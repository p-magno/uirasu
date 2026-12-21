// Sabotage cases (#140, SC-002): whatever the request or the stored row, the Worker
// never redirects to a URL outside the store's own hosts.
import { env } from "cloudflare:workers";
import { describe, expect, it } from "vitest";
import { handleTrackedLink } from "../../src/tracked-links/handler";

const pending: Promise<unknown>[] = [];

const deps = {
  storeHosts: { shop: ["s.shop.example"] },
  now: () => new Date("2026-12-18T00:00:00Z"),
  log: () => undefined,
  waitUntil: (promise: Promise<unknown>) => void pending.push(promise),
};

async function clickCount(): Promise<number> {
  await Promise.all(pending.splice(0));
  const row = await env.DB.prepare("SELECT COUNT(*) AS n FROM clicks").first<{ n: number }>();
  return row?.n ?? -1;
}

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

  it("a 404 for an unknown code records no click", async () => {
    await pushLink("shop", "k3T9xQ2a", "https://s.shop.example/p");

    const response = await visit("/shop/zzzzzzzz");

    expect(response?.status).toBe(404);
    expect(await clickCount()).toBe(0);
  });

  it.each([
    "https://EVIL.EXAMPLE/p",
    "HTTP://s.shop.example/p",
    "https://s.shоp.example/p", // Cyrillic "о": becomes punycode, another host
    "https://xn--s-shop-example.example/p",
    "https://s.shop.example./p",
    "https://evil.s.shop.example/p",
    "https://s.shop.example.evil.example/p",
    "https://evil.example\\@s.shop.example/p",
  ])("a disguised foreign host never redirects: %s", async (target) => {
    await pushLink("shop", "k3T9xQ2a", target);

    const response = await visit("/shop/k3T9xQ2a");

    expect(response?.status).toBe(404);
    expect(response?.headers.get("Location")).toBeNull();
    expect(await clickCount()).toBe(0);
  });

  it.each([
    ["https://S.SHOP.EXAMPLE/p", "https://s.shop.example/p"],
    ["HTTPS://s.shop.example/p", "https://s.shop.example/p"],
    ["https://s.shop.example\\@evil.example", "https://s.shop.example/@evil.example"],
  ])("a spelling of the store's own host stays on it: %s", async (target, location) => {
    await pushLink("shop", "k3T9xQ2a", target);

    const response = await visit("/shop/k3T9xQ2a");

    expect(response?.status).toBe(302);
    expect(response?.headers.get("Location")).toBe(location);
    expect(new URL(response?.headers.get("Location") ?? "").hostname).toBe("s.shop.example");
  });
});
