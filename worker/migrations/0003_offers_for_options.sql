-- The current options an old Tracked Link's page offers (ADR 0112): the newest products of a
-- niche that have a Tracked Link. The query repeats these conditions, or SQLite skips the index.
CREATE INDEX offers_for_options ON offers (niche, first_seen_at DESC)
WHERE tracked_code IS NOT NULL AND kind IN ('promotion', 'possible_price_bug');
