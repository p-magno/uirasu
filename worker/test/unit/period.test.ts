import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import {
  DEFAULT_PERIOD_DAYS,
  isPeriodOver,
  periodDaysOf,
  periodStart,
} from "../../src/tracked-links/period";

const CREATED = "2026-12-01T10:00:00.000Z";
const after = (seconds: number) => new Date(Date.parse(CREATED) + seconds * 1000);
const DAY = 86_400;

describe("periodDaysOf", () => {
  it.each<[string | number, number]>([
    ["1", 1],
    ["7", 7],
    ["30", 30],
    ["365", 365],
    [14, 14],
  ])("reads %j", (value, days) => {
    expect(periodDaysOf(value)).toBe(days);
  });

  it.each([
    undefined,
    null,
    "",
    "0",
    "-1",
    "366",
    "999",
    "1000",
    "7.5",
    "07",
    " 7",
    "7 ",
    "7\n",
    "x7",
    "sete",
    "1e2",
    0,
    7.5,
    Number.NaN,
    ["7"],
    {},
    true,
  ])("refuses %j", (value) => {
    expect(periodDaysOf(value)).toBeNull();
  });

  it("falls back to 7 days", () => {
    expect(DEFAULT_PERIOD_DAYS).toBe(7);
  });
});

describe("isPeriodOver", () => {
  it.each([
    [0, false],
    [7 * DAY - 1, false],
    [7 * DAY, true],
    [7 * DAY + 1, true],
    [-60, false],
  ])("at %i s of age: %s", (seconds, over) => {
    expect(isPeriodOver(CREATED, after(seconds), 7)).toBe(over);
  });

  it("agrees with periodStart, which filters the options in the database", async () => {
    await fc.assert(
      fc.property(
        fc.integer({ min: 1, max: 365 }),
        fc.integer({ min: -2000, max: 2000 }),
        (days, offset) => {
          const now = new Date(Date.parse(CREATED) + days * DAY * 1000 + offset);
          expect(isPeriodOver(CREATED, now, days)).toBe(CREATED <= periodStart(now, days));
        },
      ),
    );
  });
});
