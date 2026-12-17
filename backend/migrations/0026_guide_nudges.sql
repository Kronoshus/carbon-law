-- 0026: the guide's push state per client (backend/aprende/guide.py): the step last nudged, how many nudges went out
-- for it without progress (the back-off), when the last one went out, and the step staff were last alerted about.
CREATE TABLE IF NOT EXISTS guide_nudges (
  journey_id TEXT PRIMARY KEY,
  route TEXT NOT NULL,
  sent INTEGER NOT NULL DEFAULT 0,
  last_at TEXT,
  staff_route TEXT
)
