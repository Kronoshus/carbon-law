"""The made-up-output check: every name, number, date or place the AI wrote must come from the client's answers or from
the template and instructions it was given. Anything else is flagged for the attorney (never removed or rewritten: the
attorney decides). A heuristic that errs toward flagging: a capitalised word counts as a name or place unless the sources
contain it, the same text also uses it in lower case, or it is a single word opening a sentence and is not capitalised
anywhere else (an ordinary word, not a name)."""
import re

from .conflicts import fold

WORD = re.compile(r"[^\W\d_][\w'\u2019-]*")
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
OPEN_ITEM = re.compile(r"\[ATTORNEY TO (?:COMPLETE|CONFIRM)[^\]]*\]")
LIST_LABEL = re.compile(r"\((?:[A-Za-z]|[ivx]+)\)")                       # (A), (c), (iv): the drafter's list letters
MONTHS = {"enero": "january", "febrero": "february", "marzo": "march", "abril": "april", "mayo": "may", "junio": "june",
          "julio": "july", "agosto": "august", "septiembre": "september", "setiembre": "september", "octubre": "october",
          "noviembre": "november", "diciembre": "december"}
EN_NUMBERS = dict(zip("""two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen
seventeen eighteen nineteen twenty""".split(), range(2, 21))) | {"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "thousand": 1000, "million": 1000000, "half": 0.5}
ES_NUMBERS = dict(zip("""dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciseis diecisiete
dieciocho diecinueve veinte""".split(), range(2, 21))) | {"treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60,
    "setenta": 70, "ochenta": 80, "noventa": 90, "cien": 100, "ciento": 100, "mil": 1000, "millon": 1000000, "mitad": 0.5}
# words that open an English sentence; anything else capitalised must be in the sources
COMMON = set("""i a an the this that these those my our your his her their its it he she they we you me him them if in on
of to for and or but nor by with as at from into onto under upon any all each every no not such should shall will may must
unless when where while after before until then otherwise notwithstanding except however both either neither other be is
are was were has have had do does there here so also only mr mrs ms dr""".split())


def _number(s):
    s = s.replace(",", "").rstrip(".")
    return s.lstrip("0") or "0"


def ungrounded(text, sources):
    """The names, numbers (in digits, or written out from two up) and dates in `text` found in none of `sources`, as [{kind, text, start, end}] in text order.
    Open items ([ATTORNEY TO COMPLETE: ...], [ATTORNEY TO CONFIRM: ...]) are not checked: they are the attorney's. Nor are
    list letters such as (C) or (iv), which the drafter is told to use."""
    src = " ".join(sources)
    known = {fold(w) for w in WORD.findall(src)}
    known |= {MONTHS[w] for w in list(known) if w in MONTHS}
    numbers = {_number(n) for n in NUMBER.findall(src)}
    numbers |= {_number(str(v)) for w in known for v in [EN_NUMBERS.get(w, ES_NUMBERS.get(w))] if v is not None}
    blank = lambda m: " " * len(m.group())                              # same length: offsets stay valid
    body = LIST_LABEL.sub(blank, OPEN_ITEM.sub(blank, text))
    lower = {fold(w) for w in WORD.findall(body) if w[0].islower()}
    flags = []
    for m in NUMBER.finditer(body):
        if _number(m.group()) not in numbers:
            flags.append({"kind": "number", "text": m.group().rstrip(".,"), "start": m.start(), "end": m.start() + len(m.group().rstrip(".,"))})
    starts = lambda m: body[:m.start()].rstrip()[-1:] in ("", ".", "!", "?", ":", ";", ")", '"', "\u201c")
    caps = [m for m in WORD.finditer(body) if m.group()[0].isupper()]
    named = {fold(m.group()) for m in caps if not starts(m)}         # capitalised mid-sentence somewhere: a name
    run = None
    for m in WORD.finditer(body):
        w, f = m.group(), fold(m.group())
        if f in EN_NUMBERS and _number(str(EN_NUMBERS[f])) not in numbers:
            flags.append({"kind": "number", "text": w, "start": m.start(), "end": m.end()})
        if not w[0].isupper() or f in known or f in lower or f in COMMON:
            run = None
            continue
        kind = "date" if f in MONTHS.values() else "name or place"
        if run and run["kind"] == kind and not body[run["end"]:m.start()].strip():
            run["end"], run["text"], run["words"] = m.end(), body[run["start"]:m.end()], run["words"] + 1
        else:
            run = {"kind": kind, "text": w, "start": m.start(), "end": m.end(), "words": 1, "lead": starts(m) and f not in named}
            flags.append(run)
    # one capitalised word opening a sentence is usually an ordinary word ("Born", "Upon"), unless it is a month or
    # is capitalised mid-sentence elsewhere
    flags = [{k: v for k, v in f.items() if k not in ("words", "lead")} for f in flags
             if not (f.get("lead") and f["words"] == 1 and f["kind"] != "date")]
    return sorted(flags, key=lambda f: f["start"])
