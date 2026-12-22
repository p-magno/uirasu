/** Largest body the push endpoint reads: 32 KiB (ADR 0110). */
export const MAX_BODY_BYTES = 32 * 1024;

/**
 * Reads the raw body, or returns `null` when it is larger than `MAX_BODY_BYTES`. The
 * `Content-Length` only refuses early: the bytes that arrive are what counts, and reading stops at
 * the first one past the limit.
 */
export async function readLimitedBody(request: Request): Promise<Uint8Array<ArrayBuffer> | null> {
  if (Number(request.headers.get("Content-Length")) > MAX_BODY_BYTES) {
    return null;
  }
  const body = new Uint8Array(MAX_BODY_BYTES);
  let length = 0;
  const reader = (request.body as ReadableStream<Uint8Array> | null)?.getReader();
  for (let part = await reader?.read(); part?.done === false; part = await reader?.read()) {
    if (length + part.value.byteLength > MAX_BODY_BYTES) {
      await reader?.cancel();
      return null;
    }
    body.set(part.value, length);
    length += part.value.byteLength;
  }
  return body.slice(0, length);
}
