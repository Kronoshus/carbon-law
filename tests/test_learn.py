"""T4-03 acceptance tests, written by Opus before the code (ticket ★). Contract (see the ticket and this file):

GET  /learn/map                     -> {"units": [{"id": unit, "lessons": [{"id", "day", "title", "character", "status"}]}]}
                                       status: locked | available | done; only lessons with published items are listed
GET  /learn/lessons/{id}?lang=es    -> {"id", "title", "character", "sensitive", "steps": [{"id", "title", "items": [Item]}]}
     Item never contains the answer. choice/scenario/listen: options in authored order. truefalse: statement.
     match: {"left": [{"key", "text"}], "right": [{"key", "text"}] (shuffled)}; order: {"steps": [{"key", "text"}] (shuffled)}.
     key = the authored position as a string ("0", "1", ...).
POST /learn/attempts {"item_id", "answer"} -> {"correct", "answer" (the right option; null for match/order), "explain", "source": {"kind","cite","url"} | null}
     answer: choice/scenario/listen int; truefalse bool; match {left_key: right_key}; order [keys in order]; explain items: no attempts (422)
POST /learn/items/{id}/seen         -> {"seen": true}; explain items only (questions: 422). Lessons are mandatory.
POST /learn/items/{id}/skip         -> {"skipped": true, "petals"}; questions only (explain: 422). Quizzes are optional.
POST /learn/lessons/{id}/skip-quizzes -> {"skipped": n, "petals"}; skips every question not answered right yet.
     Petals: every question earns +10 once, answered right, wrong or skipped; none while redoing a completed lesson.
POST /learn/lessons/{id}/complete   -> {"completed": bool, "score": float, "unseen": int, "unanswered": int, "skipped": int};
     completes when every explanation was seen and every gradable item answered (right or wrong) or skipped; a completed
     lesson stays completed and may be redone; emits `lesson_completed:<unit>` once for will/trust/ahcd/poa.
Unlocking: the core lesson of day N is available as soon as the day N-1 lesson is completed, with no daily limit (the
firm, Kevin 2026-12-18); day 1 is available at once; bonus lessons once the day-1 lesson is done; the final lesson
(day 14) when the journey gate may_take_final_lesson is open. Time comes from `aprende.learn.now()` (tests patch it).
"""
import datetime
import os
import sys
import tempfile
import uuid
from zoneinfo import ZoneInfo

os.environ.setdefault("DATABASE_URL", "")
os.environ.setdefault("CARBON_DB_PATH", tempfile.mktemp(suffix=".db"))
sys.path.insert(0, "backend")

import pytest
from fastapi.testclient import TestClient

import app as backend
import db
from aprende import content, journey, learn

HERE = os.path.dirname(os.path.abspath(__file__))
c = TestClient(backend.app)
LA = ZoneInfo("America/Los_Angeles")


def publish_fixture():
    b = content.load_dir(os.path.join(HERE, "fixtures", "learn"))
    content.import_bundle(b, actor="opus")
    for lesson in b["lessons"]:
        for step in lesson["steps"]:
            for it in step["items"]:
                if it.get("legal"):
                    content.approve(it["id"], attorney="attorney@example.com")
                content.publish(it["id"], actor="paralegal@example.com")


publish_fixture()


@pytest.fixture
def clock(monkeypatch):
    t = {"now": datetime.datetime(2026, 12, 2, 10, 0, tzinfo=LA)}       # a Wednesday morning in Los Angeles
    monkeypatch.setattr(learn, "now", lambda: t["now"])
    return t


def client():
    r = c.post("/auth/signup", json={"name": "Ana Torres", "email": f"ana-{uuid.uuid4().hex[:8]}@example.com",
                                     "password": "long-secure-password", "source": "aprende", "adult": True})
    return {"Authorization": "Bearer " + r.json()["token"]}


def lessons_of(h):
    m = c.get("/learn/map", headers=h)
    assert m.status_code == 200, m.text
    return {l["id"]: l for u in m.json()["units"] for l in u["lessons"]}


def see(h, item_id):
    return c.post(f"/learn/items/{item_id}/seen", headers=h)


def skip(h, item_id):
    return c.post(f"/learn/items/{item_id}/skip", headers=h)


def answer_all(h, lid, right=True, see_all=True):
    lesson = c.get(f"/learn/lessons/{lid}?lang=es", headers=h).json()
    for step in lesson["steps"]:
        for it in step["items"]:
            if it["kind"] == "explain":
                if see_all:
                    assert see(h, it["id"]).status_code == 200
                continue
            a = {"choice": 2 if right else 0, "truefalse": False if right else True,
                 "match": {l["key"]: l["key"] for l in it.get("left", [])} if right else {l["key"]: "0" for l in it.get("left", [])},
                 "order": ["0", "1", "2"] if right else ["2", "1", "0"]}[it["kind"]]
            r = c.post("/learn/attempts", json={"item_id": it["id"], "answer": a}, headers=h)
            assert r.status_code == 200, r.text
    return c.post(f"/learn/lessons/{lid}/complete", headers=h)


def test_map_lists_published_lessons_and_day_one_is_open(clock):
    ls = lessons_of(client())
    assert {"lw", "lt", "la", "lp", "lf", "lb"} <= set(ls)
    assert ls["lw"]["status"] == "available"
    assert ls["lt"]["status"] == "locked" and ls["lb"]["status"] == "locked" and ls["lf"]["status"] == "locked"


def test_lesson_hides_answers(clock):
    h = client()
    lesson = c.get("/learn/lessons/lw?lang=es", headers=h).json()
    items = {it["id"]: it for s in lesson["steps"] for it in s["items"]}
    assert all("answer" not in it for it in items.values())
    assert "pairs" not in items["lw.1.4"] and len(items["lw.1.4"]["left"]) == 3
    assert {r["key"] for r in items["lw.1.4"]["right"]} == {"0", "1", "2"}
    assert {s["key"] for s in items["lw.1.5"]["steps"]} == {"0", "1", "2"}
    assert items["lw.1.2"]["options"] == ["Cero", "Uno", "Dos"]
    en = c.get("/learn/lessons/lw?lang=en", headers=h).json()
    assert en["title"] == "Lesson lw"


def test_locked_lesson_cannot_be_opened_or_answered(clock):
    h = client()
    assert c.get("/learn/lessons/lt?lang=es", headers=h).status_code == 409
    assert c.post("/learn/attempts", json={"item_id": "lt.1.2", "answer": 2}, headers=h).status_code == 409


def test_attempt_grading_and_feedback(clock):
    h = client()
    r = c.post("/learn/attempts", json={"item_id": "lw.1.2", "answer": 2}, headers=h).json()
    assert r["correct"] is True and r["answer"] == 2 and r["explain"] == "Dos."
    assert r["source"]["cite"] == "6110" and "leginfo" in r["source"]["url"]
    wrong = c.post("/learn/attempts", json={"item_id": "lw.1.2", "answer": 0}, headers=h).json()
    assert wrong["correct"] is False and wrong["answer"] == 2
    assert c.post("/learn/attempts", json={"item_id": "lw.1.3", "answer": False}, headers=h).json()["source"] is None
    assert c.post("/learn/attempts", json={"item_id": "lw.1.4", "answer": {"0": "0", "1": "1", "2": "2"}}, headers=h).json()["correct"] is True
    assert c.post("/learn/attempts", json={"item_id": "lw.1.4", "answer": {"0": "1", "1": "0", "2": "2"}}, headers=h).json()["correct"] is False
    assert c.post("/learn/attempts", json={"item_id": "lw.1.5", "answer": ["0", "1", "2"]}, headers=h).json()["correct"] is True
    assert c.post("/learn/attempts", json={"item_id": "lw.1.1", "answer": 0}, headers=h).status_code == 422
    assert c.post("/learn/attempts", json={"item_id": "lw.1.2", "answer": "dos"}, headers=h).status_code == 422
    assert c.post("/learn/attempts", json={"item_id": "nope.1.1", "answer": 0}, headers=h).status_code == 404


def petals(h):
    return c.get("/progress", headers=h).json()["petals"]


def test_wrong_answers_complete_the_lesson_with_full_points(clock):
    h = client()
    r = answer_all(h, "lw", right=False).json()                     # every answer wrong: no pass mark any more
    assert r["completed"] is True and r["score"] == 0.0
    assert petals(h) == 4 * 10 + 50                                 # the same petals as right answers
    jid = c.get("/journey", headers=h).json()["id"]
    assert db.query("SELECT COUNT(*) FROM journey_events WHERE journey_id = ? AND type = ?", (jid, "lesson_completed:will"))[0][0] == 1


def test_completion_needs_every_gradable_item_answered(clock):
    h = client()
    see(h, "lw.1.1")
    c.post("/learn/attempts", json={"item_id": "lw.1.2", "answer": 2}, headers=h)
    r = c.post("/learn/lessons/lw/complete", headers=h).json()
    assert r["completed"] is False and r["unanswered"] == 3
    assert lessons_of(h)["lw"]["status"] == "available"


def test_completion_needs_every_explanation_seen(clock):
    h = client()
    r = answer_all(h, "lw", see_all=False).json()                   # every question right, the explanation never seen
    assert r["completed"] is False and r["unseen"] == 1 and r["score"] == 1.0
    assert see(h, "lw.1.1").json() == {"seen": True}
    assert see(h, "lw.1.1").status_code == 200                      # seeing it twice is fine
    assert c.post("/learn/lessons/lw/complete", headers=h).json()["completed"] is True


def test_questions_are_optional_explanations_are_not(clock):
    h = client()
    assert skip(h, "lw.1.1").status_code == 422                     # an explanation cannot be skipped
    assert see(h, "lw.1.2").status_code == 422                      # a question is answered or skipped, not "seen"
    for iid in ("lw.1.2", "lw.1.3", "lw.1.4", "lw.1.5"):
        assert skip(h, iid).json() == {"skipped": True, "petals": 10}     # a skip earns full points
    assert skip(h, "lw.1.2").json() == {"skipped": True, "petals": 0}     # once per question
    assert c.post("/learn/lessons/lw/complete", headers=h).json()["completed"] is False     # the explanation is still unseen
    see(h, "lw.1.1")
    r = c.post("/learn/lessons/lw/complete", headers=h).json()
    assert r["completed"] is True and r["skipped"] == 4
    assert petals(h) == 4 * 10 + 50
    jid = c.get("/journey", headers=h).json()["id"]
    assert db.query("SELECT COUNT(*) FROM journey_events WHERE journey_id = ? AND type = ?", (jid, "lesson_completed:will"))[0][0] == 1
    assert c.get("/payments/quote?codes=will", headers=h).json()["items"][0]["price"] == 290000    # the discount still applies
    assert lessons_of(h)["lb"]["status"] == "available"             # and so does unlocking


def test_skip_every_remaining_question(clock):
    h = client()
    c.get("/learn/lessons/lw?lang=es", headers=h)
    c.post("/learn/attempts", json={"item_id": "lw.1.2", "answer": 2}, headers=h)            # right: it stays answered
    c.post("/learn/attempts", json={"item_id": "lw.1.3", "answer": True}, headers=h)         # wrong (10 petals): then skipped
    assert c.post("/learn/lessons/lw/skip-quizzes", headers=h).json() == {"skipped": 3, "petals": 20}
    see(h, "lw.1.1")
    r = c.post("/learn/lessons/lw/complete", headers=h).json()
    assert r["completed"] is True and r["skipped"] == 3
    assert petals(h) == 4 * 10 + 50
    rows = db.query("SELECT props_json FROM events WHERE type = 'item_skipped' ORDER BY created_at DESC LIMIT 3")
    assert len(rows) == 3 and all("answer" not in r[0] for r in rows)


def test_a_completed_lesson_can_be_redone_without_earning_twice(clock):
    h = client()
    answer_all(h, "lw")
    before = petals(h)
    assert c.get("/learn/lessons/lw?lang=es", headers=h).json()["done"] is True               # it opens again
    db.execute("DELETE FROM petal_awards WHERE reason = 'item_correct' AND ref = 'lw.1.2'")   # as if never awarded
    before -= 10
    r = c.post("/learn/attempts", json={"item_id": "lw.1.2", "answer": 2}, headers=h).json()
    assert r["correct"] is True and r["petals"] == 0                                          # no petals on a redo
    assert c.post("/learn/attempts", json={"item_id": "lw.1.3", "answer": True}, headers=h).json()["petals"] == 0
    assert skip(h, "lw.1.4").json()["petals"] == 0
    assert c.post("/learn/lessons/lw/skip-quizzes", headers=h).json()["petals"] == 0
    r = c.post("/learn/lessons/lw/complete", headers=h).json()
    assert r["completed"] is True                                                            # a wrong redo never undoes it
    assert petals(h) == before
    assert lessons_of(h)["lw"]["status"] == "done"
    jid = c.get("/journey", headers=h).json()["id"]
    assert db.query("SELECT COUNT(*) FROM journey_events WHERE journey_id = ? AND type = ?", (jid, "lesson_completed:will"))[0][0] == 1
    assert db.query("SELECT COUNT(*) FROM lesson_completions WHERE journey_id = ?", (jid,))[0][0] == 1
    assert c.get("/payments/quote?codes=will", headers=h).json()["items"][0]["price"] == 290000


def test_skip_and_seen_respect_locks(clock):
    h = client()
    assert skip(h, "lt.1.2").status_code == 409
    assert see(h, "lt.1.1").status_code == 409
    assert c.post("/learn/lessons/lt/skip-quizzes", headers=h).status_code == 409
    assert skip(h, "nope.1.1").status_code == 404 and see(h, "nope.1.1").status_code == 404


def test_discount_event_is_emitted_once(clock):
    h = client()
    answer_all(h, "lw")
    answer_all(h, "lw")
    jid = c.get("/journey", headers=h).json()["id"]
    n = db.query("SELECT COUNT(*) FROM journey_events WHERE journey_id = ? AND type = ?", (jid, "lesson_completed:will"))[0][0]
    assert n == 1
    assert c.get("/payments/quote?codes=will", headers=h).json()["items"][0]["price"] == 290000


def test_the_next_lesson_opens_at_once(clock):
    h = client()
    answer_all(h, "lw")
    ls = lessons_of(h)
    assert ls["lw"]["status"] == "done" and ls["lt"]["status"] == "available"     # the same day: no daily limit
    assert ls["la"]["status"] == "locked"                                         # still in order
    assert ls["lb"]["status"] == "available"                                      # bonus lessons open after day 1
    for lid in ("lt", "la", "lp"):
        assert answer_all(h, lid).json()["completed"] is True
    assert lessons_of(h)["lf"]["status"] == "locked"                              # the final one waits for the signing


def test_bonus_lessons_never_emit_a_discount(clock):
    h = client()
    answer_all(h, "lw")
    answer_all(h, "lb")
    jid = c.get("/journey", headers=h).json()["id"]
    types = {r[0] for r in db.query("SELECT type FROM journey_events WHERE journey_id = ?", (jid,))}
    assert "lesson_completed:bonus" not in types


def test_final_lesson_waits_for_signing(clock):
    h = client()
    assert lessons_of(h)["lf"]["status"] == "locked"
    jid = c.get("/journey", headers=h).json()["id"]
    journey.apply(jid, "signed", {}, actor="staff@example.com")
    assert lessons_of(h)["lf"]["status"] == "available"


def test_analytics_never_store_answers(clock):
    h = client()
    c.post("/learn/attempts", json={"item_id": "lw.1.2", "answer": 2}, headers=h)
    rows = db.query("SELECT props_json FROM events WHERE type = 'item_answered' ORDER BY created_at DESC LIMIT 5")
    assert rows and all('"answer"' not in r[0] and "Dos" not in r[0] for r in rows)


def test_unpublished_items_are_not_served(clock):
    h = client()
    db.execute("UPDATE content_items SET state = 'draft' WHERE id = ?", ("lw.1.5",))
    try:
        lesson = c.get("/learn/lessons/lw?lang=es", headers=h).json()
        assert "lw.1.5" not in {it["id"] for s in lesson["steps"] for it in s["items"]}
    finally:
        db.execute("UPDATE content_items SET state = 'published' WHERE id = ?", ("lw.1.5",))


def test_auth(clock):
    assert c.get("/learn/map").status_code == 401
    assert c.post("/learn/attempts", json={"item_id": "lw.1.2", "answer": 2}).status_code == 401
