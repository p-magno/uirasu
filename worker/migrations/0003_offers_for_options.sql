-- The current options an old Tracked Link's page offers (ADR 0112): the newest Promotions of a
-- niche, pushed for one Destination, that have a Tracked Link. The query repeats the conditions of
-- WHERE, or SQLite skips the index.
CREATE INDEX offers_for_options ON offers (destination_id, niche, first_seen_at DESC)
WHERE tracked_code IS NOT NULL AND kind = 'promotion';
