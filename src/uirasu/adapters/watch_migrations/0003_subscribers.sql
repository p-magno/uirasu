-- 0003: the pilot's subscriber registry (ADR 0086, ADR 0087, issue #207).
-- owner_id is a random id of our own; the Telegram user id lives only in this table.
-- Rows are personal data: they never go to logs or to the editorial state.

CREATE TABLE subscribers (
    owner_id TEXT PRIMARY KEY,
    telegram_id INTEGER NOT NULL UNIQUE CHECK (telegram_id > 0),
    joined_at TEXT NOT NULL,
    stopped_at TEXT,
    blocked_at TEXT,
    -- When they last showed they do not block the bot; an older block report is ignored.
    unblocked_at TEXT
);
