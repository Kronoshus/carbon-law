"""Document templates and on-demand generation (docgen.py): deterministic fields, AI passages grounded in the client's
answers, the made-up-output check, staff routes. The model is always a fake."""
import base64
import datetime
import io
import json
import os
import re
import sys
import tempfile
import uuid
import zipfile
from xml.dom import minidom

os.environ.setdefault("DATABASE_URL", "")
os.environ.setdefault("CARBON_DB_PATH", tempfile.mktemp(suffix=".db"))
sys.path.insert(0, "backend")

import pytest
from fastapi.testclient import TestClient

import app as backend
import db
import migrate
from ai import Completion, ModelError
from aprende import datos, docgen, jobs, journey
from carbon_intake import BANNER, ungrounded

migrate.run()
c = TestClient(backend.app)
PW = "docgen-password-1"
EMAIL = {r: f"docgen-{r}@example.com" for r in ("paralegal", "attorney", "admin")}
for _r, _e in EMAIL.items():
    backend.users[_e] = {"id": str(uuid.uuid4()), "name": _e, "email": _e, "role": _r, "password_hash": backend.hash_pw(PW),
                         "created_at": datetime.datetime.utcnow().isoformat()}
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def login(role):
    return {"Authorization": "Bearer " + c.post("/auth/login", json={"email": EMAIL[role], "password": PW}).json()["token"]}


def make_docx(paragraphs):
    """A Word file like the firm's: each paragraph a list of runs (text, rPr), so a placeholder can be split across runs."""
    body = "".join("<w:p><w:pPr><w:pStyle w:val=\"Body\"/></w:pPr>" + "".join(
        f'<w:r>{rpr}<w:t xml:space="preserve">{t}</w:t></w:r>' for t, rpr in p) + "</w:p>" for p in paragraphs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="xml" ContentType="application/xml"/></Types>')
        z.writestr("word/styles.xml", f'<w:styles xmlns:w="{W}"><w:style w:styleId="Body"/></w:styles>')
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document xmlns:w="{W}"><w:body>{body}<w:sectPr/></w:body></w:document>')
    return buf.getvalue()


BOLD = '<w:rPr><w:rFonts w:ascii="Garamond"/><w:b/><w:sz w:val="24"/><w:u w:val="single"/></w:rPr>'
FIRM = make_docx([
    [("1.1 Declaration. I, ", ""), ("{{nom", BOLD), ("bre}}", BOLD), (", declare this my will.", "")],
    [("1.2 Executor. I nominate {{ai: the executor I named}}.", "")],
    [("1.3 Guardian. {{tutor}}", "")],
])
QS = [{"id": "nombre", "text": "Full name?", "status": "answered", "answer": "Ana María Torres"},
      {"id": "albacea", "text": "Executor?", "status": "answered", "answer": "Mi hermana Rosa Pérez, de Fresno"},
      {"id": "tutor", "text": "Guardian?", "status": "skipped", "answer": None}]


class Fake:
    """The model: answers each blank from `replies` (a list used in order, the last one repeats) and records the calls."""
    model = "fake-model"

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    async def complete(self, system, messages, max_tokens, *, purpose, temperature=None):
        self.calls.append({"system": system, "user": messages[0]["content"], "purpose": purpose})
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return Completion(text=reply)


def body_xml(raw):
    xml = zipfile.ZipFile(io.BytesIO(raw)).read("word/document.xml").decode()
    minidom.parseString(xml)                                                     # well-formed
    return xml


# ---------------------------------------------------------------- the made-up output check

def test_the_check_flags_only_what_no_source_contains():
    sources = ["Mi hermana Rosa Pérez vive en Fresno. Mis hijos: Juan (12) y Luis. Nació el 3 de marzo de 1960.",
               "I, the testator, nominate an executor."]
    text = ("I nominate my sister Rosa Perez of Fresno, and then Carlos Mendoza of San Diego. Juan is 12 and Luis is 14. "
            "Born March 3, 1960, not April 3. Each gets two thirds. [ATTORNEY TO COMPLETE: Maria Lopez, 99] The executor serves.")
    got = [(f["kind"], f["text"]) for f in ungrounded(text, sources)]
    assert got == [("name or place", "Carlos Mendoza"), ("name or place", "San Diego"), ("number", "14"),
                   ("date", "April"), ("number", "two")]


def test_a_sentence_start_word_used_elsewhere_in_lower_case_is_not_a_name():
    assert ungrounded("Upon my death the trustee acts. The trustee may act upon request.", []) == []


def test_list_letters_are_not_names():
    text = "(A) one-third to Jorge;\n(B) one-third to Lucía; and\n(C) one-third to Ramón.\n(iv) the rest to (Z) Carlos."
    got = [(f["text"], text[f["start"]:f["end"]]) for f in ungrounded(text, ["Jorge, Lucía y Ramón"])]
    assert got == [("Carlos", "Carlos")]


# ---------------------------------------------------------------- filling a template

def test_fields_are_copied_exactly_without_the_model_and_keep_the_firms_formatting():
    raw = make_docx([[("Name: ", ""), ("{{nom", BOLD), ("bre}}", BOLD)], [("Guardian: {{tutor}}", "")]])
    out, text, flags, record, _ = docgen.fill(raw, "will", QS, client=None)          # no AI passage: the model is never needed
    xml = body_xml(out)
    assert "Name: Ana María Torres" in text and "{{" not in xml
    assert "[ATTORNEY TO COMPLETE: If you have children under 18" in text and "the client skipped this question" in text
    assert re.search(r'<w:rFonts w:ascii="Garamond"/><w:b/><w:sz w:val="24"/><w:u w:val="single"/></w:rPr><w:t xml:space="preserve">Ana María Torres</w:t>', xml)
    assert '<w:highlight w:val="yellow"/>' in xml
    assert text.startswith(BANNER) and record is None and flags == []
    assert zipfile.ZipFile(io.BytesIO(out)).read("word/styles.xml") == zipfile.ZipFile(io.BytesIO(raw)).read("word/styles.xml")


def test_an_ai_passage_is_grounded_in_the_clients_answers_and_invented_facts_are_flagged():
    fake = Fake("my sister Rosa Pérez of Fresno, or else her husband Miguel Pérez of 12 Oak Street")
    out, text, flags, record, _ = docgen.fill(FIRM, "will", QS, client=fake)
    call = fake.calls[0]
    assert "Use only facts the client gave" in call["system"] and "[ATTORNEY TO COMPLETE" in call["system"]
    assert "<client_data>" in call["user"] and "Mi hermana Rosa Pérez, de Fresno" in call["user"]
    assert "Instruction for [[BLANK]]: the executor I named" in call["user"] and "I nominate [[BLANK]]." in call["user"]
    assert "I nominate my sister Rosa Pérez of Fresno, or else her husband Miguel Pérez of 12 Oak Street." in text
    assert [(f["kind"], f["text"]) for f in flags] == [("name or place", "Miguel"), ("number", "12"), ("name or place", "Oak Street")]
    assert "Made-up output check: 3 item(s) to verify" in text
    xml = body_xml(out)
    assert xml.count('<w:highlight w:val="cyan"/>') == 3
    assert set(record) == {"provider", "model", "timestamp", "workflow", "request_hash", "response_hash", "build_id"}
    assert "Rosa" not in str(record)


def test_a_failed_model_call_leaves_a_visible_item_not_a_guess():
    out, text, flags, _, _ = docgen.fill(FIRM, "will", QS, client=Fake(ModelError("timeout")))
    assert "[ATTORNEY TO COMPLETE: the AI could not write this part: the executor I named]" in text
    assert flags == [{"kind": "AI failed", "text": "the executor I named", "context": ""}]


def test_an_ai_citation_off_the_verified_list_is_flagged():
    _, _, flags, _, _ = docgen.fill(FIRM, "will", QS, client=Fake("Rosa Pérez, as Probate Code section 9999 allows"))
    assert {"kind": "unverified citation", "text": "section 9999", "context": ""} in flags


@pytest.mark.parametrize("kind", sorted(docgen.KINDS))
def test_every_starter_template_fills(kind):
    raw = docgen.starter(kind)
    info = docgen.check_template(raw)
    assert info["fields"] == ["nombre"] and info["ai"] >= 3 and info["unverified_cites"] == []
    out, text, flags, _, _ = docgen.fill(raw, kind, QS, client=Fake("[ATTORNEY TO COMPLETE: not in the answers]"))
    assert "{{" not in body_xml(out) and "Ana María Torres" in text and "NOT ADOPTED BY CARBON LAW GROUP" in text


@pytest.mark.parametrize("raw, message", [
    (b"not a zip", "not a Word document"),
    (make_docx([[("{{apellido}}", "")]]), "Unknown field(s): {{apellido}}"),
    (make_docx([[("{{nombre}", "")]]), "not closed"),
])
def test_a_bad_template_is_refused_with_a_reason(raw, message):
    with pytest.raises(docgen.TemplateError, match=re.escape(message)):
        docgen.check_template(raw)


# ---------------------------------------------------------------- the staff routes, end to end

def client_journey(paid=False, conflict="cleared"):
    r = c.post("/auth/signup", json={"name": "Ana Torres", "email": f"ana-{uuid.uuid4().hex[:8]}@example.com",
                                     "password": "long-secure-password", "source": "aprende", "adult": True})
    h = {"Authorization": "Bearer " + r.json()["token"]}
    send = lambda t, **p: c.post("/journey/events", json={"type": t, "payload": p}, headers=h)
    send("ai_disclosed"); send("consent", answer="yes")
    jid = send("names_submitted", names=["Ana Torres"]).json()["id"]
    journey.apply(jid, "conflict_auto", {"result": "clear"}, actor="system")
    journey.apply(jid, "conflict_firm", {"result": conflict}, actor="system")
    send("documents_confirmed", codes=["will", "trust"])
    j = journey.get_journey(jid)
    datos.save(j, "nombre", answer="Ana María Torres")
    datos.save(j, "albacea", answer="Mi hermana Rosa Pérez")
    if paid:
        for ev in ("scope_approved", "engagement_signed", "engagement_countersigned", "paid"):
            journey.apply(jid, ev, {}, actor="system")
    return h, jid


def run_jobs(monkeypatch, fake):
    monkeypatch.setattr(docgen, "model_client", lambda: fake)
    for job_id, payload in db.query("SELECT id, payload_json FROM jobs WHERE kind = 'generate_document' AND status = 'pending'"):
        jobs.HANDLERS["generate_document"]({"payload": json.loads(payload)})
        db.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (job_id,))


def upload(role, kind, raw, filename="firm.docx"):
    return c.post(f"/staff/doc-templates/{kind}", headers=login(role),
                  json={"filename": filename, "content_b64": base64.b64encode(raw).decode()})


def test_staff_upload_versions_and_generation_uses_the_newest(monkeypatch):
    first = upload("paralegal", "pourover", FIRM, "v1.docx")
    assert first.status_code == 200, first.text
    second = upload("attorney", "pourover", FIRM, "v2.docx").json()
    assert (first.json()["version"], second["version"]) == (1, 2)
    assert upload("paralegal", "pourover", make_docx([[("{{apellido}}", "")]])).status_code == 422
    listed = c.get("/staff/doc-templates", headers=login("paralegal")).json()
    assert [v["filename"] for k in listed["kinds"] if k["kind"] == "pourover" for v in k["versions"]][:2] == ["v2.docx", "v1.docx"]
    assert c.get(f"/staff/doc-templates/versions/{first.json()['id']}", headers=login("paralegal")).content == FIRM

    h, jid = client_journey()
    att = login("attorney")
    view = c.get(f"/staff/journeys/{jid}/generations", headers=att).json()
    assert {(d["code"], d["kind"]) for d in view["documents"]} == {("will", "pourover"), ("trust", "trust")}
    assert next(d for d in view["documents"] if d["code"] == "will")["template"]["version"] == 2
    monkeypatch.setattr(docgen, "model_client", lambda: Fake("my sister Rosa Pérez"))
    g = c.post(f"/staff/journeys/{jid}/generations", headers=att, json={"code": "will"})
    assert g.status_code == 202 and g.json()["status"] == "queued" and g.json()["template_version"] == 2
    run_jobs(monkeypatch, Fake("my sister Rosa Pérez"))
    done = c.get(f"/staff/journeys/{jid}/generations", headers=att).json()["generations"][0]
    assert done["status"] == "done" and done["flags"] == [] and done["name"] == "Pour-over will"
    doc = backend.documents[done["document_id"]]
    assert doc["attorney_only"] and doc["status"] == "Attorney Review" and BANNER in doc["content"]
    assert "I nominate my sister Rosa Pérez." in doc["content"]
    assert c.get("/documents", headers=h).json() == []                                   # the client sees nothing
    assert any(r["journey_id"] == jid for r in c.get("/staff/review-queue", headers=att).json())
    assert c.get(f"/staff/drafts/{doc['id']}", headers=att).json()["flags"] == []
    assert "Ana María Torres" in docgen.plain_text(body_xml(c.get(f"/staff/drafts/{doc['id']}/docx", headers=att).content))

    again = c.post(f"/staff/journeys/{jid}/generations", headers=att, json={"code": "will"})
    run_jobs(monkeypatch, Fake("my sister Rosa Pérez"))
    assert backend.documents[doc["id"]]["status"] == "Superseded"                        # one draft per document waits
    # the attorney's corrected Word file becomes the next version, and approval waits for payment
    newest = c.get(f"/staff/journeys/{jid}/generations", headers=att).json()["generations"][0]["document_id"]
    fixed = make_docx([[("POUR-OVER WILL OF Ana María Torres. I nominate Rosa Pérez.", "")]])
    up = c.post(f"/staff/drafts/{newest}/docx", headers=att, json={"filename": "fixed.docx", "content_b64": base64.b64encode(fixed).decode()})
    assert up.status_code == 200 and up.json()["version"] == 3
    assert backend.documents[up.json()["id"]]["content"] == "POUR-OVER WILL OF Ana María Torres. I nominate Rosa Pérez."
    backend.matters[journey.get_journey(jid)["matter_id"]]["attorney_reviewer"] = backend.users[EMAIL["attorney"]]["id"]
    blocked = c.post(f"/staff/journeys/{jid}/review", headers=att, json={"decision": "approve"})
    assert blocked.status_code == 409 and "not paid" in blocked.json()["detail"]


def test_generation_is_for_the_attorney_after_a_cleared_conflict(monkeypatch):
    monkeypatch.setattr(docgen, "model_client", lambda: Fake("x"))
    _, held = client_journey(conflict="flagged")
    _, jid = client_journey()
    att = login("attorney")
    assert c.post(f"/staff/journeys/{jid}/generations", headers=login("paralegal"), json={"code": "trust"}).status_code == 403
    assert c.post(f"/staff/journeys/{held}/generations", headers=att, json={"code": "trust"}).status_code == 409
    assert c.post(f"/staff/journeys/{jid}/generations", headers=att, json={"code": "poa"}).status_code == 422


def test_without_a_model_key_generation_says_how_to_set_it_up(monkeypatch):
    monkeypatch.delenv("REFLECTION_API_KEY", raising=False)
    monkeypatch.delenv("BEAM_API_KEY", raising=False)
    _, jid = client_journey()
    r = c.post(f"/staff/journeys/{jid}/generations", headers=login("attorney"), json={"code": "trust"})
    assert r.status_code == 503 and "REFLECTION_API_KEY" in r.json()["detail"]
