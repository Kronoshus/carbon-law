"""The demo autopilot (release for the office test): off by default, on only with APRENDE_DEMO_AUTOPILOT=1 AND the firm
switch; while on it plays the firm's part of the journey, audited as "demo-autopilot"; off again, nothing of it reaches
a real client (the DEMO letter, the all-day hours, the same-day lessons)."""
import datetime
import os
import sys
import tempfile
import uuid

os.environ.setdefault("DATABASE_URL", "")
os.environ.setdefault("CARBON_DB_PATH", tempfile.mktemp(suffix=".db"))
sys.path.insert(0, "backend")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app as backend  # noqa: E402
import db  # noqa: E402
import migrate  # noqa: E402
from aprende import autopilot, booking, clock, conflicts, engagement, learn, legacy, payments, signing, timeline  # noqa: E402
from aprende import journey  # noqa: E402

migrate.run()
c = TestClient(backend.app)

ADMIN = "ap-admin@example.com"
backend.users[ADMIN] = {"id": str(uuid.uuid4()), "name": "AP Admin", "email": ADMIN, "role": "admin",
                        "password_hash": backend.hash_pw("ap-admin-password"), "created_at": datetime.datetime.utcnow().isoformat()}


def admin():
    t = c.post("/auth/login", json={"email": ADMIN, "password": "ap-admin-password"}).json()["token"]
    return {"Authorization": "Bearer " + t}


def client():
    body = {"name": "Demo Persona", "email": f"demo-{uuid.uuid4().hex[:8]}@example.com", "password": "long-secure-password",
            "source": "aprende", "adult": True}
    r = c.post("/auth/signup", json=body)
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def send(h, type_, **payload):
    r = c.post("/journey/events", json={"type": type_, "payload": payload}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def switch(on):
    return c.put("/staff/firm-settings", json={"switches": {"demo_autopilot": on}}, headers=admin())


@pytest.fixture
def quiet(monkeypatch):
    for mod in (booking, signing):
        monkeypatch.setattr(mod, "notify_staff", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(booking, "send_confirmation", lambda *a, **k: None)
    monkeypatch.setattr(conflicts, "notify_staff", lambda *a, **k: None, raising=False)


@pytest.fixture
def demo(monkeypatch, quiet):
    monkeypatch.setenv("APRENDE_DEMO_AUTOPILOT", "1")
    assert switch(True).status_code == 200
    yield
    assert switch(False).status_code == 200


def test_off_by_default_and_needs_the_environment(monkeypatch):
    monkeypatch.delenv("APRENDE_DEMO_AUTOPILOT", raising=False)
    got = c.get("/staff/firm-settings", headers=admin()).json()
    assert got["switches"]["demo_autopilot"] is False and got["demo_autopilot"] == {"allowed": False, "active": False}
    r = switch(True)
    assert r.status_code == 422 and "APRENDE_DEMO_AUTOPILOT" in r.text
    assert c.get("/settings/public").json()["demo"] is False
    monkeypatch.setenv("APRENDE_DEMO_AUTOPILOT", "1")
    assert not autopilot.active()                         # the environment alone is not enough: the switch is off


def test_one_person_walks_the_whole_journey(demo):
    assert c.get("/settings/public").json()["demo"] is True
    h = client()
    send(h, "ai_disclosed"); send(h, "consent", answer="yes")
    j = send(h, "names_submitted", names=["Persona Inventada"])
    jid = j["id"]
    assert j["conflict"] == "clear" and j["gates"]["may_collect_details"]        # the empty firm list no longer holds it
    assert conflicts.get_check(jid)["decision"] == "cleared"

    j = send(h, "documents_confirmed", codes=["will"])
    assert j["gates"]["may_sign_engagement"]                                     # scope approved at once

    letter = c.get("/engagement?lang=en", headers=h).json()
    assert letter["text"].startswith("# " + autopilot.DEMO_TITLE) and "DEMO-000000" in letter["text"]
    r = c.post("/engagement/sign", json={"name": "Demo Persona", "accept": True, "sha256": letter["sha256"]}, headers=h)
    assert r.status_code == 200, r.text
    sig = engagement.signature(jid)
    assert sig["attorney_name"] == autopilot.ACTOR and sig["attorney_signed_at"]
    j = journey.get_journey(jid)
    assert j["gates"]["may_pay"]

    assert payments._accept(j, "cs_test_demo_" + jid, payments._total(j), by="stripe")   # payment stays real (Stripe)
    rec = legacy.add_document_version(j["matter_id"], jid, "Last will and testament",
                                      {"status": "Attorney Review", "attorney_only": True, "content": "draft [ATTORNEY TO COMPLETE: x]"})
    journey.apply(jid, "drafts_ready", {}, actor="system")
    assert "attorney_approved" in journey.get_journey(jid)["facts"]
    assert backend.documents[rec["id"]]["status"] == "Attorney Approved" and not backend.documents[rec["id"]]["attorney_only"]

    j = journey.apply(jid, "client_confirmed", {}, actor="system")
    today = clock.now().astimezone(booking.LA).date()
    slots = c.get(f"/booking/slots?kind=signing&from={today}&days=2", headers=h).json()["slots"]
    assert slots                                                                 # every day, all day
    r = c.post("/booking", json={"kind": "signing", "start": slots[0]["start"]}, headers=h)
    assert r.status_code == 200, r.text
    j = journey.get_journey(jid)
    assert "signed" in j["facts"] and j["gates"]["may_take_final_lesson"]
    assert [d["name"] for d in signing.list_for_journey(jid)] == ["DEMO signing record"]

    actors = {a for (a,) in db.query("SELECT actor FROM journey_events WHERE journey_id = ?", (jid,))}
    assert autopilot.ACTOR in actors
    done = {e["action"] for e in backend.audit if e["actor"] == autopilot.ACTOR and e["entity_id"] == jid}
    assert done == {"conflict_cleared", "scope_approved", "engagement_countersigned", "drafts_approved", "signed"}


def test_no_day_pacing_and_a_timeline_of_today(demo):
    assert learn._lessons_per_day() == 99
    h = client()
    jid = send(h, "ai_disclosed")["id"]
    steps = timeline.for_journey(journey.get_journey(jid), clock.now())
    today = clock.now().astimezone(timeline.LA).date().isoformat()
    assert {s["date"] for s in steps} == {today} and steps[0]["status"] == "today"


def test_turned_off_nothing_of_the_demo_reaches_a_client(monkeypatch, quiet):
    monkeypatch.setenv("APRENDE_DEMO_AUTOPILOT", "1")
    assert switch(True).status_code == 200
    autopilot.ensure_template()
    assert switch(False).status_code == 200
    assert not autopilot.active()
    tpl = engagement.approved_template()
    assert tpl is None or autopilot.DEMO_TITLE not in tpl["es"]
    assert engagement.firm_profile() != autopilot.PROFILE
    assert learn._lessons_per_day() != 99
    h = client()
    send(h, "ai_disclosed"); send(h, "consent", answer="yes")
    j = send(h, "names_submitted", names=["Otra Persona"])
    assert j["conflict"] == "pending"                                            # waits for the firm again
