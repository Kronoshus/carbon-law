"""Routes for Tus datos (T5-05) and the intake form that fills the same answers."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from aprende import auth, datos

router = APIRouter()


class Answer(BaseModel):
    answer: str | None = Field(None, max_length=datos.MAX_ANSWER)
    skipped: bool = False


class Form(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)
    finish: bool = False


def _closed(j, writing=False):
    """The consent and conflict gates come first (409 gate); after payment the answers are read-only (409 locked)."""
    if not j["gates"].get("may_collect_details", False):
        return JSONResponse(status_code=409, content={"error": "gate", "missing": ["may_collect_details"]})
    if writing and datos.locked(j):
        return JSONResponse(status_code=409, content={"error": "locked"})
    return None


@router.get("/datos")
def get_datos(lang: str = "es", j: dict = Depends(auth.client_journey)):
    return _closed(j) or {**datos.get_datos(j, "en" if lang == "en" else "es"), "locked": datos.locked(j)}


@router.put("/datos")
def put_form(body: Form, j: dict = Depends(auth.client_journey)):
    closed = _closed(j, writing=True)
    if closed:
        return closed
    ids = {q["id"] for q in datos.applicable(j)}
    unknown = sorted(set(body.answers) - ids)
    if unknown:
        raise HTTPException(422, {"error": "unknown_questions", "ids": unknown})
    if any(len(v) > datos.MAX_ANSWER for v in body.answers.values()):
        raise HTTPException(422, "answer too long")
    return datos.save_form(j, body.answers, finish=body.finish)


@router.put("/datos/{question_id}")
def put_datos(question_id: str, body: Answer, j: dict = Depends(auth.client_journey)):
    closed = _closed(j, writing=True)
    if closed:
        return closed
    return save_answer(j, question_id, body, "client")


def save_answer(j, question_id, body, actor):
    """One answer or skip, by the client here or by staff on the no-AI path (routes_staff.py)."""
    if question_id not in datos.BY_ID:
        raise HTTPException(404, "unknown question")
    if not body.skipped and not (body.answer or "").strip():
        raise HTTPException(422, "answer or skipped required")
    datos.save(j, question_id, answer=None if body.skipped else body.answer.strip(), actor=actor)
    return {"ok": True}
