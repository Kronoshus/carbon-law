"""The payment plan (Kevin, 2026-12-18): 4 payments, one every 3 months, next to paying in full. Stripe Checkout in
subscription mode takes the first payment (the journey counts as paid from it); a subscription schedule ends the
subscription after the 4th; the others arrive as invoice webhooks. A failed payment tells staff and the client once and
stops nothing."""
import asyncio
import datetime
import hashlib
import hmac
import json
import os
import sys
import tempfile
import threading
import time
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
from aprende import journey, payments, pricing

migrate.run()
c = TestClient(backend.app)
SECRET = "whsec_plan_tests"


class FakeStripe:
    def __init__(self):
        self.sessions, self.schedules = [], []
        self.schedule_fails = False

    def create_checkout_session(self, **kw):
        sid = f"cs_test_{uuid.uuid4().hex}"
        self.sessions.append(dict(kw, id=sid, mode="payment"))
        return {"id": sid, "url": "https://checkout.stripe.test/full"}

    def create_plan_checkout_session(self, **kw):
        sid = f"cs_test_{uuid.uuid4().hex}"
        self.sessions.append(dict(kw, id=sid, mode="subscription"))
        return {"id": sid, "url": "https://checkout.stripe.test/plan"}

    def schedule_installments(self, subscription_id, amounts, idempotency_key):
        if self.schedule_fails:
            raise httpx.ConnectError("no answer")
        self.schedules.append((subscription_id, amounts))
        return f"sub_sched_{subscription_id}"


@pytest.fixture
def stripe(monkeypatch):
    fake = FakeStripe()
    monkeypatch.setattr(payments, "stripe_client", lambda: fake)
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_plan")
    monkeypatch.delenv("STRIPE_MODE", raising=False)
    monkeypatch.delenv("PAYMENT_PROVIDER", raising=False)
    return fake


@pytest.fixture
def alerts(monkeypatch):
    staff, emails, pushes = [], [], []
    monkeypatch.setattr(payments, "notify_staff", lambda title, msg: staff.append((title, msg)))
    monkeypatch.setattr(backend, "send_email", lambda to, subject, body: emails.append((to, subject, body)) or True)
    monkeypatch.setattr(payments.push, "send", lambda jid, texts, url: pushes.append((jid, texts, url)) or 1)
    return {"staff": staff, "emails": emails, "pushes": pushes}


def client():
    email = f"ana-{uuid.uuid4().hex[:8]}@example.com"
    r = c.post("/auth/signup", json={"name": "Ana Torres", "email": email, "password": "long-secure-password",
                                     "source": "aprende", "adult": True})
    assert r.status_code == 200, r.text
    h = {"Authorization": "Bearer " + r.json()["token"]}
    return h, c.get("/journey", headers=h).json()["id"], email


def send(h, type_, **payload):
    return c.post("/journey/events", json={"type": type_, "payload": payload}, headers=h)


def may_pay(office=False):
    h, jid, email = client()
    send(h, "ai_disclosed")
    if office:                         # the no-AI path: staff did the intake (tests/test_no_ai_path.py does it through the routes)
        send(h, "consent", answer="no")
        journey.apply(jid, "office_intake", {}, actor="staff@example.com")
        journey.apply(jid, "names_submitted", {"names": ["Ana Torres"]}, actor="staff@example.com")
    else:
        send(h, "consent", answer="yes")
        send(h, "names_submitted", names=["Ana Torres"])
    journey.apply(jid, "conflict_auto", {"result": "clear"}, actor="system")
    journey.apply(jid, "conflict_firm", {"result": "cleared"}, actor="staff@example.com")
    journey.apply(jid, "documents_confirmed", {"codes": ["will"]}, actor="staff@example.com")
    for ev in ("scope_approved", "engagement_signed", "engagement_countersigned"):
        journey.apply(jid, ev, {}, actor="system")
    assert c.get("/journey", headers=h).json()["gates"]["may_pay"] is True
    return h, jid, email


def signed(type_, obj):
    raw = json.dumps({"id": f"evt_{uuid.uuid4().hex}", "type": type_, "data": {"object": obj}}).encode()
    t = int(time.time())
    sig = hmac.new(SECRET.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()
    return {"content": raw, "headers": {"Stripe-Signature": f"t={t},v1={sig}", "Content-Type": "application/json"}}


def post_event(type_, obj):
    r = c.post("/payments/webhook", **signed(type_, obj))
    assert r.status_code == 200
    return r


def total(h):
    return c.get("/payments/quote?codes=will", headers=h).json()["total"]


def start_plan(stripe, h, jid):
    """The client chooses the plan and pays the first payment at Checkout; Stripe sends checkout.session.completed."""
    r = c.post("/payments/checkout", json={"plan": "quarterly"}, headers=h)
    assert r.status_code == 200, r.text
    s = stripe.sessions[-1]
    sub = f"sub_{uuid.uuid4().hex[:10]}"
    post_event("checkout.session.completed", {"id": s["id"], "mode": "subscription", "payment_status": "paid",
                                              "amount_total": s["first_cents"], "subscription": sub, "invoice": f"in_first_{sub}",
                                              "metadata": {"journey_id": jid}})
    return sub


def invoice(sub, n, amount, reason="subscription_cycle", jid=None):
    return {"id": f"in_{sub}_{n}", "billing_reason": reason, "amount_paid": amount, "amount_due": amount,
            "parent": {"type": "subscription_details", "subscription_details": {"subscription": sub, "metadata": {"journey_id": jid} if jid else {}}}}


# --- the amounts and dates ---

def test_four_payments_add_up_to_the_full_price_and_the_last_absorbs_the_cents():
    assert pricing.installments(300000) == [75000, 75000, 75000, 75000]
    assert pricing.installments(290003) == [72500, 72500, 72500, 72503]
    for t in (1, 99, 250001, 499999):
        assert sum(pricing.installments(t)) == t and len(pricing.installments(t)) == 4


def test_the_payments_are_three_months_apart_on_the_same_day_or_the_months_last_day():
    dues = [p["due"] for p in pricing.plan([1, 1, 1, 1], datetime.date(2026, 11, 30))]
    assert dues == ["2026-11-30", "2027-02-28", "2027-05-30", "2027-08-30"]


def test_the_quote_shows_the_plan_after_the_discounts(stripe):
    h, jid, _ = may_pay()
    journey.apply(jid, "intake_completed", {}, actor="system")       # a discount the client earned lowers the will first
    q = c.get("/payments/quote?codes=will", headers=h).json()
    assert q["total"] < 300000
    assert [p["amount"] for p in q["plan"]] == pricing.installments(q["total"]) and sum(p["amount"] for p in q["plan"]) == q["total"]
    today = payments._today()
    assert q["plan"][0]["due"] == today.isoformat() and q["plan"][1]["due"] == pricing.add_months(today, 3).isoformat()


# --- checkout and the first payment ---

def test_a_payment_during_a_sign_in_never_freezes_the_server(stripe, alerts):
    """A sign-in holds the request lock while it waits on the event loop, and a payment needs that lock to move the
    matter's stage. Waiting for it on the event loop stopped the whole server for good (CI, 2026-12-22)."""
    h, jid, _ = may_pay()
    assert c.post("/payments/checkout", json={}, headers=h).status_code == 200
    s = stripe.sessions[-1]
    event = signed("checkout.session.completed", {"id": s["id"], "mode": "payment", "payment_status": "paid",
                                                  "amount_total": s["amount_cents"], "metadata": {"journey_id": jid}})

    async def scenario():
        transport = httpx.ASGITransport(app=backend.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client_:
            backend._request_lock.acquire()                           # the sign-in is running
            sign_in_ends = threading.Timer(2, backend._request_lock.release)   # a thread: it fires even on a frozen loop
            sign_in_ends.start()
            t0 = time.monotonic()
            webhook = asyncio.create_task(client_.post("/payments/webhook", **event))
            await asyncio.sleep(0.2)
            assert (await client_.get("/health")).status_code == 200
            waited = time.monotonic() - t0
            assert (await webhook).status_code == 200
            sign_in_ends.join()
            return waited

    assert asyncio.run(scenario()) < 1.5
    assert "paid" in c.get("/journey", headers=h).json()["facts"]


def test_the_plan_checks_out_the_first_payment_and_counts_as_paid_from_it(stripe, alerts):
    h, jid, _ = may_pay()
    amount = total(h)
    sub = start_plan(stripe, h, jid)
    s = stripe.sessions[-1]
    assert s["mode"] == "subscription" and s["first_cents"] == pricing.installments(amount)[0] and s["metadata"] == {"journey_id": jid}
    j = c.get("/journey", headers=h).json()
    assert "paid" in j["facts"]                                       # assumption PP-3: work starts after the first payment
    assert stripe.schedules == [(sub, pricing.installments(amount))]
    plan = c.get("/payments/plan", headers=h).json()["plan"]
    assert plan["paid"] == 1 and plan["status"] == "active" and [p["amount"] for p in plan["payments"]] == pricing.installments(amount)
    assert alerts["staff"] == []


def test_paying_in_full_is_unchanged_and_has_no_plan(stripe):
    h, jid, _ = may_pay()
    c.post("/payments/checkout", json={"plan": "full"}, headers=h)
    s = stripe.sessions[-1]
    assert s["mode"] == "payment" and s["amount_cents"] == total(h)
    post_event("checkout.session.completed", {"id": s["id"], "mode": "payment", "payment_status": "paid", "amount_total": s["amount_cents"],
                                              "payment_intent": "pi_1", "metadata": {"journey_id": jid}})
    assert "paid" in c.get("/journey", headers=h).json()["facts"]
    assert c.get("/payments/plan", headers=h).json() == {"plan": None} and stripe.schedules == []


def test_the_full_price_and_the_plan_are_different_checkouts(stripe):
    h, _, _ = may_pay()
    c.post("/payments/checkout", json={"plan": "full"}, headers=h)
    c.post("/payments/checkout", json={"plan": "quarterly"}, headers=h)
    assert stripe.sessions[0]["idempotency_key"] != stripe.sessions[1]["idempotency_key"]


def test_stripe_retrying_the_first_payment_records_it_and_schedules_once(stripe, alerts):
    h, jid, _ = may_pay()
    c.post("/payments/checkout", json={"plan": "quarterly"}, headers=h)
    s = stripe.sessions[-1]
    obj = {"id": s["id"], "mode": "subscription", "payment_status": "paid", "amount_total": s["first_cents"], "subscription": "sub_retry",
           "invoice": "in_retry", "metadata": {"journey_id": jid}}
    for _ in range(3):
        post_event("checkout.session.completed", obj)
    post_event("invoice.paid", invoice("sub_retry", 1, s["first_cents"], reason="subscription_create"))   # the same first payment
    assert db.query("SELECT COUNT(*) FROM payments WHERE journey_id = ?", (jid,))[0][0] == 1
    assert stripe.schedules == [("sub_retry", pricing.installments(total(h)))]


def test_an_office_client_who_said_no_to_ai_can_pay_with_the_plan(stripe):
    h, jid, _ = may_pay(office=True)
    start_plan(stripe, h, jid)
    assert "paid" in c.get("/journey", headers=h).json()["facts"]


def test_lawpay_has_no_plan(stripe, monkeypatch):
    monkeypatch.setenv("PAYMENT_PROVIDER", "lawpay")
    for k in ("LAWPAY_SECRET_KEY", "LAWPAY_PUBLIC_KEY", "LAWPAY_ACCOUNT_ID"):
        monkeypatch.setenv(k, "x")
    h, _, _ = may_pay()
    assert "plan" not in c.get("/payments/quote?codes=will", headers=h).json()
    r = c.post("/payments/checkout", json={"plan": "quarterly"}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "plan_unavailable"


# --- the other payments ---

def test_the_next_payments_are_recorded_and_the_plan_completes_after_the_fourth(stripe, alerts):
    h, jid, _ = may_pay()
    amounts = pricing.installments(total(h))
    sub = start_plan(stripe, h, jid)
    for n in (2, 3, 4):
        post_event("invoice.paid", invoice(sub, n, amounts[n - 1]))
        post_event("invoice.paid", invoice(sub, n, amounts[n - 1]))  # Stripe retries an event
    plan = c.get("/payments/plan", headers=h).json()["plan"]
    assert plan["paid"] == 4 and plan["status"] == "completed"
    assert c.get("/payments/receipt", headers=h).json()["paid_cents"] == sum(amounts)
    assert alerts["staff"] == []


def test_a_failed_payment_tells_staff_and_the_client_once_and_stops_nothing(stripe, alerts):
    h, jid, email = may_pay()
    amounts = pricing.installments(total(h))
    sub = start_plan(stripe, h, jid)
    for _ in range(3):                                                # Stripe's retries fail too: one notice each
        post_event("invoice.payment_failed", invoice(sub, 2, amounts[1]))
    assert [t for t, _ in alerts["staff"]] == ["Pago del plan no cobrado"]
    assert "pago 2 de 4" in alerts["staff"][0][1] and "una persona decide" in alerts["staff"][0][1]
    assert len(alerts["emails"]) == 1 and alerts["emails"][0][0] == email
    assert "323-543-4453" in alerts["emails"][0][2] and "payment 2 of 4" in alerts["emails"][0][2]
    assert alerts["pushes"][0][2] == "#/pago"
    assert c.get("/payments/plan", headers=h).json()["plan"]["status"] == "late"
    j = c.get("/journey", headers=h).json()
    assert "paid" in j["facts"]                                       # nothing stops on its own: a person decides
    post_event("invoice.paid", invoice(sub, 2, amounts[1]))           # Stripe's retry (or the office) collected it
    assert alerts["staff"][-1][0] == "Pago del plan cobrado"
    assert c.get("/payments/plan", headers=h).json()["plan"] == {**c.get("/payments/plan", headers=h).json()["plan"], "paid": 2, "status": "active"}


def test_when_stripe_does_not_set_the_plans_end_staff_are_told_and_the_next_event_tries_again(stripe, alerts):
    h, jid, _ = may_pay()
    amounts = pricing.installments(total(h))
    stripe.schedule_fails = True
    sub = start_plan(stripe, h, jid)
    assert "paid" in c.get("/journey", headers=h).json()["facts"]
    assert [t for t, _ in alerts["staff"]] == ["Plan de pagos sin fecha de fin"]
    stripe.schedule_fails = False
    post_event("invoice.paid", invoice(sub, 2, amounts[1]))
    assert stripe.schedules == [(sub, amounts)]


def test_an_invoice_of_a_subscription_the_app_does_not_know_is_only_flagged(stripe, alerts):
    post_event("invoice.paid", invoice("sub_unknown", 2, 100, jid="j-unknown"))
    post_event("invoice.paid", invoice("sub_other_product", 2, 100))
    assert [t for t, _ in alerts["staff"]] == ["Plan de pagos desconocido"]


def test_paying_twice_alerts_staff(stripe, alerts):
    h, jid, _ = may_pay()
    c.post("/payments/checkout", json={"plan": "full"}, headers=h)
    full = stripe.sessions[-1]
    start_plan(stripe, h, jid)
    post_event("checkout.session.completed", {"id": full["id"], "mode": "payment", "payment_status": "paid",
                                              "amount_total": full["amount_cents"], "payment_intent": "pi_2", "metadata": {"journey_id": jid}})
    assert [t for t, _ in alerts["staff"]] == ["Pago doble"]


def test_staff_see_the_plan(stripe, alerts):
    h, jid, _ = may_pay()
    start_plan(stripe, h, jid)
    em = "plan-staff@example.com"
    backend.users[em] = {"id": str(uuid.uuid4()), "name": "Staff", "email": em, "role": "paralegal",
                         "password_hash": backend.hash_pw("plan-staff-password"), "created_at": datetime.datetime.utcnow().isoformat()}
    tok = c.post("/auth/login", json={"email": em, "password": "plan-staff-password"}).json()["token"]
    detail = c.get(f"/staff/journeys/{jid}", headers={"Authorization": "Bearer " + tok}).json()
    assert detail["payment"]["plan"]["paid"] == 1 and len(detail["payment"]["plan"]["payments"]) == 4


# --- what is sent to Stripe ---

class Recorder(payments.StripeClient):
    """The real client's requests, answered like the sandbox did (2026-12-19, API 2026-11-18.endive)."""
    def __init__(self, has_schedule=False):
        super().__init__("sk_test_x")
        self.calls, self.has_schedule = [], has_schedule

    def _call(self, method, path, data=None, idempotency_key=None):
        self.calls.append((method, path, data))
        if path.startswith("/v1/subscriptions/"):
            return {"id": "sub_1", "schedule": "sub_sched_1" if self.has_schedule else None,
                    "items": {"data": [{"price": {"id": "price_1", "product": "prod_1"}}]}}
        if path.startswith("/v1/subscription_schedules"):
            return {"id": "sub_sched_1", "phases": [{"start_date": 1797717404, "end_date": 1805493404, "items": [{"price": "price_1"}]}]}
        if path == "/v1/checkout/sessions":
            return {"id": "cs_1", "url": "https://checkout.stripe.com/c/pay/cs_1"}
        raise AssertionError(path)


def test_the_schedule_charges_exactly_the_four_amounts_then_cancels():
    r = Recorder()
    assert r.schedule_installments("sub_1", [72500, 72500, 72500, 72503], "k") == "sub_sched_1"
    assert r.calls[1] == ("POST", "/v1/subscription_schedules", {"from_subscription": "sub_1"})
    _, _, d = r.calls[-1]
    assert d["end_behavior"] == "cancel" and d["proration_behavior"] == "none" and d["phases[0][start_date]"] == 1797717404
    assert d["phases[0][items][0][price]"] == "price_1" and d["phases[0][duration][interval_count]"] == 9
    assert d["phases[1][items][0][price_data][unit_amount]"] == 72503 and d["phases[1][items][0][price_data][product]"] == "prod_1"
    assert d["phases[1][items][0][price_data][recurring][interval_count]"] == 3 and d["phases[1][duration][interval_count]"] == 3
    assert "phases[2][duration][interval]" not in d


def test_equal_payments_are_one_phase_and_an_existing_schedule_is_reused():
    r = Recorder(has_schedule=True)
    r.schedule_installments("sub_1", [75000] * 4, "k")
    assert ("POST", "/v1/subscription_schedules", {"from_subscription": "sub_1"}) not in r.calls
    _, _, d = r.calls[-1]
    assert d["phases[0][duration][interval_count]"] == 12 and "phases[1][items][0][quantity]" not in d


def test_the_plan_checkout_is_a_quarterly_subscription():
    r = Recorder()
    r.create_plan_checkout_session(first_cents=75000, currency="usd", description="Memento Mori", metadata={"journey_id": "j1"},
                                   success_url="https://a/", cancel_url="https://a/#/pago", idempotency_key="k")
    _, _, d = r.calls[-1]
    assert d["mode"] == "subscription" and d["line_items[0][price_data][unit_amount]"] == 75000
    assert d["line_items[0][price_data][recurring][interval]"] == "month" and d["line_items[0][price_data][recurring][interval_count]"] == 3
    assert d["subscription_data[metadata][journey_id]"] == "j1" and d["metadata[journey_id]"] == "j1"
    assert "termina solo" in d["custom_text[submit][message]"]          # Stripe's page otherwise says "until you cancel"
