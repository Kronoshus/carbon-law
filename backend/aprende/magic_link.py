"""Sign-in by email link (onboarding). The person picks a language and a theme, types an email, and gets a one-time link
to the app. The link signs in the client account for that email, created on first use. Only the token's SHA-256 is stored;
a link works once, for 15 minutes. The answer to a request is the same whether or not the email has an account (no
enumeration); staff accounts never sign in this way. The routes are under /auth, so they run inside the legacy request
lock like the other account routes (they write users and sessions)."""
import datetime
import hashlib
import logging
import os
import secrets
import uuid
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field

import app as backend_app
import db
from aprende import clock
from aprende.auth import signed_in

log = logging.getLogger("aprende.magic_link")
router = APIRouter()

LANGS = ("es", "en")
THEMES = ("muertos", "sol", "huerto", "vela", "codice")
TTL = datetime.timedelta(minutes=15)
WINDOW = datetime.timedelta(minutes=15)
PER_EMAIL = 3          # links per email per window
PER_IP = 30            # per address per window: an office shares one address
KEEP = datetime.timedelta(days=1)

# The Playwright backend only (clock.ENABLED): the last link per email, for /e2e/magic-link. Never filled elsewhere.
last_links = {}

SUBJECT = {"es": "Su enlace para entrar a Memento Mori", "en": "Your sign-in link for Memento Mori"}
BODY = {
    "es": "Hola:\n\nPara entrar a Memento Mori, abra este enlace en este dispositivo:\n{link}\n\n"
          "El enlace vence en 15 minutos y sirve una sola vez. Si usted no lo pidió, ignore este correo.\n\nCarbon Law Group",
    "en": "Hello,\n\nTo sign in to Memento Mori, open this link on this device:\n{link}\n\n"
          "The link expires in 15 minutes and works once. If you did not ask for it, ignore this email.\n\nCarbon Law Group",
}


class LinkRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    adult: bool = False
    lang: str = "es"
    theme: str = "muertos"


class LinkVerify(BaseModel):
    token: str = Field(min_length=20, max_length=100)


class Prefs(BaseModel):
    lang: Optional[str] = None
    theme: Optional[str] = None


def _sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _iso(dt):
    return dt.replace(tzinfo=None).isoformat()


def _client_ip(request):
    # On Render the app sits behind its proxy, which appends the caller's address to X-Forwarded-For.
    forwarded = request.headers.get("x-forwarded-for")
    if os.environ.get("RENDER") and forwarded:
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else ""


def _email_configured():
    if os.environ.get("EMAIL_WEBHOOK_URL"):
        return True
    # app.send_email skips SMTP on Render without the webhook
    return bool(os.environ.get("SMTP_USER") and os.environ.get("SMTP_PASS")) and not os.environ.get("RENDER")


def _app_origin():
    return os.environ.get("APP_ORIGIN") or ("" if os.environ.get("RENDER") else "http://127.0.0.1:5173")


def _check_prefs(lang, theme):
    if lang is not None and lang not in LANGS:
        raise HTTPException(422, "unknown language")
    if theme is not None and theme not in THEMES:
        raise HTTPException(422, "unknown theme")


def _find_user(email):
    return next((u for stored, u in backend_app.users.items() if stored.strip().lower() == email), None)


def _send(email, link, lang):
    if _email_configured():
        if not backend_app.send_email(email, SUBJECT[lang], BODY[lang].format(link=link)):
            log.error("sign-in link email failed")
        return
    # development and tests only (requests are refused on Render without email): the link goes to the server log
    log.warning("email not configured; sign-in link for %s: %s", email, link)


@router.post("/auth/link", status_code=202)
def request_link(body: LinkRequest, request: Request, background: BackgroundTasks):
    email = body.email.strip().lower()
    if "@" not in email or " " in email:
        raise HTTPException(422, "invalid email")
    if not body.adult:
        raise HTTPException(400, "adult confirmation required")
    _check_prefs(body.lang, body.theme)
    origin = _app_origin()
    if not origin or (os.environ.get("RENDER") and not _email_configured()):
        raise HTTPException(503, "email_unavailable")
    now = clock.now()
    since = _iso(now - WINDOW)
    ip_hash = _sha(_client_ip(request))
    db.execute("DELETE FROM magic_links WHERE created_at < ?", (_iso(now - KEEP),))
    by_email = db.query("SELECT COUNT(*) FROM magic_links WHERE email = ? AND created_at >= ?", (email, since))[0][0]
    by_ip = db.query("SELECT COUNT(*) FROM magic_links WHERE ip_hash = ? AND created_at >= ?", (ip_hash, since))[0][0]
    if by_email >= PER_EMAIL or by_ip >= PER_IP:
        raise HTTPException(429, "too_many_requests")
    token = secrets.token_urlsafe(32)
    db.execute("INSERT INTO magic_links (token_hash, email, ip_hash, lang, theme, created_at, expires_at) "
               "VALUES (?, ?, ?, ?, ?, ?, ?)",
               (_sha(token), email, ip_hash, body.lang, body.theme, _iso(now), _iso(now + TTL)))
    user = _find_user(email)
    if user is None or user.get("role") == "client":       # staff sign in with their password only; same answer
        link = f"{origin.rstrip('/')}/#/enlace?t={token}"
        if clock.ENABLED:
            last_links[email] = link
        background.add_task(_send, email, link, body.lang)  # after the answer, so its timing says nothing about the email
    return {"ok": True}


@router.post("/auth/link/verify")
def verify_link(body: LinkVerify):
    now = _iso(clock.now())
    token_hash = _sha(body.token)
    used = db.execute("UPDATE magic_links SET used_at = ? WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?",
                      (now, token_hash, now))
    if used != 1:
        raise HTTPException(400, "link_invalid")
    email, lang, theme = db.query(
        "SELECT email, lang, theme FROM magic_links WHERE token_hash = ?", (token_hash,))[0]
    user = _find_user(email)
    created = user is None
    if created:
        user = {"id": str(uuid.uuid4()), "name": "", "email": email, "role": "client",
                "password_hash": backend_app.hash_pw(secrets.token_urlsafe(32)),   # no password until the client sets one
                "created_at": backend_app.now_iso()}
        backend_app.users[email] = user
    elif user.get("role") != "client":
        raise HTTPException(400, "link_invalid")
    if "adult_confirmed_at" not in user:                    # the link was asked for with the 18+ attestation
        user["adult_confirmed_at"] = backend_app.now_iso()
    user["lang"], user["theme"] = lang, theme
    token = str(uuid.uuid4())
    backend_app.sessions[token] = {"user_id": user["id"],
                                   "expires": (datetime.datetime.utcnow() + backend_app._session_delta(user)).isoformat()}
    backend_app.log_audit(email, "signup_link" if created else "signin_link", "user", user["id"])
    return {"token": token, "user": backend_app.public_user(user), "created": created}


@router.put("/auth/prefs")
def save_prefs(body: Prefs, user: dict = Depends(signed_in)):
    _check_prefs(body.lang, body.theme)
    for key in ("lang", "theme"):
        if getattr(body, key) is not None:
            user[key] = getattr(body, key)
    backend_app.save_data()
    return backend_app.public_user(user)
