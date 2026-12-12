-- 0001: price history, offers by post, publications, and persistent deduplication (#31).
-- Times are UTC ISO 8601 text with microseconds, so text order is time order.
-- Amounts are exact decimal text; amount_key is the normalized amount used for equality.

CREATE TABLE discovered_products (
    product_key TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    market_country TEXT NOT NULL,
    market_currency TEXT NOT NULL,
    market_locale TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);

CREATE TABLE price_observations (
    id INTEGER PRIMARY KEY,
    product_key TEXT NOT NULL REFERENCES discovered_products (product_key),
    source TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    amount TEXT NOT NULL,
    amount_key TEXT NOT NULL,
    currency TEXT NOT NULL,
    exclude_from_baseline INTEGER NOT NULL CHECK (exclude_from_baseline IN (0, 1)),
    UNIQUE (product_key, source, observed_at, amount_key, currency)
);

CREATE INDEX price_observations_baseline
    ON price_observations (product_key, currency, exclude_from_baseline, observed_at);

CREATE TABLE offer_posts (
    source TEXT NOT NULL,
    post_id TEXT NOT NULL,
    posted_at TEXT NOT NULL,
    offer TEXT NOT NULL,
    admitted INTEGER NOT NULL DEFAULT 0 CHECK (admitted IN (0, 1)),
    PRIMARY KEY (source, post_id)
);

CREATE TABLE publications (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    post_id TEXT NOT NULL,
    destination_id TEXT NOT NULL,
    publication_id TEXT NOT NULL,
    published_at TEXT NOT NULL,
    UNIQUE (source, post_id, destination_id),
    FOREIGN KEY (source, post_id) REFERENCES offer_posts (source, post_id)
);

CREATE TABLE dedup_admissions (
    product_key TEXT NOT NULL,
    amount_key TEXT NOT NULL,
    currency TEXT NOT NULL,
    admitted_at TEXT NOT NULL,
    PRIMARY KEY (product_key, amount_key, currency)
);
