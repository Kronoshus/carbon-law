-- Attorney-only notes on a draft: the client's answers each AI-written paragraph used (aprende/sources.py), one row per
-- document version. Kept out of the document records so no client or legacy document list ever carries them.
CREATE TABLE IF NOT EXISTS draft_sources (
  document_id TEXT PRIMARY KEY,
  journey_id TEXT NOT NULL,
  sources_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

-- The Spanish courtesy translation of an approved English document (aprende/courtesy.py), one row per English document
-- version. The client sees it only once status = 'approved' (by the attorney, a reviewer the attorney named, or the demo
-- autopilot in demo mode).
CREATE TABLE IF NOT EXISTS courtesy_copies (
  document_id TEXT PRIMARY KEY,
  journey_id TEXT NOT NULL,
  lang TEXT NOT NULL,
  status TEXT NOT NULL,
  units_json TEXT,
  content TEXT,
  docx_b64 TEXT,
  flags_json TEXT,
  error TEXT,
  reviewer_id TEXT,
  approved_by TEXT,
  approved_at TEXT,
  ai_record_json TEXT,
  requested_at TEXT NOT NULL,
  finished_at TEXT
);

CREATE INDEX IF NOT EXISTS courtesy_copies_journey ON courtesy_copies (journey_id);
