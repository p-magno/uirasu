import type { Env } from "./env";
import { errorMessage } from "./errors";
import { log } from "./log";
import { handlePush } from "./push/handler";
import { deleteExpiredNonces } from "./push/repository";
import { handleTrackedLink, notFound } from "./tracked-links/handler";
import { CLICK_RETENTION_DAYS, deleteExpiredClicks } from "./tracked-links/repository";
import { STORE_HOSTS } from "./tracked-links/stores";

/**
 * Routes, tried in order. The Storefront and link-in-bio pages (#141) join this list.
 */
type Route = (request: Request, env: Env, ctx: ExecutionContext) => Promise<Response | null>;

const routes: readonly Route[] = [
  (request, env) => handlePush(request, env, { now: () => new Date(), log }),
  (request, env, ctx) =>
    handleTrackedLink(request, env, {
      storeHosts: STORE_HOSTS,
      now: () => new Date(),
      log,
      waitUntil: (promise) => {
        ctx.waitUntil(promise);
      },
    }),
];

// The only export: the Workers runtime takes every other one for a handler and does not start.
export default {
  async fetch(request, env, ctx): Promise<Response> {
    for (const route of routes) {
      const response = await route(request, env, ctx);
      if (response !== null) {
        return response;
      }
    }
    return notFound();
  },

  /**
   * Daily cleanup (cron in `wrangler.jsonc`): clicks older than the retention period and
   * signature nonces that can no longer be replayed go. One failure does not stop the other.
   */
  async scheduled(controller, env): Promise<void> {
    const now = new Date(controller.scheduledTime);
    const cleanups = [
      // The 395-day promise of docs/privacy.md must never fail in silence.
      ["click_cleanup_failed", () => deleteExpiredClicks(env.DB, now, CLICK_RETENTION_DAYS)],
      ["nonce_cleanup_failed", () => deleteExpiredNonces(env.DB, now)],
    ] as const;
    const failures: unknown[] = [];
    for (const [message, cleanup] of cleanups) {
      try {
        await cleanup();
      } catch (error) {
        log(message, { error: errorMessage(error) });
        failures.push(error);
      }
    }
    if (failures.length > 0) {
      throw failures[0];
    }
  },
} satisfies ExportedHandler<Env>;
