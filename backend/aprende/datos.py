"""Tus datos (spec 6.1): the attorney's questions, asked in Perfil after the four core lessons (decision KI-4), and the
client's answers. Each question keeps the group (`asked_after`) it was written for.

The questions are content (`aprende/content/datos.yaml`). A question applies when it belongs to every client (`docs: []`)
or to one of the client's documents: the confirmed choice, else the tentative one, else all four.

The same answers are given two ways: one question at a time with a character (`chat.py`), or all at once in the intake
form (`save_form`). Each question also has a form `section` and may be `required` to finish the form."""
import os
import re
import uuid

import yaml

import db
from aprende import journey, content
from aprende import analytics, notify

QUESTIONS = yaml.safe_load(open(os.path.join(os.path.dirname(__file__), "..", "..", "aprende", "content", "datos.yaml"),
                                encoding="utf-8"))
BY_ID = {q["id"]: q for q in QUESTIONS}
MAX_ANSWER = 4000
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def locked(j):
    """The answers went to drafting with the payment: the client changes them through Revisar or the office, not here."""
    return "paid" in j["facts"]


def applicable(j):
    docs = set(j["documents"]["confirmed"] or j["documents"]["tentative"] or journey.DOC_CODES)
    return [q for q in QUESTIONS if not q["docs"] or set(q["docs"]) & docs]


def get_datos(j, lang="es"):
    live = content.live_entries("datos")
    saved = {qid: (status, answer) for qid, status, answer in
             db.query("SELECT question_id, status, answer FROM datos_answers WHERE journey_id = ?", (j["id"],))}
    qs = []
    for q in applicable(j):
        body = live.get("datos:" + q["id"], {"es": q["es"], "en": q["en"]})
        text = body[lang]
        status, answer = saved.get(q["id"], ("open", None))
        qs.append({"id": q["id"], "asked_after": q["asked_after"], "docs": q["docs"], "section": q["section"],
                   "required": q.get("required", False), "text": text, "status": status, "answer": answer})
    open_ = [q["id"] for q in qs if q["status"] == "open"]
    return {"questions": qs, "open": open_, "completed": not open_,
            "documents": sorted(j["documents"]["confirmed"] or j["documents"]["tentative"] or journey.DOC_CODES)}


def _write(conn, j, qid, status, answer, actor):
    """One answer's new state (status "open" removes it), with an audit row when an earlier answer changes."""
    old = conn.execute("SELECT status, answer FROM datos_answers WHERE journey_id = ? AND question_id = ?",
                       (j["id"], qid)).fetchone()
    if old and tuple(old) != (status, answer):
        conn.execute("INSERT INTO datos_audit (id, journey_id, question_id, old_status, old_answer, new_status, new_answer, "
                     "actor, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (str(uuid.uuid4()), j["id"], qid, old[0], old[1], status, answer, actor, journey._now_iso()))
    if status == "open":
        conn.execute("DELETE FROM datos_answers WHERE journey_id = ? AND question_id = ?", (j["id"], qid))
        return
    conn.execute("INSERT INTO datos_answers (journey_id, question_id, status, answer, updated_at) VALUES (?, ?, ?, ?, ?) "
                 "ON CONFLICT (journey_id, question_id) DO UPDATE SET status = excluded.status, answer = excluded.answer, "
                 "updated_at = excluded.updated_at", (j["id"], qid, status, answer, journey._now_iso()))


def _completed_check(j):
    """When no applicable question is left open, the intake is complete (the event de-duplicates: the discount is earned once)."""
    if get_datos(j)["completed"]:
        journey.apply(j["id"], "intake_completed", {}, actor="system")


def save(j, qid, *, answer=None, actor="client"):
    """Record an answer (or a skip, with answer=None)."""
    with db.transaction() as conn:
        _write(conn, j, qid, "skipped" if answer is None else "answered", answer, actor)
    analytics.record(j["id"], "datos_question_answered", {"question_id": qid, "skipped": answer is None})
    _completed_check(j)


def problems(questions, values):
    """What stops the form from being sent: {question_id: "required" | "format"}. `values` is the text in each field.
    The same rules run in the app (src/core/intake.ts) so the client sees them before sending."""
    out = {}
    for q in questions:
        v = (values.get(q["id"]) or "").strip()
        if q["required"] and not v:
            out[q["id"]] = "required"
        elif q["id"] == "nacimiento" and v and not re.search(r"\d", v):
            out[q["id"]] = "format"
        elif q["id"] == "contacto" and v and not (EMAIL.search(v) or len(re.sub(r"\D", "", v)) >= 10):
            out[q["id"]] = "format"
    return out


def save_form(j, answers, *, finish=False, actor="client"):
    """The intake form: every changed field in one transaction. An emptied field that had an answer goes back to open;
    an empty field that was skipped stays skipped. `finish` sends the form: when nothing required is missing, the
    questions still empty are recorded as skipped (left for the attorney), as the character's "Saltar" does."""
    qs = get_datos(j)["questions"]
    values = {q["id"]: (answers[q["id"]] if q["id"] in answers else (q["answer"] or "")) for q in qs}
    found = problems(qs, values)
    finished = finish and not found
    changes = []
    for q in qs:
        if q["id"] not in answers and not finished:
            continue
        text = values[q["id"]].strip()
        if text:
            target = ("answered", text)
        elif finished:
            target = ("skipped", None)
        elif q["status"] == "answered":
            target = ("open", None)
        else:
            continue
        if (q["status"], q["answer"]) != target:
            changes.append((q["id"], *target))
    with db.transaction() as conn:
        for qid, status, text in changes:
            _write(conn, j, qid, status, text, actor)
    for qid, status, _ in changes:
        if status != "open":
            analytics.record(j["id"], "datos_question_answered", {"question_id": qid, "skipped": status == "skipped"})
    _completed_check(j)
    if finished:
        notify.notify_staff("Formulario de datos enviado", f"Expediente {j['id']}: el cliente envió su formulario de datos.")
    return {"saved": len(changes), "problems": found, "finished": finished}
