"""The intake form (decision log, "Intake form"): one page over the same "Tus datos" answers the characters collect."""
import datetime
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
from aprende import chat as chatmod
from aprende import datos, journey

migrate.run()
c = TestClient(backend.app)

HERE = os.path.dirname(os.path.abspath(__file__))
QUESTIONS = yaml.safe_load(open(os.path.join(HERE, "..", "aprende", "content", "datos.yaml"), encoding="utf-8"))
SECTIONS = {"cliente", "familia", "bienes", "herederos", "fiduciarios", "salud", "contacto"}
REQUIRED = {"nombre", "nacimiento", "domicilio", "estado_civil", "hijos", "contacto"}
STAFF_EMAIL = "intake-form-staff@example.com"
backend.users[STAFF_EMAIL] = {"id": str(uuid.uuid4()), "name": "Form Staff", "email": STAFF_EMAIL, "role": "paralegal",
                              "password_hash": backend.hash_pw("form-staff-password"),
                              "created_at": datetime.datetime.utcnow().isoformat()}
BASICS = {"nombre": "Ana María Torres", "nacimiento": "5 de mayo de 1960", "domicilio": "Fresno, condado de Fresno, California",
          "estado_civil": "Viuda", "hijos": "Sofía (30) y Luis (27)", "contacto": "559-555-0134"}   # fictional


def client():
    body = {"name": "Ana Torres", "email": f"ana-{uuid.uuid4().hex[:8]}@example.com", "password": "long-secure-password",
            "source": "aprende", "adult": True}
    r = c.post("/auth/signup", json=body)
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def send(h, type_, **payload):
    return c.post("/journey/events", json={"type": type_, "payload": payload}, headers=h)


def cleared(h, docs=("will",)):
    send(h, "ai_disclosed")
    send(h, "consent", answer="yes")
    jid = send(h, "names_submitted", names=["Ana Torres"]).json()["id"]
    journey.apply(jid, "conflict_auto", {"result": "clear"}, actor="system")
    if docs:
        send(h, "documents_tentative", codes=list(docs))
    return jid


def form(h, answers, finish=False):
    return c.put("/datos", json={"answers": answers, "finish": finish}, headers=h)


def by_id(h, lang="es"):
    r = c.get(f"/datos?lang={lang}", headers=h)
    assert r.status_code == 200, r.text
    return {q["id"]: q for q in r.json()["questions"]}


@pytest.fixture
def alerts(monkeypatch):
    sent = []
    monkeypatch.setattr(datos.notify, "notify_staff", lambda title, message: sent.append((title, message)))
    return sent


def test_every_question_has_a_form_section_and_the_basics_are_required():
    assert {q["section"] for q in QUESTIONS} == SECTIONS
    assert {q["id"] for q in QUESTIONS if q.get("required")} == REQUIRED
    assert all(not q["docs"] for q in QUESTIONS if q["id"] in REQUIRED)          # required for every client's documents


def test_the_form_waits_for_consent_and_the_conflict_check():
    h = client()
    send(h, "ai_disclosed"); send(h, "consent", answer="yes")
    assert form(h, {"nombre": "Ana"}).status_code == 409
    no = client()
    send(no, "ai_disclosed"); send(no, "consent", answer="no")                   # learning-only mode: never details
    r = form(no, {"nombre": "Ana"})
    assert r.status_code == 409 and r.json()["missing"] == ["may_collect_details"]


def test_the_form_and_the_character_share_one_set_of_answers():
    h = client()
    jid = cleared(h)
    r = form(h, {"nombre": "Ana Torres", "domicilio": "Fresno"}).json()
    assert r["saved"] == 2 and r["finished"] is False
    c.put("/datos/nombre", json={"answer": "Ana María Torres"}, headers=h)                     # the character's route
    qs = by_id(h)
    assert qs["nombre"]["answer"] == "Ana María Torres" and qs["domicilio"]["answer"] == "Fresno"
    assert qs["nombre"]["section"] == "cliente" and qs["nombre"]["required"] is True
    assert qs["legados"]["section"] == "herederos" and qs["legados"]["required"] is False
    assert chatmod._current(journey.get_journey(jid), "will")["id"] == "nacimiento"    # the character skips what the form answered
    assert form(h, {"domicilio": "Fresno"}).json()["saved"] == 0                       # an unchanged field writes nothing


def test_only_the_clients_documents_questions_are_accepted():
    h = client()
    cleared(h, docs=("will",))
    data = c.get("/datos", headers=h).json()
    assert data["documents"] == ["will"] and "poder_agente" not in by_id(h)
    r = form(h, {"poder_agente": "Sofía"})
    assert r.status_code == 422 and r.json()["detail"]["ids"] == ["poder_agente"]
    assert form(h, {"nombre": "x" * 4001}).status_code == 422


def test_saving_part_way_keeps_what_is_there_and_finishing_needs_the_basics(alerts):
    h = client()
    jid = cleared(h)
    r = form(h, {"nombre": "Ana Torres", "nacimiento": "mayo", "contacto": "llámeme"}, finish=True).json()
    assert r["finished"] is False
    assert r["problems"] == {"nacimiento": "format", "contacto": "format", "domicilio": "required", "estado_civil": "required",
                             "hijos": "required"}
    assert by_id(h)["nombre"]["answer"] == "Ana Torres"                       # saved even though the form was not sent
    assert "intake_completed" not in journey.get_journey(jid)["facts"] and alerts == []

    r = form(h, {**BASICS, "legados": "El reloj de mi padre para Luis"}, finish=True).json()
    assert r == {"saved": r["saved"], "problems": {}, "finished": True}
    qs = by_id(h)
    assert qs["legados"]["status"] == "answered"
    assert qs["albacea"]["status"] == "skipped" and qs["albacea"]["answer"] is None      # empty: left for the attorney
    assert "intake_completed" in journey.get_journey(jid)["facts"]
    assert len(alerts) == 1 and jid in alerts[0][1] and "Ana" not in alerts[0][1]        # no client details in the alert


def test_an_email_or_ten_digit_phone_is_a_contact():
    qs = [{"id": "contacto", "required": True}]
    assert datos.problems(qs, {"contacto": "ana@example.com"}) == {}
    assert datos.problems(qs, {"contacto": "(559) 555-0134"}) == {}
    assert datos.problems(qs, {"contacto": "555-0134"}) == {"contacto": "format"}
    assert datos.problems(qs, {"contacto": "  "}) == {"contacto": "required"}


def test_emptying_an_answer_reopens_it_with_an_audit_row():
    h = client()
    jid = cleared(h)
    form(h, {"legados": "El reloj"})
    form(h, {"legados": "  "})
    assert by_id(h)["legados"]["status"] == "open"
    rows = db.query("SELECT old_answer, new_status FROM datos_audit WHERE journey_id = ? AND question_id = 'legados'", (jid,))
    assert [tuple(r) for r in rows] == [("El reloj", "open")]
    c.put("/datos/tutor", json={"skipped": True}, headers=h)
    form(h, {"tutor": ""})                                                      # an empty field over a skip stays a skip
    assert by_id(h)["tutor"]["status"] == "skipped"


def test_after_payment_the_answers_are_read_only_everywhere():
    h = client()
    jid = cleared(h)
    form(h, {"nombre": "Ana Torres"})
    journey.apply(jid, "paid", {}, actor="system")
    assert c.get("/datos", headers=h).json()["locked"] is True
    assert form(h, {"nombre": "Otra"}).json() == {"error": "locked"}
    assert c.put("/datos/nombre", json={"answer": "Otra"}, headers=h).status_code == 409
    assert chatmod._current(journey.get_journey(jid), "will") is None          # the character stops asking too
    assert by_id(h)["nombre"]["answer"] == "Ana Torres"


def test_staff_see_the_answers_by_section():
    h = client()
    jid = cleared(h)
    form(h, {"nombre": "Ana Torres", "casa_titulo": "A nombre mío y de mi esposo, que ya falleció"})
    token = c.post("/auth/login", json={"email": STAFF_EMAIL, "password": "form-staff-password"}).json()["token"]
    d = c.get(f"/staff/journeys/{jid}", headers={"Authorization": "Bearer " + token}).json()
    intake = {q["id"]: q for q in d["intake"]}
    assert intake["casa_titulo"]["section"] == "bienes" and intake["casa_titulo"]["answer"].startswith("A nombre mío")
    assert intake["nombre"]["text"] == next(q["en"] for q in QUESTIONS if q["id"] == "nombre")   # staff read English
    assert d["datos"]["done"] == 2
