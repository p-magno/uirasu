import type { TrackedLinkPath } from "./path";

/** A Tracked Link as the engine pushed it. */
export interface TrackedLink {
  readonly store: string;
  readonly code: string;
  readonly affiliateUrl: string;
  readonly offerId: string;
  readonly destination: string;
}

interface TrackedLinkRow {
  store: string;
  code: string;
  affiliate_url: string;
  offer_id: string;
  destination: string;
}

/** Reads one Tracked Link, or `null` when the engine never pushed it. */
export async function findTrackedLink(
  db: D1Database,
  path: TrackedLinkPath,
): Promise<TrackedLink | null> {
  const row = await db
    .prepare(
      "SELECT store, code, affiliate_url, offer_id, destination FROM tracked_links WHERE store = ?1 AND code = ?2",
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
  };
}

/** Records one click on a Tracked Link: which link, Offer and Destination, and when. */
export async function recordClick(db: D1Database, link: TrackedLink, at: Date): Promise<void> {
  await db
    .prepare(
      "INSERT INTO clicks (store, code, offer_id, destination, clicked_at) VALUES (?1, ?2, ?3, ?4, ?5)",
    )
    .bind(link.store, link.code, link.offerId, link.destination, at.toISOString())
    .run();
}
