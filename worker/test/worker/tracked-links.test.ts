import { env } from "cloudflare:workers";
import { describe, expect, it } from "vitest";
import worker from "../../src/index";
import { handleTrackedLink, type TrackedLinkDeps } from "../../src/tracked-links/handler";

const AFFILIATE_URL = "https://s.shop.example/product/42?sub_id=telegram-general";
const CLICK_TIME = new Date("2026-12-18T12:34:56.000Z");

const deps = (overrides: Partial<TrackedLinkDeps> = {}): TrackedLinkDeps => ({
  storeHosts: { shop: ["s.shop.example"] },
  now: () => CLICK_TIME,
  log: () => undefined,
  ...overrides,
});

async function pushLink(store: string, code: string, affiliateUrl: string): Promise<void> {
  await env.DB.prepare(
    "INSERT INTO tracked_links (store, code, affiliate_url, offer_id, destination, created_at) VALUES (?1, ?2, ?3, 'offer-1', 'telegram-general', '2026-12-18T00:00:00Z')",
  )
    .bind(store, code, affiliateUrl)
    .run();
}

async function clicks(): Promise<Record<string, unknown>[]> {
  const { results } = await env.DB.prepare(
    "SELECT store, code, offer_id, destination, clicked_at FROM clicks ORDER BY id",
  ).all();
  return results;
}

const get = (path: string, method = "GET"): Request<unknown, IncomingRequestCfProperties> =>
  new Request(`https://uirasu.example.workers.dev${path}`, {
    method,
    redirect: "manual",
  });

describe("Tracked Link", () => {
  it("records the click and redirects (302) to the stored Affiliate Link", async () => {
    await pushLink("shop", "k3T9xQ2a", AFFILIATE_URL);

    const response = await handleTrackedLink(get("/shop/k3T9xQ2a"), env, deps());

    expect(response?.status).toBe(302);
    expect(response?.headers.get("Location")).toBe(AFFILIATE_URL);
    expect(response?.headers.get("Cache-Control")).toBe("no-store");
    expect(await clicks()).toEqual([
      {
        store: "shop",
        code: "k3T9xQ2a",
        offer_id: "offer-1",
        destination: "telegram-general",
        clicked_at: "2026-12-18T12:34:56.000Z",
      },
    ]);
  });

  it("records one click per visit", async () => {
    await pushLink("shop", "k3T9xQ2a", AFFILIATE_URL);

    await handleTrackedLink(get("/shop/k3T9xQ2a"), env, deps());
    await handleTrackedLink(get("/shop/k3T9xQ2a"), env, deps());

    expect(await clicks()).toHaveLength(2);
  });

  it("redirects a HEAD request without counting it as a click", async () => {
    await pushLink("shop", "k3T9xQ2a", AFFILIATE_URL);

    const response = await handleTrackedLink(get("/shop/k3T9xQ2a", "HEAD"), env, deps());

    expect(response?.status).toBe(302);
    expect(await clicks()).toEqual([]);
  });

  it("still redirects when the click cannot be recorded", async () => {
    await pushLink("shop", "k3T9xQ2a", AFFILIATE_URL);
    await env.DB.exec("DROP TABLE clicks");
    const logged: string[] = [];

    const response = await handleTrackedLink(
      get("/shop/k3T9xQ2a"),
      env,
      deps({ log: (message) => void logged.push(message) }),
    );

    expect(response?.status).toBe(302);
    expect(logged).toEqual(["click_record_failed"]);
  });

  it("refuses methods other than GET and HEAD", async () => {
    const response = await handleTrackedLink(get("/shop/k3T9xQ2a", "POST"), env, deps());

    expect(response?.status).toBe(405);
    expect(response?.headers.get("Allow")).toBe("GET, HEAD");
  });

  it("leaves paths that are not Tracked Links to the other routes", async () => {
    expect(await handleTrackedLink(get("/"), env, deps())).toBeNull();
    expect(await handleTrackedLink(get("/shop"), env, deps())).toBeNull();
  });
});

describe("Worker entry point", () => {
  it("answers 404 for a path no route serves", async () => {
    const response = await worker.fetch(get("/"), env);

    expect(response.status).toBe(404);
  });

  it("sends no store through Tracked Links until its rules are read", async () => {
    await pushLink("shop", "k3T9xQ2a", AFFILIATE_URL);

    const response = await worker.fetch(get("/shop/k3T9xQ2a"), env);

    expect(response.status).toBe(404);
    expect(response.headers.get("Location")).toBeNull();
    expect(await clicks()).toEqual([]);
  });
});
