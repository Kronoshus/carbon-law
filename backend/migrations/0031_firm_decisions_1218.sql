-- 0031: the firm's decisions of 2026-12-18 (Kevin).
-- No daily lesson limit: the lessons_per_day setting is gone (a client may take as many lessons a day as she wants).
DELETE FROM settings WHERE key = 'lessons_per_day';
-- Data is kept seven years (2557 days, leap days included): the unpaid-data retention sweep waits that long.
UPDATE settings SET value_json = '{"unpaid_personal_data_days": 2557}', updated_by = 'migration', updated_at = CURRENT_TIMESTAMP
WHERE key = 'retention';
