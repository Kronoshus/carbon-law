"""Payment providers (PAYMENT_PROVIDER=stripe|lawpay), the friendly failures of the Pago screen, and LawPay charges,
webhooks and refunds against fakes. Fictional people only; no network."""
import datetime
import os
import sys
import tempfile
import uuid

os.environ.setdefault("DATABASE_URL", "")
os.environ.setdefault("CARBON_DB_PATH", tempfile.mktemp(suffix=".db"))
sys.path.insert(0, "backend")

import httpx
import pytest
from fastapi.testclient import TestClient

import app as backend
import db
import migrate
from aprende import journey, lawpay, payments

migrate.run()
c = TestClient(backend.app)


def client():
    body = {"name": "Ana Torres", "email": f"ana-{uuid.uuid4().hex[:8]}@example.com", "password": "long-secure-password",
            "source": "aprende", "adult": True}
    return {"Authorization": "Bearer " + c.post("/auth/signup", json=body).json()["token"]}


def send(h, type_, **payload):
    return c.post("/journey/events", json={"type": type_, "payload": payload}, headers=h)


def may_pay():
    h = client()
    send(h, "ai_disclosed"); send(h, "consent", answer="yes")
    jid = send(h, "names_submitted", names=["Ana Torres"]).json()["id"]
    journey.apply(jid, "conflict_auto", {"result": "clear"}, actor="system")
    journey.apply(jid, "conflict_firm", {"result": "cleared"}, actor="staff@example.com")
    send(h, "documents_confirmed", codes=["will"])
    for ev in ("scope_approved", "engagement_signed", "engagement_countersigned"):
        journey.apply(jid, ev, {}, actor="system")
    return h, jid


def paid(h):
    return "paid" in c.get("/journey", headers=h).json()["facts"]


def admin():
    email = f"admin-{uuid.uuid4().hex[:6]}@example.com"
    backend.users[email] = {"id": str(uuid.uuid4()), "name": "Admin", "email": email, "role": "admin",
                            "password_hash": backend.hash_pw("admin-password-pp"), "created_at": datetime.datetime.utcnow().isoformat()}
    return {"Authorization": "Bearer " + c.post("/auth/login", json={"email": email, "password": "admin-password-pp"}).json()["token"]}


class FakeStripe:
    def __init__(self):
        self.sessions, self.refunds, self.status, self.fail = {}, [], "unpaid", None

    def create_checkout_session(self, *, amount_cents, currency, description, metadata, success_url, cancel_url, idempotency_key):
        if self.fail:
            raise self.fail
        sid = f"cs_test_{uuid.uuid4().hex}"
        self.sessions[sid] = dict(amount_total=amount_cents, metadata=metadata, success_url=success_url, cancel_url=cancel_url)
        return {"id": sid, "url": f"https://checkout.stripe.test/{sid}"}

    def retrieve_checkout_session(self, sid):
        return {"id": sid, "payment_status": self.status, "payment_intent": "pi_" + sid, **self.sessions[sid]}

    def refund(self, payment_intent, amount_cents, idempotency_key):
        self.refunds.append((payment_intent, amount_cents))
        return {"id": "re_" + uuid.uuid4().hex}


class FakeLawPay:
    def __init__(self):
        self.charges, self.refunds, self.fail = [], [], None

    def charge(self, *, amount_cents, token, account_id, reference):
        if self.fail:
            raise self.fail
        ch = {"id": "ch_" + uuid.uuid4().hex, "type": "CHARGE", "status": "AUTHORIZED", "amount": amount_cents,
              "account_id": account_id, "reference": reference, "token": token}
        self.charges.append(ch)
        return ch

    def transaction(self, tid):
        for ch in self.charges:
            if ch["id"] == tid:
                return ch
        raise httpx.HTTPStatusError("not found", request=httpx.Request("GET", "http://x"), response=httpx.Response(404))

    def refund(self, charge_id, amount_cents):
        self.refunds.append((charge_id, amount_cents))
        return {"id": "rf_" + uuid.uuid4().hex, "type": "REFUND"}


@pytest.fixture
def alerts(monkeypatch):
    out = []
    monkeypatch.setattr(payments, "notify_staff", lambda title, message: out.append(title))
    return out


@pytest.fixture
def stripe(monkeypatch):
    fake = FakeStripe()
    monkeypatch.setattr(payments, "stripe_client", lambda: fake)
    for k in ("PAYMENT_PROVIDER", "STRIPE_MODE", "APP_ORIGIN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_tests")
    return fake


@pytest.fixture
def lp(monkeypatch):
    fake = FakeLawPay()
    monkeypatch.setattr(payments, "lawpay_client", lambda: fake)
    monkeypatch.delenv("LAWPAY_MODE", raising=False)
    monkeypatch.setenv("PAYMENT_PROVIDER", "lawpay")
    monkeypatch.setenv("LAWPAY_SECRET_KEY", "lp_test_secret")
    monkeypatch.setenv("LAWPAY_PUBLIC_KEY", "m_test_public")
    monkeypatch.setenv("LAWPAY_ACCOUNT_ID", "acct_trust_test")
    return fake


# --- what the Pago screen is told before and when it asks to pay ---

def test_without_keys_the_client_is_told_before_paying_and_staff_are_alerted(stripe, monkeypatch, alerts):
    monkeypatch.delenv("STRIPE_SECRET_KEY")
    h, _ = may_pay()
    assert c.get("/payments/config", headers=h).json() == {"mode": "test", "provider": "stripe", "ready": False}
    r = c.post("/payments/checkout", headers=h)
    assert r.status_code == 503 and r.json() == {"error": "not_configured"}
    assert stripe.sessions == {} and alerts == ["Pagos sin configurar"]
    monkeypatch.setenv("PAYMENT_PROVIDER", "paypal")                  # a typo is a missing setting, not a crash
    assert c.post("/payments/checkout", headers=h).json() == {"error": "not_configured"}


def test_stripe_returns_the_client_to_the_page_she_paid_from(stripe):
    h, _ = may_pay()
    r = c.post("/payments/checkout", json={"return_to": "https://mementomori.carbonlg.com/aprende/"}, headers=h)
    assert r.status_code == 200 and r.json()["provider"] == "stripe"
    assert r.json()["session_id"] == list(stripe.sessions)[-1]       # the side panel asks about it while Stripe's tab is open
    s = list(stripe.sessions.values())[-1]
    assert s["success_url"] == "https://mementomori.carbonlg.com/aprende/#/pago/listo?session_id={CHECKOUT_SESSION_ID}"
    assert s["cancel_url"] == "https://mementomori.carbonlg.com/aprende/#/pago"


def test_a_return_address_on_another_site_is_ignored(stripe, monkeypatch):
    monkeypatch.setenv("APP_ORIGIN", "https://mementomori.carbonlg.com/aprende")
    h, _ = may_pay()
    c.post("/payments/checkout", json={"return_to": "https://evil.example.com/aprende/"}, headers=h)
    assert list(stripe.sessions.values())[-1]["success_url"].startswith("https://mementomori.carbonlg.com/aprende/#/pago/listo")


def test_a_stripe_failure_is_a_friendly_error_and_an_alert(stripe, alerts):
    stripe.fail = httpx.HTTPStatusError("401", request=httpx.Request("POST", "http://x"), response=httpx.Response(401))
    h, _ = may_pay()
    r = c.post("/payments/checkout", headers=h)
    assert r.status_code == 502 and r.json() == {"error": "provider"} and alerts == ["Stripe no abrió el pago"]


# --- Stripe: the return asks Stripe, so a missing webhook never strands the client ---

def test_the_return_records_a_payment_stripe_confirms(stripe):
    h, jid = may_pay()
    c.post("/payments/checkout", headers=h)
    sid = list(stripe.sessions)[-1]
    assert c.get(f"/payments/return?session_id={sid}", headers=h).json() == {"paid": False}     # not paid yet at Stripe
    stripe.status = "paid"
    assert c.get(f"/payments/return?session_id={sid}", headers=h).json() == {"paid": True}
    assert db.query("SELECT provider, charge_id FROM payments WHERE journey_id = ?", (jid,)) == [("stripe", "pi_" + sid)]


def test_the_return_never_asks_about_another_clients_session(stripe):
    h, _ = may_pay()
    c.post("/payments/checkout", headers=h)
    sid = list(stripe.sessions)[-1]
    stripe.status = "paid"
    other, _ = may_pay()
    assert c.get(f"/payments/return?session_id={sid}", headers=other).json() == {"paid": False}


# --- LawPay: hosted fields token, charged here ---

def test_lawpay_checkout_hands_the_page_a_session_and_the_public_key_only(lp):
    h, _ = may_pay()
    total = c.get("/payments/quote?codes=will", headers=h).json()["total"]
    r = c.post("/payments/checkout", headers=h)
    body = r.json()
    assert r.status_code == 200 and body["provider"] == "lawpay" and body["public_key"] == "m_test_public"
    assert body["amount_cents"] == total and body["session_id"].startswith("lp_") and "lp_test_secret" not in r.text
    assert c.get("/payments/config", headers=h).json() == {"mode": "test", "provider": "lawpay", "ready": True}


def test_lawpay_charges_the_servers_amount_into_the_configured_account_once(lp):
    h, jid = may_pay()
    sid = c.post("/payments/checkout", headers=h).json()["session_id"]
    total = c.get("/payments/quote?codes=will", headers=h).json()["total"]
    r = c.post("/payments/confirm", json={"session_id": sid, "token": "tok_1", "amount_cents": 1}, headers=h)
    assert r.status_code == 200 and r.json() == {"paid": True} and paid(h)
    ch = lp.charges[-1]
    assert (ch["amount"], ch["account_id"], ch["reference"], ch["token"]) == (total, "acct_trust_test", sid, "tok_1")
    assert c.post("/payments/confirm", json={"session_id": sid, "token": "tok_2"}, headers=h).json() == {"paid": True}
    assert len(lp.charges) == 1
    assert db.query("SELECT COUNT(*) FROM journey_events WHERE journey_id = ? AND type = 'paid'", (jid,))[0][0] == 1


def test_a_declined_card_can_be_tried_again(lp):
    h, _ = may_pay()
    sid = c.post("/payments/checkout", headers=h).json()["session_id"]
    lp.fail = lawpay.Declined("card_declined_insufficient_funds")
    r = c.post("/payments/confirm", json={"session_id": sid, "token": "tok_1"}, headers=h)
    assert r.status_code == 402 and r.json() == {"error": "declined", "code": "card_declined_insufficient_funds"} and not paid(h)
    lp.fail = None
    assert c.post("/payments/confirm", json={"session_id": sid, "token": "tok_2"}, headers=h).json() == {"paid": True}


def test_no_answer_from_lawpay_blocks_a_second_charge_and_alerts_staff(lp, alerts):
    h, _ = may_pay()
    sid = c.post("/payments/checkout", headers=h).json()["session_id"]
    lp.fail = httpx.ReadTimeout("timeout")
    r = c.post("/payments/confirm", json={"session_id": sid, "token": "tok_1"}, headers=h)
    assert r.status_code == 502 and r.json() == {"error": "unconfirmed"} and alerts == ["LawPay sin respuesta"]
    lp.fail = None
    assert c.post("/payments/confirm", json={"session_id": sid, "token": "tok_2"}, headers=h).status_code == 409
    assert lp.charges == []


def test_lawpay_never_charges_before_both_signatures_or_on_another_clients_session(lp):
    h, jid = may_pay()
    sid = c.post("/payments/checkout", headers=h).json()["session_id"]
    other, _ = may_pay()
    assert c.post("/payments/confirm", json={"session_id": sid, "token": "t"}, headers=other).status_code == 404
    journey.apply(jid, "conflict_firm", {"result": "hold"}, actor="staff@example.com")
    assert c.post("/payments/confirm", json={"session_id": sid, "token": "t"}, headers=h).status_code == 409
    assert lp.charges == []


def test_the_lawpay_webhook_only_believes_what_lawpay_says(lp):
    h, jid = may_pay()
    sid = c.post("/payments/checkout", headers=h).json()["session_id"]
    forged = {"type": "transaction.authorized", "data": {"id": "ch_forged", "status": "AUTHORIZED", "reference": sid, "amount": 1}}
    assert c.post("/payments/webhook/lawpay", json=forged).status_code == 200 and not paid(h)
    total = c.get("/payments/quote?codes=will", headers=h).json()["total"]
    other_account = lp.charge(amount_cents=total, token="t", account_id="acct_someone_else", reference=sid)
    c.post("/payments/webhook/lawpay", json={"type": "transaction.authorized", "data": {"id": other_account["id"]}})
    assert not paid(h)
    # the charge went through but /payments/confirm never got the answer: the event records it
    ch = lp.charge(amount_cents=total, token="t", account_id="acct_trust_test", reference=sid)
    assert c.post("/payments/webhook/lawpay", json={"events": [{"type": "transaction.authorized", "data": {"id": ch["id"]}}]}).status_code == 200
    assert paid(h) and db.query("SELECT charge_id FROM payments WHERE journey_id = ?", (jid,)) == [(ch["id"],)]


# --- refunds go back through the provider that took the money ---

def test_a_lawpay_refund_is_made_at_lawpay_and_recorded(lp):
    h, jid = may_pay()
    sid = c.post("/payments/checkout", headers=h).json()["session_id"]
    c.post("/payments/confirm", json={"session_id": sid, "token": "t"}, headers=h)
    r = c.post(f"/staff/journeys/{jid}/refunds", json={"amount_cents": 5000, "reason": "prueba"}, headers=admin())
    assert r.status_code == 200 and r.json()["provider_refund_id"].startswith("rf_")
    assert lp.refunds == [(lp.charges[-1]["id"], 5000)]
    assert c.get("/payments/receipt", headers=h).json()["refunds"][0]["amount_cents"] == 5000


def test_a_stripe_refund_uses_the_payment_intent_and_a_refused_refund_records_nothing(stripe):
    h, jid = may_pay()
    c.post("/payments/checkout", headers=h)
    sid = list(stripe.sessions)[-1]
    stripe.status = "paid"
    c.get(f"/payments/return?session_id={sid}", headers=h)
    adm = admin()
    assert c.post(f"/staff/journeys/{jid}/refunds", json={"amount_cents": 700, "reason": "prueba"}, headers=adm).status_code == 200
    assert stripe.refunds == [("pi_" + sid, 700)]
    stripe.refund = lambda *a: (_ for _ in ()).throw(httpx.ConnectError("down"))
    assert c.post(f"/staff/journeys/{jid}/refunds", json={"amount_cents": 700, "reason": "prueba"}, headers=adm).status_code == 502
    assert len(c.get("/payments/receipt", headers=h).json()["refunds"]) == 1
