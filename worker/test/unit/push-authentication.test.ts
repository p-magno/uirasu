import { describe, expect, inject, it } from "vitest";
import {
  authenticate,
  isUsableSecret,
  PUSH_PATH,
  TIMESTAMP_TOLERANCE_SECONDS,
} from "../../src/push/authentication";
import { FAKE_SECRET, NOW, NOW_SECONDS, signedHeaders, type SignOptions } from "../push-fixtures";

const BODY = '{"title":"Oferta de exemplo, ação"}';
const encode = (text: string) => new TextEncoder().encode(text);

const check = (headers: Record<string, string>, body = BODY, now = NOW, secret = FAKE_SECRET) =>
  authenticate(new Headers(headers), encode(body), secret, now);

const sign = (options: SignOptions = {}) => signedHeaders(BODY, options);

interface Vector {
  name: string;
  secret: string;
  timestamp: string;
  nonce: string;
  body: string;
  signature: string;
}
const { vectors } = JSON.parse(inject("contract").signatureVectors) as { vectors: Vector[] };

describe("published signature vectors", () => {
  it("are not empty", () => {
    expect(vectors.length).toBeGreaterThanOrEqual(2);
  });

  it.each(vectors)("accepts: $name", async (vector) => {
    const headers = {
      "X-Uirasu-Timestamp": vector.timestamp,
      "X-Uirasu-Nonce": vector.nonce,
      "X-Uirasu-Signature": vector.signature,
    };
    const now = new Date(Number(vector.timestamp) * 1000);

    expect(await check(headers, vector.body, now, vector.secret)).toEqual({
      ok: true,
      nonce: vector.nonce,
      timestamp: Number(vector.timestamp),
    });
    expect(await check(headers, `${vector.body} `, now, vector.secret)).toEqual({
      ok: false,
      reason: "wrong_signature",
    });
  });
});

describe("time window", () => {
  it("is 300 seconds", () => {
    expect(TIMESTAMP_TOLERANCE_SECONDS).toBe(300);
  });

  it.each([-300, -1, 0, 1, 300])("accepts a timestamp %i s away", async (seconds) => {
    const headers = await sign({ timestamp: NOW_SECONDS + seconds });
    expect(await check(headers)).toMatchObject({ ok: true, timestamp: NOW_SECONDS + seconds });
  });

  it.each([-301, 301, -86_400, 86_400])("refuses a timestamp %i s away", async (seconds) => {
    const headers = await sign({ timestamp: NOW_SECONDS + seconds });
    expect(await check(headers)).toEqual({ ok: false, reason: "outside_time_window" });
  });

  it("counts the milliseconds of the Worker's clock", async () => {
    const headers = await sign({ timestamp: NOW_SECONDS - 300 });
    expect(await check(headers, BODY, new Date(NOW.getTime() + 1))).toEqual({
      ok: false,
      reason: "outside_time_window",
    });
  });
});

describe("signature", () => {
  it.each<[string, SignOptions]>([
    ["another path", { path: "/api/offer" }],
    ["another method", { method: "PUT" }],
    ["another secret", { secret: `${FAKE_SECRET}x` }],
  ])("refuses a signature made for %s", async (_name, options) => {
    expect(await check(await sign(options))).toEqual({ ok: false, reason: "wrong_signature" });
  });

  it("refuses a changed body, time or nonce", async () => {
    const headers = await sign();
    const wrong = { ok: false, reason: "wrong_signature" };
    expect(await check(headers, BODY.replace("exemplo", "Exemplo"))).toEqual(wrong);
    expect(await check({ ...headers, "X-Uirasu-Timestamp": String(NOW_SECONDS + 1) })).toEqual(
      wrong,
    );
    expect(await check({ ...headers, "X-Uirasu-Nonce": "0".repeat(32) })).toEqual(wrong);
    expect(await check({ ...headers, "X-Uirasu-Signature": `v1=${"0".repeat(64)}` })).toEqual(
      wrong,
    );
  });

  it.each(["X-Uirasu-Timestamp", "X-Uirasu-Nonce", "X-Uirasu-Signature"])(
    "refuses a request without %s",
    async (name) => {
      const headers = Object.entries(await sign()).filter(([key]) => key !== name);
      expect(await check(Object.fromEntries(headers))).toEqual({
        ok: false,
        reason: "malformed_headers",
      });
    },
  );

  it.each<[string, (value: string) => string]>([
    ["X-Uirasu-Timestamp", () => ""],
    ["X-Uirasu-Timestamp", () => "0"],
    ["X-Uirasu-Timestamp", (v) => `${v}.0`],
    ["X-Uirasu-Timestamp", (v) => `0${v}`],
    ["X-Uirasu-Timestamp", (v) => `+${v}`],
    ["X-Uirasu-Timestamp", (v) => `${v}, ${v}`],
    ["X-Uirasu-Timestamp", () => "1".repeat(13)],
    ["X-Uirasu-Nonce", (v) => v.slice(1)],
    ["X-Uirasu-Nonce", (v) => `${v}0`],
    ["X-Uirasu-Nonce", () => "A".repeat(32)],
    ["X-Uirasu-Nonce", () => "g".repeat(32)],
    ["X-Uirasu-Signature", (v) => v.slice(3)],
    ["X-Uirasu-Signature", (v) => v.replace("v1=", "v2=")],
    ["X-Uirasu-Signature", (v) => v.slice(0, -1)],
    ["X-Uirasu-Signature", (v) => `${v}0`],
    ["X-Uirasu-Signature", (v) => `x${v}`],
    ["X-Uirasu-Signature", () => `v1=${"A".repeat(64)}`],
  ])("refuses a malformed %s (%s)", async (name, change) => {
    const headers = await sign();
    expect(await check({ ...headers, [name]: change(headers[name] ?? "") })).toEqual({
      ok: false,
      reason: "malformed_headers",
    });
  });
});

describe("isUsableSecret", () => {
  it.each([undefined, "", "a".repeat(31)])("refuses %j", (secret) => {
    expect(isUsableSecret(secret)).toBe(false);
  });

  it("accepts 32 characters or more", () => {
    expect(isUsableSecret("a".repeat(32))).toBe(true);
  });
});

it("signs the path the Worker serves", () => {
  expect(PUSH_PATH).toBe("/api/offers");
});
