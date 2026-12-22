import type { ClickContext } from "./click-context";
import type { TrackedLinkPath } from "./path";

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
