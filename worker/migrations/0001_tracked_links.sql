-- Tracked Links and their clicks (ADR 0045, ADR 0089).
-- A click keeps which link, Offer and Destination, when, the country code, the referrer's
-- host and a device class. Never the IP address, the User-Agent or the full referrer.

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
  clicked_at TEXT NOT NULL,
  country TEXT,
  referrer_host TEXT,
  device_class TEXT NOT NULL CHECK (device_class IN ('mobile', 'desktop', 'tablet', 'bot', 'unknown'))
);

CREATE INDEX clicks_by_offer ON clicks (offer_id, clicked_at);
CREATE INDEX clicks_by_destination ON clicks (destination, clicked_at);
CREATE INDEX clicks_by_time ON clicks (clicked_at);
