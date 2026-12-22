// Sabotage cases (#142): whoever does not hold the secret changes nothing, and nobody, not even
// with the secret, turns the push into an open redirect or takes another Offer's link.
import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import { handlePush } from "../../src/push/handler";
import { handleTrackedLink } from "../../src/tracked-links/handler";
import { FAKE_SECRET, NOW, NOW_SECONDS, offerBody, signedHeaders } from "../push-fixtures";

const ORIGIN = "https://uirasu.example.workers.dev";
const deps = { now: () => NOW, log: () => undefined };
const pushEnv = { ...env, PUSH_SECRET: FAKE_SECRET };

const post = (body: string, headers: Record<string, string>, path = "/api/offers") =>
  handlePush(
    new Request(`${ORIGIN}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...headers },
      body,
    }),
    pushEnv,
    deps,
  );

async function snapshot(): Promise<string> {
  const tables = await env.DB.batch(
    ["offers", "tracked_links", "push_nonces"].map((t) => env.DB.prepare(`SELECT * FROM ${t}`)),
  );
  return JSON.stringify(tables.map((table) => table.results));
}

const GENUINE = JSON.stringify(offerBody());
const FORGED = JSON.stringify(offerBody({ revision: 99, link: "https://evil.example/" }));
let genuine: Record<string, string> = {};
beforeEach(async () => {
  genuine = await signedHeaders(GENUINE);
  expect((await post(GENUINE, genuine))?.status).toBe(200);
});

const SIGNATURE = "X-Uirasu-Signature";
const forgeries: Record<string, () => Promise<Record<string, string>>> = {
  "no headers at all": () => Promise.resolve({}),
  "the genuine headers over another body": () => Promise.resolve(genuine),
  "a new nonce with the genuine signature": () =>
    Promise.resolve({ ...genuine, "X-Uirasu-Nonce": "0".repeat(32) }),
  "an empty secret": () => signedHeaders(FORGED, { secret: "\0" }),
  "the secret with a line break": () => signedHeaders(FORGED, { secret: `${FAKE_SECRET}\n` }),
  "a signature of another version": async () => {
    const headers = await signedHeaders(FORGED);
    return { ...headers, [SIGNATURE]: (headers[SIGNATURE] ?? "").replace("v1=", "v0=") };
  },
  "a truncated signature": async () => {
    const headers = await signedHeaders(FORGED);
    return { ...headers, [SIGNATURE]: (headers[SIGNATURE] ?? "").slice(0, 35) };
  },
  "an empty signature": async () => ({ ...(await signedHeaders(FORGED)), [SIGNATURE]: "v1=" }),
  "two signatures in one header": async () => {
    const headers = await signedHeaders(FORGED);
    return { ...headers, [SIGNATURE]: `v1=${"0".repeat(64)}, ${headers[SIGNATURE] ?? ""}` };
  },
  "a valid signature kept for later": () => signedHeaders(FORGED, { timestamp: NOW_SECONDS - 301 }),
  "a valid signature made for much later": () =>
    signedHeaders(FORGED, { timestamp: NOW_SECONDS + 86_400 }),
  "a timestamp that is not a number": () => signedHeaders(FORGED, { timestamp: "NaN" }),
  "a timestamp in milliseconds": () => signedHeaders(FORGED, { timestamp: NOW.getTime() }),
};

describe("forged push sabotage", () => {
  it.each(Object.entries(forgeries))("%s changes nothing", async (_name, forge) => {
    const before = await snapshot();

    const response = await post(FORGED, await forge());

    expect(response?.status).toBe(401);
    expect(await response?.text()).toBe('{"error":"unauthorized"}');
    expect(await snapshot()).toBe(before);
  });

  it("every refusal looks the same from outside", async () => {
    const answers = new Set<string>();
    for (const forge of Object.values(forgeries)) {
      const response = await post(FORGED, await forge());
      answers.add(
        JSON.stringify([response?.status, [...(response?.headers ?? [])], await response?.text()]),
      );
    }
    expect(answers.size).toBe(1);
  });

  it("the genuine request sent again changes nothing", async () => {
    const before = await snapshot();
    expect((await post(GENUINE, genuine))?.status).toBe(409);
    expect((await post(GENUINE, genuine, "/api/offers?again=1"))?.status).toBe(409);
    expect(await snapshot()).toBe(before);
  });

  it("with the secret, a foreign link is stored but never redirects", async () => {
    expect((await post(FORGED, await signedHeaders(FORGED)))?.status).toBe(200);

    const response = await handleTrackedLink(new Request(`${ORIGIN}/example-shop/k3T9xQ2a`), env, {
      ...deps,
      storeHosts: { "example-shop": ["s.shop.example"] },
      waitUntil: () => undefined,
    });

    expect(response?.status).toBe(404);
    expect(response?.headers.get("Location")).toBeNull();
  });

  it("with the secret, SQL in the text stays text", async () => {
    const title = "x'); DROP TABLE offers; --";
    const body = JSON.stringify(offerBody({ revision: 2, title }));
    expect((await post(body, await signedHeaders(body)))?.status).toBe(200);
    expect(await env.DB.prepare("SELECT title FROM offers").first("title")).toBe(title);
  });
});
