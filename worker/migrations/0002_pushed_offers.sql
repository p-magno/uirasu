-- Offers the engine pushes to the Storefront, and the single-use numbers of their signatures
-- (ADR 0110). An Offer is one row that keeps only its newest revision. Nothing here is about a
-- visitor.

CREATE TABLE offers (
  publication_id TEXT NOT NULL PRIMARY KEY,
  revision INTEGER NOT NULL,
  schema_version TEXT NOT NULL,
  destination_id TEXT NOT NULL,
  pushed_at TEXT NOT NULL,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  price_text TEXT NOT NULL,
  link TEXT,
  preview_url TEXT,
  coupon TEXT,
  niche TEXT,
  seller TEXT,
  warnings TEXT NOT NULL, -- JSON array of texts
  details TEXT NOT NULL, -- JSON array of texts
  facts TEXT, -- JSON object of the contract
  tracked_store TEXT,
  tracked_code TEXT,
  first_seen_at TEXT NOT NULL, -- when the Worker first received the Offer; never changes
  updated_at TEXT NOT NULL -- when the Worker applied the stored revision
) WITHOUT ROWID;

CREATE TABLE push_nonces (
  nonce TEXT NOT NULL PRIMARY KEY,
  signed_at INTEGER NOT NULL -- the signed timestamp, Unix seconds
) WITHOUT ROWID;

CREATE INDEX push_nonces_by_time ON push_nonces (signed_at);
