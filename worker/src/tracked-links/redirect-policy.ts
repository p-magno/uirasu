/** Hosts each store's Affiliate Links may point to, keyed by store slug. */
export type StoreHosts = Readonly<Record<string, readonly string[]>>;

/**
 * Says whether a stored Affiliate Link may be the target of a redirect for `store`.
 *
 * The target must be an `https` URL without credentials whose host is one of the
 * store's own hosts. A store missing from `storeHosts` never redirects, so a link
 * pushed for a store whose linking rules were not read (ADR 0045) stays inert, and
 * a tampered push cannot turn the Worker into an open redirect.
 */
export function isAllowedRedirect(store: string, target: string, storeHosts: StoreHosts): boolean {
  if (!Object.hasOwn(storeHosts, store)) {
    return false;
  }
  let url: URL;
  try {
    url = new URL(target);
  } catch {
    return false;
  }
  if (url.protocol !== "https:" || url.username !== "" || url.password !== "" || url.port !== "") {
    return false;
  }
  return storeHosts[store]?.includes(url.hostname) === true;
}
