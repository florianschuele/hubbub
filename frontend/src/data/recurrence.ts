/**
 * Repeat rules for chores – the same small RRULE subset as the server
 * (custom_components/hubbub/domain/recurrence.py). The client uses it to show
 * the next date right away when a chore is checked off offline; the server's
 * answer replaces the prediction on the next sync.
 *
 * Dates are ISO strings ("2026-12-14") and are computed in UTC to avoid
 * daylight-saving surprises.
 */

export const WEEKDAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"] as const;
export type Weekday = (typeof WEEKDAYS)[number];

export interface Rule {
  freq: "DAILY" | "WEEKLY" | "MONTHLY";
  interval: number;
  weekdays: number[]; // 0 = Monday, sorted
  monthday: number | null;
}

const DAY = 86_400_000;
const toDate = (iso: string) => new Date(`${iso}T00:00:00Z`);
const toIso = (date: Date) => date.toISOString().slice(0, 10);
const addDays = (iso: string, days: number) => toIso(new Date(toDate(iso).getTime() + days * DAY));
/** 0 = Monday */
const weekday = (iso: string) => (toDate(iso).getUTCDay() + 6) % 7;

export function parseRule(text: string): Rule | null {
  const parts = new Map<string, string>();
  for (const part of text.split(";")) {
    const [key, value, ...rest] = part.split("=");
    if (!key || !value || rest.length || parts.has(key)) return null;
    parts.set(key, value);
  }
  const freq = parts.get("FREQ");
  if (freq !== "DAILY" && freq !== "WEEKLY" && freq !== "MONTHLY") return null;
  const interval = Number(parts.get("INTERVAL") ?? "1");
  if (!Number.isInteger(interval) || interval < 1 || interval > 366) return null;
  const byday = parts.get("BYDAY");
  const weekdays = byday
    ? byday.split(",").map((d) => WEEKDAYS.indexOf(d as Weekday)).sort((a, b) => a - b)
    : [];
  if (weekdays.includes(-1) || (byday && freq !== "WEEKLY")) return null;
  const bymonthday = parts.get("BYMONTHDAY");
  const monthday = bymonthday === undefined ? null : Number(bymonthday);
  if (freq === "MONTHLY" && monthday === null) return null;
  if (monthday !== null && freq !== "MONTHLY") return null;
  return { freq, interval, weekdays, monthday };
}

function monthly(monthIndex: number, monthday: number): string {
  const year = Math.floor(monthIndex / 12);
  const month = monthIndex % 12; // 0-based
  const last = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
  const day = monthday === -1 ? last : Math.min(monthday, last);
  return toIso(new Date(Date.UTC(year, month, day)));
}

/** First occurrence strictly after `current`. */
export function nextAfter(rule: Rule, current: string): string {
  switch (rule.freq) {
    case "DAILY":
      return addDays(current, rule.interval);
    case "WEEKLY": {
      if (!rule.weekdays.length) return addDays(current, 7 * rule.interval);
      const today = weekday(current);
      const later = rule.weekdays.find((d) => d > today);
      if (later !== undefined) return addDays(current, later - today);
      return addDays(current, -today + 7 * rule.interval + rule.weekdays[0]);
    }
    case "MONTHLY": {
      const date = toDate(current);
      const index = date.getUTCFullYear() * 12 + date.getUTCMonth();
      const candidate = monthly(index, rule.monthday!);
      return candidate > current ? candidate : monthly(index + rule.interval, rule.monthday!);
    }
  }
}

/** Next due date after completing the occurrence on `current`; never in the past. */
export function nextDue(rule: Rule, current: string, today: string): string {
  let result = nextAfter(rule, current);
  for (let i = 0; i < 3700 && result < today; i++) result = nextAfter(rule, result);
  return result;
}

/** Today's date in the device's time zone, as an ISO string. */
export function localToday(now = new Date()): string {
  const offset = now.getTimezoneOffset() * 60_000;
  return new Date(now.getTime() - offset).toISOString().slice(0, 10);
}

export { addDays };
