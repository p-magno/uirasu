-- Tracked Links and their clicks (ADR 0045; schema proposed in ADR 0074).
-- A click keeps only which link, Offer and Destination, and when: no IP, user agent or referrer.

CREATE TABLE tracked_links (
  store TEXT NOT NULL,
  code TEXT NOT NULL,
  affiliate_url TEXT NOT NULL,
  offer_id TEXT NOT NULL,
  destination TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (store, code)
) WITHOUT ROWID;

CREATE TABLE clicks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  store TEXT NOT NULL,
  code TEXT NOT NULL,
  offer_id TEXT NOT NULL,
  destination TEXT NOT NULL,
  clicked_at TEXT NOT NULL
);

CREATE INDEX clicks_by_offer ON clicks (offer_id, clicked_at);
CREATE INDEX clicks_by_destination ON clicks (destination, clicked_at);
