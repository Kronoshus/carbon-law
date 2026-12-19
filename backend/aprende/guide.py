"""The guide: the one next thing a client can do, worked out from the gates, the lessons and the timeline, never from idle
time. The app shows it as a card from the host (`GET /journey/guide`), and the daily reminder push says it.

A push goes only to a client who turned reminders on (turning them off is the opt-out and drops every device), at most
once a day, never in California quiet hours, backing off while nothing moves, and never after payment or at the end.
A client who has made no progress for STAFF_AFTER_DAYS on a step of their own raises one staff alert for that step, in
office hours, so a person can call. The push wording needs attorney approval (#50), like the reminders'."""
import datetime
from zoneinfo import ZoneInfo

import db
from aprende import datos, journey, learn, motivation, nudge_ai, push, timeline
from aprende.notify import notify_staff

LA = ZoneInfo("America/Los_Angeles")
QUIET_FROM, QUIET_UNTIL = 21, 8            # no push from 9 p.m. to 8 a.m., California time
LATEST = "20:30"                            # a reminder set for later than this goes out at this time instead
BACKOFF_DAYS = (1, 2, 3, 7)                 # days between unanswered nudges; after the fifth the guide stops pushing
STAFF_AFTER_DAYS = 5
OFFICE_HOURS = (9, 17)                      # staff alerts on weekdays, in these hours (California)
CORE = ("will", "trust", "ahcd", "poa")
PUSHED = ("disclosure", "consent", "names", "datos", "documents", "lesson", "confirm", "agreement", "pay")
PROGRESS_EVENTS = sorted(journey.CLIENT_EVENTS | {"engagement_signed", "client_confirmed", "changes_requested", "signing_booked"})

# Wording needs attorney approval (#50).
TITLE = "Memento Mori"
TEXT = {
    "disclosure": {"es": "Su plan empieza con una nota breve sobre cómo funciona la aplicación. Le toma un minuto.",
                   "en": "Your plan starts with a short note on how the app works. It takes a minute."},
    "consent": {"es": "Falta un paso para empezar: díganos si podemos guardar lo que conversemos.",
                "en": "One step to get started: tell us whether we may keep what we talk about."},
    "names": {"es": "Falta un paso para empezar: los nombres de su familia, para que la oficina revise que no haya un conflicto.",
              "en": "One step to get started: your family's names, so the office can check for a conflict."},
    "datos": {"es": "Faltan unas preguntas sobre lo que aprendió. Puede contestarlas en unos minutos.",
              "en": "A few questions about what you learned are waiting. They take a few minutes."},
    "documents": {"es": "Falta elegir qué documentos le interesan. Puede cambiar su elección hasta el día 4.",
                  "en": "Please choose the documents you are interested in. You can change your choice until day 4."},
    "lesson": {"es": "Su lección de hoy le espera: «{title}». Son unos 15 minutos.",
               "en": "Today's lesson is waiting for you: \"{title}\". About 15 minutes."},
    "confirm": {"es": "Falta confirmar sus documentos. Revise su resumen y confírmelo para seguir.",
                "en": "Your documents still need your confirmation. Review your summary and confirm it to continue."},
    "agreement": {"es": "Su acuerdo con la oficina está listo. Puede leerlo y firmarlo en la aplicación.",
                  "en": "Your agreement with the office is ready. You can read and sign it in the app."},
    "pay": {"es": "Su acuerdo está firmado. El siguiente paso es el pago.",
            "en": "Your agreement is signed. The next step is the payment."},
}
BEHIND = {"es": "Cuando pueda, siga con su plan. ", "en": "When you can, please continue with your plan. "}


def _lessons(j):
    """(the lesson to take now or None, the core units whose lessons are all done). The lesson is the first available
    core lesson, else the final one once it is open."""
    units = {u["id"]: u["lessons"] for u in learn.get_map(j)["units"]}
    core = sorted(({**ls, "unit": u} for u in CORE for ls in units.get(u, []) if ls["status"] == "available"),
                  key=lambda ls: ls["day"] or 0)
    final = [{**ls, "unit": "final"} for ls in units.get("final", []) if ls["status"] == "available"]
    done = {u for u in CORE if units.get(u) and all(ls["status"] == "done" for ls in units[u])}
    return (core + final or [None])[0], done


def next_step(j, now):
    """-> {step, route, plan_date, lesson}: `route` is the app's hash route; `plan_date` the California date the timeline
    gives the step (None when nobody expects it of the client on a date); `lesson` the lesson's {es, en} title."""
    facts, g = j["facts"], j["gates"]
    start = timeline._local(j["started_at"])
    dates = {s["step"]: datetime.date.fromisoformat(s["date"]) for s in timeline.for_journey(j, now)}

    def out(step, route, plan=None, lesson=None):
        return {"step": step, "route": route, "plan_date": plan.isoformat() if plan else None, "lesson": lesson}

    if "ai_disclosed" not in facts:
        return out("disclosure", "/inicio/ia", start)
    if "consent" not in facts:
        return out("consent", "/inicio/consentimiento", start)
    lesson, done = _lessons(j)
    take = lesson and out("lesson", f"/leccion/{lesson['id']}",
                          dates.get("final_lesson" if lesson["unit"] == "final" else f"lesson_{lesson['unit']}"), lesson["title"])
    office = journey.office(facts)
    if office and not g["may_sign_engagement"]:
        return out("wait", "/plan")                                # the no-AI path: staff take the names, answers and documents
    if not office and facts.get("consent_answer") != "yes":       # learning only (D-007): lessons, then a person at the office
        return take or out("refused", "/inicio/no-acepto")
    if "names_submitted" not in facts:
        return out("names", "/inicio/nombres", start)
    if g["may_collect_details"] and "paid" not in facts:
        status = {q["id"]: q["status"] for q in datos.get_datos(j)["questions"]}
        group = next((q["asked_after"] for q in datos.applicable(j) if q["asked_after"] in done and status.get(q["id"]) == "open"), None)
        if group:
            return out("datos", f"/datos/{group}", dates[f"lesson_{group}"])
        if not j["documents"]["tentative"] and "trust" in done:
            return out("documents", "/documentos", start + datetime.timedelta(days=1))
    if take and "paid" not in facts and not office:
        return take
    if g["may_collect_details"] and set(CORE) <= done and "documents_confirmed" not in facts:
        return out("confirm", "/resumen", start + datetime.timedelta(days=3))
    if g["may_sign_engagement"] and "engagement_signed" not in facts:
        return out("agreement", "/acuerdo", dates["pay"])
    if g["may_pay"] and "paid" not in facts:
        return out("pay", "/pago", dates["pay"])
    if g["may_see_documents"] and "client_confirmed" not in facts:
        return out("review", "/revisar", dates["client_review"])
    if g["may_book_signing"] and "signing_booked" not in facts and "signed" not in facts:
        return out("signing", "/cita?kind=signing", dates["signing"])
    if take:
        return take
    if "final_lesson_completed" in facts:
        return out("done", "/firmados")
    if not set(CORE) <= done:
        return out("rest", "/aprender")                            # today's lesson is done; the next one opens tomorrow
    return out("wait", "/plan")                                    # the office has the next move


def last_progress(journey_id, started_at):
    """When the client last moved: an answer, a finished lesson, a reply in Tus datos or a step of their own (opening the
    app is not progress). The start of the journey counts as the first move."""
    marks = [r[0] for r in (
        db.query("SELECT MAX(created_at) FROM item_attempts WHERE journey_id = ?", (journey_id,)) +
        db.query("SELECT MAX(completed_at) FROM lesson_completions WHERE journey_id = ?", (journey_id,)) +
        db.query("SELECT MAX(updated_at) FROM datos_answers WHERE journey_id = ?", (journey_id,)) +
        db.query(f"SELECT MAX(created_at) FROM journey_events WHERE journey_id = ? AND type IN ({','.join('?' * len(PROGRESS_EVENTS))})",
                 (journey_id, *PROGRESS_EVENTS))) if r[0]]
    return max(timeline._utc(t) for t in [started_at, *marks])


def for_client(j, now, lang="es", theme=None):
    """The card in the app. `say` is the host's own line for the step (aprende/nudge_ai.py), or None for the fixed text."""
    s = next_step(j, now)
    today = now.astimezone(LA).date()
    behind = bool(s["plan_date"]) and s["step"] in PUSHED and datetime.date.fromisoformat(s["plan_date"]) < today
    say = None if journey.office(j["facts"]) else nudge_ai.line(      # no model's words for a client who said no to AI
        j["id"], s, j["day"], theme or nudge_ai.theme_of(j["user_id"]), "en" if lang == "en" else "es")
    return {**s, "behind": behind, "day": j["day"], "say": say, "reminders": motivation.get_reminder(j["id"])["enabled"]}


def push_text(s, behind, said=None):
    """The push in both languages: the host's own line when the model wrote one, else the fixed wording."""
    out = {}
    for lang in ("es", "en"):
        body = TEXT[s["step"]][lang].format(title=(s["lesson"] or {}).get(lang, ""))
        out[lang] = {"title": TITLE, "body": (said or {}).get(lang) or (BEHIND[lang] if behind else "") + body}
    return out


def _state(journey_id):
    rows = db.query("SELECT route, sent, last_at, staff_route FROM guide_nudges WHERE journey_id = ?", (journey_id,))
    return dict(zip(("route", "sent", "last_at", "staff_route"), rows[0])) if rows else None


def _save(journey_id, **fields):
    state = {"route": "", "sent": 0, "last_at": None, "staff_route": None, **(_state(journey_id) or {}), **fields}
    db.execute("INSERT INTO guide_nudges (journey_id, route, sent, last_at, staff_route) VALUES (?, ?, ?, ?, ?) "
               "ON CONFLICT (journey_id) DO UPDATE SET route = excluded.route, sent = excluded.sent, "
               "last_at = excluded.last_at, staff_route = excluded.staff_route",
               (journey_id, state["route"], state["sent"], state["last_at"], state["staff_route"]))


def _finished(j):
    return "paid" in j["facts"] or "final_lesson_completed" in j["facts"]


def nudge(journey_id, now):
    """The day's reminder for one client whose reminder time has come. Returns the push deliveries (0 when it holds back)."""
    j = journey.get_journey(journey_id)
    if j is None or _finished(j):
        return 0
    s = next_step(j, now)
    if s["step"] not in PUSHED:
        return 0
    today = now.astimezone(LA).date()
    moved = last_progress(j["id"], j["started_at"])
    if moved.astimezone(LA).date() == today:
        return 0                                                   # already moving today
    state = _state(j["id"])
    fresh = not state or state["route"] != s["route"] or not state["last_at"] or moved > timeline._utc(state["last_at"])
    sent = 0 if fresh else state["sent"]
    if sent > len(BACKOFF_DAYS):
        return 0                                                   # nothing moved after five nudges: staff take over
    if sent and (today - timeline._utc(state["last_at"]).astimezone(LA).date()).days < BACKOFF_DAYS[sent - 1]:
        return 0
    behind = (today - moved.astimezone(LA).date()).days >= 2 or (
        bool(s["plan_date"]) and datetime.date.fromisoformat(s["plan_date"]) < today)
    _save(j["id"], route=s["route"], sent=sent + 1, last_at=now.astimezone(datetime.timezone.utc).replace(tzinfo=None).isoformat())
    theme = nudge_ai.theme_of(j["user_id"])
    said = {} if journey.office(j["facts"]) else {lang: nudge_ai.line(j["id"], s, j["day"], theme, lang) for lang in ("es", "en")}
    return push.send(j["id"], push_text(s, behind, said), "#" + s["route"])


def alert_staff(now):
    """One alert per client and step when the client has made no progress for STAFF_AFTER_DAYS on a step of their own.
    Like every staff alert it carries no names: the days, the step and the link to the journey."""
    for jid, started_at in db.query("SELECT id, started_at FROM journeys"):
        idle = (now - last_progress(jid, started_at)).days
        if idle < STAFF_AFTER_DAYS:
            continue
        j = journey.get_journey(jid)
        if _finished(j):
            continue
        s = next_step(j, now)
        state = _state(jid)
        if s["step"] not in PUSHED or (state and state["staff_route"] == s["route"]):
            continue
        _save(jid, staff_route=s["route"])
        notify_staff("Cliente sin avanzar",
                     f"{idle} días sin avanzar en el paso «{s['step']}». Conviene llamarle. Expediente: /dashboard#journey={jid}")


def tick(now):
    """Every quarter hour (the daily_reminders job): the day's reminders outside quiet hours, staff alerts in office hours."""
    la = now.astimezone(LA)
    if QUIET_UNTIL <= la.hour < QUIET_FROM:
        for jid in motivation.reminders_due(now, latest=LATEST):
            nudge(jid, now)
            motivation.mark_reminded(jid, now)
    if la.weekday() < 5 and OFFICE_HOURS[0] <= la.hour < OFFICE_HOURS[1]:
        alert_staff(now)
