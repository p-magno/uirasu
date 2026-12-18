// Sabotage cases (#140, SC-002): whatever the request or the stored row, the Worker
// never redirects to a URL outside the store's own hosts.
import { env } from "cloudflare:workers";
import { describe, expect, it } from "vitest";
import { handleTrackedLink } from "../../src/tracked-links/handler";

const deps = {
  storeHosts: { shop: ["s.shop.example"] },
  now: () => new Date("2026-12-18T00:00:00Z"),
  log: () => undefined,
  waitUntil: () => undefined,
};

async function pushLink(store: string, code: string, affiliateUrl: string): Promise<void> {
  await env.DB.prepare(
    "INSERT INTO tracked_links (store, code, affiliate_url, offer_id, destination, created_at) VALUES (?1, ?2, ?3, 'offer-1', 'telegram-general', '2026-12-18T00:00:00Z')",
  )
    .bind(store, code, affiliateUrl)
    .run();
}

const visit = (path: string) =>
  handleTrackedLink(new Request(`https://uirasu.example.workers.dev${path}`), env, deps);

describe("open redirect sabotage", () => {
  it.each(["/shop/zzzzzzzz", "/other/k3T9xQ2a", "/shop/k3T9xQ2a?to=https://evil.example"])(
    "an unknown code never redirects: %s",
    async (path) => {
      const response = await visit(path);
      expect(response?.status ?? 404).toBe(404);
      expect(response?.headers.get("Location") ?? null).toBeNull();
    },
  );

  it.each([
    "/shop/https:%2F%2Fevil.example",
    "//evil.example/k3T9xQ2a",
    "/shop/k3T9xQ2a/https://evil.example",
    "/shop/..%2Fevil",
  ])("a path carrying a URL is not a Tracked Link: %s", async (path) => {
    const response = await visit(path);
    expect(response?.headers.get("Location") ?? null).toBeNull();
  });

  it.each([
    "https://evil.example/product",
    "http://s.shop.example/product",
    "https://s.shop.example.evil.example/product",
    "https://user:pass@s.shop.example/product",
    "https://s.shop.example:8443/product",
    "javascript:alert(1)",
    "//evil.example",
    "not a url",
  ])("a stored link outside the store's hosts never redirects: %s", async (target) => {
    await pushLink("shop", "k3T9xQ2a", target);

    const response = await visit("/shop/k3T9xQ2a");

    expect(response?.status).toBe(404);
    expect(response?.headers.get("Location")).toBeNull();
  });
});
