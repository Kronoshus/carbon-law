-- 0027: one-time sign-in links (onboarding by email). Only the SHA-256 of the token is stored. A row is used once, expires
-- after 15 minutes, and is deleted a day after it was made. lang and theme are what
-- the person chose before asking. Asking requires the 18+ attestation, so every link carries it.
CREATE TABLE IF NOT EXISTS magic_links (
  token_hash TEXT PRIMARY KEY,
  email TEXT NOT NULL,
  ip_hash TEXT NOT NULL,
  lang TEXT NOT NULL,
  theme TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  used_at TEXT
);
CREATE INDEX IF NOT EXISTS magic_links_email ON magic_links (email, created_at);
CREATE INDEX IF NOT EXISTS magic_links_ip ON magic_links (ip_hash, created_at)
