import type { Env } from "./env";
import { errorMessage } from "./errors";
import { log } from "./log";
import { handleTrackedLink, notFound } from "./tracked-links/handler";
import { CLICK_RETENTION_DAYS, deleteExpiredClicks } from "./tracked-links/repository";
import { STORE_HOSTS } from "./tracked-links/stores";

/**
 * Routes, tried in order. The Storefront and link-in-bio pages (#141) and the
 * authenticated push endpoint (#142) join this list.
 */
type Route = (request: Request, env: Env, ctx: ExecutionContext) => Promise<Response | null>;

const routes: readonly Route[] = [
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

  /** Daily cleanup (cron in `wrangler.jsonc`): clicks older than the retention period go. */
  async scheduled(controller, env): Promise<void> {
    try {
      await deleteExpiredClicks(env.DB, new Date(controller.scheduledTime), CLICK_RETENTION_DAYS);
    } catch (error) {
      // The 395-day promise of docs/privacy.md must never fail in silence.
      log("click_cleanup_failed", { error: errorMessage(error) });
      throw error;
    }
  },
} satisfies ExportedHandler<Env>;
