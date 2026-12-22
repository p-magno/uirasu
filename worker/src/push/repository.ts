import { errorMessage } from "../errors";
import { TIMESTAMP_TOLERANCE_SECONDS } from "./authentication";
import type { OfferPush } from "./validation";

/**
 * Seconds a nonce is kept, counted from its signed timestamp. A timestamp `t` is accepted until
 * `t + TIMESTAMP_TOLERANCE_SECONDS`, whenever the request arrived, so that is the shortest safe
 * retention. The same time again is a margin for a push still on its way to the database, and for
 * clocks that differ between machines.
 */
export const NONCE_RETENTION_SECONDS = 2 * TIMESTAMP_TOLERANCE_SECONDS;

export type StoreResult =
  | { readonly status: "applied" | "stale"; readonly revision: number }
  | { readonly status: "replayed" | "code_taken" };

// Each statement runs in the order of the batch, which is one transaction: any failure undoes all.
const INSERT_NONCE = "INSERT INTO push_nonces (nonce, signed_at) VALUES (?1, ?2)";

// Runs before the Offer is written, so it can still see whether this push is newer. A code that
// belongs to another Offer sets offer_id to NULL, which the column refuses: the batch fails.
const UPSERT_TRACKED_LINK = `
  INSERT INTO tracked_links (store, code, affiliate_url, offer_id, destination, created_at)
  SELECT ?1, ?2, ?3, ?4, ?5, ?6
  WHERE NOT EXISTS (SELECT 1 FROM offers WHERE publication_id = ?4 AND revision >= ?7)
  ON CONFLICT (store, code) DO UPDATE SET
    affiliate_url = excluded.affiliate_url,
    offer_id = CASE WHEN offer_id = excluded.offer_id THEN offer_id END,
    destination = excluded.destination`;

const UPSERT_OFFER = `
  INSERT INTO offers (
    publication_id, revision, schema_version, destination_id, pushed_at, kind, title, price_text,
    link, preview_url, coupon, niche, seller, warnings, details, facts, tracked_store,
    tracked_code, first_seen_at, updated_at
  )
  VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14, ?15, ?16, ?17, ?18, ?19, ?19)
  ON CONFLICT (publication_id) DO UPDATE SET
    revision = excluded.revision,
    schema_version = excluded.schema_version,
    destination_id = excluded.destination_id,
    pushed_at = excluded.pushed_at,
    kind = excluded.kind,
    title = excluded.title,
    price_text = excluded.price_text,
    link = excluded.link,
    preview_url = excluded.preview_url,
    coupon = excluded.coupon,
    niche = excluded.niche,
    seller = excluded.seller,
    warnings = excluded.warnings,
    details = excluded.details,
    facts = excluded.facts,
    tracked_store = excluded.tracked_store,
    tracked_code = excluded.tracked_code,
    updated_at = excluded.updated_at
  WHERE excluded.revision > offers.revision
  RETURNING revision`;

const SELECT_REVISION = "SELECT revision FROM offers WHERE publication_id = ?1";

function statements(
  db: D1Database,
  push: OfferPush,
  signature: { readonly nonce: string; readonly timestamp: number },
  receivedAt: string,
): D1PreparedStatement[] {
  const link = push.tracked_link;
  return [
    db.prepare(INSERT_NONCE).bind(signature.nonce, signature.timestamp),
    ...(link === null
      ? []
      : [
          db
            .prepare(UPSERT_TRACKED_LINK)
            .bind(
              link.store,
              link.code,
              push.link,
              push.publication_id,
              push.destination_id,
              receivedAt,
              push.revision,
            ),
        ]),
    db
      .prepare(UPSERT_OFFER)
      .bind(
        push.publication_id,
        push.revision,
        push.schema_version,
        push.destination_id,
        push.pushed_at,
        push.kind,
        push.title,
        push.price_text,
        push.link,
        push.preview_url,
        push.coupon,
        push.niche,
        push.seller,
        JSON.stringify(push.warnings),
        JSON.stringify(push.details),
        push.facts && JSON.stringify(push.facts),
        link?.store ?? null,
        link?.code ?? null,
        receivedAt,
      ),
    db.prepare(SELECT_REVISION).bind(push.publication_id),
  ];
}

/**
 * Stores a push in one transaction: the nonce, the Tracked Link and the Offer, the last two only
 * when the revision is greater than the stored one. A nonce already used, or a code that belongs
 * to another Offer, undoes everything. Throws when the database fails, also with nothing written.
 */
export async function storePush(
  db: D1Database,
  push: OfferPush,
  signature: { readonly nonce: string; readonly timestamp: number },
  now: Date,
): Promise<StoreResult> {
  let results: D1Result<{ revision: number }>[];
  try {
    results = await db.batch(statements(db, push, signature, now.toISOString()));
  } catch (error) {
    const message = errorMessage(error);
    if (message.includes("UNIQUE constraint failed: push_nonces.nonce")) {
      return { status: "replayed" };
    }
    if (message.includes("NOT NULL constraint failed: tracked_links.offer_id")) {
      return { status: "code_taken" };
    }
    throw error;
  }
  const [upserted, stored] = results.slice(-2);
  return {
    status: upserted?.results.length === 1 ? "applied" : "stale",
    revision: stored?.results[0]?.revision ?? push.revision,
  };
}

/** Deletes the nonces no accepted timestamp can use any more; returns how many. */
export async function deleteExpiredNonces(db: D1Database, now: Date): Promise<number> {
  const cutoff = Math.floor(now.getTime() / 1000) - NONCE_RETENTION_SECONDS;
  const result = await db
    .prepare("DELETE FROM push_nonces WHERE signed_at < ?1")
    .bind(cutoff)
    .run();
  return result.meta.changes;
}
