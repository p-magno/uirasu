import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import { isAllowedRedirect } from "../../src/tracked-links/redirect-policy";
import { STORE_HOSTS } from "../../src/tracked-links/stores";

const hosts = { shop: ["s.shop.example", "shop.example"] };

describe("isAllowedRedirect", () => {
  it.each([
    "https://s.shop.example/p/1?sub_id=x",
    "https://shop.example/",
    "https://SHOP.example/x",
  ])("allows the store's own https hosts: %s", (target) => {
    expect(isAllowedRedirect("shop", target, hosts)).toBe(true);
  });

  it.each([
    ["shop", "http://s.shop.example/p"],
    ["shop", "https://evil.example/p"],
    ["shop", "https://s.shop.example.evil.example/p"],
    ["shop", "https://evil.example/s.shop.example"],
    ["shop", "https://user@s.shop.example/p"],
    ["shop", "https://:pw@s.shop.example/p"],
    ["shop", "https://s.shop.example:444/p"],
    ["shop", "javascript:alert(1)"],
    ["shop", "//s.shop.example/p"],
    ["shop", ""],
    ["other", "https://s.shop.example/p"],
    ["toString", "https://s.shop.example/p"],
    ["__proto__", "https://s.shop.example/p"],
  ])("refuses %s -> %s", (store, target) => {
    expect(isAllowedRedirect(store, target, hosts)).toBe(false);
  });

  it("refuses a store listed without hosts", () => {
    expect(isAllowedRedirect("shop", "https://s.shop.example/p", { shop: [] })).toBe(false);
  });

  it("lets no store through until its linking rules are read", () => {
    expect(STORE_HOSTS).toEqual({});
    expect(isAllowedRedirect("amazon", "https://www.amazon.com.br/dp/X", STORE_HOSTS)).toBe(false);
  });

  it("never allows a host outside the store's list", async () => {
    await fc.assert(
      fc.property(fc.webUrl({ validSchemes: ["https", "http"] }), (target) => {
        if (isAllowedRedirect("shop", target, hosts)) {
          const url = new URL(target);
          expect(url.protocol).toBe("https:");
          expect(hosts.shop).toContain(url.hostname);
        }
      }),
    );
  });
});
