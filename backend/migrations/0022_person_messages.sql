CREATE TABLE IF NOT EXISTS person_messages (
  id TEXT PRIMARY KEY,
  journey_id TEXT NOT NULL,
  sender TEXT NOT NULL CHECK (sender IN ('client', 'staff')),
  staff_email TEXT,
  body TEXT NOT NULL,
  created_at TEXT NOT NULL,
  read_at TEXT
);
CREATE INDEX IF NOT EXISTS person_messages_journey ON person_messages (journey_id, created_at)
