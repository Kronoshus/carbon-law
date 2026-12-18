"""The host's own words for the guide (card and daily push): model-written from the step only, with the fixed wording as
the fallback, and the guide's limits unchanged. Fake models only."""
import datetime
import os
import sys
import tempfile
import uuid

os.environ.setdefault("DATABASE_URL", "")
os.environ.setdefault("CARBON_DB_PATH", tempfile.mktemp(suffix=".db"))
sys.path.insert(0, "backend")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app as backend  # noqa: E402
import migrate  # noqa: E402
from ai import Completion, ModelError  # noqa: E402
from aprende import guide, nudge_ai  # noqa: E402

migrate.run()
c = TestClient(backend.app)


class Fake:
    model = "fake"

    def __init__(self, text=None):
        self.text, self.calls = text, []

    async def complete(self, system, messages, max_tokens, *, purpose, temperature=None):
        self.calls.append({"system": system, "purpose": purpose})
        if self.text is None:
            raise ModelError("down")
        return Completion(text=self.text)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    nudge_ai._cache.clear()
    monkeypatch.delenv("APRENDE_AI_NUDGES", raising=False)


def client(theme="sol"):
    body = {"name": "Persona Inventada", "email": f"n-{uuid.uuid4().hex[:8]}@example.com", "password": "long-secure-password",
            "source": "aprende", "adult": True}
    r = c.post("/auth/signup", json=body)
    backend.users[body["email"]]["theme"] = theme
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_the_card_says_the_hosts_line_and_the_prompt_carries_no_client_data(monkeypatch):
    fake = Fake("  «Girasol aquí: su nota de un minuto le espera. ¡Sigamos!»  ")
    monkeypatch.setattr(nudge_ai, "model_client", lambda: fake)
    h = client("sol")
    got = c.get("/journey/guide?lang=es", headers=h).json()
    assert got["step"] == "disclosure" and got["say"] == "Girasol aquí: su nota de un minuto le espera. ¡Sigamos!"
    system = fake.calls[0]["system"]
    assert "Girasol" in system and "Persona Inventada" not in system and "Mexican Spanish" in system
    assert fake.calls[0]["purpose"] == "aprende_nudge"
    c.get("/journey/guide?lang=es", headers=h)
    assert len(fake.calls) == 1                                       # once per step, day and language
    c.get("/journey/guide?lang=en&theme=codice", headers=h)
    assert len(fake.calls) == 2 and "Doña Tortuga" in fake.calls[1]["system"] and "English" in fake.calls[1]["system"]


@pytest.mark.parametrize("reply", [None, "¿Ya pensó en su testamento?", "x" * 200, "Hola [ATTORNEY_QUESTION: algo]",
                                   "Pregunte por una anualidad hoy.",
                                   "Tu acuerdo con la oficina está listo para que lo leas y firmes."])
def test_any_failure_or_rule_break_falls_back_to_the_fixed_text(monkeypatch, reply):
    monkeypatch.setattr(nudge_ai, "model_client", lambda: Fake(reply))
    got = c.get("/journey/guide?lang=es", headers=client()).json()
    assert got["say"] is None


def test_off_switch_and_steps_without_a_line(monkeypatch):
    fake = Fake("Su paso le espera.")
    monkeypatch.setattr(nudge_ai, "model_client", lambda: fake)
    monkeypatch.setenv("APRENDE_AI_NUDGES", "0")
    assert c.get("/journey/guide", headers=client()).json()["say"] is None
    monkeypatch.delenv("APRENDE_AI_NUDGES")
    assert nudge_ai.line("j", {"step": "wait", "route": "/plan", "lesson": None}, 3, None, "es") is None
    assert fake.calls == []


def test_the_push_uses_the_line_per_language_else_the_fixed_wording():
    s = {"step": "pay", "route": "/pago", "lesson": None, "plan_date": None}
    out = guide.push_text(s, False, {"es": "Su pago le espera.", "en": None})
    assert out["es"]["body"] == "Su pago le espera." and out["en"]["body"] == guide.TEXT["pay"]["en"]
    assert guide.push_text(s, True)["es"]["body"] == guide.BEHIND["es"] + guide.TEXT["pay"]["es"]
