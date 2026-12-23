"""Payments: one provider at a time (PAYMENT_PROVIDER=stripe|lawpay), test mode until the firm approves live.

Stripe: the client pays on Stripe's Checkout page; the signed webhook, or the client's return (the server asks Stripe),
records the payment. LawPay: the client types the card into LawPay's hosted fields on the Pago screen, the browser gets a
one-time token, and /payments/confirm charges it here. Either way the card never reaches this server, the amount is the
server's own quote, and `_accept` is the one place a payment is recorded.

The payment plan (Stripe only): 4 payments, one every 3 months. Checkout runs in subscription mode for the first payment;
once it is paid, a subscription schedule ends the subscription after the 4th charge (docs.stripe.com/billing/subscriptions/
subscription-schedules/use-cases, "Installment plans"). The journey counts as paid after the first payment; the others
arrive as invoice.paid / invoice.payment_failed webhooks. A failed payment alerts staff and the client and stops nothing."""
import datetime
import hashlib
import hmac
import json
import logging
import os
import time
import uuid
from typing import Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

import app as backend_app
import db
from aprende import analytics, auth, clock, journey, jobs, lawpay, legacy, offices, pricing, push
from aprende.notify import notify_staff

router = APIRouter()
log = logging.getLogger("aprende.payments")

# What each provider needs before a client can pay. LAWPAY_ACCOUNT_ID picks the deposit account (trust or operating):
# that choice is the attorney's (docs/backend-deployment.md), so there is deliberately no default.
REQUIRED = {"stripe": ("STRIPE_SECRET_KEY",), "lawpay": ("LAWPAY_SECRET_KEY", "LAWPAY_PUBLIC_KEY", "LAWPAY_ACCOUNT_ID")}
PAID = ("AUTHORIZED", "COMPLETED")                         # a LawPay charge that took the money (captured daily)


def provider():
    return os.environ.get("PAYMENT_PROVIDER", "stripe").strip().lower()


def missing_config():
    """The server settings this provider still needs (names only), so a client never meets a dead button."""
    need = REQUIRED.get(provider())
    if need is None:
        return ["PAYMENT_PROVIDER"]
    return [k for k in need if not os.environ.get(k)]


def _approved():
    rows = db.query("SELECT value_json FROM settings WHERE key = ?", ("payments_live_approved",))
    if not rows:
        return False
    try:
        return bool(json.loads(rows[0][0]))
    except (ValueError, TypeError):
        return False


def _wants_live():
    return os.environ.get("LAWPAY_MODE" if provider() == "lawpay" else "STRIPE_MODE", "test").lower() == "live"


def mode():
    return "live" if _wants_live() and _approved() else "test"


def _refuse(status, error, **extra):
    """An error the Pago screen turns into the client's own words (aprende/i18n: pago.error.*)."""
    return JSONResponse(status_code=status, content={"error": error, **extra})


PLAN_STRIPE_NOTE = ("Plan de 4 pagos, uno cada 3 meses: Stripe cobra solo esos 4 pagos y el plan termina solo. / "
                    "4-payment plan, one payment every 3 months: Stripe charges only those 4 payments, then the plan ends by itself.")


class StripeClient:
    def __init__(self, secret_key=None):
        self.secret_key = secret_key if secret_key is not None else os.environ.get("STRIPE_SECRET_KEY", "")
        self.base = os.environ.get("STRIPE_API_BASE", "https://api.stripe.com")

    def _call(self, method, path, data=None, idempotency_key=None):
        headers = {"Authorization": f"Bearer {self.secret_key}"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        r = httpx.request(method, self.base + path, data=data, headers=headers, timeout=30)
        r.raise_for_status()
        return r.json()

    def create_checkout_session(self, *, amount_cents, currency, description, metadata, success_url, cancel_url, idempotency_key):
        data = {
            "mode": "payment",
            "success_url": success_url,
            "cancel_url": cancel_url,
            "line_items[0][price_data][currency]": currency,
            "line_items[0][price_data][product_data][name]": description or "Memento Mori",
            "line_items[0][price_data][unit_amount]": int(amount_cents),
            "line_items[0][quantity]": 1,
        }
        for k, v in (metadata or {}).items():
            data[f"metadata[{k}]"] = v
        j = self._call("POST", "/v1/checkout/sessions", data, idempotency_key)
        return {"id": j["id"], "url": j["url"]}

    def create_plan_checkout_session(self, *, first_cents, currency, description, metadata, success_url, cancel_url, idempotency_key):
        """The payment plan's Checkout: a subscription whose price repeats every PLAN_MONTHS months until
        schedule_installments ends it."""
        data = {
            "mode": "subscription",
            "success_url": success_url,
            "cancel_url": cancel_url,
            "line_items[0][price_data][currency]": currency,
            "line_items[0][price_data][product_data][name]": description or "Memento Mori",
            "line_items[0][price_data][unit_amount]": int(first_cents),
            "line_items[0][price_data][recurring][interval]": "month",
            "line_items[0][price_data][recurring][interval_count]": pricing.PLAN_MONTHS,
            "line_items[0][quantity]": 1,
            # Stripe's page says "until you cancel": this says the plan ends by itself (wording: attorney review, PP-6)
            "custom_text[submit][message]": PLAN_STRIPE_NOTE,
        }
        for k, v in (metadata or {}).items():
            data[f"metadata[{k}]"] = v
            data[f"subscription_data[metadata][{k}]"] = v
        j = self._call("POST", "/v1/checkout/sessions", data, idempotency_key)
        return {"id": j["id"], "url": j["url"]}

    def schedule_installments(self, subscription_id, amounts, idempotency_key):
        """Attach a schedule to the plan's subscription: each run of equal amounts is one phase, and the subscription
        cancels when the last phase ends, so Stripe charges exactly `amounts`. Safe to call again."""
        sub = self._call("GET", f"/v1/subscriptions/{subscription_id}")
        sched_id = sub.get("schedule")
        sched = (self._call("GET", f"/v1/subscription_schedules/{sched_id}") if sched_id else
                 self._call("POST", "/v1/subscription_schedules", {"from_subscription": subscription_id}, idempotency_key))
        current = sched["phases"][0]
        product = sub["items"]["data"][0]["price"]["product"]
        runs = []
        for a in amounts:
            if runs and runs[-1][0] == a:
                runs[-1][1] += 1
            else:
                runs.append([a, 1])
        data = {"end_behavior": "cancel", "proration_behavior": "none", "phases[0][start_date]": current["start_date"]}
        for i, (amount, count) in enumerate(runs):
            p = f"phases[{i}]"
            if i == 0:                                    # the price the client already paid at Checkout
                data[f"{p}[items][0][price]"] = current["items"][0]["price"]
            else:
                data.update({f"{p}[items][0][price_data][currency]": "usd", f"{p}[items][0][price_data][product]": product,
                             f"{p}[items][0][price_data][unit_amount]": int(amount),
                             f"{p}[items][0][price_data][recurring][interval]": "month",
                             f"{p}[items][0][price_data][recurring][interval_count]": pricing.PLAN_MONTHS})
            data.update({f"{p}[items][0][quantity]": 1, f"{p}[duration][interval]": "month",
                         f"{p}[duration][interval_count]": count * pricing.PLAN_MONTHS})
        return self._call("POST", f"/v1/subscription_schedules/{sched['id']}", data)["id"]

    def retrieve_checkout_session(self, session_id):
        return self._call("GET", f"/v1/checkout/sessions/{session_id}")

    def refund(self, payment_intent, amount_cents, idempotency_key):
        if payment_intent.startswith("in_"):              # a plan payment is recorded by its invoice
            payment_intent = self._call("GET", f"/v1/invoice_payments?invoice={payment_intent}")["data"][0]["payment"]["payment_intent"]
        return self._call("POST", "/v1/refunds", {"payment_intent": payment_intent, "amount": int(amount_cents)}, idempotency_key)


def stripe_client():
    return StripeClient()


def lawpay_client():
    return lawpay.LawPayClient()


def _earned(jid):
    return {(d, e): c for d, e, c in db.query("SELECT document, event, amount_cents FROM discounts WHERE journey_id = ?", (jid,))}


def _total(j):
    """The server's price for the confirmed documents: the only amount ever charged."""
    return int(pricing.quote(pricing.load_settings("pricing") or {}, j["facts"], j["documents"]["confirmed"], earned=_earned(j["id"]))["total"])


def _verify_signature(raw, sig_header, secret):
    if not sig_header or not secret:
        return False
    t = None
    v1 = None
    for part in sig_header.split(","):
        part = part.strip()
        if part.startswith("t="):
            t = part[2:]
        elif part.startswith("v1="):
            v1 = part[3:]
    if not t or not v1:
        return False
    try:
        t_int = int(t)
    except ValueError:
        return False
    if abs(time.time() - t_int) > 300:
        return False
    mac = hmac.new(secret.encode(), (str(t) + ".").encode() + raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(mac, v1)


def _app_url(return_to):
    """Where Stripe sends the client back: the app page that asked, when its origin is one of the app's own (the CORS
    list or APP_ORIGIN); otherwise APP_ORIGIN, the app's full address (e.g. https://mementomori.carbonlg.com/aprende/)."""
    fallback = os.environ.get("APP_ORIGIN", "http://127.0.0.1:5173").rstrip("/") + "/"
    f = urlsplit(fallback)
    allowed = set(backend_app._cors_origins) | {f"{f.scheme}://{f.netloc}"}
    u = urlsplit(return_to or "")
    if u.scheme in ("http", "https") and f"{u.scheme}://{u.netloc}" in allowed:
        return f"{u.scheme}://{u.netloc}{u.path or '/'}"
    return fallback


def _accept(j, session_id, amount, *, by, charge_id=None, plan_id=None):
    """Record a payment the provider confirmed: once per session, only after both signatures, only for our amount.
    For the payment plan this is the first payment, and the journey counts as paid from it."""
    jid = j["id"]
    if not j["gates"]["may_pay"]:            # no payment before clearance, scope and both signatures (Bus. & Prof. Code 6148)
        notify_staff("Pago antes de la contrafirma", f"Expediente {jid}: {by} cobró sin carta firmada por ambos; revise y reembolse.")
        return False
    # The amount must be what we asked for: the session's amount, or (for a session we don't know) today's quote.
    asked = db.query("SELECT amount_cents FROM checkout_sessions WHERE id = ? AND journey_id = ?", (session_id, jid))
    if amount not in ({asked[0][0]} if asked else set()) | {_total(j)}:
        notify_staff("Pago con monto distinto", f"Expediente {jid}: {by} cobró {amount} centavos; revise antes de continuar.")
        return False
    # Providers retry, sometimes concurrently: the unique session id makes recording happen once.
    new = db.execute("INSERT INTO payments (id, journey_id, session_id, amount_cents, paid_at, provider, charge_id, plan_id) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (session_id) DO NOTHING",
                     (str(uuid.uuid4()), jid, session_id, int(amount), journey._now_iso(), by, charge_id, plan_id))
    # two checkouts paid (e.g. the plan in one tab, the full price in another): a person refunds one
    if new and db.query("SELECT 1 FROM payments WHERE journey_id = ? AND COALESCE(plan_id, session_id) <> ?", (jid, session_id)):
        notify_staff("Pago doble", f"Expediente {jid}: el cliente pagó dos veces ({by}); revise, reembolse uno y cancele el plan si hace falta.")
    if new:
        journey.apply(jid, "paid", {}, actor=by)
        jobs.enqueue("draft_documents", f"draft_documents:{jid}", {"journey_id": jid})
        legacy.set_stage(journey.get_journey(jid), "4 Drafting")
    return True


@router.get("/payments/quote")
def get_quote(codes: str = Query(...), user: dict = Depends(auth.client_user)):
    """The price card: any documents the client is looking at, with the discounts she has earned."""
    j = journey.get_or_create_for_user(user["id"])
    code_list = [c.strip() for c in codes.split(",") if c.strip()]
    if any(c not in pricing.DOC_CODES for c in code_list):
        raise HTTPException(422, "invalid codes")
    if not code_list:
        raise HTTPException(422, "codes required")
    earned = _earned(j["id"])
    q = pricing.quote(pricing.load_settings("pricing") or {}, j["facts"], code_list, earned=earned)
    if provider() == "stripe" and q["total"] > 0 and "paid" not in j["facts"]:   # the plan: discounts first, then 4 payments
        q["plan"] = pricing.plan(pricing.installments(q["total"]), _today())
    return q


@router.get("/payments/config")
def get_config(user: dict = Depends(auth.signed_in)):
    return {"mode": mode(), "provider": provider(), "ready": not missing_config()}


class CheckoutBody(BaseModel):
    return_to: str | None = None
    plan: Literal["full", "quarterly"] = "full"


@router.post("/payments/checkout")
def checkout(body: CheckoutBody | None = None, user: dict = Depends(auth.client_user)):
    j = journey.get_or_create_for_user(user["id"])
    jid = j["id"]
    if not j["gates"].get("may_pay"):
        return JSONResponse(status_code=409, content={"error": "gate", "missing": ["may_pay"]})
    missing = missing_config()
    if missing:
        log.warning("checkout refused: payments are not configured (%s)", ", ".join(missing))
        notify_staff("Pagos sin configurar", f"Expediente {jid}: un cliente intentó pagar; falta {', '.join(missing)} en el servidor.")
        return _refuse(503, "not_configured")
    if _wants_live() and not _approved():
        return _refuse(503, "live_not_approved")
    amount = _total(j)
    if amount <= 0:
        return _refuse(409, "nothing_to_pay")
    plan = body is not None and body.plan == "quarterly"
    if plan and provider() != "stripe":
        return _refuse(409, "plan_unavailable")
    if provider() == "lawpay":
        sid = "lp_" + uuid.uuid4().hex
        db.execute("INSERT INTO checkout_sessions (id, journey_id, amount_cents, created_at, provider) VALUES (?, ?, ?, ?, ?)",
                   (sid, jid, amount, journey._now_iso(), "lawpay"))
        analytics.record(jid, "checkout_started")
        return {"provider": "lawpay", "session_id": sid, "public_key": os.environ["LAWPAY_PUBLIC_KEY"], "amount_cents": amount,
                "mode": mode()}
    base = _app_url(body.return_to if body else None)
    success_url = f"{base}#/pago/listo?session_id={{CHECKOUT_SESSION_ID}}"
    # Stripe rejects a reused key with other parameters, so the key covers everything we send.
    idempotency_key = hashlib.sha256(f"{jid}|{amount}|{success_url}{'|quarterly' if plan else ''}".encode()).hexdigest()
    amounts = pricing.installments(amount) if plan else [amount]
    try:
        if plan:
            session = stripe_client().create_plan_checkout_session(
                first_cents=amounts[0], currency="usd", description="Memento Mori", metadata={"journey_id": jid},
                success_url=success_url, cancel_url=f"{base}#/pago", idempotency_key=idempotency_key)
        else:
            session = stripe_client().create_checkout_session(
                amount_cents=amount, currency="usd", description="Memento Mori", metadata={"journey_id": jid},
                success_url=success_url, cancel_url=f"{base}#/pago", idempotency_key=idempotency_key)
    except httpx.HTTPError as e:
        status = getattr(getattr(e, "response", None), "status_code", "sin respuesta")
        log.exception("stripe checkout failed (%s)", status)
        notify_staff("Stripe no abrió el pago", f"Expediente {jid}: Stripe respondió {status} al abrir el pago.")
        return _refuse(502, "provider")
    db.execute("INSERT INTO checkout_sessions (id, journey_id, amount_cents, created_at, provider) VALUES (?, ?, ?, ?, ?) "
               "ON CONFLICT (id) DO NOTHING", (session["id"], jid, amounts[0], journey._now_iso(), "stripe"))
    if plan:
        db.execute("INSERT INTO payment_plans (session_id, journey_id, amounts_json, created_at) VALUES (?, ?, ?, ?) "
                   "ON CONFLICT (session_id) DO NOTHING", (session["id"], jid, json.dumps(amounts), journey._now_iso()))
    analytics.record(jid, "checkout_started")
    return {"provider": "stripe", "url": session["url"], "session_id": session["id"], "mode": mode()}


class ConfirmBody(BaseModel):
    session_id: str
    token: str


@router.post("/payments/confirm")
def confirm(body: ConfirmBody, user: dict = Depends(auth.client_user)):
    """LawPay: charge the one-time token from the hosted fields, for the amount fixed at checkout."""
    j = journey.get_or_create_for_user(user["id"])
    jid, sid = j["id"], body.session_id
    row = db.query("SELECT amount_cents FROM checkout_sessions WHERE id = ? AND journey_id = ? AND provider = 'lawpay'", (sid, jid))
    if not row:
        return _refuse(404, "unknown_session")
    if db.query("SELECT 1 FROM payments WHERE session_id = ?", (sid,)):
        return {"paid": True}
    if not j["gates"].get("may_pay"):
        return JSONResponse(status_code=409, content={"error": "gate", "missing": ["may_pay"]})
    if missing_config():
        return _refuse(503, "not_configured")
    # one charge at a time per session: a double tap or a second tab never charges twice
    if not db.execute("UPDATE checkout_sessions SET charging_at = ? WHERE id = ? AND charging_at IS NULL", (journey._now_iso(), sid)):
        return _refuse(409, "busy")
    try:
        charge = lawpay_client().charge(amount_cents=row[0][0], token=body.token, account_id=os.environ["LAWPAY_ACCOUNT_ID"], reference=sid)
    except lawpay.Declined as e:                      # LawPay answered and charged nothing: the client may try again
        db.execute("UPDATE checkout_sessions SET charging_at = NULL WHERE id = ?", (sid,))
        if e.code == "unauthorized":
            notify_staff("LawPay rechazó la clave", f"Expediente {jid}: LawPay no aceptó LAWPAY_SECRET_KEY; revise la configuración.")
            return _refuse(503, "not_configured")
        return _refuse(402, "declined", code=e.code)
    except httpx.HTTPError:                           # no answer: the card may have been charged, so no retry here
        log.exception("lawpay charge unconfirmed for %s", sid)
        notify_staff("LawPay sin respuesta", f"Expediente {jid}: no sabemos si LawPay cobró la sesión {sid}; revise LawPay antes de cobrar otra vez.")
        return _refuse(502, "unconfirmed")
    if charge.get("status") not in PAID:
        db.execute("UPDATE checkout_sessions SET charging_at = NULL WHERE id = ?", (sid,))
        return _refuse(402, "declined", code=charge.get("failure_code") or charge.get("status"))
    if not _accept(j, sid, charge.get("amount"), by="lawpay", charge_id=charge.get("id")):
        return _refuse(502, "unconfirmed")            # charged, but staff were alerted to look at it first
    return {"paid": True}


async def _raw_body(request: Request):
    return await request.body()


@router.post("/payments/webhook")
def webhook(request: Request, raw: bytes = Depends(_raw_body)):
    """Not async: recording a payment waits for the request lock (legacy.set_stage) and calls Stripe. On the event loop
    that wait froze the server when a sign-in held the lock."""
    sig_header = request.headers.get("Stripe-Signature")
    secret = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
    if not _verify_signature(raw, sig_header, secret):
        return Response(status_code=400)
    try:
        event = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return Response(status_code=400)
    obj = (event.get("data") or {}).get("object") or {}
    if event.get("type") == "checkout.session.completed":
        jid = (obj.get("metadata") or {}).get("journey_id")
        j = journey.get_journey(jid) if jid else None
        if obj.get("payment_status") == "paid" and j is not None:
            _settle(j, obj)
    elif event.get("type") in ("invoice.paid", "invoice.payment_failed"):
        _installment(event["type"], obj)
    return Response(status_code=200)


def _settle(j, s):
    """A Checkout session Stripe says is paid. For the plan, that is the first payment, and the plan's end is set now."""
    plan_id = s.get("id") if s.get("mode") == "subscription" and db.query(
        "SELECT 1 FROM payment_plans WHERE session_id = ? AND journey_id = ?", (s.get("id"), j["id"])) else None
    _accept(j, s.get("id"), s.get("amount_total"), by="stripe", charge_id=s.get("invoice") if plan_id else s.get("payment_intent"),
            plan_id=plan_id)
    if plan_id and s.get("subscription"):
        db.execute("UPDATE payment_plans SET subscription_id = ?, started_on = ? WHERE session_id = ? AND subscription_id IS NULL",
                   (s["subscription"], _today().isoformat(), plan_id))
        _schedule(plan_id)


def _today():
    return clock.now().astimezone(ZoneInfo("America/Los_Angeles")).date()


def _schedule(plan_id):
    """Tell Stripe to stop after the 4th payment. One caller at a time; a failure is retried on Stripe's next event for
    this plan, and staff are told, because until then the subscription would keep charging."""
    stale = (clock.now() - datetime.timedelta(minutes=5)).replace(tzinfo=None).isoformat()
    if not db.execute("UPDATE payment_plans SET scheduling_at = ? WHERE session_id = ? AND subscription_id IS NOT NULL "
                      "AND schedule_id IS NULL AND (scheduling_at IS NULL OR scheduling_at < ?)", (clock.now_iso(), plan_id, stale)):
        return
    sub, amounts, jid = db.query("SELECT subscription_id, amounts_json, journey_id FROM payment_plans WHERE session_id = ?", (plan_id,))[0]
    try:
        sched = stripe_client().schedule_installments(sub, json.loads(amounts), idempotency_key=f"schedule:{sub}")
    except httpx.HTTPError as e:
        status = getattr(getattr(e, "response", None), "status_code", "sin respuesta")
        log.exception("stripe schedule for %s failed (%s)", sub, status)
        db.execute("UPDATE payment_plans SET scheduling_at = NULL WHERE session_id = ?", (plan_id,))
        notify_staff("Plan de pagos sin fecha de fin", f"Expediente {jid}: Stripe ({status}) no fijó el fin del plan de 4 pagos "
                     f"(suscripción {sub}). Se intenta otra vez con el próximo aviso de Stripe; si no, cancele la suscripción en Stripe "
                     "después del 4.º pago.")
        return
    db.execute("UPDATE payment_plans SET schedule_id = ?, scheduling_at = NULL WHERE session_id = ?", (sched, plan_id))


def _dollars(cents):
    return f"${cents // 100:,}" if cents % 100 == 0 else f"${cents / 100:,.2f}"


# Wording needs attorney approval (docs/aprende-decisions.md, PP-6).
LATE = {
    "es": "No pudimos cobrar su pago {n} de {count} ({amount}). Llame a la oficina para resolverlo: {phone}.",
    "en": "We could not collect your payment {n} of {count} ({amount}). Please call the office to sort it out: {phone}.",
}


def _tell_client_late(jid, n, count, amount):
    body = {lang: text.format(n=n, count=count, amount=_dollars(amount), phone=offices.PHONE) for lang, text in LATE.items()}
    j = journey.get_journey(jid)
    email = next((u.get("email") for u in backend_app.users.values() if j and u.get("id") == j["user_id"]), None)
    if email:
        backend_app.send_email(email, "Su plan de pagos / Your payment plan", body["es"] + "\n\n" + body["en"] + "\nCarbon Law Group")
    push.send(jid, {lang: {"title": "Carbon Law Group", "body": body[lang]} for lang in body}, "#/pago")


def _installment(kind, inv):
    """The plan's 2nd to 4th payments (the first is the Checkout session's). Paid: recorded. Failed: staff and the client
    are told once per invoice; the work goes on, and a person decides what to do. Stripe retries the charge."""
    if inv.get("billing_reason") == "subscription_create":
        return
    sub = ((inv.get("parent") or {}).get("subscription_details") or {}).get("subscription") or inv.get("subscription")
    row = db.query("SELECT session_id, journey_id, amounts_json, failed_invoice FROM payment_plans WHERE subscription_id = ?", (sub,)) if sub else []
    if not row:
        jid = (((inv.get("parent") or {}).get("subscription_details") or {}).get("metadata") or {}).get("journey_id")
        if jid:
            notify_staff("Plan de pagos desconocido", f"Expediente {jid}: Stripe avisó {kind} de la suscripción {sub}, que la aplicación no tiene; revise en Stripe.")
        return
    plan_id, jid, amounts, failed = row[0]
    amounts = json.loads(amounts)
    n = db.query("SELECT COUNT(*) FROM payments WHERE plan_id = ?", (plan_id,))[0][0] + 1
    if kind == "invoice.paid":
        amount = int(inv.get("amount_paid") or 0)
        if db.execute("INSERT INTO payments (id, journey_id, session_id, amount_cents, paid_at, provider, charge_id, plan_id) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (session_id) DO NOTHING",
                      (str(uuid.uuid4()), jid, inv["id"], amount, journey._now_iso(), "stripe", inv["id"], plan_id)):
            if n > len(amounts) or amount != amounts[n - 1]:
                notify_staff("Pago del plan con monto distinto", f"Expediente {jid}: Stripe cobró el pago {n} del plan por {amount} centavos; revise.")
            if failed:
                notify_staff("Pago del plan cobrado", f"Expediente {jid}: el pago {n} de {len(amounts)} se cobró después de un fallo.")
            db.execute("UPDATE payment_plans SET status = ?, failed_invoice = NULL WHERE session_id = ?",
                       ("completed" if n >= len(amounts) else "active", plan_id))
    elif db.execute("UPDATE payment_plans SET status = 'late', failed_invoice = ? WHERE session_id = ? "
                    "AND (failed_invoice IS NULL OR failed_invoice <> ?)", (inv["id"], plan_id, inv["id"])):
        amount = int(inv.get("amount_due") or 0)
        notify_staff("Pago del plan no cobrado", f"Expediente {jid}: Stripe no cobró el pago {n} de {len(amounts)} ({_dollars(amount)}). "
                     "El trabajo no se detiene solo: una persona decide qué hacer. Stripe reintentará el cobro.")
        _tell_client_late(jid, n, len(amounts), amount)
    _schedule(plan_id)


def plan_view(jid):
    """The journey's plan, for the client's Pago screen and the staff list: each payment with its date, how many are paid."""
    row = db.query("SELECT session_id, amounts_json, started_on, status FROM payment_plans WHERE journey_id = ? "
                   "AND subscription_id IS NOT NULL ORDER BY created_at DESC LIMIT 1", (jid,))
    if not row:
        return None
    plan_id, amounts, started, status = row[0]
    paid = db.query("SELECT COUNT(*) FROM payments WHERE plan_id = ?", (plan_id,))[0][0]
    return {"payments": pricing.plan(json.loads(amounts), datetime.date.fromisoformat(started)), "paid": paid, "status": status}


@router.get("/payments/plan")
def get_plan(user: dict = Depends(auth.client_user)):
    return {"plan": plan_view(journey.get_or_create_for_user(user["id"])["id"])}


@router.post("/payments/webhook/lawpay")
def lawpay_webhook(event: dict = Body(...)):
    """LawPay's transaction events are not signed (developers.8am.com/resources/notifications.html: "anyone can send
    data to the URL"), so an event is only a hint: the transaction is read back from LawPay with our key. This is the
    backstop for a charge whose answer never reached /payments/confirm."""
    for ev in event.get("events") or [event]:
        tid = ((ev or {}).get("data") or {}).get("id")
        if str(ev.get("type", "")).startswith("transaction.") and tid and not missing_config() and provider() == "lawpay":
            try:
                t = lawpay_client().transaction(tid)
            except (httpx.HTTPError, lawpay.Declined):
                log.exception("lawpay event %s: transaction %s could not be read", ev.get("id"), tid)
                continue
            if t.get("type") != "CHARGE" or t.get("status") not in PAID or t.get("account_id") != os.environ["LAWPAY_ACCOUNT_ID"]:
                continue
            row = db.query("SELECT journey_id FROM checkout_sessions WHERE id = ? AND provider = 'lawpay'", (t.get("reference"),))
            j = journey.get_journey(row[0][0]) if row else None
            if j is not None:
                _accept(j, t["reference"], t.get("amount"), by="lawpay", charge_id=t.get("id"))
    return Response(status_code=200)


@router.get("/payments/return")
def return_payment(session_id: str = Query(...), user: dict = Depends(auth.client_user)):
    """Back from Stripe. The redirect proves nothing, so the server asks Stripe about a session it created for this
    client; that way a payment is recorded even before (or without) the webhook."""
    j = journey.get_or_create_for_user(user["id"])
    known = db.query("SELECT 1 FROM checkout_sessions WHERE id = ? AND journey_id = ? AND provider = 'stripe'", (session_id, j["id"]))
    if "paid" not in j["facts"] and known and provider() == "stripe" and not missing_config():
        try:
            s = stripe_client().retrieve_checkout_session(session_id)
        except httpx.HTTPError:
            log.exception("stripe session %s could not be read", session_id)
            s = {}
        if s.get("payment_status") == "paid" and (s.get("metadata") or {}).get("journey_id") == j["id"]:
            _settle(j, s)
        j = journey.get_journey(j["id"])
    return {"paid": "paid" in (j.get("facts") or {})}


class LiveApproval(BaseModel):
    approved: bool


class RefundBody(BaseModel):
    amount_cents: int
    reason: str


@router.post("/staff/journeys/{jid}/refunds")
def create_refund(jid: str, body: RefundBody, user: dict = Depends(auth.staff("admin"))):
    """Refund through the provider that took the payment; a payment recorded without its provider id (before 0024)
    is refunded in the provider's dashboard, and this only records it."""
    if journey.get_journey(jid) is None:
        raise HTTPException(404, "journey not found")
    paid = db.query("SELECT provider, charge_id FROM payments WHERE journey_id = ? ORDER BY paid_at DESC", (jid,))
    rid = str(uuid.uuid4())
    provider_refund_id = None
    if paid and paid[0][1]:
        by, charge_id = paid[0]
        try:
            if by == "lawpay":
                provider_refund_id = lawpay_client().refund(charge_id, body.amount_cents).get("id")
            else:
                provider_refund_id = stripe_client().refund(charge_id, body.amount_cents, rid).get("id")
        except (httpx.HTTPError, lawpay.Declined) as e:
            log.exception("refund failed for %s", jid)
            raise HTTPException(502, f"{by} did not make the refund ({e}); nothing was recorded")
    db.execute(
        "INSERT INTO refunds (id, journey_id, amount_cents, reason, created_at, provider_refund_id) VALUES (?, ?, ?, ?, ?, ?)",
        (rid, jid, int(body.amount_cents), body.reason, journey._now_iso(), provider_refund_id),
    )
    return {"ok": True, "provider_refund_id": provider_refund_id}


@router.get("/payments/receipt")
def receipt(user: dict = Depends(auth.client_user)):
    j = journey.get_or_create_for_user(user["id"])
    jid = j["id"]
    rows = db.query("SELECT amount_cents FROM payments WHERE journey_id = ?", (jid,))
    paid_cents = int(sum(r[0] for r in rows)) if rows else 0
    rrows = db.query("SELECT amount_cents, reason, created_at FROM refunds WHERE journey_id = ? ORDER BY created_at", (jid,))
    refunds = [{"amount_cents": r[0], "reason": r[1], "at": r[2]} for r in rrows]
    balance = paid_cents - sum(r["amount_cents"] for r in refunds)
    return {"paid_cents": paid_cents, "refunds": refunds, "balance_cents": balance}


@router.put("/staff/payments/live-approval")
def live_approval(body: LiveApproval, user: dict = Depends(auth.staff("admin"))):
    u = user
    approved = body.approved
    now = journey._now_iso()
    db.execute(
        "INSERT INTO settings (key, value_json, updated_by, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value_json = excluded.value_json, updated_by = excluded.updated_by, updated_at = excluded.updated_at",
        ("payments_live_approved", json.dumps(approved), u["email"], now),
    )
    return {"ok": True}
