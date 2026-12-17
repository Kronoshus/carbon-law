-- The firm's own document templates (.docx), one row per uploaded version: generation uses the newest of a kind.
CREATE TABLE IF NOT EXISTS doc_templates (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  version INTEGER NOT NULL,
  filename TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  fields_json TEXT NOT NULL,
  uploaded_by TEXT NOT NULL,
  uploaded_at TEXT NOT NULL,
  docx_b64 TEXT NOT NULL,
  UNIQUE (kind, version)
);

-- On-demand generations of a journey's documents (template_id NULL: the built-in starter template).
CREATE TABLE IF NOT EXISTS doc_generations (
  id TEXT PRIMARY KEY,
  journey_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  template_id TEXT,
  template_version INTEGER,
  status TEXT NOT NULL,
  error TEXT,
  flags_json TEXT,
  document_id TEXT,
  requested_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  finished_at TEXT
);

CREATE INDEX IF NOT EXISTS doc_generations_journey ON doc_generations (journey_id);
