"""Onboarding sign-in by email link: one use, 15 minutes, hashed in the database, rate limited per email and per address,
and the same answer whether or not the email has an account. Email is stubbed (`app.send_email`)."""
import datetime
import os
import sys
import tempfile
import types
import uuid

os.environ.setdefault("DATABASE_URL", "")
os.environ.setdefault("CARBON_DB_PATH", tempfile.mktemp(suffix=".db"))
sys.path.insert(0, "backend")

import pytest
from fastapi.testclient import TestClient

import app as backend
import db
import migrate
from aprende import magic_link

migrate.run()
c = TestClient(backend.app)
UTC = datetime.timezone.utc
_day = [0]


@pytest.fixture(autouse=True)
def now(monkeypatch):
    """Each test on its own day of a fake clock, so rate-limit windows never overlap between tests."""
    _day[0] += 1
    t = {"now": datetime.datetime(2031, 1, 1, 12, tzinfo=UTC) + datetime.timedelta(days=_day[0])}
    monkeypatch.setattr(magic_link, "clock", types.SimpleNamespace(now=lambda: t["now"], ENABLED=False))
    return t


@pytest.fixture(autouse=True)
def mail(monkeypatch):
    sent = []
    monkeypatch.setenv("EMAIL_WEBHOOK_URL", "https://webhook.invalid/hook")
    monkeypatch.setenv("APP_ORIGIN", "https://carbon.bailment.tech/aprende")
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setattr(backend, "send_email", lambda to, subject, body: sent.append((to, subject, body)) or True)
    return sent


def email():
    return f"cliente-{uuid.uuid4().hex[:8]}@example.com"


def ask(addr, **kw):
    return c.post("/auth/link", json={"email": addr, "adult": True, "lang": "en", "theme": "sol", **kw})


def token_from(mail):
    body = mail[-1][2]
    link = next(w for w in body.split() if w.startswith("https://"))
    assert link.startswith("https://carbon.bailment.tech/aprende/#/enlace?t=")
    return link.split("?t=", 1)[1]


def verify(token):
    return c.post("/auth/link/verify", json={"token": token})


def test_new_email_gets_a_link_that_creates_a_client_with_the_choices(mail):
    addr = email()
    r = ask("  " + addr.upper() + " ")
    assert r.status_code == 202 and r.json() == {"ok": True}
    assert mail[-1][0] == addr and "Memento Mori" in mail[-1][1] and "15 minutes" in mail[-1][2]
    token = token_from(mail)
    rows = db.query("SELECT token_hash FROM magic_links WHERE email = ?", (addr,))
    assert len(rows) == 1 and rows[0][0] != token and token not in rows[0][0]     # only the hash is stored
    r = verify(token)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["created"] is True
    assert body["user"]["email"] == addr and body["user"]["role"] == "client"
    assert (body["user"]["lang"], body["user"]["theme"]) == ("en", "sol")
    assert "adult_confirmed_at" in backend.users[addr]
    h = {"Authorization": "Bearer " + body["token"]}
    assert c.get("/journey", headers=h).status_code == 200                       # the 18+ gate is passed
    assert c.get("/auth/me", headers=h).json()["theme"] == "sol"


def test_a_link_works_once(mail):
    ask(email())
    token = token_from(mail)
    assert verify(token).status_code == 200
    r = verify(token)
    assert r.status_code == 400 and r.json()["detail"] == "link_invalid"


def test_a_link_expires_after_15_minutes(mail, now):
    ask(email())
    token = token_from(mail)
    now["now"] += datetime.timedelta(minutes=15, seconds=1)
    assert verify(token).json()["detail"] == "link_invalid"
    assert verify("x" * 43).json()["detail"] == "link_invalid"                    # an unknown token: the same answer


def test_same_answer_whether_or_not_the_account_exists_and_password_sign_in_still_works(mail):
    existing = email()
    signup = c.post("/auth/signup", json={"name": "Ana", "email": existing, "password": "long-secure-password",
                                          "source": "aprende", "adult": True}).json()
    a, b = ask(existing), ask(email())
    assert (a.status_code, a.json()) == (b.status_code, b.json())
    ask(existing)
    r = verify(token_from(mail)).json()
    assert r["created"] is False and r["user"]["id"] == signup["user"]["id"]
    assert backend.users[existing]["theme"] == "sol"
    assert c.post("/auth/login", json={"email": existing, "password": "long-secure-password"}).status_code == 200


def test_staff_accounts_get_no_link_but_the_same_answer(mail):
    addr = email()
    backend.users[addr] = {"id": str(uuid.uuid4()), "name": "Staff", "email": addr, "role": "paralegal",
                           "password_hash": backend.hash_pw("staff-password"), "created_at": backend.now_iso()}
    r = ask(addr)
    assert (r.status_code, r.json()) == (202, {"ok": True})
    assert mail == []


def test_rate_limit_per_email(mail, now):
    addr = email()
    assert [ask(addr).status_code for _ in range(4)] == [202, 202, 202, 429]
    assert len(mail) == 3
    now["now"] += datetime.timedelta(minutes=16)
    assert ask(addr).status_code == 202


def test_rate_limit_per_address():
    codes = [ask(email()).status_code for _ in range(magic_link.PER_IP + 1)]
    assert codes[:-1] == [202] * magic_link.PER_IP and codes[-1] == 429


def test_the_request_needs_the_18_plus_attestation_and_known_choices(mail):
    assert ask(email(), adult=False).status_code == 400
    assert ask(email(), lang="fr").status_code == 422
    assert ask(email(), theme="neon").status_code == 422
    assert ask("no-at-sign").status_code == 422
    assert mail == []


def test_on_render_without_email_the_request_fails_clearly(monkeypatch, mail):
    monkeypatch.setenv("RENDER", "1")
    monkeypatch.delenv("EMAIL_WEBHOOK_URL")
    r = ask(email())
    assert (r.status_code, r.json()["detail"]) == (503, "email_unavailable") and mail == []


def test_without_email_in_development_the_link_is_logged(monkeypatch, mail, caplog):
    monkeypatch.delenv("EMAIL_WEBHOOK_URL")
    monkeypatch.delenv("SMTP_USER", raising=False)
    with caplog.at_level("WARNING", logger="aprende.magic_link"):
        assert ask(email()).status_code == 202
    assert "/#/enlace?t=" in caplog.text and mail == []


def test_prefs_are_saved_to_the_account(mail):
    ask(email())
    h = {"Authorization": "Bearer " + verify(token_from(mail)).json()["token"]}
    assert c.put("/auth/prefs", json={"theme": "vela"}, headers=h).json()["theme"] == "vela"
    assert c.put("/auth/prefs", json={"lang": "xx"}, headers=h).status_code == 422
    me = c.get("/auth/me", headers=h).json()
    assert (me["lang"], me["theme"]) == ("en", "vela")
    assert c.put("/auth/prefs", json={"theme": "sol"}).status_code == 401
