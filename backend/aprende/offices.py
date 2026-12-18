"""The firm's offices, phone and office hours, from aprende/src/core/office.json (the app reads the same file). A client
signs at the office they choose when booking the signing; a booking made before there were two offices is at the default
(Chino Hills)."""
import json
import os
import re
import unicodedata

with open(os.path.join(os.path.dirname(__file__), "..", "..", "aprende", "src", "core", "office.json"), encoding="utf-8") as _f:
    FIRM = json.load(_f)
OFFICES = {o["id"]: o for o in FIRM["offices"]}
DEFAULT = FIRM["default_office"]
PHONE = FIRM["phone"]


def get(office_id):
    return OFFICES.get(office_id or DEFAULT) or OFFICES[DEFAULT]


def map_link(office_id):
    o = get(office_id)
    return "https://maps.google.com/?q=" + "+".join(f"{o['street']} {o['city']}".replace(",", "").split())


def place(office_id, lang):
    o = get(office_id)
    lead = "La firma es en la oficina" if lang == "es" else "The signing is at the office"
    return f"{lead}: {FIRM['name']}, {o['street']}, {o['city']}"


def _plain(text):
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return " " + re.sub(r"[^a-z0-9]+", " ", text).strip() + " "


def suggest(where):
    """The office closer to where the client lives (their answer to "what city, county and state do you live in"), or None
    when the answer does not say: a ZIP code first (longest matching prefix), then a city, then a county; when two offices
    match, the place named first wins."""
    text = _plain(where)
    for z in re.findall(r" (9\d{4}) ", text):
        best = max(((len(p), oid) for oid, o in OFFICES.items() for p in o["near"]["zips"] if z.startswith(p)), default=None)
        if best:
            return best[1]
    for level in ("cities", "counties"):
        found = [(text.find(f" {name} "), oid) for oid, o in OFFICES.items() for name in o["near"][level] if f" {name} " in text]
        if found:
            return min(found)[1]
    return None
