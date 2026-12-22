import type { Env } from "../env";
import { errorMessage } from "../errors";
import { authenticate, isUsableSecret, PUSH_PATH } from "./authentication";
import { readLimitedBody } from "./read-body";
import { storePush, type StoreResult } from "./repository";
import { type OfferPush, parsePush } from "./validation";

export interface PushDeps {
  readonly now: () => Date;
  readonly log: (message: string, fields: Record<string, string>) => void;
}

/** Every answer of the endpoint: JSON, never cached, never indexed. */
function answer(status: number, body: object, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Robots-Tag": "noindex",
      ...headers,
    },
  });
}

function isJson(contentType: string | null): boolean {
  return /^application\/json(?:\s*;\s*charset="?utf-8"?)?$/i.test(contentType ?? "");
}

/**
 * Takes the whole Offer the engine pushes (ADR 0110) and keeps its newest revision. Returns `null`
 * for any other path. The cheap checks come first and the signature before the body is parsed, so
 * a request without the secret never reaches the database nor learns why it was refused.
 */
export async function handlePush(
  request: Request,
  env: Env,
  deps: PushDeps,
): Promise<Response | null> {
  if (new URL(request.url).pathname !== PUSH_PATH) {
    return null;
  }
  if (request.method !== "POST") {
    return answer(405, { error: "method_not_allowed" }, { Allow: "POST" });
  }
  if (!isJson(request.headers.get("Content-Type"))) {
    return answer(415, { error: "unsupported_media_type" });
  }
  const body = await readLimitedBody(request);
  if (body === null) {
    return answer(413, { error: "too_large" });
  }
  if (!isUsableSecret(env.PUSH_SECRET)) {
    deps.log("push_secret_missing_or_short", {});
    return answer(503, { error: "unavailable" });
  }
  const now = deps.now();
  const authentication = await authenticate(request.headers, body, env.PUSH_SECRET, now);
  if (!authentication.ok) {
    deps.log("push_unauthorized", { reason: authentication.reason });
    return answer(401, { error: "unauthorized" });
  }
  const parsed = parsePush(body);
  if (!parsed.ok) {
    deps.log("push_invalid_body", { field: parsed.field });
    return answer(400, { error: "invalid_body" });
  }
  return store(env.DB, parsed.push, authentication, now, deps);
}

async function store(
  db: D1Database,
  push: OfferPush,
  signature: { readonly nonce: string; readonly timestamp: number },
  now: Date,
  deps: PushDeps,
): Promise<Response> {
  const { publication_id } = push;
  let result: StoreResult;
  try {
    result = await storePush(db, push, signature, now);
  } catch (error) {
    deps.log("push_store_failed", { publication_id, error: errorMessage(error) });
    return answer(503, { error: "unavailable" }, { "Retry-After": "60" });
  }
  if ("revision" in result) {
    return answer(200, { status: result.status, revision: result.revision });
  }
  deps.log(`push_${result.status}`, { publication_id });
  return answer(409, { error: result.status });
}
