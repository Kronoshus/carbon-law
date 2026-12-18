"""Demo autopilot (release for the office test and the Android demo): while it is on, the app plays the firm's part so one
person can walk the whole journey in one sitting. It clears conflicts, approves scope, countersigns the engagement letter,
approves the drafts for the client's review and their Spanish courtesy copies, confirms the signing as soon as it is booked, offers booking slots all day,
and removes the day pacing. Payment stays real (Stripe test mode). Every action is recorded with the actor below.

It is on only when BOTH the environment variable APRENDE_DEMO_AUTOPILOT=1 is set AND the firm switch `demo_autopilot` is
on (staff admin, Firm settings). It is off by default and must be turned off before real clients
(docs/aprende-decisions.md); while on, the app shows a DEMO badge and the staff admin a warning."""
import base64
import logging
import os

import app as backend_app
from aprende import firm

logger = logging.getLogger("aprende.autopilot")
ACTOR = "demo-autopilot"
DEMO_TITLE = "DEMO — NOT A REAL ENGAGEMENT AGREEMENT"
# Used instead of the firm's booking hours while the autopilot is on; never stored. Every day, all day: whoever runs the demo,
# whenever, finds a slot (30-minute blocks, LA time). The office hours the client sees (office.json) stay the real ones.
AVAILABILITY = {"hours": {d: [["00:00", "23:30"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")},
                "slot_minutes": {"consultation": 30, "signing": 30}}
# Used instead of a missing firm profile while the autopilot is on; never stored.
PROFILE = {"bar_number": "DEMO-000000",
           "costs_line": {"es": "DEMO: sin costos reales.", "en": "DEMO: no real costs."},
           "refund_policy": {"es": "DEMO: no es una política real de reembolso.", "en": "DEMO: not a real refund policy."},
           "data_promise": {"es": "DEMO: use solo datos ficticios.", "en": "DEMO: use made-up data only."}}


def allowed():
    """The deployment may run the autopilot at all (the environment variable)."""
    return os.environ.get("APRENDE_DEMO_AUTOPILOT") == "1"


def active():
    return allowed() and firm.switch("demo_autopilot")


def _audit(action, jid, detail=""):
    backend_app.log_audit(ACTOR, action, "journey", jid, detail)


def _template_text(lang):
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "aprende", "content", "engagement", f"demo.{lang}.md")
    with open(path, encoding="utf-8") as f:
        return f.read()


def ensure_template():
    """Seed the approved DEMO letter once. It is used only while the autopilot is on (engagement.approved_template)."""
    import db
    from aprende import engagement
    if db.query("SELECT id FROM engagement_templates WHERE created_by = ? AND approved_by IS NOT NULL", (ACTOR,)):
        return
    t = engagement.create_template(_template_text("es"), _template_text("en"), ACTOR)
    engagement.approve_template(t["id"], ACTOR)
    backend_app.log_audit(ACTOR, "seed", "engagement_template", t["id"], DEMO_TITLE)


def after_event(jid, event_type):
    """Called by journey.apply after it recorded an event. Plays the firm's next move, if it has one. A failure here is
    logged and leaves the step to the staff: the client's own step is already recorded."""
    if not active():
        return
    try:
        _play(jid, event_type)
    except Exception:
        logger.exception("demo autopilot failed after %s on %s", event_type, jid)


def _play(jid, event_type):
    from aprende import journey
    j = journey.get_journey(jid)
    facts = j["facts"]
    if event_type == "conflict_auto":
        from aprende import conflicts
        conflicts.decide(jid, "cleared", ACTOR)
        _audit("conflict_cleared", jid)
    elif event_type in ("conflict_firm", "documents_tentative", "documents_confirmed"):
        codes = j["documents"]["confirmed"] or j["documents"]["tentative"]
        if codes and j["conflict"] == "clear" and "names_submitted" in facts and not journey._scope_currently_approved(facts):
            journey.apply(jid, "scope_approved", {"codes": sorted(codes)}, actor=ACTOR)
            _audit("scope_approved", jid, ",".join(sorted(codes)))
    elif event_type == "engagement_signed":
        from aprende import engagement
        engagement.countersign(jid, ACTOR)
        _audit("engagement_countersigned", jid)
    elif event_type == "drafts_ready":
        from aprende import review
        if review.approve_drafts(jid):
            _audit("drafts_approved", jid)
    elif event_type == "signing_booked":
        from aprende import legacy, signing
        note = ("DEMO — NOT A REAL EXECUTED DOCUMENT. The demo autopilot marked the signing as done; nothing was signed.\n"
                "DEMO — NO ES UN DOCUMENTO FIRMADO REAL. El piloto automático de la demo marcó la firma; no se firmó nada.\n")
        signing.store_executed(jid, [{"name": "DEMO signing record", "filename": "demo-signing-record.txt",
                                      "content_b64": base64.b64encode(note.encode()).decode()}], ACTOR)
        j = journey.apply(jid, "signed", {}, actor=ACTOR)
        legacy.set_stage(j, "8 Execution")
        _audit("signed", jid)


def courtesy_ready(jid, document_id):
    """A Spanish courtesy copy is ready (courtesy.handle): in the demo it is approved for the client at once.
    Returns True when the autopilot approved it."""
    if not active() or (backend_app.documents.get(document_id) or {}).get("status") != "Attorney Approved":
        return False
    from aprende import courtesy
    if not courtesy.approve(document_id, ACTOR):
        return False
    _audit("courtesy_approved", jid, document_id)
    return True


def compress(steps, today):
    """The client's timeline with every open step on today: in the demo nothing waits for a later day."""
    out, first = [], True
    for s in steps:
        if s["status"] != "done":
            s = {**s, "date": today.isoformat(), "due": None, "shifted_days": 0, "reason_key": None,
                 "status": "today" if first else "waiting"}
            first = False
        out.append(s)
    return out
