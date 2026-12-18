import type { Env } from "../env";
import { clickContextOf } from "./click-context";
import { parseTrackedLinkPath } from "./path";
import { allowedRedirectUrl, type StoreHosts } from "./redirect-policy";
import { findTrackedLink, recordClick } from "./repository";

export interface TrackedLinkDeps {
  readonly storeHosts: StoreHosts;
  readonly now: () => Date;
  readonly log: (message: string, fields: Record<string, string>) => void;
}

const NO_STORE = { "Cache-Control": "no-store", "X-Robots-Tag": "noindex" };

export function notFound(): Response {
  return new Response("Not found\n", {
    status: 404,
    headers: { ...NO_STORE, "Content-Type": "text/plain; charset=utf-8" },
  });
}

/**
 * Answers a Tracked Link: records the click, then redirects (HTTP 302) to the stored
 * Affiliate Link (ADR 0045). Returns `null` when the path is not a Tracked Link, so the
 * router can try other routes. Anything unknown or not allowed answers 404 and never
 * redirects. A failed click record still redirects: the visitor keeps the deal.
 */
export async function handleTrackedLink(
  request: Request,
  env: Env,
  deps: TrackedLinkDeps,
): Promise<Response | null> {
  const path = parseTrackedLinkPath(new URL(request.url).pathname);
  if (path === null) {
    return null;
  }
  if (request.method !== "GET" && request.method !== "HEAD") {
    return new Response("Method not allowed\n", {
      status: 405,
      headers: { ...NO_STORE, Allow: "GET, HEAD" },
    });
  }
  const link = await findTrackedLink(env.DB, path);
  const target =
    link === null ? null : allowedRedirectUrl(link.store, link.affiliateUrl, deps.storeHosts);
  if (link === null || target === null) {
    return notFound();
  }
  if (request.method === "GET") {
    try {
      await recordClick(env.DB, link, deps.now(), clickContextOf(request));
    } catch (error) {
      deps.log("click_record_failed", {
        store: link.store,
        code: link.code,
        error: error instanceof Error ? error.message : String(error),
      });
    }
  }
  return new Response(null, {
    status: 302,
    headers: { ...NO_STORE, Location: target.href },
  });
}
