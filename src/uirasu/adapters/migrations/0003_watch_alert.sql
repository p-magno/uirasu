-- 0003: keyword watchlist alert state (ADR 0038, ADR 0068).
-- Records which WatchRule triggered a WATCH_MATCH publication so Phase 2 edits survive restarts.

ALTER TABLE publication_alerts ADD COLUMN watch_rule_id TEXT;
