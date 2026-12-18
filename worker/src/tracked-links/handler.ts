import type { Env } from "../env";
import { errorMessage } from "../errors";
import { clickContextOf } from "./click-context";
import { parseTrackedLinkPath } from "./path";
import { allowedRedirectUrl, type StoreHosts } from "./redirect-policy";
import { findTrackedLink, recordClick } from "./repository";

export interface TrackedLinkDeps {
  readonly storeHosts: StoreHosts;
  readonly now: () => Date;
  readonly log: (message: string, fields: Record<string, string>) => void;
  /** Keeps the click record running after the redirect is sent (`ExecutionContext.waitUntil`). */
  readonly waitUntil: (promise: Promise<unknown>) => void;
}

/** Headers every Tracked Link answer carries: never cached, never indexed. */
function noStore(): Record<string, string> {
  return { "Cache-Control": "no-store", "X-Robots-Tag": "noindex" };
}

function plainText(status: number, body: string, headers: Record<string, string> = {}): Response {
  return new Response(body, {
    status,
    headers: { ...noStore(), "Content-Type": "text/plain; charset=utf-8", ...headers },
  });
}

/** Answer when the database cannot be read: nothing is recorded and nothing redirects. */
export function unavailable(): Response {
  return plainText(503, "Service unavailable\n", { "Retry-After": "60" });
}

export function notFound(): Response {
  return plainText(404, "Not found\n");
}

/**
 * Answers a Tracked Link: redirects (HTTP 302) to the stored Affiliate Link at once and
 * records the click in the background (ADR 0045). Returns `null` when the path is not a Tracked Link, so the
 * router can try other routes. Anything unknown or not allowed answers 404 and never
 * redirects. A failed click record still redirects: the visitor keeps the deal. When the
 * link cannot be read, it answers 503 and records nothing.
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
    return plainText(405, "Method not allowed\n", { Allow: "GET, HEAD" });
  }
  let link;
  try {
    link = await findTrackedLink(env.DB, path);
  } catch (error) {
    deps.log("link_lookup_failed", { store: path.store, error: errorMessage(error) });
    return unavailable();
  }
  if (link === null) {
    return notFound();
  }
  const target = allowedRedirectUrl(link.store, link.affiliateUrl, deps.storeHosts);
  if (target === null) {
    return notFound();
  }
  if (request.method === "GET") {
    const record = recordClick(env.DB, link, deps.now(), clickContextOf(request)).catch(
      (error: unknown) => {
        deps.log("click_record_failed", {
          store: link.store,
          code: link.code,
          error: errorMessage(error),
        });
      },
    );
    deps.waitUntil(record);
  }
  return new Response(null, {
    status: 302,
    headers: { ...noStore(), Location: target.href },
  });
}
