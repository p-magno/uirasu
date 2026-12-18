-- 0002: the owner's alert text of a subscriber watch (ADR 0077, issue #204).
-- NULL keeps the default alert line, so existing watches are unchanged.

ALTER TABLE subscriber_watches ADD COLUMN message_template TEXT;
