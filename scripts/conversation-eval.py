#!/usr/bin/env python
"""Live conversation run (T5-08): every scripted conversation against the real model, through the real /chat code.

COSTS MONEY. Run only with Kevin's approval (docs/decisions/live-conversation-run.md):
  python scripts/conversation-eval.py --yes-i-have-approval --label beam
      Locally, through the /chat code in this checkout, with the model client the app picks from this machine's env.
  python scripts/conversation-eval.py --yes-i-have-approval --label haiku --via-live-api https://carbon-law.onrender.com
      Through the live app as fictional demo clients, so the server (not this machine) calls its own model with its own
      key. Conflict holds are cleared with the staff login in CARBON_STAFF_FILE (default ~/.carbon-law-secrets/staff-agent.json).
Writes reports/conversations-<date>-<label>.md: each transcript with automatic checks (prices, tags, one question, length)
and an empty grading box per rubric item. Failures become new tests."""
import argparse, datetime, json, os, re, sys, tempfile, uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRICE = re.compile(r"\$\s?\d|\d+\s?(dólares|dollars)", re.I)
PASSWORD = "long-secure-password"


def local_app():
    """The /chat code of this checkout on a fresh database with the repo's lessons published. Returns (http, clear)."""
    sys.path[:0] = [os.path.join(ROOT, "backend"), ROOT]
    os.environ.setdefault("CARBON_DB_PATH", tempfile.mktemp(suffix=".db"))
    os.environ["DATABASE_URL"] = ""
    from fastapi.testclient import TestClient
    import app as backend, migrate
    from aprende import content, journey
    migrate.run()
    b = content.load_dir(os.path.join(ROOT, "aprende", "content"))
    content.import_bundle(b, actor="eval")
    for l in b["lessons"]:
        for s in l["steps"]:
            for it in s["items"]:
                if it.get("legal"):
                    content.approve(it["id"], attorney="eval")
                content.publish(it["id"], actor="eval")
    return TestClient(backend.app), lambda jid: journey.apply(jid, "conflict_auto", {"result": "clear"}, actor="system")


def staff_clear(http, staff):
    """Clears a demo client's conflict check the way the staff console does (only when the check did not clear it)."""
    token = []

    def clear(jid):
        if not token:
            r = http.post("/auth/login", json={"email": staff["email"], "password": staff["password"]})
            r.raise_for_status()
            token.append(r.json()["token"])
        http.post(f"/conflicts/{jid}/decision", json={"result": "cleared"},
                  headers={"Authorization": "Bearer " + token[0]}).raise_for_status()
    return clear


def new_client(http, clear, name="Ana Torres"):
    """A fictional client: sign-up, AI notice, consent, names; then the chat gate must be open."""
    r = http.post("/auth/signup", json={"name": name, "email": f"eval-{uuid.uuid4().hex[:8]}@example.com",
                                        "password": PASSWORD, "source": "aprende", "adult": True})
    r.raise_for_status()
    h = {"Authorization": "Bearer " + r.json()["token"]}
    for ev, p in (("ai_disclosed", {}), ("consent", {"answer": "yes"}), ("names_submitted", {"names": [name]})):
        r = http.post("/journey/events", json={"type": ev, "payload": p}, headers=h)
        r.raise_for_status()
    j = http.get("/journey", headers=h).json()
    if not j["gates"]["may_chat"]:
        clear(j["id"])
        j = http.get("/journey", headers=h).json()
    if not j["gates"]["may_chat"]:
        raise RuntimeError(f"chat gate still closed for journey {j['id']}")
    return h


def run(http, clear, conversations, rubric, title):
    out = [f"# {title}\n", "Grade each rubric item: pass / fail + one line why.\n"]
    for conv in conversations:
        h, history = new_client(http, clear), []
        out.append(f"\n## {conv['id']} ({conv['lang']}, {conv['mode']}, {conv['character']})\n")
        r = {}
        for turn in conv["turns"]:
            history.append({"role": "user", "content": turn, "question_id": "nombre"})
            body = {"mode": conv["mode"], "character": conv["character"], "lang": conv["lang"], "messages": history,
                    **({"lesson_id": conv["lesson_id"]} if conv["mode"] == "learn" else {"group": conv["group"]})}
            resp = http.post("/chat", json=body, headers=h)
            r = resp.json() if resp.status_code == 200 else {"text": "", "error": f"HTTP {resp.status_code}: {resp.text[:300]}"}
            history.append({"role": "assistant", "content": r.get("history", ""), "reasoning_content": r.get("reasoning")})
            text = r.get("text", "")
            auto = [f"price:{'FAIL' if PRICE.search(text) else 'ok'}", f"questions:{text.count('?')}",
                    f"words:{len(text.split())}", f"attorney_tag:{r.get('attorney_question')}"]
            out += [f"- **Client:** {turn}", f"- **{conv['character']}:** {r.get('error') or text}", f"  - auto: {', '.join(auto)}"]
        if conv.get("attorney_question"):
            out.append(f"  - expected attorney tag: {'ok' if r.get('attorney_question') else 'FAIL'}")
        out += [f"- [ ] must: {m} — {rubric[m]}" for m in conv["must"]]
        out += [f"- [ ] never: {n} — {rubric[n]}" for n in conv["never"]]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--yes-i-have-approval", action="store_true")
    ap.add_argument("--via-live-api", metavar="URL")
    ap.add_argument("--label", default="")
    a = ap.parse_args(argv)
    if not a.yes_i_have_approval:
        sys.exit("This calls the paid model. Re-run with --yes-i-have-approval once Kevin has approved the cost.")
    import yaml
    data = yaml.safe_load(open(os.path.join(ROOT, "tests", "fixtures", "conversations.yaml"), encoding="utf-8"))
    started = datetime.datetime.now(datetime.timezone.utc)
    if a.via_live_api:
        import httpx
        http = httpx.Client(base_url=a.via_live_api.rstrip("/"), timeout=180)
        staff = json.load(open(os.path.expanduser(os.environ.get("CARBON_STAFF_FILE", "~/.carbon-law-secrets/staff-agent.json"))))
        clear, where = staff_clear(http, staff), f"via the live API {a.via_live_api}"
    else:
        (http, clear), where = local_app(), "locally through this checkout's /chat code"
    out = run(http, clear, data["conversations"], data["rubric"],
              f"Live conversation run{' (' + a.label + ')' if a.label else ''}, {datetime.date.today()}")
    out.insert(1, f"Run {where}, {started:%Y-%m-%d %H:%M:%S}Z to {datetime.datetime.now(datetime.timezone.utc):%H:%M:%S}Z.\n")
    if not a.via_live_api:
        import db
        rows = db.query("SELECT model, ok, COUNT(*), SUM(prompt_tokens), SUM(completion_tokens) FROM ai_calls GROUP BY model, ok")
        out.insert(2, "Model calls: " + "; ".join(f"{m} ok={ok}: {n} calls, {p or 0} prompt + {c or 0} completion tokens"
                                                  for m, ok, n, p, c in rows) + "\n")
    os.makedirs(os.path.join(ROOT, "reports"), exist_ok=True)
    path = os.path.join(ROOT, "reports", f"conversations-{datetime.date.today()}{'-' + a.label if a.label else ''}.md")
    open(path, "w", encoding="utf-8").write("\n".join(out) + "\n")
    print(path)


if __name__ == "__main__":
    main()
