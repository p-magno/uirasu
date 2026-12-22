import { parseTrackedLinkPath, type TrackedLinkPath } from "../tracked-links/path";

// The contract is schemas/storefront-push/v1.schema.json; the tests run every published example
// through this file, so the two cannot drift apart unnoticed.

/** The kinds a public Destination receives; the others belong to a person (ADR 0110). */
const KINDS = ["promotion", "possible_price_bug", "coupon", "perk"] as const;

const MAX_TEXT_LENGTH = 1000;

export interface PushedMoney {
  readonly amount_minor: number;
  readonly currency: string;
}

export interface PushedFacts {
  readonly store: string | null;
  readonly price: PushedMoney | null;
  readonly reference_price: PushedMoney | null;
  readonly median_price: PushedMoney | null;
}

/** The body of a push, with the field names of the contract. */
export interface OfferPush {
  readonly schema_version: string;
  readonly publication_id: string;
  readonly revision: number;
  readonly destination_id: string;
  readonly pushed_at: string;
  readonly kind: (typeof KINDS)[number];
  readonly title: string;
  readonly price_text: string;
  readonly link: string | null;
  readonly preview_url: string | null;
  readonly coupon: string | null;
  readonly niche: string | null;
  readonly seller: string | null;
  readonly warnings: readonly string[];
  readonly details: readonly string[];
  readonly facts: PushedFacts | null;
  readonly tracked_link: TrackedLinkPath | null;
}

/** `field` names the first field refused (`body` for the whole), never its value. */
export type ParsedPush =
  { readonly ok: true; readonly push: OfferPush } | { readonly ok: false; readonly field: string };

class InvalidField extends Error {}

type Reader<T> = (value: unknown) => T;
type Json = Record<string, unknown>;

function check(valid: boolean): asserts valid {
  if (!valid) {
    throw new InvalidField();
  }
}

const object: Reader<Json> = (value) => {
  check(typeof value === "object" && value !== null && !Array.isArray(value));
  return value as Json;
};

const text: Reader<string> = (value) => {
  // The schema and the Python port count characters, not UTF-16 units: an emoji is one.
  check(typeof value === "string" && value !== "" && Array.from(value).length <= MAX_TEXT_LENGTH);
  return value;
};

const matching =
  (pattern: RegExp): Reader<string> =>
  (value) => {
    check(typeof value === "string" && pattern.test(value));
    return value;
  };

const httpsUrl: Reader<string> = (value) => {
  const url = text(value);
  check(/^https:\/\/[^\s/]+\S*$/.test(url) && URL.canParse(url));
  return url;
};

const positiveInteger: Reader<number> = (value) => {
  check(Number.isSafeInteger(value) && (value as number) >= 1);
  return value as number;
};

const utcTime: Reader<string> = (value) => {
  const time = matching(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z$/)(value);
  // A date that does not exist (30 February) is refused or rolled over by the parser.
  const seconds = time.slice(0, 19);
  const parsed = new Date(`${seconds}Z`);
  check(!Number.isNaN(parsed.getTime()) && parsed.toISOString().startsWith(seconds));
  return time;
};

const kind: Reader<OfferPush["kind"]> = (value) => {
  const found = KINDS.find((known) => known === value);
  check(found !== undefined);
  return found;
};

const nullable =
  <T>(read: Reader<T>): Reader<T | null> =>
  (value) =>
    value === null ? null : read(value);

const texts: Reader<readonly string[]> = (value) => {
  check(Array.isArray(value));
  return value.map(text);
};

const money: Reader<PushedMoney> = (value) => {
  const fields = object(value);
  check(Object.keys(fields).length === 2); // the only closed object of the contract
  return {
    amount_minor: positiveInteger(fields.amount_minor),
    currency: matching(/^[A-Z]{3}$/)(fields.currency),
  };
};

const facts: Reader<PushedFacts> = (value) => {
  const fields = object(value);
  return {
    store: nullable(text)(fields.store),
    price: nullable(money)(fields.price),
    reference_price: nullable(money)(fields.reference_price),
    median_price: nullable(money)(fields.median_price),
  };
};

const trackedLink: Reader<TrackedLinkPath> = (value) => {
  const { store, code } = object(value);
  check(typeof store === "string" && typeof code === "string");
  // The parser of the public route decides: what it would not serve is not stored.
  const path = parseTrackedLinkPath(`/${store}/${code}`);
  check(path !== null);
  return path;
};

function parseJson(body: Uint8Array): unknown {
  try {
    // `ignoreBOM` keeps a byte order mark in the text, where JSON refuses it.
    return JSON.parse(new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(body));
  } catch {
    // The parser's own message quotes the body, which must never reach the log.
    throw new InvalidField();
  }
}

/** Validates a body against the contract and keeps only the fields it knows. */
export function parsePush(body: Uint8Array): ParsedPush {
  let field = "body";
  try {
    const json = object(parseJson(body));
    const read = <T>(name: keyof OfferPush, reader: Reader<T>): T => {
      field = name;
      return reader(Object.hasOwn(json, name) ? json[name] : undefined);
    };
    const push: OfferPush = {
      schema_version: read("schema_version", matching(/^1\.\d+\.\d+$/)),
      publication_id: read("publication_id", matching(/^sf-[0-9a-f]{32}$/)),
      revision: read("revision", positiveInteger),
      destination_id: read("destination_id", matching(/^[a-z0-9][a-z0-9_-]{0,63}$/)),
      pushed_at: read("pushed_at", utcTime),
      kind: read("kind", kind),
      title: read("title", text),
      price_text: read("price_text", text),
      link: read("link", nullable(httpsUrl)),
      preview_url: read("preview_url", nullable(httpsUrl)),
      coupon: read("coupon", nullable(text)),
      niche: read("niche", nullable(text)),
      seller: read("seller", nullable(text)),
      warnings: read("warnings", texts),
      details: read("details", texts),
      facts: read("facts", nullable(facts)),
      tracked_link: read("tracked_link", nullable(trackedLink)),
    };
    check(push.tracked_link === null || push.link !== null);
    return { ok: true, push };
  } catch (error) {
    if (error instanceof InvalidField) {
      return { ok: false, field };
    }
    throw error;
  }
}
