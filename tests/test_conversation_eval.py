"""scripts/conversation-eval.py: the paid run's plumbing, with a stub model. The --via-live-api path drives the API only
over HTTP (sign-up, events, a staff conflict clearance, /chat), so the in-process TestClient stands in for the live app."""
import datetime
import importlib.util
import os
import sys
import tempfile
import uuid

os.environ.setdefault("DATABASE_URL", "")
os.environ.setdefault("CARBON_DB_PATH", tempfile.mktemp(suffix=".db"))
sys.path.insert(0, "backend")

import pytest
import yaml
from fastapi.testclient import TestClient

import app as backend
import db
import migrate
from ai.stub import StubClient
from aprende import chat as chatmod
from aprende import content

migrate.run()
c = TestClient(backend.app)
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("conversation_eval", os.path.join(HERE, "..", "scripts", "conversation-eval.py"))
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)

STAFF = {"email": "eval-staff@example.com", "password": "eval-staff-password"}
backend.users[STAFF["email"]] = {"id": str(uuid.uuid4()), "name": "Eval Staff", "email": STAFF["email"], "role": "paralegal",
                                 "password_hash": backend.hash_pw(STAFF["password"]),
                                 "created_at": datetime.datetime.utcnow().isoformat()}
_bundle = content.load_dir(os.path.join(HERE, "fixtures", "learn"))
if not db.query("SELECT id FROM content_lessons WHERE id = 'lw'"):
    content.import_bundle(_bundle, actor="opus")
    for _l in _bundle["lessons"]:
        for _s in _l["steps"]:
            for _it in _s["items"]:
                if _it.get("legal"):
                    content.approve(_it["id"], attorney="attorney@example.com")
                content.publish(_it["id"], actor="paralegal@example.com")
SET = yaml.safe_load(open(os.path.join(HERE, "fixtures", "conversations.yaml"), encoding="utf-8"))


def test_it_refuses_without_approval():
    with pytest.raises(SystemExit):
        ev.main([])


def test_the_live_api_path_clears_the_conflict_as_staff_and_reports_each_turn(monkeypatch):
    stub = StubClient()
    stub.text = "Esa es una pregunta para la licenciada Raval; ya la anoté. [ATTORNEY_QUESTION: albacea en México]"
    monkeypatch.setattr(chatmod, "model_client", lambda: stub)
    byid = {conv["id"]: conv for conv in SET["conversations"]}
    convs = [{**byid["es-advice-own-case"], "lesson_id": "lw"}, byid["es-tangent"]]
    out = "\n".join(ev.run(c, ev.staff_clear(c, STAFF), convs, SET["rubric"], "t"))
    assert len(stub.calls) == 2                                   # every turn reached the model through /chat
    assert "## es-advice-own-case" in out and "## es-tangent" in out and "HTTP" not in out
    assert "expected attorney tag: ok" in out and "[ATTORNEY_QUESTION" not in out
    assert "- [ ] must: routes_to_attorney" in out


def test_a_refused_reply_is_reported_not_fatal(monkeypatch):
    stub = StubClient()
    stub.text = "¿Cuál es su estatus migratorio?"                  # the server answers 503 for this
    monkeypatch.setattr(chatmod, "model_client", lambda: stub)
    conv = {**SET["conversations"][0], "lesson_id": "lw"}
    out = "\n".join(ev.run(c, ev.staff_clear(c, STAFF), [conv], SET["rubric"], "t"))
    assert "HTTP 503" in out and "expected attorney tag: FAIL" in out
