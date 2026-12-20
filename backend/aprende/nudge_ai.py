"""The host's own words for the guide's next step (the card in the app and the daily push), written by the model.

Only the step, the plan day, the lesson title and the host's persona go to the model: never the client's name or answers.
The fixed wording in guide.TEXT stays the fallback whenever the model is off, slow, fails or breaks a rule, and none of
the guide's limits (quiet hours, once a day, back-off, opt-out) change. The persona text is the attorney-approved content
in aprende/content/personas.yaml; the instruction below is new.

DRAFT for attorney review: NUDGE."""
import asyncio
import logging
import os
import re

import app as backend_app
from aprende import content

logger = logging.getLogger("aprende.nudge_ai")

HOST = {"muertos": "calavera", "sol": "girasol", "huerto": "colibri", "vela": "velita", "codice": "tortuga"}
LANGUAGE = {"es": "Mexican Spanish", "en": "English"}
MAX_CHARS = 160
TIMEOUT_S = 8

# DRAFT for attorney review.
NUDGE = """Write one short reminder for the client's phone, in {language}, in your own voice as {name}.
It invites the client to the next step of their plan: {step}. {lesson}It is day {day} of their plan.
In Spanish address the client as "usted", never "tú".
One or two short sentences, at most 140 characters, no greeting by name, no emoji, no question about their situation,
no promise, no price, no pressure and no deadline. Say only that the step is waiting and that it is easy to continue.
Reply with the reminder text only."""

STEPS = {"disclosure": "a one-minute note on how the app works", "consent": "saying whether the office may keep what they talk about",
         "names": "giving their family's names for the office's conflict check", "datos": "answering a few questions for the attorney in \"Your details\" in their profile, now that their four lessons are done",
         "documents": "choosing the documents they are interested in", "lesson": "today's lesson",
         "confirm": "confirming their summary of documents", "agreement": "reading and signing their agreement with the office",
         "pay": "the payment", "review": "reviewing their documents", "signing": "booking their signing appointment"}

_cache = {}


def model_client():
    from ai.clients import chat_client
    return chat_client()


def theme_of(user_id):
    """The look the client chose (it picks the host who speaks), else the default."""
    return next((u.get("theme") for u in list(backend_app.users.values()) if u.get("id") == user_id), None)


def _prompt(step, day, theme, lang):
    live = content.live_entries("persona")
    host = HOST.get(theme or "", "calavera")
    c = live[f"persona:characters.{host}"]
    title = (step.get("lesson") or {}).get(lang)
    instruction = NUDGE.format(language=LANGUAGE[lang], name=c["name"][lang], step=STEPS[step["step"]], day=day,
                               lesson=f"The lesson is called \"{title}\". " if title else "")
    shared = live["persona:shared"]["text"].replace("{name}", c["name"][lang]).replace("{language}", LANGUAGE[lang])
    return shared + "\n\n" + c["persona"] + "\n\n" + instruction


TU = re.compile(r"\b(tú|tu|tus|te|ti|contigo)\b", re.I)          # the informal "you": the app speaks with usted


def _clean(text, lang):
    from aprende.chat import _breaks_rules
    text = " ".join((text or "").split()).strip().strip('"«»“”')
    if not text or len(text) > MAX_CHARS or "[" in text or "?" in text or _breaks_rules(text):
        return None
    if lang == "es" and TU.search(text):
        return None
    return text


def line(journey_id, step, day, theme, lang):
    """The model's line for this step today, or None (the caller then uses the fixed wording). One call per journey, step,
    day and language; repeats come from the cache. Any failure falls back: a reminder never fails for want of a model."""
    if os.environ.get("APRENDE_AI_NUDGES", "1") != "1" or step["step"] not in STEPS:
        return None
    key = (journey_id, step["route"], day, lang)
    if key not in _cache:
        async def call():
            return await asyncio.wait_for(model_client().complete(
                system=_prompt(step, day, theme, lang), messages=[{"role": "user", "content": "(write the reminder)"}],
                max_tokens=120, purpose="aprende_nudge", temperature=0.7), TIMEOUT_S)
        try:
            _cache[key] = _clean(asyncio.run(call()).text, lang)
        except Exception as exc:
            logger.warning("nudge model failed for %s (%r); using the fixed wording", step["step"], exc)
            _cache[key] = None
    return _cache[key]
