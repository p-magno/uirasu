/** Hosts each store's Affiliate Links may point to, keyed by store slug. */
export type StoreHosts = Readonly<Record<string, readonly string[]>>;

/**
 * Returns the URL a stored Affiliate Link redirects to for `store`, or `null` when it may not.
 *
 * The target must be an `https` URL without credentials whose host is one of the
 * store's own hosts. A store missing from `storeHosts` never redirects, so a link
 * pushed for a store whose linking rules were not read (ADR 0045) stays inert, and
 * a tampered push cannot turn the Worker into an open redirect. The caller redirects to
 * the returned URL's `href`, never to the stored text: the parser drops surrounding
 * spaces, tabs and line breaks and percent-encodes non-ASCII characters, so the
 * `Location` header is always valid.
 */
export function allowedRedirectUrl(
  store: string,
  target: string,
  storeHosts: StoreHosts,
): URL | null {
  if (!Object.hasOwn(storeHosts, store)) {
    return null;
  }
  let url: URL;
  try {
    url = new URL(target);
  } catch {
    return null;
  }
  if (url.protocol !== "https:" || url.username !== "" || url.password !== "" || url.port !== "") {
    return null;
  }
  return storeHosts[store]?.includes(url.hostname) === true ? url : null;
}
