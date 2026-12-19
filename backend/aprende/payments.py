"""Payments: one provider at a time (PAYMENT_PROVIDER=stripe|lawpay), test mode until the firm approves live.

Stripe: the client pays on Stripe's Checkout page; the signed webhook, or the client's return (the server asks Stripe),
records the payment. LawPay: the client types the card into LawPay's hosted fields on the Pago screen, the browser gets a
one-time token, and /payments/confirm charges it here. Either way the card never reaches this server, the amount is the
server's own quote, and `_accept` is the one place a payment is recorded."""
import hashlib
import hmac
import json
import logging
import os
import time
import uuid
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

import app as backend_app
import db
from aprende import analytics, auth, journey, jobs, lawpay, legacy, pricing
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

    def retrieve_checkout_session(self, session_id):
        return self._call("GET", f"/v1/checkout/sessions/{session_id}")

    def refund(self, payment_intent, amount_cents, idempotency_key):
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
    list or APP_ORIGIN); otherwise APP_ORIGIN, the app's full address (e.g. https://carbon.bailment.tech/aprende/)."""
    fallback = os.environ.get("APP_ORIGIN", "http://127.0.0.1:5173").rstrip("/") + "/"
    f = urlsplit(fallback)
    allowed = set(backend_app._cors_origins) | {f"{f.scheme}://{f.netloc}"}
    u = urlsplit(return_to or "")
    if u.scheme in ("http", "https") and f"{u.scheme}://{u.netloc}" in allowed:
        return f"{u.scheme}://{u.netloc}{u.path or '/'}"
    return fallback


def _accept(j, session_id, amount, *, by, charge_id=None):
    """Record a payment the provider confirmed: once per session, only after both signatures, only for our amount."""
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
    new = db.execute("INSERT INTO payments (id, journey_id, session_id, amount_cents, paid_at, provider, charge_id) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (session_id) DO NOTHING",
                     (str(uuid.uuid4()), jid, session_id, int(amount), journey._now_iso(), by, charge_id))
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
    return pricing.quote(pricing.load_settings("pricing") or {}, j["facts"], code_list, earned=earned)


@router.get("/payments/config")
def get_config(user: dict = Depends(auth.signed_in)):
    return {"mode": mode(), "provider": provider(), "ready": not missing_config()}


class CheckoutBody(BaseModel):
    return_to: str | None = None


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
    idempotency_key = hashlib.sha256(f"{jid}|{amount}|{success_url}".encode()).hexdigest()
    try:
        session = stripe_client().create_checkout_session(
            amount_cents=amount, currency="usd", description="Memento Mori", metadata={"journey_id": jid},
            success_url=success_url, cancel_url=f"{base}#/pago", idempotency_key=idempotency_key)
    except httpx.HTTPError as e:
        status = getattr(getattr(e, "response", None), "status_code", "sin respuesta")
        log.exception("stripe checkout failed (%s)", status)
        notify_staff("Stripe no abrió el pago", f"Expediente {jid}: Stripe respondió {status} al abrir el pago.")
        return _refuse(502, "provider")
    db.execute("INSERT INTO checkout_sessions (id, journey_id, amount_cents, created_at, provider) VALUES (?, ?, ?, ?, ?) "
               "ON CONFLICT (id) DO NOTHING", (session["id"], jid, amount, journey._now_iso(), "stripe"))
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


@router.post("/payments/webhook")
async def webhook(request: Request):
    raw = await request.body()
    sig_header = request.headers.get("Stripe-Signature")
    secret = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
    if not _verify_signature(raw, sig_header, secret):
        return Response(status_code=400)
    try:
        event = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return Response(status_code=400)
    if event.get("type") != "checkout.session.completed":
        return Response(status_code=200)
    obj = (event.get("data") or {}).get("object") or {}
    jid = (obj.get("metadata") or {}).get("journey_id")
    j = journey.get_journey(jid) if jid else None
    if obj.get("payment_status") == "paid" and j is not None:
        _accept(j, obj.get("id"), obj.get("amount_total"), by="stripe", charge_id=obj.get("payment_intent"))
    return Response(status_code=200)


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
            _accept(j, session_id, s.get("amount_total"), by="stripe", charge_id=s.get("payment_intent"))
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
