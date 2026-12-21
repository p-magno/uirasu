import type { StoreHosts } from "./redirect-policy";

/**
 * Stores whose links go through Tracked Links, with the hosts their Affiliate Links use.
 *
 * Empty on purpose: a store enters only in a pull request that cites the reading of its
 * affiliate program's linking rules (ADR 0045, FR-003). Amazon stays out until the
 * product API (ADR 0064); Mercado Livre and Magalu go out untagged for now (ADR 0061).
 */
export const STORE_HOSTS: StoreHosts = Object.freeze({});
