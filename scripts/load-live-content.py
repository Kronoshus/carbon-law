#!/usr/bin/env python
"""Load the lesson content in aprende/content into the database named by DATABASE_URL, through the app's own import path,
and publish every item. Demo only: a legal item can publish only with an approval, so legal items are approved as
"demo-autopilot", which is NOT an attorney approval. Before real clients, run with --unpublish-demo and have the attorney
approve each legal item in the staff admin (docs/aprende-decisions.md, demo autopilot).

    DATABASE_URL=... python scripts/load-live-content.py [--unpublish-demo]
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

import app  # noqa: F401,E402  (runs the migrations and puts the repo root on the path)
import db  # noqa: E402
from aprende import content  # noqa: E402

DEMO = "demo-autopilot"


def load():
    bundle = content.load_dir(os.path.join(ROOT, "aprende", "content"))
    print(content.import_bundle(bundle, actor=DEMO))
    published = 0
    for lesson in bundle["lessons"]:
        for step in lesson.get("steps") or []:
            for it in step.get("items") or []:
                if it.get("legal"):
                    content.approve(it["id"], attorney=DEMO)
                content.publish(it["id"], actor=DEMO)
                published += 1
    print(f"published {published} items in {len(bundle['lessons'])} lessons")


def unpublish_demo():
    """Back to draft: every published item whose current version was approved only by the demo."""
    rows = db.query("SELECT i.id FROM content_items i JOIN content_approvals a ON a.item_id = i.id AND a.version = i.version "
                    "WHERE i.state = 'published' AND a.attorney = ?", (DEMO,))
    for (iid,) in rows:
        db.execute("UPDATE content_items SET state = 'draft' WHERE id = ?", (iid,))
    app.log_audit(DEMO, "unpublish", "content", "bundle", f"items={len(rows)}")
    print(f"unpublished {len(rows)} demo-approved items")


if __name__ == "__main__":
    unpublish_demo() if "--unpublish-demo" in sys.argv else load()
