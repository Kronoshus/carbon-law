-- 0032: the payment plan (Kevin, 2026-12-18): 4 payments, one every 3 months, through a Stripe subscription that a
-- subscription schedule ends after the 4th charge. One row per plan checkout. amounts_json is fixed when the client
-- chooses the plan (the last payment absorbs the cents). subscription_id is set when the first payment goes through.
CREATE TABLE IF NOT EXISTS payment_plans (
  session_id TEXT PRIMARY KEY,
  journey_id TEXT NOT NULL,
  amounts_json TEXT NOT NULL,
  subscription_id TEXT UNIQUE,
  started_on TEXT,
  schedule_id TEXT,
  scheduling_at TEXT,
  status TEXT NOT NULL DEFAULT 'active',
  failed_invoice TEXT,
  created_at TEXT NOT NULL
);
-- each installment is a payments row: the checkout session's id for the first, the Stripe invoice id for the others
ALTER TABLE payments ADD COLUMN plan_id TEXT
