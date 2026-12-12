-- 0002: what the engine needs about a post after a restart (#118, ADR 0038).
-- The seller data of each post (JSON, or NULL when the Source gave none), the comments received
-- under it, and the alert each publication carried (NULL columns for publications made before).

ALTER TABLE offer_posts ADD COLUMN seller TEXT;

CREATE TABLE post_comments (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    post_id TEXT NOT NULL,
    posted_at TEXT NOT NULL,
    text TEXT NOT NULL,
    FOREIGN KEY (source, post_id) REFERENCES offer_posts (source, post_id)
);

CREATE INDEX post_comments_by_post ON post_comments (source, post_id, id);

CREATE TABLE publication_alerts (
    publication INTEGER PRIMARY KEY REFERENCES publications (id),
    kind TEXT NOT NULL,
    curated_item_id TEXT,
    anomaly_amount TEXT,
    anomaly_currency TEXT,
    anomaly_samples INTEGER
);
