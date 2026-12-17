"""Chat with a person at the firm: one thread per journey between the client and firm staff (not an AI).

A new client message alerts staff by phone (notify.py: no names or content, only a link to the journey); a staff reply
reaches the client in the app's chat panel and, when the client has push on, as a push without the reply's text."""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import app as backend_app
import db
from aprende import auth, clock, firm, journey, notify, push

router = APIRouter()

MAX_CHARS = 2000
STAFF_LINK = "https://carbon.bailment.tech/admin.html?journey={jid}#clients"
REPLY_PUSH = {
    "es": {"title": "Carbon Law Group le respondió", "body": "Abra Memento Mori para leer el mensaje."},
    "en": {"title": "Carbon Law Group replied", "body": "Open Memento Mori to read the message."},
}


class MessageBody(BaseModel):
    body: str


def _text(body):
    text = (body or "").strip()
    if not 1 <= len(text) <= MAX_CHARS:
        raise HTTPException(422, f"message must be 1-{MAX_CHARS} characters")
    return text


def _insert(jid, sender, text, staff_email=None):
    mid = str(uuid.uuid4())
    now = clock.now_iso()
    db.execute("INSERT INTO person_messages (id, journey_id, sender, staff_email, body, created_at) VALUES (?, ?, ?, ?, ?, ?)",
               (mid, jid, sender, staff_email, text, now))
    return mid


def _mark_read(jid, sender):
    db.execute("UPDATE person_messages SET read_at = ? WHERE journey_id = ? AND sender = ? AND read_at IS NULL",
               (clock.now_iso(), jid, sender))


def unread(jid, sender):
    """Messages from `sender` that the other side has not opened yet."""
    return db.query("SELECT COUNT(*) FROM person_messages WHERE journey_id = ? AND sender = ? AND read_at IS NULL",
                    (jid, sender))[0][0]


def thread(jid):
    rows = db.query("SELECT id, sender, staff_email, body, created_at FROM person_messages WHERE journey_id = ? "
                    "ORDER BY created_at, id", (jid,))
    out = []
    for mid, sender, staff_email, body, created_at in rows:
        author = None
        if sender == "staff":
            author = (backend_app.users.get(staff_email) or {}).get("name") or None
        out.append({"id": mid, "from": sender, "author": author, "body": body, "created_at": created_at})
    return out


def waiting(jid):
    """True when the client wrote last: someone at the firm owes a reply."""
    rows = db.query("SELECT sender FROM person_messages WHERE journey_id = ? ORDER BY created_at DESC, id DESC LIMIT 1", (jid,))
    return bool(rows) and rows[0][0] == "client"


@router.get("/journey/messages")
def client_thread(j: dict = Depends(auth.client_journey)):
    return {"messages": thread(j["id"]), "unread": unread(j["id"], "staff"),
            "hours": (firm.get()["availability"] or {}).get("hours") or None,
            "details_ok": bool(j["gates"].get("may_collect_details"))}


@router.post("/journey/messages")
def client_send(body: MessageBody, j: dict = Depends(auth.client_journey)):
    text = _text(body.body)
    first_unread = unread(j["id"], "client") == 0      # one phone alert per batch the firm has not opened yet
    mid = _insert(j["id"], "client", text)
    if first_unread:
        notify.notify_staff("Mensaje nuevo de un cliente",
                            "Un cliente escribió en el chat de la app. Expediente: " + STAFF_LINK.format(jid=j["id"]))
    return {"id": mid, "messages": thread(j["id"])}


@router.post("/journey/messages/read")
def client_read(j: dict = Depends(auth.client_journey)):
    _mark_read(j["id"], "staff")
    return {"unread": 0}


def _staff_journey(jid):
    if not journey.get_journey(jid):
        raise HTTPException(404, "journey not found")


@router.get("/staff/journeys/{jid}/messages")
def staff_thread(jid: str, user: dict = Depends(auth.staff())):
    _staff_journey(jid)
    _mark_read(jid, "client")
    return {"messages": thread(jid)}


@router.post("/staff/journeys/{jid}/messages")
def staff_reply(jid: str, body: MessageBody, user: dict = Depends(auth.staff())):
    _staff_journey(jid)
    text = _text(body.body)
    _mark_read(jid, "client")
    mid = _insert(jid, "staff", text, user["email"])
    backend_app.log_audit(user["email"], "reply", "person_message", mid, "")
    push.send(jid, REPLY_PUSH, "#/aprender?chat=1")
    return {"id": mid, "messages": thread(jid)}
