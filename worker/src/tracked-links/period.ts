/** Days a Tracked Link redirects before it opens a page, when the configuration has none (ADR 0112). */
export const DEFAULT_PERIOD_DAYS = 7;

const MAX_PERIOD_DAYS = 365;
const DAY_MS = 86_400_000;

/** Reads the configured period: whole days from 1 to 365, or `null` when it is anything else. */
export function periodDaysOf(value: unknown): number | null {
  if (typeof value !== "string" && typeof value !== "number") {
    return null;
  }
  const days = /^[1-9][0-9]{0,2}$/.test(String(value)) ? Number(value) : Infinity;
  return days <= MAX_PERIOD_DAYS ? days : null;
}

/** What the Worker first stored at this time or earlier is past the period at `now`. */
export function periodStart(now: Date, days: number): string {
  return new Date(now.getTime() - days * DAY_MS).toISOString();
}

/** Whether the period that started at `createdAt` is over: the exact last moment already counts. */
export function isPeriodOver(createdAt: string, now: Date, days: number): boolean {
  return now.getTime() - Date.parse(createdAt) >= days * DAY_MS;
}
