-- 0004: Coupons by store and code, and where each was published (#192, ADR 0071).
-- A discount is an amount in reais or a percentage (discount_kind); minimum, cap and validity are
-- optional. expires_at is the written validity, or a day after first_seen, so "live" and
-- "expired" are queries on it.

CREATE TABLE coupons (
    id INTEGER PRIMARY KEY,
    store TEXT NOT NULL,
    code TEXT NOT NULL,
    discount_kind TEXT NOT NULL CHECK (discount_kind IN ('amount', 'percent')),
    discount TEXT NOT NULL,
    minimum TEXT,
    cap TEXT,
    valid_until TEXT,
    source TEXT NOT NULL,
    post_id TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    ended_at TEXT
);

CREATE INDEX coupons_by_code ON coupons (store, code, id);
CREATE INDEX coupons_by_post ON coupons (source, post_id, id);
CREATE INDEX coupons_open_by_expiry ON coupons (expires_at) WHERE ended_at IS NULL;

CREATE TABLE coupon_publications (
    id INTEGER PRIMARY KEY,
    coupon INTEGER NOT NULL REFERENCES coupons (id),
    destination_id TEXT NOT NULL,
    publication_id TEXT NOT NULL,
    published_at TEXT NOT NULL
);

CREATE INDEX coupon_publications_by_coupon ON coupon_publications (coupon, id);
