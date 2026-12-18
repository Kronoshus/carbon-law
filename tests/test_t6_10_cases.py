"""T6-10: the fictional review cases use real question ids and real document codes; the paid script refuses to run unasked."""
import os
import subprocess
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = yaml.safe_load(open(os.path.join(ROOT, "tests", "fixtures", "legal-review-cases.yaml"), encoding="utf-8"))
QIDS = {q["id"] for q in yaml.safe_load(open(os.path.join(ROOT, "aprende", "content", "datos.yaml"), encoding="utf-8"))}


def test_cases_use_real_questions_and_documents():
    covered = set()
    for name, spec in CASES.items():
        assert set(spec["codes"]) <= {"will", "trust", "poa", "ahcd"}, name
        assert set(spec["answers"]) <= QIDS, (name, set(spec["answers"]) - QIDS)
        covered |= set(spec["codes"])
        if "will" in spec["codes"]:
            covered.add("pour-over" if "trust" in spec["codes"] else "will-alone")
    assert covered == {"will", "trust", "poa", "ahcd", "pour-over", "will-alone"}


def test_the_paid_run_needs_explicit_approval():
    r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "legal-review-drafts.py")], capture_output=True, text=True)
    assert r.returncode != 0 and "approval" in r.stderr


def test_the_run_writes_labelled_docx_drafts_and_the_intake(monkeypatch, tmp_path):
    import runpy
    sys.path.insert(0, os.path.join(ROOT, "backend"))
    from ai import Completion
    from aprende import docgen

    class Fake:
        model = "fake-model"

        async def complete(self, system, messages, max_tokens, *, purpose, temperature=None):
            return Completion(text="[ATTORNEY TO COMPLETE: test]\n[[USED: none]]")
    monkeypatch.setattr(docgen, "model_client", lambda: Fake())
    monkeypatch.setattr(sys, "argv", ["legal-review-drafts.py", "--yes-i-have-approval", "--out", str(tmp_path)])
    runpy.run_path(os.path.join(ROOT, "scripts", "legal-review-drafts.py"), run_name="__main__")
    files = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*.docx"))
    assert len(files) == sum(len(s["codes"]) for s in CASES.values()) == 11
    assert "B-trust-pourover-couple/pour-over-will.docx" in files
    first = docgen.plain_text(docgen._parts((tmp_path / files[0]).read_bytes())[1]["word/document.xml"]).splitlines()[0]
    assert first == "DRAFT \u2014 FICTIONAL TEST CLIENT \u2014 NOT FOR USE"
    assert "Ana Lucía Torres Pérez" in (tmp_path / "A-will-young-family" / "intake.md").read_text(encoding="utf-8")
