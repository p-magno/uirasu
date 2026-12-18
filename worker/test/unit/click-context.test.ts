import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import {
  clickContextOf,
  countryOf,
  deviceClassOf,
  MAX_REFERRER_HOST_LENGTH,
  referrerHostOf,
} from "../../src/tracked-links/click-context";

describe("deviceClassOf", () => {
  it.each([
    [null, "unknown"],
    ["", "unknown"],
    ["   ", "unknown"],
    ["SomethingElse/1.0", "unknown"],
    ["TelegramBot (like TwitterBot)", "bot"],
    ["facebookexternalhit/1.1", "bot"],
    ["WhatsApp/2.23.20.0 A", "bot"],
    ["Mozilla/5.0 (compatible; Googlebot/2.1)", "bot"],
    ["Mozilla/5.0 (X11; Linux x86_64) HeadlessChrome/120.0", "bot"],
    ["curl/8.4.0", "bot"],
    ["python-requests/2.31", "bot"],
    ["Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X)", "tablet"],
    ["Mozilla/5.0 (Linux; Android 14; SM-X710) AppleWebKit/537.36 Safari/537.36", "tablet"],
    ["Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Mobile/15E148", "mobile"],
    ["Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Mobile Safari/537.36", "mobile"],
    ["Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0", "desktop"],
    ["Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) Safari/605.1.15", "desktop"],
    ["Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:120.0) Firefox/120.0", "desktop"],
    ["Mozilla/5.0 (X11; CrOS x86_64 14541.0.0)", "desktop"],
  ])("classifies %j as %s", (userAgent, expected) => {
    expect(deviceClassOf(userAgent)).toBe(expected);
  });

  it("always answers one of the five classes", async () => {
    await fc.assert(
      fc.property(fc.option(fc.string(), { nil: null }), (userAgent) => {
        expect(["mobile", "desktop", "tablet", "bot", "unknown"]).toContain(
          deviceClassOf(userAgent),
        );
      }),
    );
  });
});

describe("referrerHostOf", () => {
  it.each([
    ["https://www.instagram.com/p/abc?igsh=secret#x", "www.instagram.com"],
    ["http://t.co/abc", "t.co"],
    ["https://User:Pass@Example.COM:8443/path?q=1", "example.com"],
  ])("keeps only the host of %s", (referrer, expected) => {
    expect(referrerHostOf(referrer)).toBe(expected);
  });

  it.each([
    null,
    "",
    "not a url",
    "android-app://org.telegram.messenger/",
    "file:///etc/passwd",
    "data:text/plain,hi",
  ])("keeps nothing from %j", (referrer) => {
    expect(referrerHostOf(referrer)).toBeNull();
  });

  it("cuts a host longer than 253 characters", () => {
    const label = "a".repeat(60);
    const host = [label, label, label, label, label].join(".");
    expect(host.length).toBeGreaterThan(MAX_REFERRER_HOST_LENGTH);

    expect(referrerHostOf(`https://${host}/p`)).toBe(host.slice(0, MAX_REFERRER_HOST_LENGTH));
    expect(referrerHostOf(`https://${host.slice(0, 253)}/p`)).toBe(host.slice(0, 253));
  });

  it("never keeps a path, a query or credentials", async () => {
    await fc.assert(
      fc.property(fc.webUrl({ withQueryParameters: true, withFragments: true }), (referrer) => {
        const host = referrerHostOf(referrer);
        expect(host).toBe(new URL(referrer).hostname.slice(0, MAX_REFERRER_HOST_LENGTH));
        expect(host).not.toMatch(/[/?#@:]/);
      }),
    );
  });
});

describe("countryOf", () => {
  it.each([
    ["BR", "BR"],
    ["US", "US"],
    ["XX", null],
    ["T1", null],
    ["A1", null],
    ["br", null],
    ["BRA", null],
    ["", null],
    [undefined, null],
    [55, null],
    [["BR"], null],
  ])("reads %j as %j", (country, expected) => {
    expect(countryOf(country)).toBe(expected);
  });
});

describe("clickContextOf", () => {
  it("reads country, referrer host and device class, and nothing else", () => {
    const request = new Request("https://w.example/shop/k3T9xQ2a", {
      headers: {
        Referer: "https://www.instagram.com/p/abc?igsh=secret",
        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Mobile/15E148",
      },
    });
    Object.defineProperty(request, "cf", { value: { country: "BR", city: "Brasília" } });

    expect(clickContextOf(request)).toEqual({
      country: "BR",
      referrerHost: "www.instagram.com",
      deviceClass: "mobile",
    });
  });

  it("works without Cloudflare data or headers", () => {
    expect(clickContextOf(new Request("https://w.example/shop/k3T9xQ2a"))).toEqual({
      country: null,
      referrerHost: null,
      deviceClass: "unknown",
    });
  });
});
