import { createExecutionContext, waitOnExecutionContext } from "cloudflare:test";
import { env } from "cloudflare:workers";
import { describe, expect, it } from "vitest";
import * as entryPoint from "../../src/index";
import { log } from "../../src/log";
import { CLICK_RETENTION_DAYS, deleteExpiredClicks } from "../../src/tracked-links/repository";
import { handleTrackedLink, type TrackedLinkDeps } from "../../src/tracked-links/handler";

const worker = entryPoint.default;

const AFFILIATE_URL = "https://s.shop.example/product/42?sub_id=telegram-general";
const CLICK_TIME = new Date("2026-12-18T12:34:56.000Z");

/** Click records the handler left running after its response. */
const pending: Promise<unknown>[] = [];

const deps = (overrides: Partial<TrackedLinkDeps> = {}): TrackedLinkDeps => ({
  storeHosts: { shop: ["s.shop.example"] },
  now: () => CLICK_TIME,
  log: () => undefined,
  waitUntil: (promise) => void pending.push(promise),
  ...overrides,
});

async function settle(): Promise<void> {
  await Promise.all(pending.splice(0));
}

async function pushLink(store: string, code: string, affiliateUrl: string): Promise<void> {
  await env.DB.prepare(
    "INSERT INTO tracked_links (store, code, affiliate_url, offer_id, destination, created_at) VALUES (?1, ?2, ?3, 'offer-1', 'telegram-general', '2026-12-18T00:00:00Z')",
  )
    .bind(store, code, affiliateUrl)
    .run();
}

async function clicks(): Promise<Record<string, unknown>[]> {
  await settle();
  const { results } = await env.DB.prepare(
    "SELECT store, code, offer_id, destination, clicked_at, country, referrer_host, device_class FROM clicks ORDER BY id",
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
    expect(response?.headers.get("X-Robots-Tag")).toBe("noindex");
    expect(await clicks()).toEqual([
      {
        store: "shop",
        code: "k3T9xQ2a",
        offer_id: "offer-1",
        destination: "telegram-general",
        clicked_at: "2026-12-18T12:34:56.000Z",
        country: null,
        referrer_host: null,
        device_class: "unknown",
      },
    ]);
  });

  it("records the country code, referrer host and device class, never the IP or User-Agent", async () => {
    await pushLink("shop", "k3T9xQ2a", AFFILIATE_URL);
    const request = new Request("https://uirasu.example.workers.dev/shop/k3T9xQ2a", {
      headers: {
        Referer: "https://www.instagram.com/p/abc?igsh=secret",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0",
        "CF-Connecting-IP": "203.0.113.7",
      },
      cf: { country: "BR" },
    }) as Request<unknown, IncomingRequestCfProperties>;

    await handleTrackedLink(request, env, deps());

    const [click] = await clicks();
    expect(click).toMatchObject({
      country: "BR",
      referrer_host: "www.instagram.com",
      device_class: "desktop",
    });
    expect(JSON.stringify(click)).not.toMatch(/203\.0\.113\.7|igsh|Chrome/);
  });

  it.each([
    [" https://s.shop.example/p ", "https://s.shop.example/p"],
    ["https://s.shop.example/p\n", "https://s.shop.example/p"],
    ["https://s.shop.example/café", "https://s.shop.example/caf%C3%A9"],
  ])("redirects a stored %j to the normalized %s", async (stored, location) => {
    await pushLink("shop", "k3T9xQ2a", stored);

    const response = await handleTrackedLink(get("/shop/k3T9xQ2a"), env, deps());

    expect(response?.status).toBe(302);
    expect(response?.headers.get("Location")).toBe(location);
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

  it("sends the redirect before the click record finishes", async () => {
    await pushLink("shop", "k3T9xQ2a", AFFILIATE_URL);
    const held: Promise<unknown>[] = [];

    const response = await handleTrackedLink(
      get("/shop/k3T9xQ2a"),
      env,
      deps({ waitUntil: (promise) => void held.push(promise) }),
    );

    expect(response?.status).toBe(302);
    expect(held).toHaveLength(1);
    await Promise.all(held);
    expect(await clicks()).toHaveLength(1);
  });

  it("still redirects when the click cannot be recorded", async () => {
    await pushLink("shop", "k3T9xQ2a", AFFILIATE_URL);
    await env.DB.exec("DROP TABLE clicks");
    const logged: [string, Record<string, string>][] = [];

    const response = await handleTrackedLink(
      get("/shop/k3T9xQ2a"),
      env,
      deps({ log: (message, fields) => void logged.push([message, fields]) }),
    );

    expect(response?.status).toBe(302);
    await settle();
    expect(logged).toEqual([
      [
        "click_record_failed",
        {
          store: "shop",
          code: "k3T9xQ2a",
          error: expect.stringContaining("no such table") as string,
        },
      ],
    ]);
  });

  it("answers 503 and records nothing when the link cannot be read", async () => {
    await env.DB.exec("DROP TABLE tracked_links");
    const logged: [string, Record<string, string>][] = [];

    const response = await handleTrackedLink(
      get("/shop/k3T9xQ2a"),
      env,
      deps({ log: (message, fields) => void logged.push([message, fields]) }),
    );

    expect(response?.status).toBe(503);
    expect(response?.headers.get("Location")).toBeNull();
    expect(response?.headers.get("Cache-Control")).toBe("no-store");
    expect(await response?.text()).toBe("Service unavailable\n");
    expect(response?.headers.get("Retry-After")).toBe("60");
    expect(response?.headers.get("Content-Type")).toBe("text/plain; charset=utf-8");
    expect(response?.headers.get("X-Robots-Tag")).toBe("noindex");
    expect(logged).toEqual([
      [
        "link_lookup_failed",
        { store: "shop", error: expect.stringContaining("no such table") as string },
      ],
    ]);
    expect(await clicks()).toEqual([]);
  });

  it("refuses methods other than GET and HEAD", async () => {
    const response = await handleTrackedLink(get("/shop/k3T9xQ2a", "POST"), env, deps());

    expect(response?.status).toBe(405);
    expect(response?.headers.get("Allow")).toBe("GET, HEAD");
    expect(await response?.text()).toBe("Method not allowed\n");
    expect(response?.headers.get("Cache-Control")).toBe("no-store");
    expect(response?.headers.get("Content-Type")).toBe("text/plain; charset=utf-8");
  });

  it("leaves paths that are not Tracked Links to the other routes", async () => {
    expect(await handleTrackedLink(get("/"), env, deps())).toBeNull();
    expect(await handleTrackedLink(get("/shop"), env, deps())).toBeNull();
  });
});

describe("Worker entry point", () => {
  it("exports only the handlers, or the Workers runtime does not start", () => {
    expect(Object.keys(entryPoint)).toEqual(["default"]);
  });

  it("answers 404 for a path no route serves", async () => {
    const ctx = createExecutionContext();
    const response = await worker.fetch(get("/"), env, ctx);
    await waitOnExecutionContext(ctx);

    expect(response.status).toBe(404);
  });

  it("sends no store through Tracked Links until its rules are read", async () => {
    await pushLink("shop", "k3T9xQ2a", AFFILIATE_URL);

    const ctx = createExecutionContext();
    const response = await worker.fetch(get("/shop/k3T9xQ2a"), env, ctx);
    await waitOnExecutionContext(ctx);

    expect(response.status).toBe(404);
    expect(response.headers.get("Location")).toBeNull();
    expect(await response.text()).toBe("Not found\n");
    expect(response.headers.get("Content-Type")).toBe("text/plain; charset=utf-8");
    expect(response.headers.get("Cache-Control")).toBe("no-store");
    expect(response.headers.get("X-Robots-Tag")).toBe("noindex");
    expect(await clicks()).toEqual([]);
  });
});

async function insertClickAt(clickedAt: string): Promise<void> {
  await env.DB.prepare(
    "INSERT INTO clicks (store, code, offer_id, destination, clicked_at, device_class) VALUES ('shop', 'k3T9xQ2a', 'offer-1', 'telegram-general', ?1, 'unknown')",
  )
    .bind(clickedAt)
    .run();
}

describe("click retention", () => {
  it("deletes only the clicks older than the retention period", async () => {
    await insertClickAt("2026-01-01T00:00:00.000Z");
    await insertClickAt("2026-12-09T23:59:59.999Z");
    await insertClickAt("2026-12-10T00:00:00.000Z");
    await insertClickAt("2026-12-18T00:00:00.000Z");

    const deleted = await deleteExpiredClicks(env.DB, new Date("2026-12-20T00:00:00.000Z"), 10);

    expect(deleted).toBe(2);
    expect((await clicks()).map((click) => click.clicked_at)).toEqual([
      "2026-12-10T00:00:00.000Z",
      "2026-12-18T00:00:00.000Z",
    ]);
  });

  it("runs the cleanup on the daily schedule with the retention period", async () => {
    const now = Date.parse("2026-12-18T06:00:00.000Z");
    const day = 86_400_000;
    await insertClickAt(new Date(now - (CLICK_RETENTION_DAYS + 1) * day).toISOString());
    await insertClickAt(new Date(now - (CLICK_RETENTION_DAYS - 1) * day).toISOString());

    await worker.scheduled(
      { scheduledTime: now, cron: "0 6 * * *", noRetry: () => undefined },
      env,
    );

    expect(await clicks()).toHaveLength(1);
  });
});

describe("click cleanup failure", () => {
  it("logs an error and fails the scheduled run", async () => {
    await env.DB.exec("DROP TABLE clicks");
    const lines: unknown[] = [];
    const original = console.error;
    console.error = (line: unknown) => void lines.push(line);
    try {
      await expect(
        worker.scheduled(
          { scheduledTime: Date.now(), cron: "0 6 * * *", noRetry: () => undefined },
          env,
        ),
      ).rejects.toThrow();
    } finally {
      console.error = original;
    }
    expect(lines).toHaveLength(1);
    expect(JSON.parse(String(lines[0]))).toMatchObject({
      level: "error",
      message: "click_cleanup_failed",
    });
  });
});

describe("log", () => {
  it("writes one JSON line", () => {
    const lines: unknown[] = [];
    const original = console.error;
    console.error = (line: unknown) => void lines.push(line);
    try {
      log("click_record_failed", { store: "shop" });
    } finally {
      console.error = original;
    }
    expect(lines).toEqual(['{"level":"error","message":"click_record_failed","store":"shop"}']);
  });
});
