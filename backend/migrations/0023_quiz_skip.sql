-- 0023: quizzes are optional, lessons are mandatory. An attempt may be a skip (no answer, never correct), and the
-- server records which explanations a client has seen: a lesson completes only when all of them were seen.
ALTER TABLE item_attempts ADD COLUMN skipped INTEGER NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS item_views (
  journey_id TEXT NOT NULL,
  item_id TEXT NOT NULL,
  seen_at TEXT NOT NULL,
  PRIMARY KEY (journey_id, item_id)
);
