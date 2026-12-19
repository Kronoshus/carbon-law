"""Sign-in by email (onboarding). The person picks a language and a theme, types an email, and gets one email with a
one-time link and a 6-digit code. Either signs in the client account for that email, created on first use. Link and code
are one sign-in (one magic_links row): using either uses both, both last 15 minutes, and five wrong codes end it. The code
is for the screen already open (the link may open in another browser, outside the Android app). Only the token's SHA-256
and the code's salted scrypt hash are stored; codes are never logged. The answer to a request is the same whether or not
the email has an account (no enumeration); staff accounts never sign in this way. The routes are under /auth, so they run
inside the legacy request lock like the other account routes (they write users and sessions)."""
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
CODE_TRIES = 5         # wrong codes per sign-in email; then it is dead, link included
PER_IP_WRONG = 30      # wrong codes per address per window, across all emails

# The Playwright backend only (clock.ENABLED): the last link and code per email, for /e2e/magic-link. Never filled elsewhere.
last_links = {}
last_codes = {}

SUBJECT = {"es": "Su código para entrar a Memento Mori", "en": "Your sign-in code for Memento Mori"}
BODY = {
    "es": "Hola:\n\nSu código para entrar: {code}. Vence en 15 minutos.\n"
          "Escríbalo en la pantalla de Memento Mori que tiene abierta.\n\n"
          "O abra este enlace en el teléfono o la computadora donde usa la app:\n{link}\n\n"
          "El código y el enlace sirven una sola vez: si usa uno, el otro deja de servir. "
          "Si usted no lo pidió, ignore este correo.\n\nCarbon Law Group",
    "en": "Hello,\n\nYour sign-in code: {code}. It expires in 15 minutes.\n"
          "Type it on the Memento Mori screen you have open.\n\n"
          "Or open this link on the phone or computer where you use the app:\n{link}\n\n"
          "The code and the link work once: using one ends the other. "
          "If you did not ask for this, ignore this email.\n\nCarbon Law Group",
}


class LinkRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    adult: bool = False
    lang: str = "es"
    theme: str = "muertos"
    signin: bool = False          # a returning client who skipped the look and language steps: the account's own win


class LinkVerify(BaseModel):
    token: str = Field(min_length=20, max_length=100)


class CodeVerify(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    code: str = Field(min_length=6, max_length=20)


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


def _send(email, link, code, lang):
    if _email_configured():
        if not backend_app.send_email(email, SUBJECT[lang], BODY[lang].format(link=link, code=f"{code[:3]} {code[3:]}")):
            log.error("sign-in email failed")
        return
    # development and tests only (requests are refused on Render without email): the link goes to the server log, the
    # code never does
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
    user = _find_user(email)
    lang, theme = body.lang, body.theme
    if body.signin and user is not None and user.get("role") == "client":
        lang, theme = user.get("lang") or lang, user.get("theme") or theme
    token = secrets.token_urlsafe(32)
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.execute("INSERT INTO magic_links (token_hash, email, ip_hash, lang, theme, created_at, expires_at, code_hash) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
               (_sha(token), email, ip_hash, lang, theme, _iso(now), _iso(now + TTL), backend_app.hash_pw(code)))
    if user is None or user.get("role") == "client":       # staff sign in with their password only; same answer
        link = f"{origin.rstrip('/')}/#/enlace?t={token}"
        if clock.ENABLED:
            last_links[email], last_codes[email] = link, code
        background.add_task(_send, email, link, code, lang)  # after the answer: its timing says nothing about the email
    return {"ok": True}


@router.post("/auth/link/verify")
def verify_link(body: LinkVerify):
    now = _iso(clock.now())
    token_hash = _sha(body.token)
    used = db.execute("UPDATE magic_links SET used_at = ? WHERE token_hash = ? AND used_at IS NULL AND expires_at > ? "
                      "AND code_tries < ?", (now, token_hash, now, CODE_TRIES))
    if used != 1:
        raise HTTPException(400, "link_invalid")
    return _sign_in(token_hash, "link", "link_invalid")


@router.post("/auth/code/verify")
def verify_code(body: CodeVerify, request: Request):
    """The code from the email, typed on the screen that asked for it. Wrong, expired and dead codes say which, so the
    client knows to ask for a new email; none of that depends on whether the email has an account."""
    email = body.email.strip().lower()
    code = "".join(body.code.split())
    if len(code) != 6 or not code.isdigit():
        raise HTTPException(422, "invalid code")
    now = clock.now()
    now_s = _iso(now)
    ip_hash = _sha(_client_ip(request))
    db.execute("DELETE FROM sign_in_code_failures WHERE created_at < ?", (_iso(now - KEEP),))
    wrong = db.query("SELECT COUNT(*) FROM sign_in_code_failures WHERE ip_hash = ? AND created_at >= ?",
                     (ip_hash, _iso(now - WINDOW)))[0][0]
    if wrong >= PER_IP_WRONG:
        raise HTTPException(429, "too_many_requests")
    live = db.query("SELECT token_hash, code_hash FROM magic_links WHERE email = ? AND used_at IS NULL AND expires_at > ? "
                    "AND code_tries < ? AND code_hash IS NOT NULL", (email, now_s, CODE_TRIES))
    # every live row is checked (a resent email does not end the first one), and with none the same hashing is done once,
    # so the time taken says nothing about the email
    matches = [token_hash for token_hash, code_hash in live if backend_app.verify_pw(code, code_hash)]
    if not live:
        backend_app.hash_pw(code)
    if matches and db.execute("UPDATE magic_links SET used_at = ? WHERE token_hash = ? AND used_at IS NULL",
                              (now_s, matches[0])) == 1:
        return _sign_in(matches[0], "code", "code_wrong")
    db.execute("INSERT INTO sign_in_code_failures (ip_hash, created_at) VALUES (?, ?)", (ip_hash, now_s))
    db.execute("UPDATE magic_links SET code_tries = code_tries + 1 WHERE email = ? AND used_at IS NULL AND expires_at > ? "
               "AND code_tries < ?", (email, now_s, CODE_TRIES))
    raise HTTPException(400, _why_not(email, now_s))


def _why_not(email, now):
    """After a wrong code: the newest sign-in email for this address decides what the client is told."""
    rows = db.query("SELECT used_at, expires_at, code_tries FROM magic_links WHERE email = ? ORDER BY created_at DESC "
                    "LIMIT 1", (email,))
    if not rows:
        return "code_wrong"
    used_at, expires_at, tries = rows[0]
    if tries >= CODE_TRIES:
        return "code_locked"
    if used_at is not None or expires_at <= now:
        return "code_expired"
    return "code_wrong"


def _sign_in(token_hash, how, refused):
    """The used magic_links row signs in (or creates) its client account."""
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
        raise HTTPException(400, refused)
    if "adult_confirmed_at" not in user:                    # the link was asked for with the 18+ attestation
        user["adult_confirmed_at"] = backend_app.now_iso()
    user["lang"], user["theme"] = lang, theme
    token = str(uuid.uuid4())
    backend_app.sessions[token] = {"user_id": user["id"],
                                   "expires": (datetime.datetime.utcnow() + backend_app._session_delta(user)).isoformat()}
    backend_app.log_audit(email, f"signup_{how}" if created else f"signin_{how}", "user", user["id"])
    return {"token": token, "user": backend_app.public_user(user), "created": created}


@router.put("/auth/prefs")
def save_prefs(body: Prefs, user: dict = Depends(signed_in)):
    _check_prefs(body.lang, body.theme)
    for key in ("lang", "theme"):
        if getattr(body, key) is not None:
            user[key] = getattr(body, key)
    backend_app.save_data()
    return backend_app.public_user(user)
