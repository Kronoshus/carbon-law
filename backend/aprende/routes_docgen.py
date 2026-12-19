"""Staff routes for the firm's document templates and on-demand generation (docgen.py)."""
import base64
import binascii

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

import app as backend_app
from aprende import auth, docgen, journey, legacy, review, sources

router = APIRouter()
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class Upload(BaseModel):
    filename: str
    content_b64: str


class Generate(BaseModel):
    code: str


class DraftUpload(Upload):
    code: str


def _decode(body):
    try:
        raw = base64.b64decode(body.content_b64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(422, "The file could not be read. Choose the .docx file again.")
    if not body.filename.lower().endswith(".docx"):
        raise HTTPException(422, "Upload a Word document (.docx).")
    return raw


@router.get("/staff/doc-templates")
def list_templates(user: dict = Depends(auth.staff())):
    return {"kinds": [{"kind": k, "name": n, "versions": docgen.versions(k)} for k, n in docgen.KINDS.items()],
            "fields": docgen.FIELDS}


@router.post("/staff/doc-templates/{kind}")
def upload_template(kind: str, body: Upload, user: dict = Depends(auth.staff())):
    if kind not in docgen.KINDS:
        raise HTTPException(404, "unknown document type")
    try:
        row = docgen.add_template(kind, body.filename[:200], _decode(body), user["email"])
    except docgen.TemplateError as e:
        raise HTTPException(422, str(e))
    backend_app.log_audit(user["email"], "upload", "doc_template", row["id"], f"{kind} v{row['version']}")
    return row


@router.get("/staff/doc-templates/{kind}/starter")
def starter_template(kind: str, user: dict = Depends(auth.staff())):
    if kind not in docgen.KINDS:
        raise HTTPException(404, "unknown document type")
    return Response(docgen.starter(kind), media_type=DOCX)


@router.get("/staff/doc-templates/versions/{tid}")
def template_file(tid: str, user: dict = Depends(auth.staff())):
    raw = docgen.template_bytes(tid)
    if raw is None:
        raise HTTPException(404, "template not found")
    return Response(raw, media_type=DOCX)


@router.get("/staff/journeys/{jid}/generations")
def list_generations(jid: str, user: dict = Depends(auth.staff("attorney", "admin"))):
    j = journey.get_journey(jid)
    if not j:
        raise HTTPException(404, "journey not found")
    codes = j["documents"]["confirmed"] or j["documents"]["tentative"] or []
    docs = []
    for code in codes:
        kind = docgen.kind_for(code, codes)
        tpl = docgen.current(kind)
        docs.append({"code": code, "kind": kind, "name": docgen.KINDS[kind],
                     "template": {"version": tpl["version"], "filename": tpl["filename"]} if tpl else None})
    return {"conflict": j["conflict"], "documents": docs, "generations": docgen.generations(jid)}


@router.post("/staff/journeys/{jid}/generations", status_code=202)
def generate(jid: str, body: Generate, user: dict = Depends(auth.staff("attorney", "admin"))):
    j = journey.get_journey(jid)
    if not j:
        raise HTTPException(404, "journey not found")
    if j["conflict"] != "clear":
        raise HTTPException(409, "The conflict check is not cleared for this client.")
    if body.code not in (j["documents"]["confirmed"] or j["documents"]["tentative"] or []):
        raise HTTPException(422, "The client has not chosen this document.")
    try:
        g = docgen.request(jid, body.code, user["email"])
    except docgen.AiNotConfigured as e:
        raise HTTPException(503, str(e))
    except docgen.AiDeclined as e:
        raise HTTPException(409, str(e))
    backend_app.log_audit(user["email"], "generate", "journey", jid, g["kind"])
    return g


@router.post("/staff/drafts/{doc_id}/docx")
def upload_corrected(doc_id: str, body: Upload, user: dict = Depends(auth.staff("attorney", "admin"))):
    """The attorney's corrected Word file becomes the draft's next version (its text is what approval checks)."""
    old = backend_app.documents.get(doc_id)
    if not old or not old.get("journey_id"):
        raise HTTPException(404, "document not found")
    raw = _decode(body)
    try:
        _, parts = docgen._parts(raw)
    except docgen.TemplateError as e:
        raise HTTPException(422, str(e))
    rec = legacy.add_document_version(old["matter_id"], old["journey_id"], old["name"], {
        "status": "Attorney Review", "attorney_only": True, "content": docgen.plain_text(parts["word/document.xml"]),
        "docx_b64": base64.b64encode(raw).decode()})
    sources.carry(doc_id, rec["id"], old["journey_id"])
    if old.get("status") != "Attorney Approved":
        with backend_app._request_lock:
            backend_app.documents[doc_id]["status"] = "Superseded"
            backend_app.save_data()
    backend_app.log_audit(user["email"], "create", "document", rec["id"], "corrected docx")
    return {"id": rec["id"], "name": rec["name"], "version": rec["version"]}


@router.post("/staff/journeys/{jid}/drafts")
def upload_draft(jid: str, body: DraftUpload, user: dict = Depends(auth.staff("attorney", "admin"))):
    """The no-AI path: the attorney drafts by hand and uploads the Word file of one paid document. It is stored like any
    draft (attorney-only, in the review queue); with a draft of every paid document the drafts are ready for review."""
    j = journey.get_journey(jid)
    if not j:
        raise HTTPException(404, "journey not found")
    if not journey.office(j["facts"]):
        raise HTTPException(409, "The client is not doing the intake with the office.")
    if "paid" not in j["facts"]:
        raise HTTPException(409, "The client has not paid yet; drafts are added after payment.")
    codes = j["documents"]["confirmed"]
    if body.code not in codes:
        raise HTTPException(422, "The client has not chosen this document.")
    raw = _decode(body)
    try:
        _, parts = docgen._parts(raw)
    except docgen.TemplateError as e:
        raise HTTPException(422, str(e))
    kind = docgen.kind_for(body.code, codes)
    doc = docgen.store(jid, kind, raw, docgen.plain_text(parts["word/document.xml"]), [], None, [])
    backend_app.log_audit(user["email"], "create", "document", doc["id"], f"{kind} drafted by hand")
    waiting = {d["name"] for d in review._current_drafts(jid)}
    if all(docgen.KINDS[docgen.kind_for(c, codes)] in waiting for c in codes):
        journey.apply(jid, "drafts_ready", {}, actor="system")
        legacy.set_stage(journey.get_journey(jid), "5 Review Queue")
    return {"id": doc["id"], "name": doc["name"], "version": doc["version"]}
