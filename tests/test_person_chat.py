"""Chat with a person at the firm: one thread per journey, staff alerted by phone without content, replies pushed."""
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

import app as backend
import db
import migrate
from aprende import messages, push

migrate.run()
c = TestClient(backend.app)

PARA, ATT = "pm-para@example.com", "pm-att@example.com"
PW = "pm-password-1"
for _em, _role in ((PARA, "paralegal"), (ATT, "attorney")):
    backend.users[_em] = {"id": str(uuid.uuid4()), "name": "Marta Ruiz" if _role == "paralegal" else "Raval", "email": _em,
                          "role": _role, "password_hash": backend.hash_pw(PW), "created_at": datetime.datetime.utcnow().isoformat()}


def login(em):
    return {"Authorization": "Bearer " + c.post("/auth/login", json={"email": em, "password": PW}).json()["token"]}


def client(name="Ana Torres"):
    r = c.post("/auth/signup", json={"name": name, "email": f"c-{uuid.uuid4().hex[:8]}@example.com",
                                     "password": "long-secure-password", "source": "aprende", "adult": True})
    assert r.status_code == 200, r.text
    h = {"Authorization": "Bearer " + r.json()["token"]}
    return h, c.get("/journey", headers=h).json()["id"]


@pytest.fixture
def out(monkeypatch):
    o = {"staff": [], "push": []}
    monkeypatch.setattr(messages.notify, "notify_staff", lambda title, message: o["staff"].append((title, message)))
    monkeypatch.setattr(push, "_deliver", lambda sub, data: (o["push"].append(json.loads(data)), 201)[1])
    return o


def test_a_client_message_reaches_staff_and_alerts_by_phone_without_names_or_content(out):
    h, jid = client("Ana Torres")
    assert c.get("/journey/messages", headers=h).json()["messages"] == []
    r = c.post("/journey/messages", json={"body": "  ¿Puedo cambiar la fecha de la firma?  "}, headers=h)
    assert r.status_code == 200, r.text
    assert [m["body"] for m in r.json()["messages"]] == ["¿Puedo cambiar la fecha de la firma?"]
    assert len(out["staff"]) == 1
    title, message = out["staff"][0]
    assert jid in message and "Ana" not in title + message and "firma" not in title + message

    c.post("/journey/messages", json={"body": "Y otra pregunta."}, headers=h)
    assert len(out["staff"]) == 1                                   # one alert until staff open the thread

    row = next(r for r in c.get("/staff/journeys", headers=login(PARA)).json() if r["journey_id"] == jid)
    assert row["messages"] == {"unread": 2, "waiting": True}
    thread = c.get(f"/staff/journeys/{jid}/messages", headers=login(PARA)).json()["messages"]
    assert [m["from"] for m in thread] == ["client", "client"]
    row = next(r for r in c.get("/staff/journeys", headers=login(PARA)).json() if r["journey_id"] == jid)
    assert row["messages"] == {"unread": 0, "waiting": True}

    c.post("/journey/messages", json={"body": "¿Me oyen?"}, headers=h)
    assert len(out["staff"]) == 2                                   # read, so the next message alerts again


def test_a_staff_reply_reaches_the_client_and_a_push_carries_no_text(out):
    h, jid = client()
    c.post("/journey/messages", json={"body": "Hola"}, headers=h)
    c.put("/progress/reminders", json={"enabled": True, "local_time": "18:00"}, headers=h)
    push.subscribe(jid, "https://push.example/pm-" + uuid.uuid4().hex, "p", "a", "es")
    r = c.post(f"/staff/journeys/{jid}/messages", json={"body": "Sí, la cambiamos. Llámenos."}, headers=login(PARA))
    assert r.status_code == 200, r.text
    assert out["push"] and all("cambiamos" not in p["body"] for p in out["push"])
    assert out["push"][0]["url"] == "#/aprender?chat=1"

    d = c.get("/journey/messages", headers=h).json()
    assert d["unread"] == 1
    reply = d["messages"][-1]
    assert reply == {**reply, "from": "staff", "author": "Marta Ruiz", "body": "Sí, la cambiamos. Llámenos."}
    assert "staff_email" not in reply
    assert c.post("/journey/messages/read", headers=h).status_code == 200
    assert c.get("/journey/messages", headers=h).json()["unread"] == 0
    row = next(r for r in c.get("/staff/journeys", headers=login(ATT)).json() if r["journey_id"] == jid)
    assert row["messages"] == {"unread": 0, "waiting": False}
    assert any(a["action"] == "reply" and a["entity"] == "person_message" and a["detail"] == "" for a in backend.audit)


def test_each_client_sees_only_their_own_thread(out):
    a, ajid = client()
    b, bjid = client()
    c.post("/journey/messages", json={"body": "solo de Ana"}, headers=a)
    assert c.get("/journey/messages", headers=b).json()["messages"] == []
    assert c.get(f"/staff/journeys/{ajid}/messages", headers=a).status_code == 403


def test_empty_or_long_messages_are_refused(out):
    h, jid = client()
    assert c.post("/journey/messages", json={"body": "   "}, headers=h).status_code == 422
    assert c.post("/journey/messages", json={"body": "x" * 2001}, headers=h).status_code == 422
    assert c.post(f"/staff/journeys/{jid}/messages", json={"body": ""}, headers=login(PARA)).status_code == 422
    assert c.post("/staff/journeys/nope/messages", json={"body": "hola"}, headers=login(PARA)).status_code == 404
    assert out["staff"] == []


def test_the_thread_warns_before_the_conflict_check_and_leaves_office_hours_to_the_app(out):
    h, jid = client()
    d = c.get("/journey/messages", headers=h).json()
    assert d["details_ok"] is False
    assert "hours" not in d                     # the app shows the firm's office hours from office.json, not the booking hours
