"""Documents from the firm's own templates (Word .docx), filled with the client's answers (Tus datos).

A template marks what to fill with placeholders in its text:
  {{nombre}}         a field: the client's answer to that Tus datos question, copied exactly (no AI)
  {{ai: what to write}}  a passage the AI writes from the client's answers only, following the instruction
A field the client has not answered, and any fact the AI does not have, becomes a yellow
[ATTORNEY TO COMPLETE: ...] item; the AI never guesses. Then the made-up-output check (carbon_intake.ungrounded) flags
every name, number, date or place in the AI's text that is in neither the client's answers nor the template, and those
flags are highlighted in the document and listed for the attorney. Every document is a DRAFT for attorney review,
stored attorney-only in the review queue; the client sees nothing until the attorney approves it.

The .docx is edited as text: placeholders may be split across Word runs, so each paragraph's text is matched as a whole
and only the <w:t> elements of a placeholder are rewritten. Everything else in the file (styles, numbering, fonts,
headers) is the firm's and stays as it is."""
import asyncio
import base64
import datetime
import hashlib
import html
import io
import json
import logging
import os
import re
import uuid
import zipfile

import app as backend_app
import db
from ai import ModelError
from aprende import datos, jobs, journey, legacy, sources
from aprende.notify import notify_staff
from carbon_intake import BANNER, UNTRUSTED, docx as markdown_docx, looping, ungrounded, unverified_cites

KINDS = {"will": "Last will and testament", "pourover": "Pour-over will", "trust": "Revocable living trust",
         "poa": "Financial power of attorney", "ahcd": "Advance health care directive"}
FIELDS = {q["id"]: q["en"] for q in datos.QUESTIONS}
MAX_BYTES = 5 * 1024 * 1024
STARTERS = os.path.join(os.path.dirname(__file__), "starter_templates")
NOTICE = ("Not an executed or execution-ready legal instrument. Filled from the client's Tus datos answers; passages "
          "written by AI are limited to those answers. Yellow items are facts to complete; green items are terms to confirm; "
          "blue marks a name, number, date or place the AI wrote that is not in the client's answers or the template: check it.")
PLACEHOLDER = re.compile(r"\{\{\s*(?:ai\s*:\s*(?P<ai>[^{}\x00]+?)|(?P<field>[A-Za-z_]\w*))\s*\}\}")
T = re.compile(r"<w:t(?:\s[^>]*?)?(?:/>|>(.*?)</w:t>)", re.S)
RUN = re.compile(r"<w:r(?:\s[^>]*)?>")
LATER_IN_RPR = re.compile(r"<w:(?:u|effect|bdr|shd|fitText|vertAlign|rtl|cs|em|lang|eastAsianLayout|specVanish|oMath|rPrChange)[\s/>]")
COLORS = {"todo": "yellow", "confirm": "green", "flag": "cyan"}
log = logging.getLogger("aprende.docgen")


class TemplateError(ValueError):
    """The upload is not a template we can fill; the message says why, for staff."""


class AiNotConfigured(RuntimeError):
    pass


class AiDeclined(RuntimeError):
    """The client said no to AI (the no-AI path): a template with {{ai: ...}} passages cannot be used for them."""


def kind_for(code, codes):
    """The template a journey document code uses: a will is a pour-over will when the client also has a trust."""
    return "pourover" if code == "will" and "trust" in codes else code


def model_client():
    if not (os.environ.get("REFLECTION_API_KEY") or os.environ.get("BEAM_API_KEY")):
        raise AiNotConfigured("AI drafting is not set up on the server: set REFLECTION_API_KEY (or BEAM_API_KEY) "
                              "and restart. Templates without {{ai: ...}} passages still fill without it.")
    from ai.beam import BeamClient
    return BeamClient()


# ---------------------------------------------------------------- reading and writing the .docx text

def _parts(raw):
    """The XML parts that hold text: the body, headers and footers."""
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise TemplateError("This file is not a Word document (.docx).")
    names = [n for n in z.namelist() if re.fullmatch(r"word/(document|header\d*|footer\d*)\.xml", n)]
    if "word/document.xml" not in names:
        raise TemplateError("This file is not a Word document (.docx).")
    return z, {n: z.read(n).decode("utf-8") for n in names}


def _nodes(xml):
    """The <w:t> elements in order, and their text joined, with \x00 between paragraphs."""
    nodes, text, last, pos = [], [], 0, 0
    for m in T.finditer(xml):
        if nodes and "</w:p>" in xml[last:m.start()]:
            text.append("\x00")
            pos += 1
        value = html.unescape(m.group(1) or "")
        nodes.append({"m": m, "text": value, "start": pos, "end": pos + len(value)})
        text.append(value)
        pos += len(value)
        last = m.end()
    return nodes, "".join(text)


def plain_text(xml):
    """A part's text, one line per paragraph (line breaks inside a paragraph kept)."""
    lines = []
    for para in re.findall(r"<w:p[\s>].*?</w:p>", xml, re.S):
        line = "".join(html.unescape(m.group(1) or "") if m.group(0).startswith("<w:t") else "\n"
                       for m in re.finditer(r"<w:t(?:\s[^>]*?)?(?:/>|>(.*?)</w:t>)|<w:br\b[^>]*/>", para, re.S)).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def placeholders(raw):
    """[(kind, value, paragraph)] for every placeholder, in document order: kind "field" or "ai", and the paragraph's
    text with this placeholder shown as [[BLANK]] (the AI's context)."""
    _, parts = _parts(raw)
    out = []
    for xml in parts.values():
        _, text = _nodes(xml)
        for m in PLACEHOLDER.finditer(text):
            a, b = text.rfind("\x00", 0, m.start()) + 1, text.find("\x00", m.end())
            para = text[a:m.start()] + "[[BLANK]]" + text[m.end():b if b >= 0 else len(text)]
            out.append(("ai", m.group("ai").strip(), para) if m.group("ai") else ("field", m.group("field"), para))
    return out


def check_template(raw):
    """What the template fills (its fields and the number of AI passages) and the sections it cites that are not on the
    verified list (approval stays blocked while a draft cites one), or TemplateError naming what to fix."""
    if len(raw) > MAX_BYTES:
        raise TemplateError("The template is larger than 5 MB.")
    found = placeholders(raw)
    unknown = sorted({v for k, v, _ in found if k == "field" and v not in FIELDS})
    if unknown:
        raise TemplateError("Unknown field(s): " + ", ".join("{{" + u + "}}" for u in unknown)
                            + ". Use a Tus datos question id, for example {{nombre}}, or {{ai: instruction}}.")
    if any("{{" in t or "}}" in t for t in (PLACEHOLDER.sub("", _nodes(x)[1]) for x in _parts(raw)[1].values())):
        raise TemplateError("A placeholder is not closed or not valid: each {{ needs a matching }} on the same paragraph.")
    return {"fields": sorted({v for k, v, _ in found if k == "field"}), "ai": sum(1 for k, _, _ in found if k == "ai"),
            "unverified_cites": unverified_cites(" ".join(_nodes(x)[1] for x in _parts(raw)[1].values()))}


def _highlight(rpr, color):
    rpr = re.sub(r"<w:highlight\b[^>]*/>", "", rpr) or "<w:rPr></w:rPr>"
    mark = f'<w:highlight w:val="{color}"/>'
    later = LATER_IN_RPR.search(rpr)
    at = later.start() if later else rpr.rindex("</w:rPr>")
    return rpr[:at] + mark + rpr[at:]


def _t(text):
    pieces = [html.escape(p, quote=False) for p in text.split("\n")]
    return '<w:t xml:space="preserve">' + '</w:t><w:br/><w:t xml:space="preserve">'.join(pieces) + "</w:t>"


def _render(xml, node, segments):
    """New XML for one <w:t>: plain segments stay in its run, highlighted ones get a run of their own."""
    if all(style is None for _, style in segments):
        return _t("".join(text for text, _ in segments))
    run = None
    for run in RUN.finditer(xml, 0, node["m"].start()):
        pass
    rpr = ""
    if run:
        after = xml[run.end():node["m"].start()]
        if after.startswith("<w:rPr>"):
            rpr = after[:after.index("</w:rPr>") + len("</w:rPr>")]
    out = []
    for text, style in segments:
        if not text:
            continue
        if style is None:
            out.append(_t(text))
        else:
            out.append(f"</w:r><w:r>{_highlight(rpr, COLORS[style])}{_t(text)}</w:r><w:r>{rpr}")
    return "".join(out) or _t("")


def _fill(xml, replace):
    """Replace every placeholder in one XML part; `replace(match)` gives the segments [(text, style)] to put in."""
    nodes, text = _nodes(xml)
    matches = list(PLACEHOLDER.finditer(text))
    if not matches:
        return xml
    out, pos = [], 0
    for n in nodes:
        segs, cursor = [], n["start"]
        for m in matches:
            if m.end() <= n["start"] or m.start() >= n["end"]:
                continue
            if m.start() > cursor:
                segs.append((text[cursor:m.start()], None))
            if n["start"] <= m.start() < n["end"]:
                segs.extend(replace(m))
            cursor = max(cursor, min(m.end(), n["end"]))
        if cursor == n["start"] and not segs:
            continue                                                     # untouched
        segs.append((text[cursor:n["end"]], None))
        out.append(xml[pos:n["m"].start()])
        out.append(_render(xml, n, segs))
        pos = n["m"].end()
    out.append(xml[pos:])
    return "".join(out)


def _segments(text, flags=()):
    """Open items and flagged spans of a passage as highlighted segments."""
    marks = [(m.start(), m.end(), "confirm" if "CONFIRM" in m.group()[:20] else "todo")
             for m in re.finditer(r"\[ATTORNEY TO (?:COMPLETE|CONFIRM)[^\]]*\]", text)]
    marks += [(f["start"], f["end"], "flag") for f in flags]
    out, pos = [], 0
    for a, b, style in sorted(marks):
        if a < pos:
            continue
        out += [(text[pos:a], None), (text[a:b], style)]
        pos = b
    return out + [(text[pos:], None)]


def _paragraph(text, color=None, bold=False):
    rpr = ("<w:rPr>" + ("<w:b/>" if bold else "") + (f'<w:color w:val="{color}"/>' if color else "") + "</w:rPr>")
    return f'<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r>{rpr}{_t(text)}</w:r></w:p>'


def _label(xml, check):
    """The notice and the check's summary at the top of the body, after the draft label (added when the template lacks it)."""
    at = re.search(r"<w:body>", xml).end()
    lines = _paragraph(NOTICE) + _paragraph(check, None, True)
    first = re.search(r"<w:p[\s>].*?</w:p>", xml[at:], re.S)
    if first and BANNER in "".join(n["text"] for n in _nodes(first.group())[0]):
        at += first.end()
    elif BANNER not in "".join(n["text"] for n in _nodes(xml)[0]):
        lines = _paragraph(BANNER, "C00000", True) + lines
    return xml[:at] + lines + xml[at:]


# ---------------------------------------------------------------- templates: the firm's uploads, else the starter

def starter(kind):
    """The built-in starter template (not firm-approved) for a kind, as .docx bytes."""
    md = open(os.path.join(STARTERS, f"{kind}.md"), encoding="utf-8").read()
    return markdown_docx(md, KINDS[kind])


def _template_row(r):
    return {"id": r[0], "kind": r[1], "version": r[2], "filename": r[3], "sha256": r[4],
            "fields": json.loads(r[5]), "uploaded_by": r[6], "uploaded_at": r[7]}


COLS = "id, kind, version, filename, sha256, fields_json, uploaded_by, uploaded_at"


def versions(kind):
    return [_template_row(r) for r in db.query(f"SELECT {COLS} FROM doc_templates WHERE kind = ? ORDER BY version DESC", (kind,))]


def template_bytes(template_id):
    rows = db.query("SELECT docx_b64 FROM doc_templates WHERE id = ?", (template_id,))
    return base64.b64decode(rows[0][0]) if rows else None


def add_template(kind, filename, raw, actor):
    """A new version of the kind's template; the newest version is the one generation uses."""
    info = check_template(raw)
    tid = str(uuid.uuid4())
    with db.transaction() as conn:
        n = (conn.execute("SELECT MAX(version) FROM doc_templates WHERE kind = ?", (kind,)).fetchone()[0] or 0) + 1
        conn.execute(f"INSERT INTO doc_templates ({COLS}, docx_b64) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (tid, kind, n, filename, hashlib.sha256(raw).hexdigest(), json.dumps(info), actor,
                      journey._now_iso(), base64.b64encode(raw).decode()))
    return versions(kind)[0]


def current(kind):
    """The template generation uses now: the newest upload, else None (the starter)."""
    v = versions(kind)
    return v[0] if v else None


# ---------------------------------------------------------------- generation

def _client_data(qs):
    lines = [f"- [{q['id']}] {q['text']}\n  Client: {q['answer'] if q['status'] == 'answered' else '(no answer)'}" for q in qs]
    return "<client_data>\n" + "\n".join(lines).replace("</client_data>", "") + "\n</client_data>"


def system_prompt(name):
    return f"""You fill one blank in a draft {name.lower()} for a California estate-planning attorney at Carbon Law \
Group. The attorney reviews every word; the draft is never given to the client as it stands. {UNTRUSTED}

Write only the words that replace [[BLANK]] in the paragraph you are shown, in formal legal English that fits the \
sentence around it, following the firm's instruction for this blank.

Rules:
- Use only facts the client gave in <client_data>. The client may have answered in Spanish: translate into English, \
but copy every name of a person, organization or place exactly as the client wrote it.
- Never invent, assume or complete a name, relationship, number, amount, share, percentage, age, date, address or place. \
Where the instruction needs a fact the client did not give, or gave unclearly or inconsistently, write \
[ATTORNEY TO COMPLETE: what is needed] in its place.
- Do not cite statutes, cases or regulations. Give no legal advice.
- Plain text only: no markdown, no headings, no notes or commentary, no quotation marks around your answer. When the \
blank holds a list, put each item on its own line lettered (A), (B), (C); sub-items (i), (ii); further sub-items (a), (b).
- After your words, on a last line by itself, write [[USED: ...]] with the ids in square brackets in <client_data> of \
every answer whose facts you used, separated by commas, for example [[USED: nombre, albacea]], or [[USED: none]]. \
That line is removed before the attorney reads the draft."""


def _ask(client, name, kind, instruction, para, data):
    user = (f"Document: {name}\nParagraph: {para}\nInstruction for [[BLANK]]: {instruction}\n\n{data}")
    async def one():
        reply = await client.complete(system=system_prompt(name), messages=[{"role": "user", "content": user}],
                                      max_tokens=3000, purpose=f"draft-docgen-{kind}")
        text, used = sources.used_line((reply.text or "").strip())
        text = re.sub(r"^#+\s*|\*\*", "", text, flags=re.M).strip()
        if not text or len(text) > 8000 or looping(text):
            raise ModelError("unusable reply")
        return text, used
    return one(), user


async def _gather(coros):
    gate = asyncio.Semaphore(4)

    async def limited(c):
        async with gate:
            try:
                return await c
            except ModelError as e:
                return e
    return await asyncio.gather(*(limited(c) for c in coros))


def fill(raw, kind, qs, client=None):
    """The filled .docx, its text, the flags, an AI record (hashes only) and the source links (which of the client's
    answers each AI passage used, as the model named them, for the attorney only: sources.py), from the template and the
    client's Tus datos questions in English (datos.get_datos(j, "en")["questions"])."""
    z, parts = _parts(raw)
    by_id = {q["id"]: q for q in qs}
    name = KINDS[kind]
    blocks = [(v, para) for k, v, para in placeholders(raw) if k == "ai"]
    answers = [q["answer"] for q in qs if q["status"] == "answered" and q["answer"]]
    template_text = " ".join(_nodes(x)[1] for x in parts.values())
    written, flags, requests, links = [], [], [], []
    if blocks:
        client = client or model_client()
        data = _client_data(qs)
        asks = [_ask(client, name, kind, instruction, para, data) for instruction, para in blocks]
        requests = [user for _, user in asks]
        replies = asyncio.run(_gather([coro for coro, _ in asks]))
        for (instruction, _), reply in zip(blocks, replies):
            if isinstance(reply, Exception):
                written.append((f"[ATTORNEY TO COMPLETE: the AI could not write this part: {instruction}]", []))
                flags.append({"kind": "AI failed", "text": instruction, "context": ""})
                continue
            reply, used = reply
            links.append((reply, used))
            found = ungrounded(reply, answers + [template_text])
            flags += [{"kind": f["kind"], "text": f["text"],
                       "context": reply[max(0, f["start"] - 60):f["end"] + 60].replace("\n", " ")} for f in found]
            written.append((reply, found))
    queue = list(written)                                   # the AI passages, in the order _fill meets them

    def replace(m):
        if m.group("ai"):
            return _segments(*queue.pop(0))
        q = by_id.get(m.group("field"))
        if q and q["status"] == "answered" and q["answer"]:
            return [(q["answer"], None)]
        why = "the client skipped this question" if q and q["status"] == "skipped" else "not answered yet"
        return [(f"[ATTORNEY TO COMPLETE: {FIELDS[m.group('field')]} ({why})]", "todo")]

    filled = {n: _fill(x, replace) for n, x in parts.items()}
    flags += [{"kind": "unverified citation", "text": f"section {c}", "context": ""}
              for c in unverified_cites(" ".join(t for t, _ in written))]
    links = sources.named(qs, links)
    check = ("Made-up output check: nothing to verify." if not flags else
             f"Made-up output check: {len(flags)} item(s) to verify (highlighted in blue, and listed in the review screen).")
    filled["word/document.xml"] = _label(filled["word/document.xml"], check)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for item in z.infolist():
            out.writestr(item, filled[item.filename].encode("utf-8") if item.filename in filled else z.read(item.filename))
    sha = lambda s: hashlib.sha256(s.encode()).hexdigest()
    record = {"provider": "reflection", "model": getattr(client, "model", None),
              "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
              "workflow": f"aprende/docgen-{kind}", "request_hash": sha(json.dumps(requests, ensure_ascii=False)),
              "response_hash": sha(json.dumps([t for t, _ in written], ensure_ascii=False)),
              "build_id": sha(system_prompt(name))[:16]} if blocks else None
    return buf.getvalue(), plain_text(filled["word/document.xml"]), flags, record, links


def request(jid, code, actor):
    """Queue one generation for a journey's document code (will, trust, poa, ahcd). Returns the generation row."""
    j = journey.get_journey(jid)
    codes = j["documents"]["confirmed"] or j["documents"]["tentative"] or []
    kind = kind_for(code, codes)
    tpl = current(kind)
    raw = template_bytes(tpl["id"]) if tpl else starter(kind)
    if any(k == "ai" for k, _, _ in placeholders(raw)):
        if journey.office(j["facts"]):
            raise AiDeclined("This client said no to AI: this template has AI passages. Fill it by hand and upload the "
                             "draft, or use a template without {{ai: ...}} passages.")
        model_client()                                                       # AiNotConfigured, before anything queues
    gid = str(uuid.uuid4())
    db.execute("INSERT INTO doc_generations (id, journey_id, kind, template_id, template_version, status, requested_by, created_at) "
               "VALUES (?, ?, ?, ?, ?, 'queued', ?, ?)", (gid, jid, kind, tpl and tpl["id"], tpl and tpl["version"], actor, journey._now_iso()))
    jobs.enqueue("generate_document", f"generate_document:{gid}", {"generation_id": gid})
    return generation(gid)


GEN_COLS = "id, journey_id, kind, template_id, template_version, status, error, flags_json, document_id, requested_by, created_at, finished_at"


def _gen_row(r):
    g = dict(zip(GEN_COLS.split(", "), r))
    g["flags"] = json.loads(g.pop("flags_json") or "[]")
    g["name"] = KINDS[g["kind"]]
    g["replaced"] = (backend_app.documents.get(g["document_id"]) or {}).get("status") == "Superseded"
    return g


def generation(gid):
    rows = db.query(f"SELECT {GEN_COLS} FROM doc_generations WHERE id = ?", (gid,))
    return _gen_row(rows[0]) if rows else None


def generations(jid):
    return [_gen_row(r) for r in db.query(f"SELECT {GEN_COLS} FROM doc_generations WHERE journey_id = ? ORDER BY created_at DESC, id", (jid,))]


def _finish(gid, status, error=None, flags=None, document_id=None):
    db.execute("UPDATE doc_generations SET status = ?, error = ?, flags_json = ?, document_id = ?, finished_at = ? WHERE id = ?",
               (status, error, json.dumps(flags or []), document_id, journey._now_iso(), gid))


def store(jid, kind, raw, content, flags, record, links):
    """A new attorney-only version in the review queue; earlier drafts of the same document waiting for review are superseded."""
    j = journey.get_journey(jid)
    mid = j.get("matter_id") or legacy.ensure_matter(j)
    name = KINDS[kind]
    with backend_app._request_lock:
        for d in list(backend_app.documents.values()):
            if d.get("journey_id") == jid and d.get("name") == name and d.get("attorney_only") and d.get("status") == "Attorney Review":
                d["status"] = "Superseded"
        backend_app.save_data()
    doc = legacy.add_document_version(mid, jid, name, {
        "status": "Attorney Review", "attorney_only": True, "content": content, "flags": flags,
        "ai_record": record, "docx_b64": base64.b64encode(raw).decode()})
    sources.save(doc["id"], jid, links)
    return doc


def handle(job):
    gid = job["payload"]["generation_id"]
    g = generation(gid)
    if not g or g["status"] in ("done", "failed"):
        return
    db.execute("UPDATE doc_generations SET status = 'running' WHERE id = ?", (gid,))
    j = journey.get_journey(g["journey_id"])
    raw = template_bytes(g["template_id"]) if g["template_id"] else starter(g["kind"])
    try:
        out, content, flags, record, links = fill(raw, g["kind"], datos.get_datos(j, "en")["questions"])
    except (AiNotConfigured, TemplateError) as e:
        _finish(gid, "failed", str(e))
        return
    except Exception:
        log.exception("generation %s failed", gid)
        _finish(gid, "failed", "Generation failed on the server. Try again; if it fails again, tell the developer.")
        notify_staff("Documento fallido", f"Expediente {g['journey_id']}: no se pudo generar un documento.")
        return
    doc = store(g["journey_id"], g["kind"], out, content, flags, record, links)
    _finish(gid, "done", None, flags, doc["id"])


jobs.register("generate_document", handle)
