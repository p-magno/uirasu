import * as fc from "fast-check";
import { describe, expect, inject, it } from "vitest";
import { parsePush } from "../../src/push/validation";
import { offerBody } from "../push-fixtures";

const parse = (text: string) => parsePush(new TextEncoder().encode(text));
const parseBody = (body: unknown) => parse(JSON.stringify(body));
const { valid, invalid } = inject("contract");

describe("published examples", () => {
  it("cover both sides", () => {
    expect(Object.keys(valid).length).toBeGreaterThanOrEqual(2);
    expect(Object.keys(invalid).length).toBeGreaterThanOrEqual(2);
  });

  it.each(Object.entries(valid))("accepts valid/%s", (_name, text) => {
    expect(parse(text)).toMatchObject({ ok: true });
  });

  it.each(Object.entries(invalid))("refuses invalid/%s", (_name, text) => {
    expect(parse(text)).toMatchObject({ ok: false });
  });
});

describe("parsePush", () => {
  it("reads every known field and drops the unknown ones", () => {
    const body = offerBody();
    const facts = body.facts as object;
    const result = parseBody({
      ...body,
      future: 1,
      facts: { ...facts, future: 1 },
      tracked_link: { store: "example-shop", code: "k3T9xQ2a", future: 1 },
    });
    expect(result).toEqual({ ok: true, push: body });
  });

  const text = "a".repeat(1000);
  it.each<[string, unknown]>([
    ["schema_version", "1.12.345"],
    ["revision", 9_007_199_254_740_991],
    ["destination_id", "a".repeat(64)],
    ["destination_id", "0_a-b"],
    ["pushed_at", "2028-02-29T23:59:59.123456789Z"],
    ["title", text],
    ["title", "🦅".repeat(1000)],
    ["price_text", " "],
    ["link", `https://a.example/${"b".repeat(982)}`],
    ["link", "https://a.example/café"],
    ["preview_url", null],
    ["coupon", null],
    ["niche", null],
    ["seller", null],
    ["warnings", []],
    ["details", ["a", text]],
    ["facts", null],
    ["facts", { store: null, price: null, reference_price: null, median_price: null }],
    ["tracked_link", null],
    ["tracked_link", { store: "a".repeat(32), code: "00000000" }],
  ])("accepts %s = %j", (field, value) => {
    expect(parseBody(offerBody({ [field]: value }))).toEqual({
      ok: true,
      push: offerBody({ [field]: value }),
    });
  });

  const money = { amount_minor: 1, currency: "BRL" };
  const facts = { store: null, price: money, reference_price: null, median_price: null };
  it.each<[string, unknown]>([
    ["schema_version", "1.0"],
    ["schema_version", "11.0.0"],
    ["schema_version", "1.0.0-rc1"],
    ["schema_version", "v1.0.0"],
    ["schema_version", 1],
    ["publication_id", `sf-${"0".repeat(31)}`],
    ["publication_id", `sf-${"0".repeat(33)}`],
    ["publication_id", `xsf-${"0".repeat(32)}`],
    ["publication_id", `sf-${"A".repeat(32)}`],
    ["revision", -1],
    ["revision", null],
    ["revision", true],
    ["destination_id", ""],
    ["destination_id", "a".repeat(65)],
    ["destination_id", "-a"],
    ["destination_id", "Aa"],
    ["pushed_at", "2026-12-22T12:00:00"],
    ["pushed_at", "2026-12-22 12:00:00Z"],
    ["pushed_at", "2026-12-22T12:00:00.Z"],
    ["pushed_at", "2026-12-22T12:00:00.1234567890Z"],
    ["pushed_at", "2026-02-30T12:00:00Z"],
    ["pushed_at", "2026-13-01T12:00:00Z"],
    ["pushed_at", "2026-12-22T24:00:00Z"],
    ["pushed_at", "x2026-12-22T12:00:00Z"],
    ["pushed_at", "2026-12-22T12:00:00Zx"],
    ["kind", null],
    ["kind", "Promotion"],
    ["title", null],
    ["title", "🦅".repeat(1001)],
    ["price_text", ""],
    ["link", ""],
    ["link", "HTTPS://a.example/"],
    ["link", "https:///a"],
    ["link", "https://[/"],
    ["link", " https://a.example/"],
    ["link", "https://a.example/\n"],
    ["link", `https://a.example/${"b".repeat(983)}`],
    ["preview_url", "http://a.example/"],
    ["coupon", ""],
    ["niche", 1],
    ["seller", {}],
    ["warnings", null],
    ["warnings", { length: 0 }],
    ["warnings", [""]],
    ["details", ["a".repeat(1001)]],
    ["facts", []],
    ["facts", "x"],
    ["facts", { ...facts, store: "" }],
    ["facts", { ...facts, store: undefined }],
    ["facts", { ...facts, price: undefined }],
    ["facts", { ...facts, reference_price: undefined }],
    ["facts", { ...facts, price: [] }],
    ["facts", { ...facts, price: { currency: "BRL" } }],
    ["facts", { ...facts, price: { amount_minor: 1 } }],
    ["facts", { ...facts, price: { ...money, amount_minor: 0 } }],
    ["facts", { ...facts, price: { ...money, amount_minor: 2 ** 53 } }],
    ["facts", { ...facts, price: { ...money, currency: "BRLL" } }],
    ["facts", { ...facts, price: { ...money, currency: "xBRL" } }],
    ["facts", { ...facts, reference_price: { ...money, extra: 1 } }],
    ["facts", { ...facts, median_price: 1 }],
    ["tracked_link", []],
    ["tracked_link", { store: "a" }],
    ["tracked_link", { code: "k3T9xQ2a" }],
    ["tracked_link", { store: "a".repeat(33), code: "k3T9xQ2a" }],
    ["tracked_link", { store: "a", code: "k3T9xQ2ab" }],
    ["tracked_link", { store: "a", code: 12345678 }],
    ["tracked_link", { store: 1, code: "k3T9xQ2a" }],
  ])("refuses %s = %j and names only the field", (field, value) => {
    expect(parseBody(offerBody({ [field]: value }))).toEqual({ ok: false, field });
  });

  it.each(Object.keys(offerBody()))("requires %s", (field) => {
    expect(parseBody(offerBody({ [field]: undefined }))).toEqual({ ok: false, field });
  });

  it("requires a link behind a Tracked Link", () => {
    expect(parseBody(offerBody({ link: null }))).toEqual({ ok: false, field: "tracked_link" });
    expect(parseBody(offerBody({ link: null, tracked_link: null }))).toMatchObject({ ok: true });
  });

  it.each(["", "{", "null", "[]", '"text"', "1", "\uFEFF{}"])(
    "refuses a body that is not a JSON object: %j",
    (text) => {
      expect(parse(text)).toEqual({ ok: false, field: "body" });
    },
  );

  it("refuses a byte order mark before a valid body", () => {
    expect(parse(`\uFEFF${JSON.stringify(offerBody())}`)).toEqual({ ok: false, field: "body" });
  });

  it("refuses invalid UTF-8 instead of replacing it", () => {
    const bytes = new TextEncoder().encode(JSON.stringify(offerBody({ title: "abc" })));
    bytes[bytes.indexOf(0x61, 60)] = 0xff;
    expect(parsePush(bytes)).toEqual({ ok: false, field: "body" });
  });

  it("does not read fields from the prototype", () => {
    const text = JSON.stringify(offerBody({ title: undefined })).replace(
      "{",
      '{"__proto__":{"title":"x"},',
    );
    expect(parse(text)).toEqual({ ok: false, field: "title" });
  });
});

describe("properties", () => {
  const part = fc.string({ unit: "binary", minLength: 1, maxLength: 1000 });
  const optional = fc.option(part);

  it("gives back every valid text exactly as sent", async () => {
    await fc.assert(
      fc.property(
        fc.record({
          title: part,
          price_text: part,
          coupon: optional,
          niche: optional,
          seller: optional,
          warnings: fc.array(part, { maxLength: 4 }),
          details: fc.array(part, { maxLength: 4 }),
          revision: fc.integer({ min: 1, max: Number.MAX_SAFE_INTEGER }),
        }),
        (changes) => {
          const body = offerBody(changes);
          expect(parseBody(body)).toEqual({ ok: true, push: body });
        },
      ),
    );
  });

  it("answers for any bytes without throwing, and never accepts them", async () => {
    await fc.assert(
      fc.property(fc.uint8Array({ maxLength: 200 }), (bytes) => {
        expect(parsePush(new Uint8Array(bytes)).ok).toBe(false);
      }),
    );
  });

  it("answers for any JSON value in any field without throwing", async () => {
    await fc.assert(
      fc.property(
        fc.constantFrom(...Object.keys(offerBody())),
        fc.jsonValue({ maxDepth: 3 }),
        (field, value) => {
          const body = offerBody({ [field]: value });
          const result = parseBody(body);
          if (!result.ok) {
            expect(field === "link" ? ["link", "tracked_link"] : [field]).toContain(result.field);
          }
        },
      ),
    );
  });
});
