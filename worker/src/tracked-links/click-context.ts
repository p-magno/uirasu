/** Device classes a click keeps instead of the User-Agent (ADR 0090). */
export type DeviceClass = "mobile" | "desktop" | "tablet" | "bot" | "unknown";

/** What a click keeps about its visit: never the IP, the User-Agent or the full referrer. */
export interface ClickContext {
  readonly country: string | null;
  readonly referrerHost: string | null;
  readonly deviceClass: DeviceClass;
}

/** Classifies a User-Agent into a device class; the User-Agent itself is never stored. */
export function deviceClassOf(userAgent: string | null): DeviceClass {
  const agent = userAgent ?? "";
  if (
    /bot|crawl|spider|slurp|preview|facebookexternalhit|whatsapp|headless|curl|wget|python-|go-http-client|okhttp|java\/|axios|node-fetch|httpclient/i.test(
      agent,
    )
  ) {
    return "bot";
  }
  if (/ipad|tablet|kindle|silk|playbook|android(?!.*mobile)/i.test(agent)) {
    return "tablet";
  }
  if (/mobi|iphone|ipod|windows phone|blackberry|opera mini/i.test(agent)) {
    return "mobile";
  }
  if (/windows nt|macintosh|x11|cros|linux/i.test(agent)) {
    return "desktop";
  }
  return "unknown";
}

/** Longest host name DNS allows; a longer referrer host is cut to this length. */
export const MAX_REFERRER_HOST_LENGTH = 253;

/** Keeps only the host of an `http` or `https` referrer, such as `instagram.com`; never its path or query. */
export function referrerHostOf(referrer: string | null): string | null {
  let url: URL;
  try {
    url = new URL(referrer ?? "");
  } catch {
    return null;
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") {
    return null;
  }
  return url.hostname.slice(0, MAX_REFERRER_HOST_LENGTH);
}

/**
 * Keeps the two-letter country code Cloudflare gives (such as `BR`). Codes that are not two
 * letters, such as `T1` (Tor), become unknown (`null`); so does `XX`, Cloudflare's code for
 * an unknown country.
 */
export function countryOf(country: unknown): string | null {
  return typeof country === "string" && country !== "XX" && /^[A-Z]{2}$/.test(country)
    ? country
    : null;
}

/** Reads the click context from a request without keeping anything else from it. */
export function clickContextOf(request: Request): ClickContext {
  const cf = (request as { cf?: { country?: unknown } }).cf;
  return {
    country: countryOf(cf?.country),
    referrerHost: referrerHostOf(request.headers.get("Referer")),
    deviceClass: deviceClassOf(request.headers.get("User-Agent")),
  };
}
