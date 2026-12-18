-- 0028: the sign-in email also carries a 6-digit code, for the screen the client already has open (the link may open in
-- another browser). The code belongs to the same magic_links row: using the link or the code uses the row. Only a salted
-- scrypt hash of the code is stored. Five wrong codes end the row (code_tries). Wrong codes are also counted per address
-- (sign_in_code_failures, deleted after a day) to limit guessing across many emails.
ALTER TABLE magic_links ADD COLUMN code_hash TEXT;
ALTER TABLE magic_links ADD COLUMN code_tries INTEGER NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS sign_in_code_failures (
  ip_hash TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sign_in_code_failures_ip ON sign_in_code_failures (ip_hash, created_at)
