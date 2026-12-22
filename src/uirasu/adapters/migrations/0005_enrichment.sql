CREATE TABLE enrichment_cache (
    cache_key TEXT PRIMARY KEY,
    expires REAL NOT NULL,
    store TEXT,
    niche TEXT,
    confidence REAL,
    summary TEXT
);
CREATE TABLE enrichment_spend (
    day TEXT PRIMARY KEY,
    usd TEXT NOT NULL
);
