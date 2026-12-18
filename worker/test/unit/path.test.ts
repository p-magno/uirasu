import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import { MAX_STORE_LENGTH, parseTrackedLinkPath } from "../../src/tracked-links/path";

const BASE62 = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
const code = fc.string({
  unit: fc.constantFrom(...Array.from(BASE62)),
  minLength: 8,
  maxLength: 8,
});
const store = fc
  .array(
    fc.string({
      unit: fc.constantFrom(...Array.from("abcdefghijklmnopqrstuvwxyz0123456789")),
      minLength: 1,
      maxLength: 6,
    }),
    {
      minLength: 1,
      maxLength: 4,
    },
  )
  .map((words) => words.join("-"));

describe("parseTrackedLinkPath", () => {
  it("reads the store and the code", () => {
    expect(parseTrackedLinkPath("/shopee/k3T9xQ2a")).toEqual({ store: "shopee", code: "k3T9xQ2a" });
    expect(parseTrackedLinkPath("/ali-express/00000000")).toEqual({
      store: "ali-express",
      code: "00000000",
    });
  });

  it.each([
    "/",
    "",
    "/shopee",
    "/shopee/",
    "shopee/k3T9xQ2a",
    "x/shopee/k3T9xQ2a",
    "/shopee/k3T9xQ2a/",
    "/shopee/k3T9xQ2a/extra",
    "//k3T9xQ2a",
    "/Shopee/k3T9xQ2a",
    "/shop_ee/k3T9xQ2a",
    "/-shopee/k3T9xQ2a",
    "/shopee-/k3T9xQ2a",
    "/sho--pee/k3T9xQ2a",
    "/shopee/k3T9xQ2",
    "/shopee/k3T9xQ2ab",
    "/shopee/k3T9-Q2a",
    "/shopee/k3T9%2FQ2",
    "/shopee/k3T9xQ2a\n",
    "/shopee\n/k3T9xQ2a",
  ])("rejects %j", (pathname) => {
    expect(parseTrackedLinkPath(pathname)).toBeNull();
  });

  it("caps the store slug length", () => {
    expect(parseTrackedLinkPath(`/${"a".repeat(MAX_STORE_LENGTH)}/k3T9xQ2a`)).not.toBeNull();
    expect(parseTrackedLinkPath(`/${"a".repeat(MAX_STORE_LENGTH + 1)}/k3T9xQ2a`)).toBeNull();
  });

  it("round-trips every well-formed Tracked Link", async () => {
    await fc.assert(
      fc.property(
        store.filter((s) => s.length <= MAX_STORE_LENGTH),
        code,
        (s, c) => {
          expect(parseTrackedLinkPath(`/${s}/${c}`)).toEqual({ store: s, code: c });
        },
      ),
    );
  });

  it("never accepts a path that is not exactly two segments", async () => {
    await fc.assert(
      fc.property(fc.string(), (pathname) => {
        const parsed = parseTrackedLinkPath(pathname);
        if (parsed !== null) {
          expect(pathname).toBe(`/${parsed.store}/${parsed.code}`);
        }
      }),
    );
  });
});
