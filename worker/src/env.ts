/** Bindings the Worker receives from `wrangler.jsonc`, and its secrets. */
export interface Env {
  DB: D1Database;
  /** Days a Tracked Link redirects before it opens a page: 1 to 365 (ADR 0112). */
  TRACKED_LINK_PERIOD_DAYS?: string;
  /**
   * Secret shared with the engine that signs each push (ADR 0110). Set with
   * `wrangler secret put PUSH_SECRET`; without it the push endpoint answers 503.
   */
  PUSH_SECRET?: string;
}
