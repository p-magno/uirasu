/** Path of the push endpoint; part of the signed text (ADR 0110). */
export const PUSH_PATH = "/api/offers";

/** How far, on either side, a signed timestamp may be from the Worker's clock. */
export const TIMESTAMP_TOLERANCE_SECONDS = 300;

/** A shorter secret is treated as missing. */
export const MIN_SECRET_LENGTH = 32;

/** Why a request was refused: for the log only, the answer is always the same. */
export type RefusalReason = "malformed_headers" | "outside_time_window" | "wrong_signature";

export type Authentication =
  | { readonly ok: true; readonly nonce: string; readonly timestamp: number }
  | { readonly ok: false; readonly reason: RefusalReason };

interface SignedHeaders {
  readonly timestamp: string;
  readonly nonce: string;
  readonly signature: Uint8Array<ArrayBuffer>;
}

const encoder = new TextEncoder();

export function isUsableSecret(secret: string | undefined): secret is string {
  return secret !== undefined && secret.length >= MIN_SECRET_LENGTH;
}

function toHex(bytes: ArrayBuffer): string {
  return Array.from(new Uint8Array(bytes), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function fromHex(hex: string): Uint8Array<ArrayBuffer> {
  return Uint8Array.from(hex.match(/../g) ?? [], (pair) => Number.parseInt(pair, 16));
}

function readHeaders(headers: Headers): SignedHeaders | null {
  const timestamp = headers.get("X-Uirasu-Timestamp") ?? "";
  const nonce = headers.get("X-Uirasu-Nonce") ?? "";
  const signature = /^v1=([0-9a-f]{64})$/.exec(headers.get("X-Uirasu-Signature") ?? "")?.[1];
  if (
    !/^[1-9][0-9]{0,11}$/.test(timestamp) ||
    !/^[0-9a-f]{32}$/.test(nonce) ||
    signature === undefined
  ) {
    return null;
  }
  return { timestamp, nonce, signature: fromHex(signature) };
}

/**
 * Checks that a request was signed with `secret` over exactly this body, at most
 * `TIMESTAMP_TOLERANCE_SECONDS` away from `now`. It does not know whether the nonce was used
 * before: only the database does, in the same transaction that stores the Offer.
 */
export async function authenticate(
  headers: Headers,
  body: Uint8Array<ArrayBuffer>,
  secret: string,
  now: Date,
): Promise<Authentication> {
  const signed = readHeaders(headers);
  if (signed === null) {
    return { ok: false, reason: "malformed_headers" };
  }
  const timestamp = Number(signed.timestamp);
  if (Math.abs(now.getTime() - timestamp * 1000) > TIMESTAMP_TOLERANCE_SECONDS * 1000) {
    return { ok: false, reason: "outside_time_window" };
  }
  const bodyHash = toHex(await crypto.subtle.digest("SHA-256", body));
  const text = ["v1", "POST", PUSH_PATH, signed.timestamp, signed.nonce, bodyHash].join("\n");
  const key = await crypto.subtle.importKey(
    "raw",
    encoder.encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["verify"],
  );
  // `verify` compares in constant time.
  return (await crypto.subtle.verify("HMAC", key, signed.signature, encoder.encode(text)))
    ? { ok: true, nonce: signed.nonce, timestamp }
    : { ok: false, reason: "wrong_signature" };
}
