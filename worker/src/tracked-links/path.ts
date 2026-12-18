/** A Tracked Link address: `/<store>/<code>` (ADR 0045). */
export interface TrackedLinkPath {
  readonly store: string;
  readonly code: string;
}

export const MAX_STORE_LENGTH = 32;

/** Store slugs are lowercase words joined by hyphens, such as `shopee` or `ali-express`. */
function isStoreSlug(store: string): boolean {
  return store.length <= MAX_STORE_LENGTH && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(store);
}

/** Codes are 8 letters or digits drawn at random by the engine (ADR 0074). */
function isCode(code: string): boolean {
  return /^[A-Za-z0-9]{8}$/.test(code);
}

/**
 * Reads a Tracked Link from a URL path. Returns `null` for any other shape, so the
 * Worker never looks up, records or redirects anything it did not issue.
 */
export function parseTrackedLinkPath(pathname: string): TrackedLinkPath | null {
  const parts = pathname.split("/");
  if (parts.length !== 3 || parts[0] !== "") {
    return null;
  }
  const [, store, code] = parts as [string, string, string];
  return isStoreSlug(store) && isCode(code) ? { store, code } : null;
}
