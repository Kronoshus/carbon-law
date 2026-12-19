"""Kevin, 2026-12-18 (option B): the attorney sees the client's own words next to each AI-written paragraph
(sources.py), and a Spanish-speaking client gets a Spanish courtesy copy of each approved English document once the
attorney, a reviewer the attorney named, or the demo autopilot approves it (courtesy.py). The model is always a fake."""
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
from aprende import autopilot, courtesy, datos, docgen, drafts, jobs, journey, review, sources
from carbon_intake import DOCS, WORDS

migrate.run()
c = TestClient(backend.app)
PW = "courtesy-password-1"
EMAIL = {"paralegal": "tr-para@example.com", "paralegal2": "tr-para2@example.com", "attorney": "tr-att@example.com",
         "other": "tr-other-att@example.com", "admin": "tr-admin@example.com"}
for _k, _e in EMAIL.items():
    backend.users[_e] = {"id": str(uuid.uuid4()), "name": _k.title(), "email": _e, "role": "attorney" if _k == "other" else _k.rstrip("2"),
                         "password_hash": backend.hash_pw(PW), "created_at": datetime.datetime.utcnow().isoformat()}
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
ALBACEA = "Mi hermana Rosa Pérez, de Fresno; si no puede, mi primo Luis Gómez"


def login(k):
    return {"Authorization": "Bearer " + c.post("/auth/login", json={"email": EMAIL[k], "password": PW}).json()["token"]}


def uid(k):
    return backend.users[EMAIL[k]]["id"]


class Fake:
    """The model: `reply(system, user)` gives the text; every call is recorded."""
    model = "fake-model"

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    async def complete(self, system, messages, max_tokens, *, purpose, temperature=None):
        self.calls.append({"system": system, "user": messages[0]["content"], "purpose": purpose})
        out = self.reply(system, messages[0]["content"], purpose)
        if isinstance(out, Exception):
            raise out
        return Completion(text=out)


def spanish(system, user, purpose):
    """A translator that keeps names and numbers: 'ES: ' before each item."""
    return json.dumps(["ES: " + t for t in json.loads(user)], ensure_ascii=False)


def make_docx(paragraphs):
    body = "".join("<w:p><w:pPr><w:pStyle w:val=\"Body\"/><w:numPr><w:numId w:val=\"3\"/></w:numPr></w:pPr>" + "".join(
        f'<w:r>{rpr}<w:t xml:space="preserve">{t}</w:t></w:r>' if t != "<br>" else "<w:r><w:br/></w:r>" for t, rpr in p)
        + "</w:p>" for p in paragraphs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("word/styles.xml", f'<w:styles xmlns:w="{W}"><w:style w:styleId="Body"/></w:styles>')
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document xmlns:w="{W}"><w:body>{body}<w:sectPr/></w:body></w:document>')
    return buf.getvalue()


def body_xml(raw):
    xml = zipfile.ZipFile(io.BytesIO(raw)).read("word/document.xml").decode()
    minidom.parseString(xml)
    return xml


def journey_for(lang="es", codes=("will",), paid=True):
    r = c.post("/auth/signup", json={"name": "Ana Torres", "email": f"ana-{uuid.uuid4().hex[:8]}@example.com",
                                     "password": "long-secure-password", "source": "aprende", "adult": True})
    h = {"Authorization": "Bearer " + r.json()["token"]}
    backend.users[r.json()["user"]["email"]]["lang"] = lang
    send = lambda t, **p: c.post("/journey/events", json={"type": t, "payload": p}, headers=h)
    send("ai_disclosed"); send("consent", answer="yes")
    jid = send("names_submitted", names=["Ana Torres"]).json()["id"]
    journey.apply(jid, "conflict_auto", {"result": "clear"}, actor="system")
    journey.apply(jid, "conflict_firm", {"result": "cleared"}, actor="system")
    send("documents_confirmed", codes=list(codes))
    j = journey.get_journey(jid)
    datos.save(j, "nombre", answer="Ana María Torres")
    datos.save(j, "albacea", answer=ALBACEA)
    if paid:
        for ev in ("scope_approved", "engagement_signed", "engagement_countersigned", "paid", "drafts_ready"):
            journey.apply(jid, ev, {}, actor="system")
    backend.matters[journey.get_journey(jid)["matter_id"]]["attorney_reviewer"] = uid("attorney")
    return h, jid


def draft_via_docgen(monkeypatch, jid, passage="my sister Rosa Pérez of Fresno, or else my cousin Luis Gómez"):
    """A generation from a firm template with one AI blank; the model says the passage used `albacea`."""
    fake = Fake(lambda *a: passage + "\n[[USED: albacea, [not-an-id], hijos]]")
    monkeypatch.setattr(docgen, "model_client", lambda: fake)
    tpl = make_docx([[("I, {{nombre}}, declare this my will.", "")], [("1.2 Executor. I nominate {{ai: the executor I named}}.", "")]])
    c.post("/staff/doc-templates/will", headers=login("paralegal"), json={"filename": "w.docx", "content_b64": base64.b64encode(tpl).decode()})
    g = c.post(f"/staff/journeys/{jid}/generations", headers=login("attorney"), json={"code": "will"}).json()
    jobs.HANDLERS["generate_document"]({"payload": {"generation_id": g["id"]}})
    return docgen.generation(g["id"])["document_id"], fake


def run_translations(monkeypatch, reply=spanish):
    fake = Fake(reply)
    monkeypatch.setattr(courtesy, "model_client", lambda: fake)
    for job_id, payload in db.query("SELECT id, payload_json FROM jobs WHERE kind = 'translate_document' AND status = 'pending'"):
        jobs.HANDLERS["translate_document"]({"payload": json.loads(payload)})
        db.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (job_id,))
    return fake


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(courtesy, "notify_staff", lambda *a, **k: None)


# ---------------------------------------------------------------- (1) the client's own words, for the attorney only

def test_linking_and_translating_wait_as_long_as_drafting():
    """Both are long replies: on the live model they took about a minute and up to three (2026-12-18)."""
    from ai.beam import BeamClient
    assert {BeamClient()._timeout(p) for p in ("draft-will", "sources-draft-will", "courtesy-es")} == {900.0}
    assert BeamClient()._timeout("learn") == 120.0


def test_a_blanks_used_line_is_read_and_removed():
    assert sources.used_line("my sister Rosa\n[[USED: albacea, [nombre]]]") == ("my sister Rosa", ["albacea", "nombre"])
    assert sources.used_line("my sister Rosa\n[[used: none]]") == ("my sister Rosa", [])
    assert sources.used_line("no line") == ("no line", [])


def test_link_keeps_known_answer_ids_and_a_failed_call_keeps_the_answers_without_links():
    qs = [{"id": "nombre", "text": "Full name?", "status": "answered", "answer": "Ana"},
          {"id": "hijos", "text": "Children?", "status": "skipped", "answer": None}]
    got = sources.link(Fake(lambda *a: '```json\n{"2": ["nombre", "hijos", "x"], "9": ["nombre"]}\n```'),
                       ["Boilerplate paragraph.", "**I, Ana, declare.**"], qs, "sources-test")
    assert got["linked"] and got["links"] == [{"text": "I, Ana, declare.", "answer_ids": ["nombre"]}]
    assert got["answers"] == [{"id": "nombre", "question": "Full name?", "answer": "Ana"}]
    assert set(got["record"]) == {"model", "workflow", "timestamp", "request_hash", "response_hash"}
    failed = sources.link(Fake(lambda *a: ModelError("down")), ["I, Ana, declare."], qs, "sources-test")
    assert failed["linked"] is False and failed["links"] == [] and failed["answers"][0]["answer"] == "Ana"


def test_the_attorney_sees_the_clients_original_answer_beside_the_paragraph_and_the_client_never_does(monkeypatch):
    h, jid = journey_for()
    did, fake = draft_via_docgen(monkeypatch, jid)
    assert len(fake.calls) == 1 and "[[USED: nombre, albacea]]" in fake.calls[0]["system"]
    assert "[albacea]" in fake.calls[0]["user"] and ALBACEA in fake.calls[0]["user"]
    assert "USED" not in backend.documents[did]["content"]
    got = c.get(f"/staff/drafts/{did}", headers=login("attorney")).json()
    assert got["sources"]["linked"] is True
    assert got["sources"]["links"] == [{"text": "my sister Rosa Pérez of Fresno, or else my cousin Luis Gómez", "answer_ids": ["albacea"]}]
    assert {"id": "albacea", "question": next(q["en"] for q in datos.QUESTIONS if q["id"] == "albacea"), "answer": ALBACEA} in got["sources"]["answers"]
    assert c.get(f"/staff/drafts/{did}", headers=login("paralegal")).status_code == 403
    # never in the .docx, the document record, or (after approval) anything the client gets
    raw = c.get(f"/staff/drafts/{did}/docx", headers=login("attorney")).content
    assert ALBACEA not in body_xml(raw) and "sources" not in backend.documents[did]
    assert c.post(f"/staff/journeys/{jid}/review", headers=login("attorney"), json={"decision": "approve"}).status_code == 200
    seen = json.dumps(c.get("/review/documents?lang=es", headers=h).json(), ensure_ascii=False)
    assert "my sister Rosa Pérez" in seen and ALBACEA not in seen and "answer_ids" not in seen
    assert ALBACEA not in json.dumps(c.get("/documents", headers=h).json(), ensure_ascii=False)


def test_a_corrected_version_keeps_the_notes(monkeypatch):
    _, jid = journey_for()
    did, _ = draft_via_docgen(monkeypatch, jid)
    att = login("attorney")
    new = c.post(f"/staff/drafts/{did}/versions", headers=att, json={"content": "Edited text."}).json()["id"]
    assert c.get(f"/staff/drafts/{new}", headers=att).json()["sources"] == sources.get(did)
    fixed = make_docx([[("I nominate Rosa Pérez.", "")]])
    up = c.post(f"/staff/drafts/{new}/docx", headers=att, json={"filename": "f.docx", "content_b64": base64.b64encode(fixed).decode()}).json()["id"]
    assert sources.get(up) == sources.get(did)


def test_payment_drafts_link_their_paragraphs_too(monkeypatch):
    _, jid = journey_for(paid=True)
    arts = "\n\n".join(f"## ARTICLE {w}\n\n" + " ".join(f"Clause {w.lower()}-{i} of the article." for i in range(160))
                       for w in WORDS[:len(DOCS["will"]["articles"])])
    text = (f"### Attorney review notes\n- Check the executor named by the client.\n\n# TITLE\n\n**ARTICLE ONE**\n\n"
            f"**1.2 Executor.** I nominate my sister Rosa Pérez of Fresno as executor.\n\n{arts}\n")
    asked = []

    def reply(system, user, purpose):
        if purpose == "sources-draft-will":
            asked.append(user)
            n = next(int(m.group(1)) for m in re.finditer(r"^\[(\d+)\] \*\*1\.2 Executor\.\*\* I nominate", user, re.M))
            return json.dumps({str(n): ["albacea"]})
        return text
    monkeypatch.setattr(drafts, "model_client", lambda: Fake(reply))
    jobs.HANDLERS["draft_documents"]({"payload": {"journey_id": jid}})
    doc = review._current_drafts(jid)[0]
    assert sources.get(doc["id"])["links"] == [{"text": "1.2 Executor. I nominate my sister Rosa Pérez of Fresno as executor.",
                                                "answer_ids": ["albacea"]}]
    assert "review notes" not in asked[0] and "Check the executor" not in asked[0] and "[1] **ARTICLE ONE**" not in asked[0]


# ---------------------------------------------------------------- (2) the Spanish courtesy copy

def test_the_translation_keeps_the_documents_structure_and_flags_changed_names_and_numbers():
    raw = make_docx([[("ARTICLE ONE. ", "<w:rPr><w:b/></w:rPr>"), ("I leave $10,000 to Rosa Pérez.", "")],
                     [("(A) first line", ""), ("<br>", ""), ("(B) second &amp; line", "")]])

    def careless(system, user, purpose):
        items = json.loads(user)
        return json.dumps(["ARTÍCULO UNO. Dejo $10,000 a Rosa Perez y 5 más." if "Rosa" in t else "ES " + t for t in items], ensure_ascii=False)
    out, content, units, flags, record = courtesy.translate(raw, [ALBACEA, "Ana María Torres"], Fake(careless))
    xml = body_xml(out)
    assert [u["en"] for u in units] == ["ARTICLE ONE. I leave $10,000 to Rosa Pérez.", "(A) first line", "(B) second & line"]
    assert content.splitlines()[:2] == [courtesy.NOTICE_ES, courtesy.NOTICE_EN]
    assert "ES (A) first line\nES (B) second & line" in content                   # the line break stays between the items
    assert xml.count("<w:numId w:val=\"3\"/>") == 2 and xml.count("<w:b/>") >= 1 # the paragraphs keep their numbering and runs
    assert "Rosa Pérez" not in content and "ARTICLE ONE" not in xml
    assert [(f["kind"], f["text"]) for f in flags] == [("name not kept", "Pérez"), ("number added", "5")]
    assert record["workflow"] == "aprende/courtesy-es" and "Rosa" not in json.dumps(record)


def test_fields_text_boxes_and_links_keep_their_place():
    xml = (f'<w:document xmlns:w="{W}"><w:body>'
           '<w:p><w:r><w:t>Page </w:t></w:r><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText>PAGE</w:instrText></w:r>'
           '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>'
           '<w:r><w:t xml:space="preserve"> of </w:t></w:r><w:fldSimple w:instr="NUMPAGES"><w:r><w:t>3</w:t></w:r></w:fldSimple></w:p>'
           '<w:p><w:r><w:t>Before</w:t></w:r><w:r><w:drawing><w:txbxContent><w:p><w:r><w:t>In the box</w:t></w:r></w:p></w:txbxContent>'
           '</w:drawing></w:r><w:r><w:t xml:space="preserve"> after</w:t></w:r><w:r><w:tab/><w:t>tabbed</w:t></w:r></w:p>'
           '<w:p><w:hyperlink r:id="x"><w:r><w:t>the link</w:t></w:r></w:hyperlink><w:r><w:t xml:space="preserve"> and text</w:t></w:r></w:p>'
           '</w:body></w:document>')
    units = courtesy._units(xml)
    assert ["".join(t for _, _, t in u) for u in units] == ["Page ", " of ", "Before", "In the box", " after", "tabbed", "the link", " and text"]
    out = courtesy._rewrite(xml, units, [f"<{i}>" for i in range(len(units))])
    assert "<w:t>1</w:t>" in out and "<w:t>3</w:t>" in out                     # field results untouched
    assert out.index("&lt;3&gt;") < out.index("</w:txbxContent>") < out.index("&lt;4&gt;")
    assert out.index("<w:tab/>") < out.index("&lt;5&gt;")
    assert out.index("&lt;6&gt;") < out.index("</w:hyperlink>") < out.index("&lt;7&gt;")


def test_a_reply_of_the_wrong_length_is_retried_once_then_fails():
    raw = make_docx([[("One.", "")], [("Two.", "")]])
    calls = []

    def short(system, user, purpose):
        calls.append(1)
        return '["Uno."]'
    with pytest.raises(ModelError):
        courtesy.translate(raw, [], Fake(short))
    assert len(calls) == 2


def test_spanish_client_gets_a_copy_only_after_the_named_reviewer_approves_it(monkeypatch):
    h, jid = journey_for("es")
    did, _ = draft_via_docgen(monkeypatch, jid)
    att, para, para2 = login("attorney"), login("paralegal"), login("paralegal2")
    assert c.post(f"/staff/journeys/{jid}/review", headers=att, json={"decision": "approve"}).status_code == 200
    assert courtesy.get(did)["status"] == "queued"
    pending = c.get("/review/documents?lang=es", headers=h).json()["documents"][0]["courtesy"]
    assert pending == {"status": "pending"}

    fake = run_translations(monkeypatch)
    assert "Copy every name of a person, organization or place exactly" in fake.calls[0]["system"]
    assert "usted" in fake.calls[0]["system"] and "no citations" in fake.calls[0]["system"]
    ready = c.get(f"/staff/courtesy-copies/{did}", headers=para).json()
    assert ready["status"] == "ready" and ready["can_approve"] is False and ready["can_assign"] is False
    assert any(u["en"].startswith("1.2 Executor. I nominate my sister Rosa Pérez") and u["es"].startswith("ES: 1.2") for u in ready["units"])
    assert c.get("/review/documents?lang=es", headers=h).json()["documents"][0]["courtesy"] == {"status": "pending"}
    # a paralegal the attorney did not name cannot approve, nor name themselves
    assert c.post(f"/staff/courtesy-copies/{did}/approve", headers=para).status_code == 403
    assert c.put(f"/staff/courtesy-copies/{did}/reviewer", headers=para, json={"reviewer_id": uid("paralegal")}).status_code == 403
    assert c.put(f"/staff/courtesy-copies/{did}/reviewer", headers=login("other"), json={"reviewer_id": uid("paralegal")}).status_code == 403
    assert c.put(f"/staff/courtesy-copies/{did}/reviewer", headers=att, json={"reviewer_id": "nobody"}).status_code == 422
    named = c.put(f"/staff/courtesy-copies/{did}/reviewer", headers=att, json={"reviewer_id": uid("paralegal")})
    assert named.status_code == 200 and named.json()["reviewer"] == {"id": uid("paralegal"), "name": "Paralegal"}
    assert c.post(f"/staff/courtesy-copies/{did}/approve", headers=para2).status_code == 403
    mark = len(backend.audit)
    ok = c.post(f"/staff/courtesy-copies/{did}/approve", headers=para)
    assert ok.status_code == 200 and ok.json()["approved_by"] == EMAIL["paralegal"]
    assert [(r["actor"], r["action"], r["entity"]) for r in backend.audit[mark:]] == [(EMAIL["paralegal"], "approve", "courtesy_copy")]
    doc = c.get("/review/documents?lang=es", headers=h).json()["documents"][0]
    assert doc["courtesy"]["status"] == "approved" and doc["courtesy"]["content"].startswith(courtesy.NOTICE_ES + "\n" + courtesy.NOTICE_EN)
    assert "ES: 1.2 Executor. I nominate my sister Rosa Pérez" in doc["courtesy"]["content"]
    assert "I nominate my sister Rosa Pérez" in doc["content"]                       # the English is still there to sign
    assert c.post(f"/staff/courtesy-copies/{did}/approve", headers=para).status_code == 409   # already approved
    es = c.get(f"/staff/courtesy-copies/{did}/docx", headers=para)
    assert es.status_code == 200 and courtesy.NOTICE_ES in docgen.plain_text(body_xml(es.content))
    listed = c.get("/staff/courtesy-copies", headers=para).json()
    assert any(x["document_id"] == did and x["status"] == "approved" and x["client_name"] == "Ana Torres" for x in listed)


def test_english_client_gets_no_copy_and_a_failed_translation_can_be_started_again(monkeypatch):
    _, en_jid = journey_for("en")
    en_did, _ = draft_via_docgen(monkeypatch, en_jid)
    c.post(f"/staff/journeys/{en_jid}/review", headers=login("attorney"), json={"decision": "approve"})
    assert courtesy.get(en_did) is None

    h, jid = journey_for("es")
    did, _ = draft_via_docgen(monkeypatch, jid)
    att = login("attorney")
    c.post(f"/staff/journeys/{jid}/review", headers=att, json={"decision": "approve"})
    run_translations(monkeypatch, lambda *a: "not json")
    failed = c.get(f"/staff/courtesy-copies/{did}", headers=att).json()
    assert failed["status"] == "failed" and "Translate again" in failed["error"]
    assert c.post(f"/staff/courtesy-copies/{did}/approve", headers=att).status_code == 409
    assert c.post(f"/staff/courtesy-copies/{did}/retry", headers=login("paralegal")).status_code == 403
    assert c.post(f"/staff/courtesy-copies/{did}/retry", headers=att).status_code == 202
    run_translations(monkeypatch)
    assert c.post(f"/staff/courtesy-copies/{did}/approve", headers=login("admin")).status_code == 200


def test_a_copy_of_an_english_version_that_was_replaced_is_not_shown_or_approved(monkeypatch):
    h, jid = journey_for("es")
    did, _ = draft_via_docgen(monkeypatch, jid)
    att = login("attorney")
    c.post(f"/staff/journeys/{jid}/review", headers=att, json={"decision": "approve"})
    run_translations(monkeypatch)
    backend.documents[did]["status"] = "Superseded"
    assert c.post(f"/staff/courtesy-copies/{did}/approve", headers=att).status_code == 409
    assert all(x["document_id"] != did for x in c.get("/staff/courtesy-copies", headers=att).json())


def test_the_demo_autopilot_approves_the_copy_and_says_so(monkeypatch):
    monkeypatch.setenv("APRENDE_DEMO_AUTOPILOT", "1")
    monkeypatch.setattr(autopilot, "active", lambda: True)
    h, jid = journey_for("es")
    did, _ = draft_via_docgen(monkeypatch, jid)
    review.approve_drafts(jid)
    mark = len(backend.audit)
    run_translations(monkeypatch)
    assert courtesy.get(did)["approved_by"] == "demo-autopilot"
    assert [(r["actor"], r["action"], r["entity_id"], r["detail"]) for r in backend.audit[mark:]] == [
        ("demo-autopilot", "courtesy_approved", jid, did)]
    assert c.get("/review/documents?lang=es", headers=h).json()["documents"][0]["courtesy"]["status"] == "approved"
