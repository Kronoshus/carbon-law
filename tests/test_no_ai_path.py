"""The no-AI path (Kevin, 2026-12-18): a client who says no to AI and recording does the intake with a person at the
office. Staff record the office intake, enter the names (the same conflict check), the answers and the documents; the
client signs and pays as everyone does; nothing about the client goes to a model: the attorney drafts by hand, uploads
the Word file, approves it, and the client reviews it. No courtesy translation (it is the AI's)."""
import datetime
import os
import sys
import tempfile
import uuid

os.environ.setdefault("DATABASE_URL", "")
os.environ.setdefault("CARBON_DB_PATH", tempfile.mktemp(suffix=".db"))
sys.path.insert(0, "backend")

import base64

import pytest
from fastapi.testclient import TestClient

import app as backend
import db
import migrate
from aprende import chat, courtesy, docgen, drafts, guide as guide_mod, jobs, journey, nudge_ai, payments, review
from carbon_intake import docx as make_docx

migrate.run()
c = TestClient(backend.app)
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PW = "no-ai-password-1"
EMAIL = {r: f"no-ai-{r}@example.com" for r in ("paralegal", "attorney", "admin")}
for _role, _em in EMAIL.items():
    backend.users[_em] = {"id": str(uuid.uuid4()), "name": "Pankaj Raval" if _role == "attorney" else _em.split("@")[0],
                          "email": _em, "role": _role, "password_hash": backend.hash_pw(PW),
                          "created_at": datetime.datetime.utcnow().isoformat()}
PROFILE = {"bar_number": "000000", "costs_line": {"es": "Sin costos adicionales.", "en": "No additional costs."},
           "refund_policy": {"es": "Política de reembolso de prueba.", "en": "Test refund policy."},
           "data_promise": {"es": "Promesa de datos de prueba.", "en": "Test data promise."}}
WILL = "# LAST WILL AND TESTAMENT\n\nI, the client, make this will.\n\n## ARTICLE ONE\n\nI give my estate to my children.\n"


def login(role):
    return {"Authorization": "Bearer " + c.post("/auth/login", json={"email": EMAIL[role], "password": PW}).json()["token"]}


def client():
    r = c.post("/auth/signup", json={"name": "Ana Torres", "email": f"ana-{uuid.uuid4().hex[:8]}@example.com",
                                     "password": "long-secure-password", "source": "aprende", "adult": True})
    assert r.status_code == 200, r.text
    h = {"Authorization": "Bearer " + r.json()["token"]}
    return h, c.get("/journey", headers=h).json()["id"]


def send(h, type_, **payload):
    return c.post("/journey/events", json={"type": type_, "payload": payload}, headers=h)


def declined():
    h, jid = client()
    assert send(h, "ai_disclosed").status_code == 200
    assert send(h, "consent", answer="no").status_code == 200
    return h, jid


def guide(h):
    g = c.get("/journey/guide", headers=h).json()
    return g["step"], g["route"]


def upload(code="will", role="attorney", jid=None, md=WILL):
    return c.post(f"/staff/journeys/{jid}/drafts", headers=login(role), json={
        "code": code, "filename": "will.docx", "content_b64": base64.b64encode(make_docx(md, "Last will")).decode()})


@pytest.fixture
def no_model(monkeypatch):
    """Every model client the backend builds fails the test, and is recorded."""
    calls = []

    def never(who):
        def build(*a, **k):
            calls.append(who)
            raise AssertionError(f"{who}: the client said no to AI")
        return build
    for mod in (drafts, docgen, courtesy, chat, nudge_ai):
        monkeypatch.setattr(mod, "model_client", never(mod.__name__))
    return calls


@pytest.fixture
def engagement_ready():
    r = c.post("/staff/engagement-templates", headers=login("attorney"), json={
        "es": open(os.path.join(ROOT, "aprende", "content", "engagement", "es.md"), encoding="utf-8").read(),
        "en": open(os.path.join(ROOT, "aprende", "content", "engagement", "en.md"), encoding="utf-8").read()})
    assert c.post(f"/staff/engagement-templates/{r.json()['id']}/approve", headers=login("attorney")).status_code == 200
    assert c.put("/staff/firm-profile", json=PROFILE, headers=login("attorney")).status_code == 200


def office_cleared(codes=("will",)):
    """A client who said no, with the office intake done up to the attorney's scope approval."""
    h, jid = declined()
    para = login("paralegal")
    assert c.post(f"/staff/journeys/{jid}/office-intake", headers=para).status_code == 200
    assert c.post(f"/staff/journeys/{jid}/names", headers=para, json={"names": ["Ana Torres"]}).status_code == 200
    assert c.post(f"/conflicts/{jid}/decision", headers=para, json={"result": "cleared"}).status_code == 200
    assert c.post(f"/staff/journeys/{jid}/documents", headers=para, json={"codes": list(codes), "confirmed": True}).status_code == 200
    assert c.post(f"/staff/journeys/{jid}/scope-approval", headers=login("attorney")).status_code == 200
    return h, jid


def signed_and_paid(h, jid):
    sha = c.get("/engagement?lang=es", headers=h).json()["sha256"]
    assert c.post("/engagement/sign", headers=h, json={"name": "Ana Torres", "accept": True, "sha256": sha}).status_code == 200
    assert c.post(f"/staff/journeys/{jid}/engagement/countersign", headers=login("attorney")).status_code == 200
    j = journey.get_journey(jid)
    assert payments._accept(j, "cs_no_ai_" + uuid.uuid4().hex, payments._total(j), by="stripe")
    jobs.HANDLERS["draft_documents"]({"payload": {"journey_id": jid}})      # the job payment queues


# ---------------------------------------------------------------- declining does not dead-end

def test_a_client_who_says_no_is_pointed_to_a_person_at_the_office(monkeypatch):
    h, jid = declined()
    monkeypatch.setattr(guide_mod, "_lessons", lambda j: (None, set()))   # the lessons come first; with none to take now
    assert guide(h) == ("refused", "/inicio/no-acepto")
    detail = c.get(f"/staff/journeys/{jid}", headers=login("paralegal")).json()
    assert detail["consent"] == "no" and detail["office_intake"] is False
    journey.apply(jid, "office_intake", {}, actor=EMAIL["paralegal"])      # the no-AI path: staff do the intake
    assert guide(h) == ("wait", "/plan")


def test_only_a_client_who_said_no_does_the_intake_with_the_office():
    h, jid = client()
    para = login("paralegal")
    assert c.post(f"/staff/journeys/{jid}/office-intake", headers=para).status_code == 409        # no answer yet
    send(h, "ai_disclosed")
    send(h, "consent", answer="yes")
    assert c.post(f"/staff/journeys/{jid}/office-intake", headers=para).status_code == 409
    assert c.get(f"/staff/journeys/{jid}", headers=para).json()["consent"] == "yes"
    assert c.post(f"/staff/journeys/{jid}/names", headers=para, json={"names": ["Ana Torres"]}).status_code == 409
    assert c.post("/staff/journeys/nope/office-intake", headers=para).status_code == 404


def test_the_whole_no_ai_path(monkeypatch, no_model, engagement_ready):
    told = []
    monkeypatch.setattr(drafts, "notify_staff", lambda title, message: told.append((title, message)))
    h, jid = declined()
    para, att = login("paralegal"), login("attorney")
    assert c.post(f"/staff/journeys/{jid}/names", headers=para, json={"names": ["Ana Torres"]}).status_code == 409
    mark = len(backend.audit)
    assert c.post(f"/staff/journeys/{jid}/office-intake", headers=para).json() == {"ok": True, "office_intake": True}
    assert any(a["action"] == "create" and a["entity"] == "office_intake" and a["actor"] == EMAIL["paralegal"]
               for a in backend.audit[mark:])
    assert c.get(f"/staff/journeys/{jid}", headers=para).json()["office_intake"] is True
    assert guide(h) == ("wait", "/plan")

    # the client's own data entry and the AI chat stay closed: staff enter the data
    assert send(h, "names_submitted", names=["Ana Torres"]).status_code == 409
    assert send(h, "documents_tentative", codes=["will"]).status_code == 409
    assert c.get("/datos", headers=h).status_code == 409
    assert c.put("/datos/nombre", headers=h, json={"answer": "Ana Torres"}).status_code == 409
    assert c.post("/chat", headers=h, json={"mode": "learn", "character": "calavera", "lesson_id": "lw",
                                            "messages": [{"role": "user", "content": "Hola"}]}).status_code in (404, 409)

    # names: the same conflict check as the client's names step; the answers wait for a clear check
    assert c.put(f"/staff/journeys/{jid}/datos/nombre", headers=para, json={"answer": "Ana Torres"}).status_code == 409
    assert c.post(f"/staff/journeys/{jid}/names", headers=para, json={"names": []}).status_code == 422
    assert c.post(f"/staff/journeys/{jid}/names", headers=para, json={"names": ["Ana Torres"]}).status_code == 200
    names = db.query("SELECT actor FROM journey_events WHERE journey_id = ? AND type = 'names_submitted'", (jid,))
    assert names == [(EMAIL["paralegal"],)]
    assert db.query("SELECT COUNT(*) FROM conflict_checks WHERE journey_id = ?", (jid,))[0][0] == 1
    assert c.post(f"/conflicts/{jid}/decision", headers=para, json={"result": "cleared"}).status_code == 200
    assert journey.get_journey(jid)["conflict"] == "clear"
    assert c.get("/journey/messages", headers=h).json()["details_ok"] is True      # she may now write details to a person

    # the answers and the documents, by staff
    assert c.put(f"/staff/journeys/{jid}/datos/nombre", headers=para, json={"answer": "Ana Torres"}).status_code == 200
    assert c.put(f"/staff/journeys/{jid}/datos/albacea", headers=para, json={"skipped": True}).status_code == 200
    assert c.put(f"/staff/journeys/{jid}/datos/nope", headers=para, json={"answer": "x"}).status_code == 404
    assert c.put(f"/staff/journeys/{jid}/datos/nombre", headers=para, json={"answer": "Ana María Torres"}).status_code == 200
    assert db.query("SELECT actor FROM datos_audit WHERE journey_id = ? AND question_id = 'nombre'", (jid,)) == [(EMAIL["paralegal"],)]
    intake = {q["id"]: q for q in c.get(f"/staff/journeys/{jid}", headers=para).json()["intake"]}
    assert intake["nombre"]["answer"] == "Ana María Torres" and intake["albacea"]["status"] == "skipped"
    assert c.post(f"/staff/journeys/{jid}/documents", headers=para, json={"codes": ["nope"]}).status_code == 422
    assert c.post(f"/staff/journeys/{jid}/documents", headers=para, json={"codes": ["will"]}).json()["documents"]["tentative"] == ["will"]
    r = c.post(f"/staff/journeys/{jid}/documents", headers=para, json={"codes": ["will"], "confirmed": True})
    assert r.json()["documents"]["confirmed"] == ["will"]
    assert guide(h) == ("wait", "/plan")

    # scope, agreement and payment as for everyone
    assert c.post(f"/staff/journeys/{jid}/scope-approval", headers=att).status_code == 200
    assert guide(h) == ("agreement", "/acuerdo")
    signed_and_paid(h, jid)
    assert no_model == []                                               # the drafting job sent nothing to a model
    assert told and "a mano" in told[-1][1]
    facts = journey.get_journey(jid)["facts"]
    assert "paid" in facts and "drafts_ready" not in facts
    assert c.put(f"/staff/journeys/{jid}/datos/nombre", headers=para, json={"answer": "Otra"}).status_code == 409   # locked

    # the attorney drafts by hand and uploads the Word file; review, approval and the client's Revisar work as usual
    assert upload(role="paralegal", jid=jid).status_code == 403
    assert upload(code="trust", jid=jid).status_code == 422
    r = upload(jid=jid)
    assert r.status_code == 200, r.text
    draft = backend.documents[r.json()["id"]]
    assert draft["attorney_only"] is True and draft["status"] == "Attorney Review" and draft["name"] == "Last will and testament"
    assert "I give my estate to my children." in draft["content"]
    assert "drafts_ready" in journey.get_journey(jid)["facts"]
    queue = c.get("/staff/review-queue", headers=att).json()
    assert [d["id"] for row in queue if row["journey_id"] == jid for d in row["documents"]] == [draft["id"]]
    mid = journey.get_journey(jid)["matter_id"]
    backend.matters[mid]["attorney_reviewer"] = backend.users[EMAIL["attorney"]]["id"]
    mark = len(backend.audit)
    assert c.post(f"/staff/journeys/{jid}/review", headers=att, json={"decision": "approve"}).status_code == 200
    assert any(a["entity"] == "courtesy_copy" and a["action"] == "skip" for a in backend.audit[mark:])
    assert courtesy.current(jid) == []                                   # no Spanish copy: the translation is the AI's
    assert c.get("/journey", headers=h).json()["gates"]["may_see_documents"] is True
    assert [d["id"] for d in c.get("/review/documents", headers=h).json()["documents"]] == [draft["id"]]
    assert guide(h) == ("review", "/revisar")
    assert no_model == []


def test_no_draft_before_payment_and_only_for_an_office_client(engagement_ready):
    h, jid = office_cleared()
    assert upload(jid=jid).status_code == 409                            # not paid yet
    h2, jid2 = client()
    assert upload(jid=jid2).status_code == 409                           # not an office client


def test_a_template_with_ai_passages_is_refused_for_an_office_client(monkeypatch, no_model):
    h, jid = office_cleared()
    monkeypatch.setattr(docgen, "current", lambda kind: None)          # the built-in starter: it has {{ai: ...}} passages
    r = c.post(f"/staff/journeys/{jid}/generations", headers=login("attorney"), json={"code": "will"})
    assert r.status_code == 409 and "said no to AI" in r.json()["detail"]
    assert no_model == []


def test_a_translation_queued_for_an_office_client_never_reaches_the_model(no_model):
    h, jid = office_cleared()
    doc = str(uuid.uuid4())
    backend.documents[doc] = {"id": doc, "journey_id": jid, "matter_id": journey.get_journey(jid)["matter_id"], "name": "Last will and testament",
                              "version": 1, "status": "Attorney Approved", "attorney_only": False, "content": "x",
                              "docx_b64": base64.b64encode(make_docx(WILL, "Last will")).decode()}
    try:
        courtesy.queue(doc, jid)
        jobs.HANDLERS["translate_document"]({"payload": {"document_id": doc}})
        assert courtesy.get(doc)["status"] == "failed" and no_model == []
    finally:
        backend.documents.pop(doc, None)


def test_the_new_staff_routes_are_for_staff_only():
    h, jid = declined()
    calls = [("POST", f"/staff/journeys/{jid}/office-intake", None), ("POST", f"/staff/journeys/{jid}/names", {"names": ["A"]}),
             ("PUT", f"/staff/journeys/{jid}/datos/nombre", {"answer": "A"}),
             ("POST", f"/staff/journeys/{jid}/documents", {"codes": ["will"]}),
             ("POST", f"/staff/journeys/{jid}/drafts", {"code": "will", "filename": "w.docx", "content_b64": ""})]
    for method, path, body in calls:
        assert c.request(method, path, json=body).status_code == 401, path
        assert c.request(method, path, json=body, headers=h).status_code == 403, path
    assert c.post(f"/staff/journeys/{jid}/drafts", headers=login("paralegal"),
                  json={"code": "will", "filename": "w.docx", "content_b64": ""}).status_code == 403
    for role in ("paralegal", "attorney", "admin"):
        assert c.post(f"/staff/journeys/{jid}/office-intake", headers=login(role)).status_code == 200, role
