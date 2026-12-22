import { inject } from "vitest";
import { PUSH_PATH } from "../src/push/authentication";

/** Invented for the tests; no real deployment uses it. */
export const FAKE_SECRET = "fake-secret-for-tests-only-000000000000";
export const NOW = new Date("2026-12-22T12:00:00.000Z");
export const NOW_SECONDS = NOW.getTime() / 1000;

const encoder = new TextEncoder();

function hex(bytes: ArrayBuffer): string {
  return Array.from(new Uint8Array(bytes), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

export interface SignOptions {
  readonly secret?: string;
  readonly timestamp?: string | number;
  readonly nonce?: string;
  readonly method?: string;
  readonly path?: string;
}

export function randomNonce(): string {
  return crypto.randomUUID().replaceAll("-", "");
}

/** The three headers of the contract, signed the way the engine signs them. */
export async function signedHeaders(
  body: string | Uint8Array<ArrayBuffer>,
  options: SignOptions = {},
): Promise<Record<string, string>> {
  const bytes = typeof body === "string" ? encoder.encode(body) : body;
  const timestamp = String(options.timestamp ?? NOW_SECONDS);
  const nonce = options.nonce ?? randomNonce();
  const text = [
    "v1",
    options.method ?? "POST",
    options.path ?? PUSH_PATH,
    timestamp,
    nonce,
    hex(await crypto.subtle.digest("SHA-256", bytes)),
  ].join("\n");
  const key = await crypto.subtle.importKey(
    "raw",
    encoder.encode(options.secret ?? FAKE_SECRET),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  return {
    "X-Uirasu-Timestamp": timestamp,
    "X-Uirasu-Nonce": nonce,
    "X-Uirasu-Signature": `v1=${hex(await crypto.subtle.sign("HMAC", key, encoder.encode(text)))}`,
  };
}

/** The published full Offer with some fields changed. */
export function offerBody(changes: Record<string, unknown> = {}): Record<string, unknown> {
  const text = inject("contract").valid["full-offer.json"] ?? "{}";
  return { ...(JSON.parse(text) as Record<string, unknown>), ...changes };
}
