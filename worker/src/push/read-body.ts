/**
 * Largest body the push endpoint reads: 256 KiB (ADR 0110). The longest message of the Publisher port
 * with 20 warnings and 20 details, every character of 4 bytes, takes about 190 KiB.
 */
export const MAX_BODY_BYTES = 256 * 1024;

/**
 * Reads the raw body, or returns `null` when it is larger than `MAX_BODY_BYTES`. The
 * `Content-Length` only refuses early: the bytes that arrive are what counts, and reading stops at
 * the first one past the limit.
 */
export async function readLimitedBody(request: Request): Promise<Uint8Array<ArrayBuffer> | null> {
  if (Number(request.headers.get("Content-Length")) > MAX_BODY_BYTES) {
    return null;
  }
  const parts: Uint8Array[] = [];
  let length = 0;
  const reader = (request.body as ReadableStream<Uint8Array> | null)?.getReader();
  for (let part = await reader?.read(); part?.done === false; part = await reader?.read()) {
    if (length + part.value.byteLength > MAX_BODY_BYTES) {
      await reader?.cancel();
      return null;
    }
    parts.push(part.value);
    length += part.value.byteLength;
  }
  const body = new Uint8Array(length);
  let offset = 0;
  for (const part of parts) {
    body.set(part, offset);
    offset += part.byteLength;
  }
  return body;
}
