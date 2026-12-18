import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import { allowedRedirectUrl } from "../../src/tracked-links/redirect-policy";
import { STORE_HOSTS } from "../../src/tracked-links/stores";

const hosts = { shop: ["s.shop.example", "shop.example"] };

describe("allowedRedirectUrl", () => {
  it.each([
    "https://s.shop.example/p/1?sub_id=x",
    "https://shop.example/",
    "https://SHOP.example/x",
  ])("allows the store's own https hosts: %s", (target) => {
    expect(allowedRedirectUrl("shop", target, hosts)?.href).toBe(new URL(target).href);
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
    expect(allowedRedirectUrl(store, target, hosts)).toBeNull();
  });

  it.each([
    [" https://s.shop.example/p ", "https://s.shop.example/p"],
    ["\thttps://s.shop.example/p\n", "https://s.shop.example/p"],
    ["https://s.shop.ex\tample/p?a=1\n&b=2", "https://s.shop.example/p?a=1&b=2"],
    [
      "https://s.shop.example/café?q=promoção",
      "https://s.shop.example/caf%C3%A9?q=promo%C3%A7%C3%A3o",
    ],
  ])("normalizes %j to a header-safe URL", (target, href) => {
    expect(allowedRedirectUrl("shop", target, hosts)?.href).toBe(href);
  });

  it("refuses a store listed without hosts", () => {
    expect(allowedRedirectUrl("shop", "https://s.shop.example/p", { shop: [] })).toBeNull();
  });

  it("lets no store through until its linking rules are read", () => {
    expect(STORE_HOSTS).toEqual({});
    expect(allowedRedirectUrl("amazon", "https://www.amazon.com.br/dp/X", STORE_HOSTS)).toBeNull();
  });

  it("never allows a host outside the store's list", async () => {
    await fc.assert(
      fc.property(fc.webUrl({ validSchemes: ["https", "http"] }), (target) => {
        const url = allowedRedirectUrl("shop", target, hosts);
        if (url !== null) {
          expect(url.protocol).toBe("https:");
          expect(hosts.shop).toContain(url.hostname);
        }
      }),
    );
  });
});
