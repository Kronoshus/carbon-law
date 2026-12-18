"""Staff routes for the Spanish courtesy copies (courtesy.py): the list, one copy beside its English, naming the
reviewer, approving, and translating again."""
import base64

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

import app as backend_app
from aprende import auth, courtesy, journey, legacy

router = APIRouter()
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
STAFF_ROLES = ("paralegal", "attorney", "admin")


class Reviewer(BaseModel):
    reviewer_id: str | None = None


def _copy(doc_id):
    c = courtesy.get(doc_id)
    if not c:
        raise HTTPException(404, "courtesy copy not found")
    return c


def _name(user_id):
    return legacy._user_name(user_id) if user_id else None


def _summary(c, user):
    d = backend_app.documents.get(c["document_id"]) or {}
    j = journey.get_journey(c["journey_id"]) or {}
    return {"document_id": c["document_id"], "journey_id": c["journey_id"], "client_name": legacy._user_name(j.get("user_id")),
            "name": d.get("name"), "version": d.get("version"), "status": c["status"], "flags": len(c["flags"]),
            "reviewer": {"id": c["reviewer_id"], "name": _name(c["reviewer_id"])} if c["reviewer_id"] else None,
            "approved_by": c["approved_by"], "approved_at": c["approved_at"], "requested_at": c["requested_at"],
            "can_approve": courtesy.may_approve(user, c), "can_assign": courtesy.may_assign(user, c)}


@router.get("/staff/courtesy-copies")
def list_copies(user: dict = Depends(auth.staff())):
    return [_summary(c, user) for c in courtesy.current()]


@router.get("/staff/courtesy-copies/{doc_id}")
def get_copy(doc_id: str, user: dict = Depends(auth.staff())):
    c = _copy(doc_id)
    return {**_summary(c, user), "units": c["units"], "flag_list": c["flags"], "error": c["error"],
            "notice": {"es": courtesy.NOTICE_ES, "en": courtesy.NOTICE_EN}}


@router.get("/staff/courtesy-copies/{doc_id}/docx")
def get_copy_docx(doc_id: str, user: dict = Depends(auth.staff())):
    c = _copy(doc_id)
    if not c["docx_b64"]:
        raise HTTPException(409, "The translation is not ready yet.")
    return Response(base64.b64decode(c["docx_b64"]), media_type=DOCX)


@router.put("/staff/courtesy-copies/{doc_id}/reviewer")
def name_reviewer(doc_id: str, body: Reviewer, user: dict = Depends(auth.staff("attorney", "admin"))):
    c = _copy(doc_id)
    if not courtesy.may_assign(user, c):
        raise HTTPException(403, "Only the matter's attorney or an admin names the reviewer.")
    if body.reviewer_id is not None and not any(u.get("id") == body.reviewer_id and u.get("role") in STAFF_ROLES
                                                for u in list(backend_app.users.values())):
        raise HTTPException(422, "The reviewer must be a staff member.")
    courtesy.name_reviewer(doc_id, body.reviewer_id)
    backend_app.log_audit(user["email"], "assign", "courtesy_copy", doc_id, f"reviewer {body.reviewer_id or 'none'}")
    return _summary(courtesy.get(doc_id), user)


@router.post("/staff/courtesy-copies/{doc_id}/approve")
def approve_copy(doc_id: str, user: dict = Depends(auth.staff())):
    c = _copy(doc_id)
    if not courtesy.may_approve(user, c):
        raise HTTPException(403, "Only the matter's attorney, an admin, or the reviewer the attorney named approves the translation.")
    if (backend_app.documents.get(doc_id) or {}).get("status") != "Attorney Approved":
        raise HTTPException(409, "The English document is no longer the approved version.")
    if not courtesy.approve(doc_id, user["email"]):
        raise HTTPException(409, "The translation is not ready to approve.")
    backend_app.log_audit(user["email"], "approve", "courtesy_copy", doc_id, "es")
    return _summary(courtesy.get(doc_id), user)


@router.post("/staff/courtesy-copies/{doc_id}/retry", status_code=202)
def retry_copy(doc_id: str, user: dict = Depends(auth.staff("attorney", "admin"))):
    c = _copy(doc_id)
    if not courtesy.may_assign(user, c):
        raise HTTPException(403, "Only the matter's attorney or an admin starts the translation again.")
    if (backend_app.documents.get(doc_id) or {}).get("status") != "Attorney Approved":
        raise HTTPException(409, "The English document is no longer the approved version.")
    courtesy.queue(doc_id, c["journey_id"])
    backend_app.log_audit(user["email"], "create", "courtesy_copy", doc_id, "translate again")
    return _summary(courtesy.get(doc_id), user)
