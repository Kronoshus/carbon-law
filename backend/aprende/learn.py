"""Learning (T4-03): which lessons a client may take, lessons served without their answers, grading, completion.
Lessons come from the content tables (aprende.content); only published items are served. All times are aware datetimes;
`now()` is the one clock (tests patch it)."""
import datetime
import hashlib
import json
import random
import uuid
from zoneinfo import ZoneInfo

import db
from aprende import analytics, characters, clock, journey as journeys

DISCOUNT_UNITS = ("will", "trust", "ahcd", "poa")      # completing these emits lesson_completed:<unit> (a $100 discount)
GRADED = ("choice", "scenario", "listen", "truefalse", "match", "order")


def now():
    return clock.now()


def _lessons():
    """Lessons that have at least one published item, in authoring order."""
    rows = db.query("SELECT l.id, l.unit, l.day, l.character, l.sensitive, l.title_es, l.title_en FROM content_lessons l "
                    "WHERE EXISTS (SELECT 1 FROM content_items i WHERE i.lesson_id = l.id AND i.state = 'published') "
                    "ORDER BY l.position, l.id")
    return [dict(zip(("id", "unit", "day", "character", "sensitive", "title_es", "title_en"), r)) for r in rows]


def _items(lesson_id):
    rows = db.query("SELECT i.id, i.step_id, i.kind, i.character, i.sensitive, i.source_id, i.answer, i.version, "
                    "i.payload_json_es, i.payload_json_en FROM content_items i JOIN content_steps s ON s.id = i.step_id "
                    "WHERE i.lesson_id = ? AND i.state = 'published' ORDER BY s.position, i.position", (lesson_id,))
    return [dict(zip(("id", "step_id", "kind", "character", "sensitive", "source_id", "answer", "version", "es", "en"), r))
            for r in rows]


def _completions(journey_id):
    """{lesson_id: completed_at} for this journey."""
    return {lid: datetime.datetime.fromisoformat(at) for lid, at in
            db.query("SELECT lesson_id, completed_at FROM lesson_completions WHERE journey_id = ?", (journey_id,))}


def _lessons_per_day():
    from aprende import autopilot
    if autopilot.active():
        return 99                                       # the demo: every lesson the same day
    rows = db.query("SELECT value_json FROM settings WHERE key = 'lessons_per_day'")
    return int(json.loads(rows[0][0])) if rows else 1


def _status(journey, lesson, lessons, done):
    """-> (locked | available | done, unlock_at or None)."""
    if lesson["id"] in done:
        return "done", None
    core = sorted((l for l in lessons if l["unit"] in DISCOUNT_UNITS), key=lambda l: l["day"])
    if lesson["unit"] == "final":
        return ("available" if journey["gates"]["may_take_final_lesson"] else "locked"), None
    if lesson["unit"] == "bonus":
        return ("available" if core and core[0]["id"] in done else "locked"), None
    i = next(k for k, l in enumerate(core) if l["id"] == lesson["id"])
    if i == 0:
        return "available", None
    prev = core[i - 1]["id"]
    if prev not in done:
        return "locked", None
    tz = ZoneInfo(journey.get("tz") or "America/Los_Angeles")
    day = done[prev].astimezone(tz).date()
    same_day = sum(1 for at in done.values() if at.astimezone(tz).date() == day)
    if same_day < _lessons_per_day():
        return "available", None
    unlock = datetime.datetime.combine(day + datetime.timedelta(days=1), datetime.time(0), tzinfo=tz)
    return ("available", None) if now() >= unlock else ("locked", unlock)


def _open_lesson(journey, lesson_id):
    """The lesson row if this client may take it; KeyError if unknown, PermissionError if locked."""
    lessons = _lessons()
    lesson = next((l for l in lessons if l["id"] == lesson_id), None)
    if lesson is None:
        raise KeyError(lesson_id)
    if _status(journey, lesson, lessons, _completions(journey["id"]))[0] == "locked":
        raise PermissionError(lesson_id)
    return lesson


def _rng(journey_id, item_id):
    """The same shuffle for the same client and item, across reloads and server restarts."""
    return random.Random(int(hashlib.sha256(f"{journey_id}:{item_id}".encode()).hexdigest(), 16))


def _serve(item, lang, journey_id, host):
    payload = json.loads(item["es"] if lang == "es" else item["en"])
    out = {"id": item["id"], "kind": item["kind"]}
    char = characters.item_character(item["character"], host)
    if char:
        out["character"] = char
    if item["sensitive"]:
        out["sensitive"] = True
    if item["kind"] == "match":
        pairs = payload.pop("pairs")
        right = [{"key": str(k), "text": b} for k, (_, b) in enumerate(pairs)]
        _rng(journey_id, item["id"]).shuffle(right)
        payload.update(left=[{"key": str(k), "text": a} for k, (a, _) in enumerate(pairs)], right=right)
    elif item["kind"] == "order":
        steps = [{"key": str(k), "text": s} for k, s in enumerate(payload["steps"])]
        _rng(journey_id, item["id"]).shuffle(steps)
        payload["steps"] = steps
    payload.pop("explain", None)                    # the explanation comes back with the graded attempt
    return {**out, **payload}


def get_map(journey):
    lessons, done = _lessons(), _completions(journey["id"])
    units = {}
    for lesson in lessons:
        status, unlock = _status(journey, lesson, lessons, done)
        units.setdefault(lesson["unit"], []).append({
            "id": lesson["id"], "day": lesson["day"], "character": characters.lesson_character(lesson["unit"], lesson["character"]),
            "title": {"es": lesson["title_es"], "en": lesson["title_en"]}, "status": status,
            "unlock_at": unlock.isoformat() if unlock else None})
    return {"units": [{"id": unit, "lessons": ls} for unit, ls in units.items()]}


def get_lesson(journey, lesson_id, lang):
    lesson = _open_lesson(journey, lesson_id)
    steps = {sid: {"id": sid, "title": t_es if lang == "es" else t_en, "items": []} for sid, t_es, t_en in
             db.query("SELECT id, title_es, title_en FROM content_steps WHERE lesson_id = ? ORDER BY position", (lesson_id,))}
    for item in _items(lesson_id):
        host = characters.lesson_character(lesson["unit"], lesson["character"])
        steps[item["step_id"]]["items"].append(_serve(item, lang, journey["id"], host))
    analytics.record_once(journey["id"], "lesson_started", {"lesson_id": lesson_id})
    return {"id": lesson["id"], "title": lesson["title_es"] if lang == "es" else lesson["title_en"],
            "character": characters.lesson_character(lesson["unit"], lesson["character"]), "sensitive": bool(lesson["sensitive"]),
            "done": lesson_id in _completions(journey["id"]), "steps": [s for s in steps.values() if s["items"]]}


def grade(item, answer):
    """True or False; ValueError when the answer has the wrong shape for the item."""
    kind, expected = item["kind"], json.loads(item["answer"]) if item["answer"] is not None else None
    payload = json.loads(item["es"])
    if kind in ("choice", "scenario", "listen"):
        if isinstance(answer, bool) or not isinstance(answer, int):
            raise ValueError("answer must be an option index")
        return answer == expected
    if kind == "truefalse":
        if not isinstance(answer, bool):
            raise ValueError("answer must be true or false")
        return answer == expected
    if kind == "match":                             # pairs are authored in their correct pairing
        keys = {str(k) for k in range(len(payload["pairs"]))}
        if not isinstance(answer, dict) or set(answer) != keys:
            raise ValueError("answer must map every left key to a right key")
        return all(k == v for k, v in answer.items())
    if kind == "order":                             # steps are authored in their correct order
        if not isinstance(answer, list) or sorted(answer) != sorted(str(k) for k in range(len(payload["steps"]))):
            raise ValueError("answer must list every step key once")
        return answer == [str(k) for k in range(len(payload["steps"]))]
    raise ValueError(f"{kind} items are not answered")


def _lesson_item(journey, item_id):
    """A published item of a lesson this client may take; KeyError if unknown, PermissionError if locked."""
    rows = db.query("SELECT lesson_id FROM content_items WHERE id = ? AND state = 'published'", (item_id,))
    if not rows:
        raise KeyError(item_id)
    _open_lesson(journey, rows[0][0])
    return {**next(i for i in _items(rows[0][0]) if i["id"] == item_id), "lesson_id": rows[0][0]}


def _record_attempt(conn, journey_id, item, correct, skipped, at):
    attempt = conn.execute("SELECT COUNT(*) FROM item_attempts WHERE journey_id = ? AND item_id = ?",
                           (journey_id, item["id"])).fetchone()[0] + 1
    conn.execute("INSERT INTO item_attempts (id, journey_id, item_id, version, attempt, correct, skipped, created_at) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (str(uuid.uuid4()), journey_id, item["id"], item["version"], attempt,
                                                     1 if correct else 0, 1 if skipped else 0, at))
    return attempt


def _item_petals(conn, journey_id, item, at):
    """Every question earns its petals once, answered right, wrong or skipped (Kevin, 2026-12-17); a redo of a completed
    lesson earns none. The reason stays "item_correct" so petals awarded before this rule are not awarded twice."""
    if item["lesson_id"] in _completions(journey_id):
        return 0
    from aprende import motivation       # motivation imports learn (for the clock)
    return motivation.award_petal_tx(conn, journey_id, "item_correct", item["id"], motivation.PETAL_ITEM, at)


def submit_attempt(journey, item_id, answer, lang="es"):
    item = _lesson_item(journey, item_id)
    correct = grade(item, answer)
    at = now().isoformat()
    with db.transaction() as conn:
        attempt = _record_attempt(conn, journey["id"], item, correct, False, at)
        analytics.record(journey["id"], "item_answered",
                          {"item_id": item_id, "correct": correct, "attempt": attempt}, conn=conn)
        awarded = _item_petals(conn, journey["id"], item, at)
    rows = db.query("SELECT kind, cite, url FROM content_sources WHERE id = ?", (item["source_id"],)) if item["source_id"] else []
    return {"correct": correct, "explain": json.loads(item[lang]).get("explain"),
            "source": dict(zip(("kind", "cite", "url"), rows[0])) if rows else None,
            "petals": awarded}


def _skip(conn, journey_id, item, at):
    _record_attempt(conn, journey_id, item, False, True, at)
    analytics.record(journey_id, "item_skipped", {"item_id": item["id"]}, conn=conn)
    return _item_petals(conn, journey_id, item, at)


def skip_item(journey, item_id):
    """Quizzes are optional: a skipped question counts as done and earns the same petals as an answer."""
    item = _lesson_item(journey, item_id)
    if item["kind"] not in GRADED:
        raise ValueError("explanations cannot be skipped")
    with db.transaction() as conn:
        petals = _skip(conn, journey["id"], item, now().isoformat())
    return {"skipped": True, "petals": petals}


def skip_quizzes(journey, lesson_id):
    """Skip every question of the lesson not answered right yet (the explanations still have to be seen)."""
    _open_lesson(journey, lesson_id)
    latest = _latest(journey["id"])
    todo = [{**i, "lesson_id": lesson_id} for i in _items(lesson_id) if i["kind"] in GRADED and latest.get(i["id"]) != "correct"]
    at = now().isoformat()
    with db.transaction() as conn:
        petals = sum(_skip(conn, journey["id"], item, at) for item in todo)
    return {"skipped": len(todo), "petals": petals}


def mark_seen(journey, item_id):
    """The client saw an explanation (lessons are mandatory: completion needs every one of them seen)."""
    item = _lesson_item(journey, item_id)
    if item["kind"] in GRADED:
        raise ValueError("questions are answered or skipped, not seen")
    db.execute("INSERT INTO item_views (journey_id, item_id, seen_at) VALUES (?, ?, ?) "
               "ON CONFLICT (journey_id, item_id) DO NOTHING", (journey["id"], item_id, now().isoformat()))
    return {"seen": True}


def _latest(journey_id):
    """{item_id: correct | wrong | skipped}: the latest attempt at each item wins."""
    return {item_id: "skipped" if skipped else "correct" if correct else "wrong" for item_id, correct, skipped, _ in db.query(
        "SELECT item_id, correct, skipped, attempt FROM item_attempts WHERE journey_id = ? ORDER BY attempt", (journey_id,))}


def complete_lesson(journey, lesson_id):
    """Completes when every explanation was seen and every question answered (right or wrong) or skipped; a completed
    lesson stays completed (a redo changes nothing). -> {completed, score, unseen, unanswered, skipped}, where score is
    the share of answered (not skipped) questions whose latest answer is right, for the client's information only."""
    lesson = _open_lesson(journey, lesson_id)
    items = _items(lesson_id)
    seen = {r[0] for r in db.query("SELECT item_id FROM item_views WHERE journey_id = ?", (journey["id"],))}
    latest = _latest(journey["id"])
    unseen = sum(1 for i in items if i["kind"] not in GRADED and i["id"] not in seen)
    states = [latest.get(i["id"]) for i in items if i["kind"] in GRADED]
    answered = [s for s in states if s in ("correct", "wrong")]
    score = answered.count("correct") / len(answered) if answered else 1.0
    completed = lesson_id in _completions(journey["id"]) or (unseen == 0 and None not in states)
    if completed and lesson_id not in _completions(journey["id"]):
        from aprende import motivation
        at = now().isoformat()
        with db.transaction() as conn:
            conn.execute("INSERT INTO lesson_completions (journey_id, lesson_id, completed_at) VALUES (?, ?, ?) "
                         "ON CONFLICT (journey_id, lesson_id) DO NOTHING", (journey["id"], lesson_id, at))
            motivation.award_petal_tx(conn, journey["id"], "lesson_complete", lesson_id, motivation.PETAL_LESSON, at)
        analytics.record(journey["id"], "lesson_completed", {"lesson_id": lesson_id})
        if lesson["unit"] in DISCOUNT_UNITS:
            journeys.apply(journey["id"], f"lesson_completed:{lesson['unit']}", {}, actor="system")
        elif lesson["unit"] == "final":
            journeys.apply(journey["id"], "final_lesson_completed", {}, actor="system")
    return {"completed": completed, "score": score, "unseen": unseen, "unanswered": states.count(None),
            "skipped": states.count("skipped")}
