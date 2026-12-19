"""Staff views of Aprende journeys (spec 11)."""
import datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

import app as backend_app
import db
from aprende import analytics, auth, clock, datos, journey, legacy, messages, payments, review, routes_datos, timeline

router = APIRouter()


def _row(j, now):
    jid = j["id"]
    steps = timeline.for_journey(j, now)
    late = [s for s in steps if s["status"] == "late"]
    upcoming = next((s for s in steps if s["status"] != "done"), steps[-1] if steps else None)
    dd = datos.get_datos(j)
    qs = dd["questions"]
    total = len(qs)
    done = sum(1 for q in qs if q["status"] != "open")
    paid_cents = sum(r[0] for r in db.query("SELECT amount_cents FROM payments WHERE journey_id = ?", (jid,)))
    refunded_cents = sum(r[0] for r in db.query("SELECT amount_cents FROM refunds WHERE journey_id = ?", (jid,)))
    appointments = [{"kind": r[0], "start_utc": r[1]}
                    for r in db.query("SELECT kind, start_utc FROM bookings WHERE journey_id = ? AND status = 'active' ORDER BY start_utc", (jid,))]
    qrows = db.query("SELECT answer FROM attorney_questions WHERE journey_id = ?", (jid,))
    open_q = sum(1 for (a,) in qrows if a is None)
    answered_q = len(qrows) - open_q
    return {"journey_id": jid, "client_name": legacy._user_name(j["user_id"]), "day": j["day"],
            "next_step": upcoming["step"] if upcoming else None, "late": [s["step"] for s in late],
            "due": (min(s["due"] for s in late) if late else ((upcoming.get("due") or upcoming.get("date")) if upcoming else None)),
            "conflict": j["conflict"],
            "datos": {"done": done, "total": total, "complete": not dd["open"]},
            "payment": {"paid": "paid" in j["facts"], "paid_cents": paid_cents, "refunded_cents": refunded_cents,
                        "plan": payments.plan_view(jid)},
            "drafts_waiting": len(review._current_drafts(jid)),
            "appointments": appointments,
            "questions": {"open": open_q, "answered": answered_q},
            "messages": {"unread": messages.unread(jid, "client"), "waiting": messages.waiting(jid)}}


@router.get("/staff/journeys")
def list_journeys(user: dict = Depends(auth.staff())):
    now = clock.now()
    rows = []
    for (jid,) in db.query("SELECT id FROM journeys"):
        j = journey.get_journey(jid)
        if not j:
            continue
        rows.append(_row(j, now))
    return sorted(rows, key=lambda r: (-len(r["late"]), r["due"] if r["late"] else "9999"))


@router.get("/staff/journeys/{jid}")
def get_journey_detail(jid: str, user: dict = Depends(auth.staff())):
    j = journey.get_journey(jid)
    if not j:
        raise HTTPException(404, "journey not found")
    now = clock.now()
    row = _row(j, now)
    steps = timeline.for_journey(j, now)
    qrows = db.query("SELECT id, question, lesson_id, character, created_at, answer, answered_by, answered_at "
                     "FROM attorney_questions WHERE journey_id = ? ORDER BY created_at, id", (jid,))
    questions = [{"id": r[0], "question": r[1], "lesson_id": r[2], "character": r[3], "created_at": r[4],
                  "answer": r[5], "answered_by": r[6], "answered_at": r[7]} for r in qrows]
    intake = [{k: q[k] for k in ("id", "section", "docs", "required", "text", "status", "answer")}
              for q in datos.get_datos(j, "en")["questions"]]
    return {**row, "timeline": steps, "questions": questions, "intake": intake,
            "consent": j["facts"].get("consent_answer"), "office_intake": journey.office(j["facts"]),
            "names_submitted": "names_submitted" in j["facts"], "documents": j["documents"]}


# ---------------------------------------------------------------- the no-AI path (Kevin, 2026-12-18)
# A client who said no to AI and recording does the intake with a person at the office: staff record that, then enter
# the family names, the answers and the documents for the client. The client's own data entry and the AI stay closed.

class Names(BaseModel):
    names: list[str]


class Documents(BaseModel):
    codes: list[str]
    confirmed: bool = False


def _office_journey(jid, conflict_clear=False):
    j = journey.get_journey(jid)
    if not j:
        raise HTTPException(404, "journey not found")
    if not journey.office(j["facts"]):
        raise HTTPException(409, "The client is not doing the intake with the office.")
    if conflict_clear and j["conflict"] != "clear":
        raise HTTPException(409, "The conflict check is not cleared for this client.")
    return j


@router.post("/staff/journeys/{jid}/office-intake")
def start_office_intake(jid: str, user: dict = Depends(auth.staff())):
    j = journey.get_journey(jid)
    if not j:
        raise HTTPException(404, "journey not found")
    if j["facts"].get("consent_answer") != "no":
        raise HTTPException(409, "Only a client who said no to AI does the intake with the office.")
    journey.apply(jid, "office_intake", {}, actor=user["email"])
    backend_app.log_audit(user["email"], "create", "office_intake", jid, "no-AI intake with the office")
    return {"ok": True, "office_intake": True}


@router.post("/staff/journeys/{jid}/names")
def office_names(jid: str, body: Names, user: dict = Depends(auth.staff())):
    """The family names the client gave by phone or in person: the same conflict check as the client's names step."""
    j = _office_journey(jid)
    try:
        payload = journey.check_payload("names_submitted", {"names": [n.strip() for n in body.names]})
    except ValueError as e:
        raise HTTPException(422, str(e))
    journey.apply(jid, "names_submitted", payload, actor=user["email"])
    return {"conflict": journey.get_journey(jid)["conflict"]}


@router.put("/staff/journeys/{jid}/datos/{question_id}")
def office_datos(jid: str, question_id: str, body: routes_datos.Answer, user: dict = Depends(auth.staff())):
    j = _office_journey(jid, conflict_clear=True)
    if datos.locked(j):
        raise HTTPException(409, "The answers went to the attorney with the payment; change them through the attorney.")
    return routes_datos.save_answer(j, question_id, body, user["email"])


@router.post("/staff/journeys/{jid}/documents")
def office_documents(jid: str, body: Documents, user: dict = Depends(auth.staff())):
    _office_journey(jid, conflict_clear=True)
    etype = "documents_confirmed" if body.confirmed else "documents_tentative"
    try:
        payload = journey.check_payload(etype, {"codes": body.codes})
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"documents": journey.apply(jid, etype, payload, actor=user["email"])["documents"]}


class AnswerBody(BaseModel):
    answer: str = Field(...)


@router.post("/staff/attorney-questions/{qid}/answer")
def answer_question(qid: str, body: AnswerBody, user: dict = Depends(auth.staff("attorney"))):
    u = user
    rows = db.query("SELECT id FROM attorney_questions WHERE id = ?", (qid,))
    if not rows:
        raise HTTPException(404, "question not found")
    ans = (body.answer or "").strip()
    if len(ans) < 1 or len(ans) > 4000:
        raise HTTPException(422, "answer must be 1-4000 chars")
    now = journey._now_iso()
    with db.transaction() as conn:
        conn.execute("UPDATE attorney_questions SET answer = ?, answered_by = ?, answered_at = ? WHERE id = ?",
                     (ans, u["email"], now, qid))
    backend_app.log_audit(u["email"], "answer", "attorney_question", qid, "")
    return {"id": qid, "answer": ans, "answered_by": u["email"], "answered_at": now}


@router.get("/staff/analytics")
def staff_analytics(since: str = None, until: str = None, user: dict = Depends(auth.staff())):
    return analytics.dashboard(since, until)
