import type { Env } from "../env";
import { errorMessage } from "../errors";
import { clickContextOf } from "./click-context";
import { oldLinkPage, STYLE } from "./old-link-page";
import { parseTrackedLinkPath } from "./path";
import { DEFAULT_PERIOD_DAYS, isPeriodOver, periodDaysOf, periodStart } from "./period";
import { allowedRedirectUrl, type StoreHosts } from "./redirect-policy";
import {
  findOfferAndCandidates,
  findTrackedLink,
  recordClick,
  type TrackedLink,
} from "./repository";
import { selectSimilar } from "./similar";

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

/** Nothing may load, run, be framed or be sent; the page adds only its own style. */
const LOCKED_POLICY =
  "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";

/** Headers of every answer with a body: locked down, and silent about where the visitor was. */
function bodyHeaders(): Record<string, string> {
  return {
    ...noStore(),
    "Content-Security-Policy": LOCKED_POLICY,
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
  };
}

function plainText(status: number, body: string, headers: Record<string, string> = {}): Response {
  return new Response(body, {
    status,
    headers: { ...bodyHeaders(), "Content-Type": "text/plain; charset=utf-8", ...headers },
  });
}

/** Answer when the database cannot be read: nothing is recorded and nothing redirects. */
export function unavailable(): Response {
  return plainText(503, "Service unavailable\n", { "Retry-After": "60" });
}

export function notFound(): Response {
  return plainText(404, "Not found\n");
}

/** The configured period, or the default one with a log line: a bad value never breaks a link. */
function periodDays(env: Env, deps: TrackedLinkDeps): number {
  const days = periodDaysOf(env.TRACKED_LINK_PERIOD_DAYS);
  if (days === null) {
    deps.log("tracked_link_period_invalid", {
      value: env.TRACKED_LINK_PERIOD_DAYS ?? "missing",
      used: String(DEFAULT_PERIOD_DAYS),
    });
  }
  return days ?? DEFAULT_PERIOD_DAYS;
}

/** Headers of the page: the only thing its policy allows is its own style, by hash. */
async function pageHeaders(): Promise<Record<string, string>> {
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(STYLE));
  const source = btoa(String.fromCharCode(...new Uint8Array(hash)));
  return {
    ...bodyHeaders(),
    "Content-Type": "text/html; charset=utf-8",
    "Content-Security-Policy": `${LOCKED_POLICY}; style-src 'sha256-${source}'`,
  };
}

/**
 * The page of a link past its period (ADR 0112). It records nothing: only its button is a click.
 * A link whose Offer is not stored gets the page without the product's name and price.
 */
async function answerOldLink(
  method: string,
  env: Env,
  deps: TrackedLinkDeps,
  link: TrackedLink,
  since: string,
): Promise<Response> {
  let found;
  try {
    found = await findOfferAndCandidates(env.DB, link, since, Object.keys(deps.storeHosts));
  } catch (error) {
    deps.log("old_link_page_failed", {
      store: link.store,
      code: link.code,
      error: errorMessage(error),
    });
    return unavailable();
  }
  const { offer, candidates } = found;
  const allowed = candidates.filter(
    ({ store, affiliateUrl }) => allowedRedirectUrl(store, affiliateUrl, deps.storeHosts) !== null,
  );
  const html = oldLinkPage(link, offer, offer === null ? [] : selectSimilar(offer, allowed));
  return new Response(method === "HEAD" ? null : html, { headers: await pageHeaders() });
}

/**
 * Answers a Tracked Link: redirects (HTTP 302) to the stored Affiliate Link at once and
 * records the click in the background (ADR 0045). Past its period the link opens a page instead,
 * whose button comes back with `?go=1` and redirects as before (ADR 0112). Returns `null` when the path is not a Tracked Link, so the
 * router can try other routes. Anything unknown or not allowed answers 404 and never
 * redirects. A failed click record still redirects: the visitor keeps the deal. When the
 * link cannot be read, it answers 503 and records nothing.
 */
export async function handleTrackedLink(
  request: Request,
  env: Env,
  deps: TrackedLinkDeps,
): Promise<Response | null> {
  const url = new URL(request.url);
  const path = parseTrackedLinkPath(url.pathname);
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
  if (url.searchParams.get("go") !== "1") {
    const now = deps.now();
    const days = periodDays(env, deps);
    if (isPeriodOver(link.createdAt, now, days)) {
      return answerOldLink(request.method, env, deps, link, periodStart(now, days));
    }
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
