import { describe, expect, it } from "vitest";
import { errorMessage } from "../../src/errors";

describe("errorMessage", () => {
  it("reads the message of an Error", () => {
    expect(errorMessage(new TypeError("D1_ERROR: no such table"))).toBe("D1_ERROR: no such table");
  });

  it("turns anything else into text", () => {
    expect(errorMessage("timeout")).toBe("timeout");
    expect(errorMessage(42)).toBe("42");
  });
});
