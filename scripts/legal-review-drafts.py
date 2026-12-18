#!/usr/bin/env python
"""T6-10 legal output review: real drafts for fictional clients, through the code the app runs when staff generate a
document (docgen.py: the firm's .docx template, else the built-in starter, with Beam filling the {{ai: ...}} blanks).

COSTS MONEY (Beam). Run only with Kevin's approval (decision PR):
    python scripts/legal-review-drafts.py --yes-i-have-approval [--out DIR]
For each fictional client, DIR/<case>/ gets every generated .docx (labelled as a fictional test client), its flags, and
the client's intake answers (intake.md). Default DIR: reports/legal-review."""
import argparse
import base64
import io
import json
import os
import sys
import tempfile
import zipfile

ap = argparse.ArgumentParser()
ap.add_argument("--yes-i-have-approval", action="store_true")
ap.add_argument("--out", default=None)
args = ap.parse_args()
if not args.yes_i_have_approval:
    sys.exit("This calls the paid model. Re-run with --yes-i-have-approval once Kevin has approved the cost.")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "backend"), ROOT]
os.environ["CARBON_DB_PATH"] = tempfile.mktemp(suffix=".db")
os.environ["DATABASE_URL"] = ""
import yaml
from fastapi.testclient import TestClient

import app as backend
import db
import migrate
from aprende import datos, docgen, journey

LABEL = "DRAFT \u2014 FICTIONAL TEST CLIENT \u2014 NOT FOR USE"
migrate.run()
CASES = yaml.safe_load(open(os.path.join(ROOT, "tests", "fixtures", "legal-review-cases.yaml"), encoding="utf-8"))
OUT = args.out or os.path.join(ROOT, "reports", "legal-review")
c = TestClient(backend.app)


def client_journey(case, codes, answers):
    """A fictional client as the app makes one: signed up, conflict cleared, documents confirmed, Tus datos answered."""
    r = c.post("/auth/signup", json={"name": answers["nombre"], "email": f"{case.lower()}@example.com",
                                     "password": "legal-review-password", "source": "aprende", "adult": True})
    h = {"Authorization": "Bearer " + r.json()["token"]}
    send = lambda t, **p: c.post("/journey/events", json={"type": t, "payload": p}, headers=h)
    send("ai_disclosed"); send("consent", answer="yes")
    jid = send("names_submitted", names=[answers["nombre"]]).json()["id"]
    journey.apply(jid, "conflict_auto", {"result": "clear"}, actor="system")
    journey.apply(jid, "conflict_firm", {"result": "cleared"}, actor="system")
    send("documents_confirmed", codes=codes)
    j = journey.get_journey(jid)
    for qid, answer in answers.items():
        datos.save(j, qid, answer=answer)
    return jid


def labelled(raw):
    """The .docx with the fictional-client label as its first line (the app's own banner and notice follow)."""
    z, parts = docgen._parts(raw)
    xml = parts["word/document.xml"]
    at = xml.index("<w:body>") + len("<w:body>")
    parts["word/document.xml"] = xml[:at] + docgen._paragraph(LABEL, "C00000", True) + xml[at:]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for item in z.infolist():
            out.writestr(item, parts[item.filename].encode("utf-8") if item.filename in parts else z.read(item.filename))
    return buf.getvalue()


for case, spec in CASES.items():
    codes, answers = spec["codes"], spec["answers"]
    jid = client_journey(case, codes, answers)
    out = os.path.join(OUT, case)
    os.makedirs(out, exist_ok=True)
    qs = datos.get_datos(journey.get_journey(jid), "en")["questions"]
    intake = [f"# {LABEL}\n\nIntake answers (Tus datos) for {case}. Documents: {', '.join(codes)}.\n"]
    intake += [f"**{q['text']}** (`{q['id']}`)\n\n{q['answer'] if q['status'] == 'answered' else '(no answer)'}\n" for q in qs]
    open(os.path.join(out, "intake.md"), "w", encoding="utf-8").write("\n".join(intake))
    for code in codes:
        g = docgen.request(jid, code, "legal-review-script")
        docgen.handle({"payload": {"generation_id": g["id"]}})
        g = docgen.generation(g["id"])
        stem = docgen.KINDS[g["kind"]].lower().replace(" ", "-")
        if g["status"] != "done":
            open(os.path.join(out, f"{stem}.FAILED.txt"), "w", encoding="utf-8").write(g["error"] or "failed")
            print(case, g["kind"], "FAILED:", g["error"])
            continue
        doc = backend.documents[g["document_id"]]
        open(os.path.join(out, f"{stem}.docx"), "wb").write(labelled(base64.b64decode(doc["docx_b64"])))
        json.dump(g["flags"], open(os.path.join(out, f"{stem}.flags.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(case, g["kind"], "ok,", len(g["flags"]), "flag(s)")

calls, prompt, completion = db.query("SELECT COUNT(*), COALESCE(SUM(prompt_tokens), 0), COALESCE(SUM(completion_tokens), 0) FROM ai_calls")[0]
print(f"Beam calls: {calls}; tokens: {prompt} prompt + {completion} completion = {prompt + completion}")
