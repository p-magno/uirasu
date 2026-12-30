import { env } from "cloudflare:workers";
import * as fc from "fast-check";
import { beforeEach, describe, expect, it } from "vitest";
import type { Env } from "../../src/env";
import { handlePush } from "../../src/push/handler";
import { handleTrackedLink, type TrackedLinkDeps } from "../../src/tracked-links/handler";
import {
  findOfferAndCandidates,
  findTrackedLink,
  MAX_CANDIDATES,
  SELECT_CANDIDATES,
} from "../../src/tracked-links/repository";
import { text } from "../page-fixtures";
import { FAKE_SECRET, offerBody, randomNonce, signedHeaders } from "../push-fixtures";

const ORIGIN = "https://uirasu.example.workers.dev";
const PUBLISHED = new Date("2026-12-01T12:00:00.000Z");
const DAY = 86_400_000;
const at = (days: number, seconds = 0) =>
  new Date(PUBLISHED.getTime() + days * DAY + seconds * 1000);
const storeHosts = { "example-shop": ["s.shop.example"], other: ["other.example"] };
const OWN_LINK = "https://s.shop.example/p/42?sub_id=storefront";
const PATH = "/example-shop/k3T9xQ2a";

let logged: [string, Record<string, string>][] = [];
let pending: Promise<unknown>[] = [];
beforeEach(() => {
  logged = [];
  pending = [];
});

async function push(changes: Record<string, unknown> = {}, now = PUBLISHED): Promise<void> {
  const body = JSON.stringify(offerBody(changes));
  const headers = await signedHeaders(body, { timestamp: now.getTime() / 1000 });
  const response = await handlePush(
    new Request(`${ORIGIN}/api/offers`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...headers },
      body,
    }),
    { ...env, PUSH_SECRET: FAKE_SECRET },
    { now: () => now, log: () => undefined },
  );
  expect(await response?.json()).toMatchObject({ status: "applied" });
}

/** Pushes another product, by default one hour before the page is opened on day 7. */
async function pushOther(
  code: string,
  changes: Record<string, unknown> = {},
  now = at(7, -3600),
): Promise<void> {
  const link = `https://s.shop.example/${code}`;
  await push(
    {
      publication_id: `sf-${randomNonce()}`,
      title: `Produto ${code}`,
      link,
      preview_url: `https://shop.example/${code}`,
      tracked_link: { store: "example-shop", code },
      warnings: [],
      ...changes,
    },
    now,
  );
}

interface VisitOptions {
  readonly now?: Date;
  readonly method?: string;
  readonly env?: Partial<Env>;
  readonly storeHosts?: TrackedLinkDeps["storeHosts"];
}

async function visit(path = PATH, options: VisitOptions = {}): Promise<Response> {
  const response = await handleTrackedLink(
    new Request(`${ORIGIN}${path}`, { method: options.method ?? "GET" }),
    { ...env, ...options.env },
    {
      storeHosts: options.storeHosts ?? storeHosts,
      now: () => options.now ?? at(7),
      log: (message, fields) => void logged.push([message, fields]),
      waitUntil: (promise) => void pending.push(promise),
    },
  );
  await Promise.all(pending);
  if (response === null) {
    throw new Error("not a Tracked Link");
  }
  return response;
}

const clicks = async () =>
  (await env.DB.prepare("SELECT store, code, offer_id FROM clicks").all()).results;
const codes = (html: string) =>
  [...html.matchAll(/<li>\s*<a href="\/[^/"]+\/([^"]+)"/g)].map((match) => match[1]);

describe("before the period ends", () => {
  it.each([at(0), at(6), at(7, -1)])("redirects and records the click at %s", async (now) => {
    await push();
    const response = await visit(PATH, { now });
    expect(response.status).toBe(302);
    expect(response.headers.get("Location")).toBe(OWN_LINK);
    expect(await clicks()).toHaveLength(1);
    expect(logged).toEqual([]);
  });
});

describe("after the period", () => {
  it.each([at(7), at(7, 1), at(400)])("opens the page and records nothing at %s", async (now) => {
    await push();
    const response = await visit(PATH, { now });
    expect(response.status).toBe(200);
    expect(response.headers.get("Location")).toBeNull();
    const words = text(await response.text());
    expect(words).toContain("Teclado mecânico Exemplo 75% R$ 199,90 Publicado em 01/12/2026");
    expect(words).toContain("O preço pode ter mudado");
    expect(await clicks()).toEqual([]);
  });

  it("answers with strict headers and a policy that allows only its own style", async () => {
    await push();
    const response = await visit();
    const html = await response.text();
    const style = /<style>(.*)<\/style>/s.exec(html)?.[1] ?? "";
    const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(style));
    const encoded = btoa(String.fromCharCode(...new Uint8Array(hash)));
    expect(Object.fromEntries(response.headers)).toEqual({
      "cache-control": "no-store",
      "content-security-policy": `default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; style-src 'sha256-${encoded}'`,
      "content-type": "text/html; charset=utf-8",
      "referrer-policy": "no-referrer",
      "x-content-type-options": "nosniff",
      "x-robots-tag": "noindex",
    });
  });

  it("the button records the click and redirects to the same Affiliate Link", async () => {
    await push();
    const href = /class="button" href="([^"]+)"/.exec(await (await visit()).text())?.[1] ?? "";
    expect(href).toBe(`${PATH}?go=1`);
    const response = await visit(href, { now: at(400) });
    expect(response.status).toBe(302);
    expect(response.headers.get("Location")).toBe(OWN_LINK);
    expect(await clicks()).toHaveLength(1);
  });

  it.each(["?go=", "?go=0", "?go=2", "?go=11", "?GO=1", "?to=1"])(
    "%s is not the button",
    async (query) => {
      await push();
      expect((await visit(PATH + query)).status).toBe(200);
      expect(await clicks()).toEqual([]);
    },
  );

  it("answers HEAD like GET, without a body and without a click", async () => {
    await push();
    const [head, get] = [await visit(PATH, { method: "HEAD" }), await visit()];
    expect(head.status).toBe(200);
    expect([...head.headers]).toEqual([...get.headers]);
    expect(await head.text()).toBe("");
    expect((await visit(`${PATH}?go=1`, { method: "HEAD" })).status).toBe(302);
    expect(await clicks()).toEqual([]);
  });

  it.each(["POST", "PUT", "DELETE"])("refuses %s", async (method) => {
    await push();
    expect((await visit(PATH, { method })).status).toBe(405);
    expect((await visit(`${PATH}?go=1`, { method })).status).toBe(405);
  });

  it.each([{}, { "example-shop": ["another.example"] }])(
    "answers 404 without a page when the allowlist is %j",
    async (hosts) => {
      await push();
      for (const path of [PATH, `${PATH}?go=1`]) {
        const response = await visit(path, { storeHosts: hosts });
        expect(response.status).toBe(404);
        expect(await response.text()).toBe("Not found\n");
      }
    },
  );

  it("a Possible Price Bug still gets the page of its own link", async () => {
    await push({ kind: "possible_price_bug" });
    expect(text(await (await visit()).text())).toContain("Teclado mecânico Exemplo 75% R$ 199,90");
  });

  it("the plain answers carry the same protections as the page", async () => {
    await push();
    const answers = [
      await visit("/example-shop/zzzzzzzz"),
      await visit(PATH, { method: "POST" }),
      await visit(PATH, { storeHosts: {} }),
    ];
    await env.DB.exec("DROP TABLE offers");
    answers.push(await visit());
    expect(answers.map(({ status }) => status)).toEqual([404, 405, 404, 503]);
    for (const { headers } of answers) {
      expect(headers.get("Content-Type")).toBe("text/plain; charset=utf-8");
      expect(headers.get("X-Content-Type-Options")).toBe("nosniff");
      expect(headers.get("Referrer-Policy")).toBe("no-referrer");
      expect(headers.get("Content-Security-Policy")).toBe(
        "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
      );
    }
  });

  it("answers 404 for an unknown code", async () => {
    await push();
    expect((await visit("/example-shop/zzzzzzzz")).status).toBe(404);
  });
});

describe("an edited Offer", () => {
  it("keeps the age of its link and shows the price of the edit with its date", async () => {
    await push();
    await push({ revision: 2, price_text: "R$ 150,00" }, at(6));
    expect((await visit(PATH, { now: at(7, -1) })).status).toBe(302);
    const words = text(await (await visit()).text());
    expect(words).toContain("R$ 150,00 Publicado em 01/12/2026, atualizado em 07/12/2026");
  });
});

describe("the period", () => {
  it("comes from the configuration", async () => {
    await push();
    const vars = { TRACKED_LINK_PERIOD_DAYS: "2" };
    expect((await visit(PATH, { now: at(2, -1), env: vars })).status).toBe(302);
    expect((await visit(PATH, { now: at(2), env: vars })).status).toBe(200);
    expect(logged).toEqual([]);
  });

  it("is 7 days in wrangler.jsonc", () => {
    expect(env.TRACKED_LINK_PERIOD_DAYS).toBe("7");
  });

  it.each(["", "0", "366", "abc"])("%j falls back to 7 days, in the log", async (value) => {
    await push();
    const vars = { TRACKED_LINK_PERIOD_DAYS: value };
    expect((await visit(PATH, { now: at(7, -1), env: vars })).status).toBe(302);
    expect((await visit(PATH, { now: at(7), env: vars })).status).toBe(200);
    expect(logged).toEqual(Array(2).fill(["tracked_link_period_invalid", { value, used: "7" }]));
  });

  it("a missing value falls back too", async () => {
    await push();
    const without = { DB: env.DB };
    const response = await handleTrackedLink(new Request(ORIGIN + PATH), without, {
      storeHosts,
      now: () => at(7),
      log: (message, fields) => void logged.push([message, fields]),
      waitUntil: () => undefined,
    });
    expect(response?.status).toBe(200);
    expect(logged).toEqual([["tracked_link_period_invalid", { value: "missing", used: "7" }]]);
  });
});

describe("similar options", () => {
  const options = async () => codes(await (await visit()).text());

  it("are absent, with their section, when there is none", async () => {
    await push();
    const html = await (await visit()).text();
    expect(html).not.toContain("<section");
  });

  it("are absent when the Offer has no niche", async () => {
    await push({ niche: null });
    await pushOther("aaaaaaaa", { niche: null });
    expect(await options()).toEqual([]);
  });

  it("are at most six, by shared words and then the newest", async () => {
    await push();
    for (let n = 1; n <= 7; n += 1) {
      await pushOther(`aaaaaaa${String(n)}`, {}, at(6, n));
    }
    await pushOther("bbbbbbbb", { title: "Teclado mecânico compacto" }, at(5));
    expect(await options()).toEqual([
      "bbbbbbbb",
      "aaaaaaa7",
      "aaaaaaa6",
      "aaaaaaa5",
      "aaaaaaa4",
      "aaaaaaa3",
    ]);
  });

  it.each<[string, Record<string, unknown>, Date?]>([
    ["another niche", { niche: "games" }],
    ["another Destination", { destination_id: "telegram-general" }],
    [
      "a Possible Price Bug, whose warning the list has no room for",
      { kind: "possible_price_bug" },
    ],
    [
      "a Promotion with a warning, for the same reason",
      { warnings: ["Possível bug de preço: pode ser erro do anúncio."] },
    ],
    ["a Coupon", { kind: "coupon" }],
    ["a Perk", { kind: "perk" }],
    ["no Tracked Link", { tracked_link: null }],
    ["a store outside the allowlist", { tracked_link: { store: "unlisted", code: "aaaaaaaa" } }],
    ["a host of another store", { link: "https://other.example/x" }],
    ["the same product", { preview_url: "https://shop.example/p/42" }],
    ["the end of its own period", {}, at(0)],
  ])("leave out an Offer with %s", async (_name, changes, now) => {
    await push();
    await pushOther("aaaaaaaa", changes, now);
    await pushOther("bbbbbbbb");
    expect(await options()).toEqual(["bbbbbbbb"]);
  });

  it("each open their own Affiliate Link directly", async () => {
    await push();
    await pushOther("aaaaaaaa", {}, at(0, 1)); // the last second of its period
    expect(await options()).toEqual(["aaaaaaaa"]);
    const response = await visit("/example-shop/aaaaaaaa");
    expect(response.status).toBe(302);
    expect(response.headers.get("Location")).toBe("https://s.shop.example/aaaaaaaa");
  });

  it("are not emptied by many newer Offers of a store outside the allowlist", async () => {
    await push();
    await pushOther("aaaaaaaa");
    await env.DB.exec(
      `WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < ${String(MAX_CANDIDATES)}) INSERT INTO offers (publication_id, revision, schema_version, destination_id, pushed_at, kind, title, price_text, link, niche, warnings, details, tracked_store, tracked_code, first_seen_at, updated_at) SELECT 'sf-' || i, 1, '1.0.0', 'storefront', 'x', 'promotion', 'Teclado ' || i, 'x', 'https://s.shop.example/' || i, 'hardware', '[]', '[]', 'unlisted', printf('%08d', i), '2026-12-08T11:59:59.000Z', '2026-12-08T11:59:59.000Z' FROM n`,
    );
    await env.DB.exec(
      "INSERT INTO tracked_links (store, code, affiliate_url, offer_id, destination, created_at) SELECT tracked_store, tracked_code, link, publication_id, destination_id, first_seen_at FROM offers WHERE tracked_store = 'unlisted'",
    );
    expect(await options()).toEqual(["aaaaaaaa"]);
  });

  it("read a bounded part of the table through the index", async () => {
    const plan = await env.DB.prepare(`EXPLAIN QUERY PLAN ${SELECT_CANDIDATES}`)
      .bind("sf-x", "2026-12-01", "storefront", '["example-shop"]')
      .all<{ detail: string }>();
    const details = plan.results.map((row) => row.detail).join("\n");
    expect(details).toContain(
      "USING INDEX offers_for_options (destination_id=? AND niche=? AND first_seen_at>?)",
    );
    expect(details).not.toMatch(/SCAN (o|l)\b|TEMP B-TREE/);
  });

  it.each([
    [[], 1],
    [["example-shop"], 2],
  ])("with the enabled stores %j, runs %i statements", async (stores, statements) => {
    await push();
    await pushOther("aaaaaaaa");
    const prepared: string[] = [];
    const db = {
      prepare: (sql: string) => {
        prepared.push(sql);
        return env.DB.prepare(sql);
      },
      batch: (batch: D1PreparedStatement[]) => env.DB.batch(batch),
    } as unknown as D1Database;
    const link = await findTrackedLink(env.DB, { store: "example-shop", code: "k3T9xQ2a" });
    if (link === null) {
      throw new Error("the link was not stored");
    }
    const found = await findOfferAndCandidates(db, link, at(0).toISOString(), stores);
    expect(prepared).toHaveLength(statements);
    expect(found.offer?.title).toBe("Teclado mecânico Exemplo 75%");
    expect(found.candidates).toHaveLength(statements - 1);
  });
});

describe("when the Offer cannot be shown", () => {
  it("a link without its Offer opens a page with the store, the notice and the button", async () => {
    await push();
    await pushOther("aaaaaaaa");
    await env.DB.exec(`DELETE FROM offers WHERE tracked_code = 'k3T9xQ2a'`);
    const response = await visit();
    const html = await response.text();
    expect(response.status).toBe(200);
    expect(text(html)).toContain("Produto da loja Example Shop Publicado em 01/12/2026");
    expect(html).toContain(`href="${PATH}?go=1"`);
    expect(codes(html)).toEqual([]);
  });

  it("a database failure answers 503, and the button still works", async () => {
    await push();
    await env.DB.exec("DROP TABLE offers");
    const response = await visit();
    expect(response.status).toBe(503);
    expect(response.headers.get("Retry-After")).toBe("60");
    expect(await response.text()).toBe("Service unavailable\n");
    expect(logged).toEqual([
      [
        "old_link_page_failed",
        {
          store: "example-shop",
          code: "k3T9xQ2a",
          error: expect.stringContaining("no such table") as string,
        },
      ],
    ]);
    expect((await visit(`${PATH}?go=1`)).status).toBe(302);
  });
});

it("a redirect always goes to the link's own Affiliate Link", async () => {
  await push();
  await pushOther("aaaaaaaa", { title: "Teclado mecânico Exemplo" });
  await fc.assert(
    fc.property(
      fc.integer({ min: 0, max: 800 }),
      fc.constantFrom(
        "",
        "?go=1",
        "?go=1&go=2",
        "?to=https://s.shop.example/aaaaaaaa",
        "?go=/example-shop/aaaaaaaa",
      ),
      async (days, query) => {
        const response = await visit(PATH + query, { now: at(days) });
        if (response.status === 302) {
          expect(response.headers.get("Location")).toBe(OWN_LINK);
        } else {
          expect(response.status).toBe(200);
          expect(days).toBeGreaterThanOrEqual(7);
        }
      },
    ),
  );
});
