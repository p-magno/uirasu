/** Bindings the Worker receives from `wrangler.jsonc`, and its secrets. */
export interface Env {
  DB: D1Database;
  /**
   * Secret shared with the engine that signs each push (ADR 0110). Set with
   * `wrangler secret put PUSH_SECRET`; without it the push endpoint answers 503.
   */
  PUSH_SECRET?: string;
}
