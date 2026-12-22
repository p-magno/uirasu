import { describe, expect, it } from "vitest";
import { MAX_BODY_BYTES, readLimitedBody } from "../../src/push/read-body";

/** A request that streams `chunks` without a Content-Length, and says whether it was cancelled. */
function streamed(chunks: number[], headers: Record<string, string> = {}) {
  const state = { cancelled: false, pulled: 0 };
  const body = new ReadableStream<Uint8Array>(
    {
      pull(controller) {
        const size = chunks[state.pulled];
        if (size === undefined) {
          controller.close();
          return;
        }
        state.pulled += 1;
        controller.enqueue(new Uint8Array(size).fill(state.pulled));
      },
      cancel() {
        state.cancelled = true;
      },
    },
    { highWaterMark: 0 },
  );
  const init = { method: "POST", body, headers, duplex: "half" };
  return { request: new Request("https://w.example/api/offers", init as RequestInit), state };
}

describe("readLimitedBody", () => {
  it("allows 32 KiB", () => {
    expect(MAX_BODY_BYTES).toBe(32_768);
  });

  it("joins the chunks in order", async () => {
    const { request } = streamed([2, 1, 3]);
    expect(await readLimitedBody(request)).toEqual(new Uint8Array([1, 1, 2, 3, 3, 3]));
  });

  it("reads a request without a body as empty", async () => {
    const request = new Request("https://w.example/api/offers", { method: "POST" });
    expect(await readLimitedBody(request)).toEqual(new Uint8Array());
  });

  it("accepts exactly the limit", async () => {
    const { request } = streamed([MAX_BODY_BYTES - 1, 1]);
    expect((await readLimitedBody(request))?.byteLength).toBe(MAX_BODY_BYTES);
  });

  it("stops reading at the first byte past the limit, without a Content-Length", async () => {
    const { request, state } = streamed([MAX_BODY_BYTES, 1, 1, 1]);
    expect(request.headers.get("Content-Length")).toBeNull();
    expect(await readLimitedBody(request)).toBeNull();
    expect(state).toEqual({ cancelled: true, pulled: 2 });
  });

  it("does not trust a Content-Length smaller than the body", async () => {
    const { request } = streamed([MAX_BODY_BYTES + 1], { "Content-Length": "10" });
    expect(await readLimitedBody(request)).toBeNull();
  });

  it("refuses by Content-Length before reading anything", async () => {
    const { request, state } = streamed([1], { "Content-Length": String(MAX_BODY_BYTES + 1) });
    expect(await readLimitedBody(request)).toBeNull();
    expect(state.pulled).toBe(0);
  });

  it("reads on when the Content-Length is exactly the limit", async () => {
    const { request } = streamed([1], { "Content-Length": String(MAX_BODY_BYTES) });
    expect(await readLimitedBody(request)).toEqual(new Uint8Array([1]));
  });
});
