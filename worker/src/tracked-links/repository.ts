import type { ClickContext } from "./click-context";
import type { TrackedLinkPath } from "./path";
import type { PublishedOffer } from "./similar";

/**
 * Days a click is kept before the daily cleanup deletes it (ADR 0090, docs/privacy.md).
 */
export const CLICK_RETENTION_DAYS = 395;

/** A Tracked Link as the engine pushed it. */
export interface TrackedLink {
  readonly store: string;
  readonly code: string;
  readonly affiliateUrl: string;
  readonly offerId: string;
  readonly destination: string;
  /** When the Worker first stored the link; an edit of the Offer does not change it. */
  readonly createdAt: string;
}

interface TrackedLinkRow {
  store: string;
  code: string;
  affiliate_url: string;
  offer_id: string;
  destination: string;
  created_at: string;
}

/** Reads one Tracked Link, or `null` when the engine never pushed it. */
export async function findTrackedLink(
  db: D1Database,
  path: TrackedLinkPath,
): Promise<TrackedLink | null> {
  const row = await db
    .prepare(
      "SELECT store, code, affiliate_url, offer_id, destination, created_at FROM tracked_links WHERE store = ?1 AND code = ?2",
    )
    .bind(path.store, path.code)
    .first<TrackedLinkRow>();
  if (row === null) {
    return null;
  }
  return {
    store: row.store,
    code: row.code,
    affiliateUrl: row.affiliate_url,
    offerId: row.offer_id,
    destination: row.destination,
    createdAt: row.created_at,
  };
}

/** A current Offer of the same niche, with the Tracked Link it would open. */
export interface Candidate extends PublishedOffer, TrackedLinkPath {
  readonly affiliateUrl: string;
}

/** Most Offers one page reads to choose its options from. */
export const MAX_CANDIDATES = 200;

const OFFER_COLUMNS =
  "o.title, o.price_text AS priceText, o.link, o.preview_url AS previewUrl, o.first_seen_at AS firstSeenAt, o.updated_at AS updatedAt";

/**
 * Options for a link: its Offer, the start of the period, its Destination and the enabled stores as
 * a JSON array. The stores are filtered here, before the limit, so that Offers of a store that is
 * not enabled never use it up. The conditions on kind and tracked_code are those of the index
 * (migration 0003). The list has no room for a warning, so an Offer that carries one, such as a
 * Promotion whose price looks like a mistake (ADR 0117), is not an option.
 */
export const SELECT_CANDIDATES = `
  SELECT ${OFFER_COLUMNS}, l.store, l.code, l.affiliate_url AS affiliateUrl
  FROM offers o JOIN tracked_links l ON l.store = o.tracked_store AND l.code = o.tracked_code
  WHERE o.niche = (SELECT niche FROM offers WHERE publication_id = ?1)
    AND o.first_seen_at > ?2
    AND o.destination_id = ?3
    AND o.tracked_store IN (SELECT value FROM json_each(?4))
    AND o.tracked_code IS NOT NULL AND o.kind = 'promotion' AND o.warnings = '[]'
  ORDER BY o.first_seen_at DESC
  LIMIT ${String(MAX_CANDIDATES)}`;

/**
 * Reads the Offer behind a link (`null` when it is not stored) and, among the enabled `stores`, the
 * newest Promotions of its niche pushed for the same Destination and first seen after `since`. One
 * round trip; without an enabled store the options are not even asked for.
 */
export async function findOfferAndCandidates(
  db: D1Database,
  link: TrackedLink,
  since: string,
  stores: readonly string[],
): Promise<{ offer: PublishedOffer | null; candidates: Candidate[] }> {
  const statements = [
    db
      .prepare(`SELECT ${OFFER_COLUMNS} FROM offers o WHERE publication_id = ?1`)
      .bind(link.offerId),
  ];
  if (stores.length > 0) {
    statements.push(
      db
        .prepare(SELECT_CANDIDATES)
        .bind(link.offerId, since, link.destination, JSON.stringify(stores)),
    );
  }
  const [offers, candidates] = await db.batch(statements);
  return {
    offer: (offers?.results[0] as PublishedOffer | undefined) ?? null,
    candidates: (candidates?.results ?? []) as Candidate[],
  };
}

/** Records one click on a Tracked Link: which link, Offer and Destination, when, and its context. */
export async function recordClick(
  db: D1Database,
  link: TrackedLink,
  at: Date,
  context: ClickContext,
): Promise<void> {
  await db
    .prepare(
      "INSERT INTO clicks (store, code, offer_id, destination, clicked_at, country, referrer_host, device_class) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)",
    )
    .bind(
      link.store,
      link.code,
      link.offerId,
      link.destination,
      at.toISOString(),
      context.country,
      context.referrerHost,
      context.deviceClass,
    )
    .run();
}

/**
 * Deletes clicks older than `retentionDays` before `now` (privacy note, ADR 0090).
 * Returns how many clicks were deleted.
 */
export async function deleteExpiredClicks(
  db: D1Database,
  now: Date,
  retentionDays: number,
): Promise<number> {
  const cutoff = new Date(now.getTime() - retentionDays * 86_400_000).toISOString();
  const result = await db.prepare("DELETE FROM clicks WHERE clicked_at < ?1").bind(cutoff).run();
  return result.meta.changes;
}
