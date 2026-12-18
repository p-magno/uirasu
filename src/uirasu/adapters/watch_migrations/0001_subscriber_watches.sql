-- 0001: subscriber-owned watches in their own store (ADR 0076, issue #202).
-- This file is never the editorial state file: the application id marks it as a watch store.

PRAGMA application_id = 1430868567;

CREATE TABLE subscriber_watches (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    name TEXT NOT NULL,
    market_country TEXT NOT NULL,
    market_currency TEXT NOT NULL,
    market_locale TEXT NOT NULL,
    required_words TEXT NOT NULL,
    excluded_words TEXT NOT NULL,
    max_price TEXT,
    niches TEXT NOT NULL,
    retailers TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'paused')),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX subscriber_watches_by_owner ON subscriber_watches (owner_id, created_at, id);

CREATE INDEX subscriber_watches_by_status ON subscriber_watches (status);

-- One row per client request id, so a repeated request returns its first result.
CREATE TABLE watch_requests (
    owner_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    watch_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (owner_id, request_id)
);
