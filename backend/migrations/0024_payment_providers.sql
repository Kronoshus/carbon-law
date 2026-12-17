-- 0024: payment providers (Stripe or LawPay). Rows before this are Stripe's. charge_id is the provider's payment id
-- (Stripe payment_intent, LawPay charge id) for refunds, and charging_at holds a LawPay session while its charge is in flight.
ALTER TABLE checkout_sessions ADD COLUMN provider TEXT NOT NULL DEFAULT 'stripe';
ALTER TABLE checkout_sessions ADD COLUMN charging_at TEXT;
ALTER TABLE payments ADD COLUMN provider TEXT NOT NULL DEFAULT 'stripe';
ALTER TABLE payments ADD COLUMN charge_id TEXT;
ALTER TABLE refunds ADD COLUMN provider_refund_id TEXT
