import type { Env } from "./env";
import { handleTrackedLink, notFound } from "./tracked-links/handler";
import { deleteExpiredClicks } from "./tracked-links/repository";
import { STORE_HOSTS } from "./tracked-links/stores";

/**
 * Days a click is kept before the daily cleanup deletes it. PROPOSED in #140 and waiting
 * for the owner's decision (ADR 0089, docs/privacy.md).
 */
export const CLICK_RETENTION_DAYS = 395;

/** Structured log line without secrets (quality standard, item 17). */
export function log(message: string, fields: Record<string, string>): void {
  console.error(JSON.stringify({ level: "error", message, ...fields }));
}

/**
 * Routes, tried in order. The Storefront and link-in-bio pages (#141) and the
 * authenticated push endpoint (#142) join this list.
 */
type Route = (request: Request, env: Env) => Promise<Response | null>;

const routes: readonly Route[] = [
  (request, env) =>
    handleTrackedLink(request, env, { storeHosts: STORE_HOSTS, now: () => new Date(), log }),
];

export default {
  async fetch(request, env): Promise<Response> {
    for (const route of routes) {
      const response = await route(request, env);
      if (response !== null) {
        return response;
      }
    }
    return notFound();
  },

  /** Daily cleanup (cron in `wrangler.jsonc`): clicks older than the retention period go. */
  async scheduled(controller, env): Promise<void> {
    await deleteExpiredClicks(env.DB, new Date(controller.scheduledTime), CLICK_RETENTION_DAYS);
  },
} satisfies ExportedHandler<Env>;
