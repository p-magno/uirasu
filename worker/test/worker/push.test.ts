import { createExecutionContext, waitOnExecutionContext } from "cloudflare:test";
import { env } from "cloudflare:workers";
import * as fc from "fast-check";
import { beforeEach, describe, expect, inject, it } from "vitest";
import worker from "../../src/index";
import { TIMESTAMP_TOLERANCE_SECONDS } from "../../src/push/authentication";
import { handlePush, type PushDeps } from "../../src/push/handler";
import { MAX_BODY_BYTES } from "../../src/push/read-body";
import { deleteExpiredNonces, NONCE_RETENTION_SECONDS } from "../../src/push/repository";
import { parseTrackedLinkPath } from "../../src/tracked-links/path";
import {
  FAKE_SECRET,
  NOW,
  NOW_SECONDS,
  offerBody,
  randomNonce,
  signedHeaders,
  type SignOptions,
} from "../push-fixtures";

const URL_OF_PUSH = "https://uirasu.example.workers.dev/api/offers";
const ID = "sf-0123456789abcdef0123456789abcdef";
const OTHER_ID = "sf-ffffffffffffffffffffffffffffffff";

let logged: [string, Record<string, string>][] = [];
beforeEach(() => {
  logged = [];
});

const deps = (now = NOW): PushDeps => ({
  now: () => now,
  log: (message, fields) => void logged.push([message, fields]),
});

const pushEnv = { ...env, PUSH_SECRET: FAKE_SECRET };

interface SendOptions extends SignOptions {
  readonly now?: Date;
  readonly headers?: Record<string, string>;
  readonly url?: string;
  readonly env?: { DB: D1Database; PUSH_SECRET?: string };
}

async function pushRequest(body: BodyInit | object, options: SendOptions = {}): Promise<Request> {
  const raw = typeof body === "string" || body instanceof Uint8Array ? body : JSON.stringify(body);
  const signed = await signedHeaders(raw as string, options);
  return new Request(options.url ?? URL_OF_PUSH, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...signed, ...options.headers },
    body: raw as BodyInit,
  });
}

async function handled(request: Request, options: SendOptions = {}): Promise<Response> {
  const response = await handlePush(request, options.env ?? pushEnv, deps(options.now));
  if (response === null) {
    throw new Error("the push route did not take the request");
  }
  return response;
}

const send = async (body: BodyInit | object, options: SendOptions = {}): Promise<Response> =>
  handled(await pushRequest(body, options), options);

async function expectAnswer(response: Response, status: number, body: unknown): Promise<void> {
  expect(await response.json()).toEqual(body);
  expect(response.status).toBe(status);
  expect(response.headers.get("Content-Type")).toBe("application/json; charset=utf-8");
  expect(response.headers.get("Cache-Control")).toBe("no-store");
  expect(response.headers.get("X-Robots-Tag")).toBe("noindex");
}

async function rows(table: "offers" | "tracked_links" | "push_nonces") {
  const { results } = await env.DB.prepare(`SELECT * FROM ${table}`).all();
  return results;
}

async function expectNothingWritten(): Promise<void> {
  expect(await rows("offers")).toEqual([]);
  expect(await rows("tracked_links")).toEqual([]);
  expect(await rows("push_nonces")).toEqual([]);
}

describe("an accepted push", () => {
  it("stores the whole Offer, its Tracked Link and the nonce", async () => {
    const nonce = randomNonce();
    await expectAnswer(await send(offerBody(), { nonce }), 200, {
      status: "applied",
      revision: 1,
    });

    expect(await rows("offers")).toEqual([
      {
        publication_id: ID,
        revision: 1,
        schema_version: "1.0.0",
        destination_id: "storefront",
        pushed_at: "2026-12-22T12:00:00Z",
        kind: "promotion",
        title: "Teclado mecânico Exemplo 75%",
        price_text: "R$ 199,90",
        link: "https://s.shop.example/p/42?sub_id=storefront",
        preview_url: "https://shop.example/p/42",
        coupon: "EXEMPLO10",
        niche: "hardware",
        seller: "Loja Exemplo",
        warnings: '["Preço pode mudar a qualquer momento"]',
        details: '["Frete grátis","Cupom na página do produto"]',
        facts: JSON.stringify(offerBody().facts),
        tracked_store: "example-shop",
        tracked_code: "k3T9xQ2a",
        first_seen_at: NOW.toISOString(),
        updated_at: NOW.toISOString(),
      },
    ]);
    expect(await rows("tracked_links")).toEqual([
      {
        store: "example-shop",
        code: "k3T9xQ2a",
        affiliate_url: "https://s.shop.example/p/42?sub_id=storefront",
        offer_id: ID,
        destination: "storefront",
        created_at: NOW.toISOString(),
      },
    ]);
    expect(await rows("push_nonces")).toEqual([{ nonce, signed_at: NOW_SECONDS }]);
    expect(logged).toEqual([]);
  });

  it.each(Object.entries(inject("contract").valid))("takes valid/%s", async (_name, text) => {
    const revision = (JSON.parse(text) as { revision: number }).revision;
    await expectAnswer(await send(text), 200, { status: "applied", revision });
    expect((await rows("offers"))[0]?.revision).toBe(revision);
  });

  it("stores an Offer without optional parts as NULL and writes no Tracked Link", async () => {
    const empty = { link: null, preview_url: null, coupon: null, facts: null, tracked_link: null };
    expect((await send(offerBody(empty))).status).toBe(200);

    const [offer] = await rows("offers");
    expect(offer).toMatchObject({ link: null, facts: null, tracked_store: null });
    expect(offer).toMatchObject({ preview_url: null, coupon: null, tracked_code: null });
    expect(await rows("tracked_links")).toEqual([]);
  });

  it.each([
    "application/json; charset=utf-8",
    "Application/JSON",
    'application/json;charset="UTF-8"',
  ])("accepts the content type %s", async (type) => {
    expect((await send(offerBody(), { headers: { "Content-Type": type } })).status).toBe(200);
  });

  it("survives text that is not well-formed Unicode", async () => {
    const text = JSON.stringify(offerBody()).replace("Teclado", "\\ud800 \\u0000");
    expect((await send(text)).status).toBe(200);
  });

  it.each([-300, 300])("accepts a clock %i s away", async (seconds) => {
    expect((await send(offerBody(), { timestamp: NOW_SECONDS + seconds })).status).toBe(200);
  });
});

describe("revisions", () => {
  const LATER = new Date(NOW.getTime() + 60_000);

  it("replaces the Offer with a newer one and keeps when it was first seen", async () => {
    await send(offerBody());
    const newer = offerBody({
      revision: 3,
      title: "Novo título",
      coupon: null,
      link: "https://s.shop.example/p/43",
    });
    await expectAnswer(await send(newer, { now: LATER }), 200, { status: "applied", revision: 3 });

    expect(await rows("offers")).toMatchObject([
      {
        revision: 3,
        title: "Novo título",
        coupon: null,
        first_seen_at: NOW.toISOString(),
        updated_at: LATER.toISOString(),
      },
    ]);
    expect(await rows("tracked_links")).toMatchObject([
      { affiliate_url: "https://s.shop.example/p/43", created_at: NOW.toISOString() },
    ]);
  });

  it("replaces every field, not only some of them", async () => {
    await send(offerBody());
    const other = offerBody({
      schema_version: "1.1.0",
      revision: 2,
      destination_id: "other",
      pushed_at: "2026-12-22T12:01:00Z",
      kind: "coupon",
      title: "t",
      price_text: "p",
      link: "https://a.example/",
      preview_url: "https://b.example/",
      coupon: "c",
      niche: "n",
      seller: "s",
      warnings: ["w"],
      details: ["d"],
      facts: { store: "f", price: null, reference_price: null, median_price: null },
      tracked_link: { store: "g", code: "00000000" },
    });
    await send(other);
    const replaced = await rows("offers");

    await env.DB.exec("DELETE FROM offers");
    await send(other);
    expect(replaced).toEqual(await rows("offers"));
  });

  it.each([
    ["an older revision", 4],
    ["the same revision again", 5],
  ])("changes nothing for %s", async (_name, revision) => {
    await send(offerBody({ revision: 5 }));
    const offers = await rows("offers");
    const links = await rows("tracked_links");
    const late = offerBody({ revision, title: "Velho", link: "https://s.shop.example/old" });

    await expectAnswer(await send(late, { now: LATER }), 200, { status: "stale", revision: 5 });

    expect(await rows("offers")).toEqual(offers);
    expect(await rows("tracked_links")).toEqual(links);
    expect(await rows("push_nonces")).toHaveLength(2);
  });

  it("a late push does not add a Tracked Link either", async () => {
    await send(offerBody({ revision: 5 }));
    const late = offerBody({
      revision: 4,
      tracked_link: { store: "example-shop", code: "00000000" },
    });
    expect(await (await send(late)).json()).toEqual({ status: "stale", revision: 5 });
    expect(await rows("tracked_links")).toHaveLength(1);
  });

  it("keeps an old code working when a revision brings another or none", async () => {
    await send(offerBody());
    await send(
      offerBody({ revision: 2, tracked_link: { store: "example-shop", code: "00000000" } }),
    );
    await send(offerBody({ revision: 3, tracked_link: null }));
    expect((await rows("tracked_links")).map((row) => row.code)).toEqual(["00000000", "k3T9xQ2a"]);
  });

  it("any order of revisions ends in the highest one", async () => {
    await fc.assert(
      fc.property(
        fc.array(fc.integer({ min: 1, max: 12 }), { minLength: 1, maxLength: 6 }),
        fc.boolean(),
        async (revisions, together) => {
          const publication_id = `sf-${randomNonce()}`;
          const code = randomNonce().slice(0, 8);
          const pushes = revisions.map(
            (revision) => () =>
              send(
                offerBody({
                  publication_id,
                  revision,
                  title: `r${String(revision)}`,
                  link: `https://s.shop.example/r${String(revision)}`,
                  tracked_link: { store: "example-shop", code },
                }),
              ),
          );
          if (together) {
            await Promise.all(pushes.map((push) => push()));
          } else {
            for (const push of pushes) {
              await push();
            }
          }
          const highest = Math.max(...revisions);
          const stored = await env.DB.prepare(
            "SELECT o.revision, o.title, l.affiliate_url FROM offers o JOIN tracked_links l ON l.offer_id = o.publication_id WHERE o.publication_id = ?1",
          )
            .bind(publication_id)
            .all();
          expect(stored.results).toEqual([
            {
              revision: highest,
              title: `r${String(highest)}`,
              affiliate_url: `https://s.shop.example/r${String(highest)}`,
            },
          ]);
        },
      ),
      { numRuns: 30 },
    );
  });
});

describe("a code that belongs to another Offer", () => {
  it("is refused with the whole push", async () => {
    await send(offerBody());
    const links = await rows("tracked_links");
    const thief = offerBody({ publication_id: OTHER_ID, link: "https://s.shop.example/other" });

    await expectAnswer(await send(thief), 409, { error: "code_taken" });

    expect(await rows("tracked_links")).toEqual(links);
    expect(await rows("offers")).toHaveLength(1);
    expect(await rows("push_nonces")).toHaveLength(1);
    expect(logged).toEqual([["push_code_taken", { publication_id: OTHER_ID }]]);
  });

  it("does not turn a late push into a refusal", async () => {
    await send(offerBody());
    const own = { store: "example-shop", code: "00000000" };
    await send(offerBody({ publication_id: OTHER_ID, revision: 2, tracked_link: own }));
    const response = await send(offerBody({ publication_id: OTHER_ID, revision: 1 }));
    await expectAnswer(response, 200, { status: "stale", revision: 2 });
  });

  it("may repeat in another store", async () => {
    await send(offerBody());
    const tracked_link = { store: "other-shop", code: "k3T9xQ2a" };
    const response = await send(offerBody({ publication_id: OTHER_ID, tracked_link }));
    expect(response.status).toBe(200);
  });
});

describe("replay", () => {
  it("refuses a request sent again", async () => {
    const request = await pushRequest(offerBody());
    const again = request.clone();
    expect((await handled(request)).status).toBe(200);

    await expectAnswer(await handled(again), 409, { error: "replayed" });

    expect(await rows("push_nonces")).toHaveLength(1);
    expect(logged).toEqual([["push_replayed", { publication_id: ID }]]);
  });

  it("refuses a nonce used again in a newer push, and changes nothing", async () => {
    const nonce = randomNonce();
    await send(offerBody(), { nonce });
    const response = await send(offerBody({ revision: 2 }), { nonce, timestamp: NOW_SECONDS + 1 });
    await expectAnswer(response, 409, { error: "replayed" });
    expect(await rows("offers")).toMatchObject([{ revision: 1 }]);
  });

  it("accepts only one of the same request sent many times at once", async () => {
    const request = await pushRequest(offerBody());
    const copies = Array.from({ length: 8 }, () => request.clone());
    const statuses = (await Promise.all(copies.map((copy) => handled(copy)))).map((r) => r.status);
    expect(statuses.sort()).toEqual([200, ...Array<number>(7).fill(409)]);
  });
});

describe("nonce cleanup", () => {
  it("keeps a nonce past the last moment its timestamp is accepted", async () => {
    // Signed as far in the future as the Worker accepts: usable for twice the window.
    const timestamp = NOW_SECONDS + TIMESTAMP_TOLERANCE_SECONDS;
    const request = await pushRequest(offerBody(), { timestamp });
    const [again, tooLate] = [request.clone(), request.clone()];
    expect((await handled(request)).status).toBe(200);

    const lastMoment = new Date((timestamp + TIMESTAMP_TOLERANCE_SECONDS) * 1000);
    expect(await deleteExpiredNonces(env.DB, lastMoment)).toBe(0);
    expect((await handled(again, { now: lastMoment })).status).toBe(409);

    const after = new Date(lastMoment.getTime() + 1000);
    expect(await deleteExpiredNonces(env.DB, after)).toBe(0);
    expect((await handled(tooLate, { now: after })).status).toBe(401);
  });

  it("deletes only after the retention, with a margin over the window", async () => {
    expect(NONCE_RETENTION_SECONDS).toBeGreaterThan(TIMESTAMP_TOLERANCE_SECONDS);
    await send(offerBody());
    const edge = (NOW_SECONDS + NONCE_RETENTION_SECONDS) * 1000;
    expect(await deleteExpiredNonces(env.DB, new Date(edge))).toBe(0);
    expect(await deleteExpiredNonces(env.DB, new Date(edge + 1000))).toBe(1);
    expect(await rows("push_nonces")).toEqual([]);
  });

  const cron = (scheduledTime: number) =>
    worker.scheduled({ scheduledTime, cron: "0 6 * * *", noRetry: () => undefined }, env);

  it("runs on the daily schedule", async () => {
    await send(offerBody());
    await cron(NOW.getTime() + 86_400_000);
    expect(await rows("push_nonces")).toEqual([]);
    expect(await rows("offers")).toHaveLength(1);
  });

  it.each([
    ["clicks", "push_nonces", "click_cleanup_failed"],
    ["push_nonces", "clicks", "nonce_cleanup_failed"],
  ])("a failure on %s still cleans %s", async (broken, other, message) => {
    await send(offerBody());
    await env.DB.exec(
      "INSERT INTO clicks (store, code, offer_id, destination, clicked_at, device_class) VALUES ('a', 'b', 'c', 'd', '2020-01-01T00:00:00.000Z', 'bot')",
    );
    await env.DB.exec(`DROP TABLE ${broken}`);
    const lines: string[] = [];
    const original = console.error;
    console.error = (line: string) => void lines.push(line);
    try {
      await expect(cron(NOW.getTime() + 86_400_000)).rejects.toThrow("no such table");
    } finally {
      console.error = original;
    }
    expect(lines.map((line) => (JSON.parse(line) as { message: string }).message)).toEqual([
      message,
    ]);
    const left = await env.DB.prepare(`SELECT COUNT(*) AS n FROM ${other}`).first("n");
    expect(left).toBe(0);
  });
});

describe("refusals", () => {
  it.each(["GET", "HEAD", "PUT", "DELETE", "OPTIONS"])("405 for %s", async (method) => {
    await send(offerBody());
    const response = await handled(new Request(URL_OF_PUSH, { method }));
    expect(response.status).toBe(405);
    expect(response.headers.get("Allow")).toBe("POST");
    if (method !== "HEAD") {
      await expectAnswer(response, 405, { error: "method_not_allowed" });
    }
  });

  it.each([
    "text/plain",
    "application/jsonp",
    "application/json; charset=latin1",
    "text/application/json",
  ])("415 for %s", async (type) => {
    const response = await send(offerBody(), { headers: { "Content-Type": type } });
    await expectAnswer(response, 415, { error: "unsupported_media_type" });
    await expectNothingWritten();
  });

  it("415 without a content type", async () => {
    const request = new Request(URL_OF_PUSH, { method: "POST", body: new Uint8Array([1]) });
    await expectAnswer(await handled(request), 415, { error: "unsupported_media_type" });
  });

  it("413 for an oversized body that carries no Content-Length, even signed", async () => {
    const raw = new Uint8Array(MAX_BODY_BYTES + 1).fill(32);
    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(raw);
        controller.close();
      },
    });
    const request = new Request(URL_OF_PUSH, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(await signedHeaders(raw)) },
      body: stream,
    });
    expect(request.headers.get("Content-Length")).toBeNull();
    await expectAnswer(await handled(request), 413, { error: "too_large" });
    await expectNothingWritten();
  });

  it("accepts the longest message of the port with 20 warnings and 20 details", async () => {
    const longest = "🦅".repeat(1000);
    const link = `https://a.example/${"🦅".repeat(982)}`;
    const twenty = Array<string>(20).fill(longest);
    const text = JSON.stringify(
      offerBody({
        title: longest,
        price_text: longest,
        link,
        preview_url: link,
        coupon: longest,
        niche: longest,
        seller: longest,
        warnings: twenty,
        details: twenty,
        facts: { ...(offerBody().facts as object), store: longest },
      }),
    );
    expect(new TextEncoder().encode(text).length).toBeGreaterThan(190_000);
    expect((await send(text)).status).toBe(200);
  });

  it("accepts a body of exactly 256 KiB and refuses one byte more", async () => {
    const text = JSON.stringify(offerBody());
    const padding = MAX_BODY_BYTES - new TextEncoder().encode(text).length;
    expect((await send(text + " ".repeat(padding))).status).toBe(200);
    expect((await send(text + " ".repeat(padding + 1))).status).toBe(413);
  });

  it.each<[string, SendOptions, string]>([
    ["an old timestamp", { timestamp: NOW_SECONDS - 301 }, "outside_time_window"],
    ["a future timestamp", { timestamp: NOW_SECONDS + 301 }, "outside_time_window"],
    ["another secret", { secret: "another-fake-secret-for-tests-00000000" }, "wrong_signature"],
    ["another path", { path: "/api/other" }, "wrong_signature"],
    ["a malformed nonce", { headers: { "X-Uirasu-Nonce": "x" } }, "malformed_headers"],
  ])("401 for %s, the reason only in the log", async (_name, options, reason) => {
    const response = await send(offerBody(), options);
    await expectAnswer(response, 401, { error: "unauthorized" });
    expect(logged).toEqual([["push_unauthorized", { reason }]]);
    await expectNothingWritten();
  });

  it("401 comes before anything is said about the body", async () => {
    const response = await send("not json", { timestamp: NOW_SECONDS - 301 });
    await expectAnswer(response, 401, { error: "unauthorized" });
  });

  it.each(Object.entries(inject("contract").invalid))("400 for invalid/%s", async (_name, text) => {
    await expectAnswer(await send(text), 400, { error: "invalid_body" });
    await expectNothingWritten();
  });

  it("400 for invalid UTF-8", async () => {
    const response = await send(new Uint8Array([0x7b, 0xff, 0x7d]));
    await expectAnswer(response, 400, { error: "invalid_body" });
    expect(logged).toEqual([["push_invalid_body", { field: "body" }]]);
  });

  it.each([undefined, "", "x".repeat(31)])("503 when the secret is %j", async (secret) => {
    const broken = secret === undefined ? { DB: env.DB } : { DB: env.DB, PUSH_SECRET: secret };
    const response = await handled(await pushRequest(offerBody()), { env: broken });
    await expectAnswer(response, 503, { error: "unavailable" });
    expect(response.headers.get("Retry-After")).toBeNull();
    expect(logged).toEqual([["push_secret_missing_or_short", {}]]);
    await expectNothingWritten();
  });

  it.each(["offers", "tracked_links", "push_nonces"] as const)(
    "503 with nothing half-written when D1 fails on %s",
    async (table) => {
      await env.DB.exec(`DROP TABLE ${table}`);
      const response = await send(offerBody());
      expect(response.headers.get("Retry-After")).toBe("60");
      await expectAnswer(response, 503, { error: "unavailable" });
      expect(logged).toEqual([
        [
          "push_store_failed",
          { publication_id: ID, error: expect.stringContaining("no such table") as string },
        ],
      ]);
      for (const other of ["offers", "tracked_links", "push_nonces"] as const) {
        if (other !== table) {
          expect(await rows(other)).toEqual([]);
        }
      }
    },
  );

  it("never logs the secret, the signature or the body", async () => {
    const lines: string[] = [];
    const original = console.error;
    console.error = (line: string) => void lines.push(line);
    try {
      const now = Math.floor(Date.now() / 1000);
      const requests = [
        await pushRequest('{"title":"marca-do-corpo"', { timestamp: now }),
        await pushRequest({ title: "marca-do-corpo" }, { timestamp: now }),
        await pushRequest({ title: "marca-do-corpo" }, { timestamp: 1 }),
      ];
      for (const request of requests) {
        await worker.fetch(incoming(request), pushEnv, createExecutionContext());
      }
      expect(lines).toHaveLength(3);
      for (const secret of ["marca-do-corpo", FAKE_SECRET, "v1="]) {
        expect(lines.join("\n")).not.toContain(secret);
      }
    } finally {
      console.error = original;
    }
  });
});

const incoming = (request: Request) =>
  request as unknown as Request<unknown, IncomingRequestCfProperties>;

async function visit(request: Request): Promise<Response> {
  const ctx = createExecutionContext();
  const response = await worker.fetch(incoming(request), pushEnv, ctx);
  await waitOnExecutionContext(ctx);
  return response;
}

describe("routing", () => {
  it("serves the push at the entry point with the real clock", async () => {
    const timestamp = Math.floor(Date.now() / 1000);
    const response = await visit(await pushRequest(offerBody(), { timestamp }));
    await expectAnswer(response, 200, { status: "applied", revision: 1 });
  });

  it("keeps the push path away from the Tracked Links", () => {
    expect(parseTrackedLinkPath("/api/offers")).toBeNull();
  });

  it.each(["/api/offers/", "/api/offers/x", "/api", "/API/offers", "//api/offers"])(
    "leaves %s to the other routes",
    async (path) => {
      const request = new Request(`https://uirasu.example.workers.dev${path}`, { method: "POST" });
      expect(await handlePush(request, pushEnv, deps())).toBeNull();
    },
  );

  it("answers 404 for robots.txt, which lets the engine post", async () => {
    const response = await visit(new Request("https://uirasu.example.workers.dev/robots.txt"));
    expect(response.status).toBe(404);
  });

  it("no public route shows a pushed Offer", async () => {
    await send(offerBody());
    for (const path of [
      "/",
      "/api/offers",
      `/api/offers/${ID}`,
      `/${ID}`,
      "/example-shop/k3T9xQ2a",
    ]) {
      const response = await visit(new Request(`https://uirasu.example.workers.dev${path}`));
      expect([404, 405]).toContain(response.status);
      expect(await response.text()).not.toMatch(/Teclado|shop\.example|sf-/);
    }
  });
});
