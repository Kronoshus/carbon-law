"""The guide (aprende/guide.py): the one next thing, from the gates, the lessons and the timeline; the daily push that says it,
with its limits (quiet hours in California, once a day, back-off, stop after payment or on opt-out); and the staff alert
when a client has not moved for days. Push delivery and staff alerts are stubbed."""
import datetime
import json
import os
import sys
import tempfile
import uuid

os.environ.setdefault("DATABASE_URL", "")
os.environ.setdefault("CARBON_DB_PATH", tempfile.mktemp(suffix=".db"))
sys.path.insert(0, "backend")

import pytest
from fastapi.testclient import TestClient
from zoneinfo import ZoneInfo

import app as backend
import db
import migrate
from aprende import clock, content, datos, guide, journey, push

migrate.run()
c = TestClient(backend.app)
HERE = os.path.dirname(os.path.abspath(__file__))
LA = ZoneInfo("America/Los_Angeles")
UTC = datetime.timezone.utc
SUB = {"endpoint": "https://fcm.googleapis.com/fcm/send/guide-", "lang": "es",
       "keys": {"p256dh": "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQtUbVlUls0VJXg7A8u-Ts1XbjhazAkj7I99e8QcYP7DkM",
                "auth": "tBHItJI5svbpez7KI4CCXg"}}

if not db.query("SELECT id FROM content_lessons WHERE id = 'lw'"):
    _bundle = content.load_dir(os.path.join(HERE, "fixtures", "learn"))
    content.import_bundle(_bundle, actor="opus")
    for _l in _bundle["lessons"]:
        for _s in _l["steps"]:
            for _it in _s["items"]:
                if _it.get("legal"):
                    content.approve(_it["id"], attorney="attorney@example.com")
                content.publish(_it["id"], actor="paralegal@example.com")


def client(lang="es", reminder="18:30"):
    r = c.post("/auth/signup", json={"name": "Ana Torres", "email": f"ana-{uuid.uuid4().hex[:8]}@example.com",
                                     "password": "long-secure-password", "source": "aprende", "adult": True})
    h = {"Authorization": "Bearer " + r.json()["token"]}
    jid = c.get("/journey", headers=h).json()["id"]
    if reminder:
        assert c.put("/progress/reminders", json={"enabled": True, "local_time": reminder}, headers=h).status_code == 200
        assert c.put("/progress/push", json={**SUB, "endpoint": SUB["endpoint"] + jid, "lang": lang}, headers=h).status_code == 200
    return h, jid


def event(h, etype, payload=None):
    r = c.post("/journey/events", json={"type": etype, "payload": payload or {}}, headers=h)
    assert r.status_code == 200, r.text


def complete(jid, lid, unit):
    db.execute("INSERT INTO lesson_completions (journey_id, lesson_id, completed_at) VALUES (?, ?, ?)",
               (jid, lid, clock.now().isoformat()))
    journey.apply(jid, f"lesson_completed:{unit}" if unit != "final" else "final_lesson_completed", {})


def answer_datos(jid, group):
    j = journey.get_journey(jid)
    for q in datos.applicable(j):
        if q["asked_after"] == group:
            datos.save(j, q["id"], answer="Respuesta de prueba")


def step(jid, now=None):
    s = guide.next_step(journey.get_journey(jid), now or clock.now())
    return s["step"], s["route"]


def monday(days_ahead, hour, minute=0):
    """A weekday at a California time, at least `days_ahead` days after now (the client's journey starts now)."""
    d = clock.now().astimezone(LA).date() + datetime.timedelta(days=days_ahead)
    while d.weekday() != 0:
        d += datetime.timedelta(days=1)
    return datetime.datetime(d.year, d.month, d.day, hour, minute, tzinfo=LA)


@pytest.fixture
def out(monkeypatch):
    o = {"push": [], "staff": []}
    monkeypatch.setattr(push, "_deliver", lambda sub, data: (o["push"].append((sub["endpoint"], json.loads(data))), 201)[1])
    monkeypatch.setattr(guide, "notify_staff", lambda title, message: o["staff"].append(title + ": " + message))
    return o


def mine(o, jid):
    return [p for e, p in o["push"] if e.endswith(jid)]


# ---------------------------------------------------------------- the next step

def test_the_next_step_follows_the_journey_from_sign_up_to_the_end():
    h, jid = client(reminder=None)
    assert step(jid) == ("disclosure", "/inicio/ia")
    event(h, "ai_disclosed")
    assert step(jid) == ("consent", "/inicio/consentimiento")
    event(h, "consent", {"answer": "yes"})
    assert step(jid) == ("names", "/inicio/nombres")
    event(h, "names_submitted", {"names": ["Ana Torres"]})
    assert step(jid) == ("lesson", "/leccion/lw")                      # the office checks the names; the lessons go on
    journey.apply(jid, "conflict_auto", {"result": "clear"})
    journey.apply(jid, "conflict_firm", {"result": "cleared"})
    complete(jid, "lw", "will")
    assert step(jid) == ("lesson", "/leccion/lt")                      # no daily limit, and no intake yet (Kevin, 2026-12-20)
    complete(jid, "lt", "trust")
    assert step(jid) == ("documents", "/documentos")
    event(h, "documents_tentative", {"codes": ["will", "trust"]})
    complete(jid, "la", "ahcd")
    assert step(jid) == ("lesson", "/leccion/lp")
    complete(jid, "lp", "poa")
    assert step(jid) == ("datos", "/perfil")                           # after the four core lessons: Tus datos, in Perfil
    for unit in ("will", "trust", "ahcd", "poa", "resumen"):
        answer_datos(jid, unit)
    assert step(jid) == ("confirm", "/resumen")
    event(h, "documents_confirmed", {"codes": ["will", "trust"]})
    assert step(jid) == ("wait", "/plan")                              # the attorney reviews the scope
    for ev, expected in (("scope_approved", ("agreement", "/acuerdo")), ("engagement_signed", ("wait", "/plan")),
                         ("engagement_countersigned", ("pay", "/pago")), ("paid", ("wait", "/plan")),
                         ("drafts_ready", ("wait", "/plan")), ("attorney_approved", ("review", "/revisar")),
                         ("client_confirmed", ("signing", "/cita?kind=signing")), ("signing_booked", ("wait", "/plan")),
                         ("signed", ("lesson", "/leccion/lf"))):
        journey.apply(jid, ev, {})
        assert step(jid) == expected, ev
    complete(jid, "lf", "final")
    assert step(jid) == ("done", "/firmados")


def test_a_client_who_said_no_is_guided_through_the_lessons_only():
    h, jid = client(reminder=None)
    event(h, "ai_disclosed")
    event(h, "consent", {"answer": "no"})
    assert step(jid) == ("lesson", "/leccion/lw")
    for lid, unit in (("lw", "will"), ("lt", "trust"), ("la", "ahcd"), ("lp", "poa")):
        complete(jid, lid, unit)
    assert step(jid) == ("refused", "/inicio/no-acepto")               # nothing collected (D-007); she may change her mind


def test_the_card_says_where_she_is_and_flags_a_step_past_its_day():
    h, jid = client(reminder=None)
    g = c.get("/journey/guide", headers=h).json()
    assert g == {"step": "disclosure", "route": "/inicio/ia", "plan_date": g["plan_date"], "lesson": None,
                 "behind": False, "day": 1, "say": None, "reminders": False}
    later = guide.for_client(journey.get_journey(jid), clock.now() + datetime.timedelta(days=3))
    assert later["behind"] is True                                    # the first step belongs to day 1


# ---------------------------------------------------------------- the push

def test_the_daily_push_names_the_next_step_once_a_day_in_her_language(out):
    h, jid = client(lang="en")
    event(h, "ai_disclosed")
    event(h, "consent", {"answer": "yes"})
    day = monday(1, 18, 31)
    guide.tick(day)
    guide.tick(day + datetime.timedelta(hours=1))
    [p] = mine(out, jid)
    assert p["url"] == "#/inicio/nombres" and "family's names" in p["body"] and "Ana" not in json.dumps(p)


def test_no_push_in_california_quiet_hours_and_late_times_go_out_before_them(out):
    _, early = client(reminder="06:00")
    _, late = client(reminder="23:00")
    day = monday(1, 6, 30)
    guide.tick(day)
    assert mine(out, early) == [] and mine(out, late) == []
    guide.tick(day.replace(hour=8, minute=5))
    assert len(mine(out, early)) == 1
    guide.tick(day.replace(hour=20, minute=35))                       # 23:00 is quiet: the reminder comes at 20:30
    assert len(mine(out, late)) == 1
    guide.tick(day.replace(hour=23, minute=5))
    assert len(mine(out, late)) == 1


def test_unanswered_pushes_back_off_then_stop_and_progress_starts_them_again(out):
    h, jid = client()
    first = monday(1, 18, 31)
    for n in range(25):
        guide.tick(first + datetime.timedelta(days=n))
    sent = [p for p in mine(out, jid)]
    assert len(sent) == 5                                              # days 0, 1, 3, 6, 13; then staff take over
    assert sent[0]["body"].startswith("Cuando pueda") and "nota breve" in sent[0]["body"]
    event(h, "ai_disclosed")                                           # she moves: the guide starts again, on the next step
    assert guide.nudge(jid, first + datetime.timedelta(days=26)) == 1
    assert mine(out, jid)[-1]["url"] == "#/inicio/consentimiento"


def test_no_push_on_a_day_she_moved_after_payment_or_without_reminders(out):
    h, jid = client()
    assert guide.nudge(jid, clock.now()) == 0                          # she signed up today
    assert guide.nudge(jid, clock.now() + datetime.timedelta(days=1)) == 1
    journey.apply(jid, "paid", {})
    assert guide.nudge(jid, clock.now() + datetime.timedelta(days=3)) == 0
    h2, jid2 = client()
    assert c.put("/progress/reminders", json={"enabled": False, "local_time": "18:30"}, headers=h2).status_code == 200
    assert guide.nudge(jid2, clock.now() + datetime.timedelta(days=1)) == 0 and mine(out, jid2) == []


# ---------------------------------------------------------------- staff

def test_staff_hear_once_per_step_when_a_client_has_not_moved_for_days(out):
    h, jid = client(reminder=None)
    guide.alert_staff(clock.now() + datetime.timedelta(days=2))
    assert not [s for s in out["staff"] if jid in s]
    guide.tick(monday(6, 10))
    guide.tick(monday(6, 11))
    [alert] = [s for s in out["staff"] if jid in s]
    assert "disclosure" in alert and "Ana" not in alert and "Torres" not in alert
    event(h, "ai_disclosed")                                           # a new step, and again no progress for days
    guide.tick(monday(13, 10))
    assert len([s for s in out["staff"] if jid in s]) == 2


def test_no_staff_alert_at_night_or_at_the_weekend(out):
    _, jid = client(reminder=None)
    guide.tick(monday(6, 20))
    guide.tick(monday(6, 10) - datetime.timedelta(days=1))             # Sunday
    assert not [s for s in out["staff"] if jid in s]


def test_the_wording_is_bilingual_and_marked_for_the_attorney():
    for s in guide.PUSHED:
        assert guide.TEXT[s]["es"] and guide.TEXT[s]["en"], s
    assert "attorney approval" in open(guide.__file__, encoding="utf-8").read()


def test_the_push_follows_the_language_she_uses_the_app_in(out):
    """Kevin, 2026-12-20: one language throughout. A device that subscribed in Spanish gets English after Perfil changes it."""
    h, jid = client(lang="es")
    assert c.put("/auth/prefs", json={"lang": "en"}, headers=h).status_code == 200
    assert guide.nudge(jid, clock.now() + datetime.timedelta(days=1)) == 1
    assert "how the app works" in mine(out, jid)[-1]["body"]
