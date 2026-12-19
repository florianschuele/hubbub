/**
 * Calendar expansion on the device – the same rules as the server
 * (custom_components/hubbub/domain/agenda.py), so the app shows the right
 * occurrences offline.
 *
 * Own events store wall time plus an IANA zone. Repeats are expanded in wall
 * time with rrule.js (a port of python-dateutil, which the server uses) on
 * "floating" dates – UTC Date objects standing for wall-clock values – and
 * only then placed in their zone. rrule.js's own time zone support is not used.
 */

import { RRule, rrulestr } from "rrule";

import type { CalendarEvent, ExternalCalendar, ExternalEvent, Member } from "./types";

export const MAX_OCCURRENCES_PER_EVENT = 2000;
/** Dates one expansion may produce over all events (also those leading up to the window). */
export const MAX_DATES_PER_EXPANSION = 10_000;
const DAY = 86_400_000;

// ------------------------------------------------------------ repeat rules

// Repeat rules are limited to forms that occur regularly; rrule.js (like
// dateutil on the server) iterates from the series start and checks UNTIL only
// on matching days, so 30 February or "every second" would hang the app. The
// same grammar as custom_components/hubbub/domain/agenda.py, checked against
// tests/fixtures/rrule_policy.json on both sides.
export const MAX_COUNT = 1000;
export const FIRST_YEAR = 1900;
export const LAST_YEAR = 2200;
const WEEKDAY = "(MO|TU|WE|TH|FR|SA|SU)";
const DAYS = new RegExp(`^${WEEKDAY}(,${WEEKDAY})*$`);
const ORDINAL_DAYS = new RegExp(`^[+-]?\\d{0,2}${WEEKDAY}(,[+-]?\\d{0,2}${WEEKDAY})*$`);
const INTS = /^[+-]?\d{1,2}(,[+-]?\d{1,2})*$/;
const UNTIL = /^\d{8}(T\d{6}Z?)?$/;
const MONTH_DAYS = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
const SHORTEST_MONTH_DAYS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
const ALLOWED_PARTS: Record<string, string[]> = {
  DAILY: ["BYDAY"],
  WEEKLY: ["BYDAY"],
  MONTHLY: ["BYDAY", "BYMONTHDAY", "BYSETPOS"],
  YEARLY: ["BYDAY", "BYMONTHDAY", "BYMONTH", "BYSETPOS"],
};
const COMMON_PARTS = ["FREQ", "INTERVAL", "COUNT", "UNTIL", "WKST"];

function ints(value: string, low: number, high: number): number[] {
  if (!INTS.test(value)) throw new Error("invalid rule");
  const numbers = value.split(",").map(Number);
  if (numbers.some((n) => n === 0 || Math.abs(n) < low || Math.abs(n) > high)) {
    throw new Error("invalid rule");
  }
  return numbers;
}

/** Check a repeat rule against the supported grammar; return its parts (throws if not). */
export function ruleParts(text: string): Map<string, string> {
  if (!text || text.length > 300) throw new Error("invalid rule");
  const parts = new Map<string, string>();
  for (const part of text.split(";")) {
    const i = part.indexOf("=");
    const key = i < 0 ? part : part.slice(0, i);
    const value = i < 0 ? "" : part.slice(i + 1);
    if (i < 0 || !value || parts.has(key)) throw new Error("invalid rule");
    parts.set(key, value);
  }
  const freq = parts.get("FREQ") ?? "";
  const allowed = ALLOWED_PARTS[freq];
  if (!allowed) throw new Error("unsupported frequency");
  for (const key of parts.keys()) {
    if (!COMMON_PARTS.includes(key) && !allowed.includes(key)) throw new Error("unsupported rule part");
  }
  for (const [key, limit] of [["INTERVAL", 1000], ["COUNT", MAX_COUNT]] as const) {
    const value = parts.get(key);
    if (value !== undefined && !(/^\d+$/.test(value) && +value >= 1 && +value <= limit)) {
      throw new Error("invalid rule");
    }
  }
  if (parts.has("COUNT") && parts.has("UNTIL")) throw new Error("invalid rule");
  if (parts.has("UNTIL") && !UNTIL.test(parts.get("UNTIL")!)) throw new Error("invalid rule");
  if (parts.has("WKST") && !new RegExp(`^${WEEKDAY}$`).test(parts.get("WKST")!)) {
    throw new Error("invalid rule");
  }
  const days = parts.get("BYDAY");
  if (days !== undefined) {
    if (freq === "DAILY" || freq === "WEEKLY" || parts.has("BYSETPOS") || parts.has("BYMONTHDAY")) {
      if (!DAYS.test(days)) throw new Error("invalid rule");
    } else {
      if (!ORDINAL_DAYS.test(days)) throw new Error("invalid rule");
      const most = freq === "MONTHLY" || parts.has("BYMONTH") ? 5 : 53;
      for (const day of days.split(",")) {
        const ordinal = day.slice(0, -2);
        if (!["", "+", "-"].includes(ordinal)) ints(ordinal, 1, most);
      }
    }
  }
  if (parts.has("BYMONTHDAY") && parts.has("BYDAY")) throw new Error("invalid rule");
  if (parts.has("BYSETPOS")) {
    if (!parts.has("BYDAY")) throw new Error("invalid rule");
    ints(parts.get("BYSETPOS")!, 1, 4);
  }
  const monthDays = parts.has("BYMONTHDAY") ? ints(parts.get("BYMONTHDAY")!, 1, 31) : [];
  const months = parts.has("BYMONTH") ? ints(parts.get("BYMONTH")!, 1, 12) : [];
  if (
    months.length &&
    monthDays.length &&
    !months.some((m) => monthDays.some((d) => Math.abs(d) <= MONTH_DAYS[m - 1]))
  ) {
    throw new Error("invalid rule");
  }
  checkPeriods(parts, null);
  return parts;
}

/**
 * Whether some periods (months, years) of a rule have no date; null: none
 * ever has one. `startDay` is the day of the series start, which a yearly
 * rule with BYMONTH but no day takes as its day (null: assumed fine).
 */
function emptyPeriods(parts: Map<string, string>, startDay: number | null): boolean | null {
  const freq = parts.get("FREQ")!;
  if (freq === "DAILY" || freq === "WEEKLY") return false;
  const byDay = parts.get("BYDAY");
  if (byDay !== undefined) {
    const days = byDay.split(",");
    if (parts.has("BYSETPOS") || days.some((d) => ["", "+", "-"].includes(d.slice(0, -2)))) {
      return false; // a plain weekday: every month and year has it
    }
    // every month has four of each weekday, every year 52
    const most = freq === "MONTHLY" || parts.has("BYMONTH") ? 4 : 52;
    return days.every((d) => Math.abs(Number(d.slice(0, -2))) > most);
  }
  let monthDays: number[];
  if (parts.has("BYMONTHDAY")) {
    monthDays = ints(parts.get("BYMONTHDAY")!, 1, 31).map(Math.abs);
  } else if (freq === "YEARLY" && parts.has("BYMONTH") && startDay !== null) {
    monthDays = [startDay];
  } else {
    return false; // the day and month of the start: they exist (in leap years at least)
  }
  if (freq === "MONTHLY") return !monthDays.some((d) => d <= 28);
  if (!parts.has("BYMONTH")) return false; // that day in every month of the year
  const pairs = ints(parts.get("BYMONTH")!, 1, 12).flatMap((m) => monthDays.map((d) => [m, d]));
  if (!pairs.some(([m, d]) => d <= MONTH_DAYS[m - 1])) return null;
  return !pairs.some(([m, d]) => d <= SHORTEST_MONTH_DAYS[m - 1]);
}

/**
 * Refuse a rule whose periods may all lack a date: repeated by INTERVAL, the
 * periods it lands on can all miss (every second year from an odd year has
 * no 29 February) and rrule.js would search until the year 9999. The same as
 * _check_periods in custom_components/hubbub/domain/agenda.py.
 */
function checkPeriods(parts: Map<string, string>, startDay: number | null): void {
  const empty = emptyPeriods(parts, startDay);
  if (empty === null) throw new Error("invalid rule");
  if (!empty) return;
  const interval = Number(parts.get("INTERVAL") ?? "1");
  if (parts.get("FREQ") === "MONTHLY" && !parts.has("BYDAY")) {
    if (interval % 12 === 0) throw new Error("invalid rule");
  } else if (interval > 1) {
    throw new Error("invalid rule");
  }
}

/**
 * Whether the app repeats an event with this rule and start (its parts, or
 * throws): the grammar, a start within FIRST_YEAR..LAST_YEAR, and a day the
 * rule takes from the start that exists in the months it names.
 */
export function checkSeries(rule: string, start: string): Map<string, string> {
  const parts = ruleParts(rule);
  const year = Number(start.slice(0, 4));
  if (!(year >= FIRST_YEAR && year <= LAST_YEAR)) throw new Error("invalid start");
  checkPeriods(parts, Number(start.slice(8, 10)));
  return parts;
}

/** Whether a repeat rule is in the supported grammar. */
export function isSupportedRule(text: string): boolean {
  try {
    ruleParts(text);
    return true;
  } catch {
    return false;
  }
}

/**
 * A later start with the same dates from `windowStart` on, where that is exact:
 * a daily or weekly series without COUNT repeats in whole periods.
 */
function closer(base: Date, parts: Map<string, string>, windowStart: Date): Date {
  const freq = parts.get("FREQ");
  if (parts.has("COUNT") || (freq !== "DAILY" && freq !== "WEEKLY")) return base;
  const period = Number(parts.get("INTERVAL") ?? "1") * (freq === "WEEKLY" ? 7 : 1) * DAY;
  const periods = Math.floor((windowStart.getTime() - base.getTime()) / period) - 1;
  return periods > 0 ? new Date(base.getTime() + periods * period) : base;
}

export interface Occurrence {
  key: string;
  kind: "event" | "external" | "birthday";
  title: string;
  start: Date;
  end: Date;
  allDay: boolean;
  /** first day (local), and the day after the last one, for all-day events */
  startDay: string;
  endDay: string;
  /** wall-time start of this occurrence in its series */
  recurrenceId: string | null;
  color: string | null;
  location: string | null;
  members: string[];
  event?: CalendarEvent;
  external?: ExternalEvent;
  calendar?: ExternalCalendar;
  member?: Member;
  age?: number;
}

// ------------------------------------------------------------------ time

export const deviceTimeZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;

export const isAllDay = (value: string) => /^\d{4}-\d{2}-\d{2}$/.test(value);

/** A wall-clock string as a floating Date (its UTC fields are the wall time). */
export function floating(value: string): Date {
  const [d, t = "00:00:00"] = value.split("T");
  const [y, m, day] = d.split("-").map(Number);
  const [hh, mm, ss = 0] = t.split(":").map(Number);
  return new Date(Date.UTC(y, m - 1, day, hh, mm, ss));
}

export function formatFloating(date: Date, allDay: boolean): string {
  const iso = date.toISOString();
  return allDay ? iso.slice(0, 10) : iso.slice(0, 19);
}

/** Normalize a stored time the way the server does ("…T08:00" → "…T08:00:00"). */
export function normalizeWhen(value: string): string {
  return isAllDay(value) ? value : formatFloating(floating(value), false);
}

const formatters = new Map<string, Intl.DateTimeFormat>();
function formatter(tz: string): Intl.DateTimeFormat {
  let f = formatters.get(tz);
  if (!f) {
    f = new Intl.DateTimeFormat("en-US", {
      timeZone: tz,
      hourCycle: "h23",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
    formatters.set(tz, f);
  }
  return f;
}

/** The wall time of an instant in a zone, as a floating Date. */
export function wallOf(instant: Date, tz: string): Date {
  const parts = Object.fromEntries(
    formatter(tz)
      .formatToParts(instant)
      .map((p) => [p.type, p.value]),
  );
  return new Date(
    Date.UTC(+parts.year, +parts.month - 1, +parts.day, +parts.hour, +parts.minute, +parts.second),
  );
}

/** The instant at which a zone shows a wall time (earlier one if ambiguous). */
export function instantOf(wall: Date, tz: string): Date {
  const guess = wall.getTime();
  const offset1 = wallOf(new Date(guess), tz).getTime() - guess;
  const first = guess - offset1;
  const offset2 = wallOf(new Date(first), tz).getTime() - first;
  if (offset2 === offset1) return new Date(first);
  // across a transition: prefer the result that maps back to the wall time
  const second = guess - offset2;
  return wallOf(new Date(second), tz).getTime() === guess
    ? new Date(Math.min(first, second))
    : new Date(Math.max(first, second));
}

/** Local calendar day of an instant on this device, "YYYY-MM-DD". */
export function localDay(date: Date): string {
  const offset = date.getTimezoneOffset() * 60_000;
  return new Date(date.getTime() - offset).toISOString().slice(0, 10);
}

/** Local midnight of a day on this device. */
export function dayStart(day: string): Date {
  const [y, m, d] = day.split("-").map(Number);
  return new Date(y, m - 1, d);
}

export function addDays(day: string, days: number): string {
  return new Date(floating(day).getTime() + days * DAY).toISOString().slice(0, 10);
}

// ----------------------------------------------------------------- rules

/** A UTC UNTIL becomes wall time in the series' zone (like the server). */
function ruleText(text: string, tz: string): string {
  return text.replace(/UNTIL=(\d{8}T\d{6})Z/, (_, value: string) => {
    const utc = new Date(
      Date.UTC(+value.slice(0, 4), +value.slice(4, 6) - 1, +value.slice(6, 8), +value.slice(9, 11),
        +value.slice(11, 13), +value.slice(13, 15)),
    );
    const wall = wallOf(utc, tz).toISOString().replace(/[-:]/g, "").slice(0, 15);
    return `UNTIL=${wall}`;
  });
}

export function parseRule(text: string, dtstart: Date, tz = "UTC"): RRule {
  return rrulestr(ruleText(text, tz), { dtstart }) as RRule;
}

/** Expand a rule between two floating dates (inclusive), at most `limit` dates. */
export function between(rule: RRule, after: Date, before: Date, limit = MAX_OCCURRENCES_PER_EVENT) {
  return rule.between(after, before, true, (_, i) => i < limit);
}

// ------------------------------------------------------------- expansion

function overlaps(start: Date, end: Date, from: Date, to: Date): boolean {
  return start < to && (end > from || (start.getTime() === end.getTime() && start >= from));
}

/** Occurrences of own events overlapping [from, to). */
export function expandEvents(
  events: CalendarEvent[],
  from: Date,
  to: Date,
  defaultTz = deviceTimeZone(),
): Occurrence[] {
  const overridden = new Map<string, Set<string>>();
  for (const e of events) {
    if (e.recurrence_of && e.recurrence_id) {
      if (!overridden.has(e.recurrence_of)) overridden.set(e.recurrence_of, new Set());
      overridden.get(e.recurrence_of)!.add(normalizeWhen(e.recurrence_id));
    }
  }
  const result: Occurrence[] = [];
  const budget = { left: MAX_DATES_PER_EXPANSION };
  for (const event of events) {
    try {
      result.push(...occurrences(event, from, to, defaultTz, overridden, budget));
    } catch {
      // a broken record must not hide everybody else's events
    }
  }
  return result;
}

function occurrences(
  event: CalendarEvent,
  from: Date,
  to: Date,
  defaultTz: string,
  overridden: Map<string, Set<string>>,
  budget: { left: number },
): Occurrence[] {
  const allDay = isAllDay(event.start);
  const tz = allDay ? defaultTz : event.tz || defaultTz;
  const base = floating(event.start);
  const duration = Math.max(0, floating(event.end).getTime() - base.getTime());

  const make = (wall: Date, recurrenceId: string | null): Occurrence | null => {
    const wallEnd = new Date(wall.getTime() + duration);
    const startDay = formatFloating(wall, true);
    const endDay = formatFloating(wallEnd, true);
    const start = allDay ? dayStart(startDay) : instantOf(wall, tz);
    const end = allDay ? dayStart(endDay) : instantOf(wallEnd, tz);
    if (!overlaps(start, end, from, to)) return null;
    return {
      key: `${event.id}/${recurrenceId ?? ""}`,
      kind: "event",
      title: event.summary,
      start,
      end,
      allDay,
      startDay: allDay ? startDay : localDay(start),
      endDay: allDay ? endDay : localDay(end),
      recurrenceId,
      color: event.color,
      location: event.location,
      members: event.participants ?? [],
      event,
    };
  };

  if (event.recurrence_of) {
    const o = make(base, event.recurrence_id ? normalizeWhen(event.recurrence_id) : null);
    return o ? [o] : [];
  }
  let parts: Map<string, string> | null = null;
  try {
    // the start's text, not base: Date.UTC reads year 1 as 1901
    parts = event.rrule ? checkSeries(event.rrule, event.start) : null;
  } catch {
    parts = null; // saved before the grammar existed, or from another calendar: the first date only
  }
  if (!parts) {
    const o = make(base, null);
    return o ? [o] : [];
  }
  const windowStart = new Date(wallOf(from, tz).getTime() - duration - DAY);
  const windowEnd = new Date(wallOf(to, tz).getTime() + DAY);
  const rule = parseRule(event.rrule!, closer(base, parts, windowStart), tz);
  const skip = new Set((event.exdates ?? []).map(normalizeWhen));
  for (const id of overridden.get(event.id) ?? []) skip.add(id);
  const found: Occurrence[] = [];
  let inWindow = 0;
  rule.all((wall) => {
    budget.left -= 1;
    if (budget.left < 0 || wall >= windowEnd || inWindow >= MAX_OCCURRENCES_PER_EVENT) return false;
    if (wall < windowStart) return true;
    inWindow += 1;
    const id = formatFloating(wall, allDay);
    if (!skip.has(id)) {
      const o = make(wall, id);
      if (o) found.push(o);
    }
    return true;
  });
  return found;
}

/** Mirrored events of external HA calendars overlapping [from, to). */
export function externalOccurrences(
  events: ExternalEvent[],
  calendars: Map<string, ExternalCalendar>,
  from: Date,
  to: Date,
): Occurrence[] {
  const result: Occurrence[] = [];
  for (const e of events) {
    const calendar = calendars.get(e.calendar_id);
    if (!calendar) continue;
    const allDay = isAllDay(e.start);
    const start = allDay ? dayStart(e.start) : new Date(e.start);
    const end = allDay ? dayStart(e.end) : new Date(e.end);
    if (Number.isNaN(start.getTime()) || !overlaps(start, end, from, to)) continue;
    result.push({
      key: e.id,
      kind: "external",
      title: e.summary || "–",
      start,
      end,
      allDay,
      startDay: allDay ? e.start : localDay(start),
      endDay: allDay ? e.end : localDay(end),
      recurrenceId: null,
      color: calendar.color,
      location: e.location,
      members: calendar.member_id ? [calendar.member_id] : [],
      external: e,
      calendar,
    });
  }
  return result;
}

/** Birthdays in [from, to); 29 February falls on 28 February in other years. */
export function birthdayOccurrences(members: Member[], from: Date, to: Date): Occurrence[] {
  const result: Occurrence[] = [];
  for (const member of members) {
    if (!member.birthday) continue;
    const [by, bm, bd] = member.birthday.split("-").map(Number);
    for (let year = from.getFullYear(); year <= to.getFullYear(); year++) {
      const leap = new Date(year, 1, 29).getMonth() === 1;
      const day = `${year}-${String(bm).padStart(2, "0")}-${
        bm === 2 && bd === 29 && !leap ? "28" : String(bd).padStart(2, "0")
      }`;
      const start = dayStart(day);
      const end = dayStart(addDays(day, 1));
      if (!overlaps(start, end, from, to)) continue;
      result.push({
        key: `birthday/${member.id}/${year}`,
        kind: "birthday",
        title: member.name,
        start,
        end,
        allDay: true,
        startDay: day,
        endDay: addDays(day, 1),
        recurrenceId: null,
        color: member.color,
        location: null,
        members: [member.id],
        member,
        age: year - by,
      });
    }
  }
  return result;
}

/** The last local day an occurrence touches. */
export function lastDay(o: Occurrence): string {
  if (o.allDay) return addDays(o.endDay, -1) < o.startDay ? o.startDay : addDays(o.endDay, -1);
  return localDay(new Date(Math.max(o.start.getTime(), o.end.getTime() - 1)));
}

/** Whether an occurrence shows on a local day. */
export const covers = (o: Occurrence, day: string) => o.startDay <= day && day <= lastDay(o);

export const byStart = (a: Occurrence, b: Occurrence) =>
  a.start.getTime() - b.start.getTime() ||
  Number(b.allDay) - Number(a.allDay) ||
  a.title.localeCompare(b.title);

/** End a series just before an occurrence (wall time), like the server. */
export function truncateRule(text: string, before: string): string {
  const parts = text.split(";").filter((p) => !p.startsWith("COUNT=") && !p.startsWith("UNTIL="));
  const date = floating(before);
  const until = isAllDay(before)
    ? new Date(date.getTime() - DAY).toISOString().slice(0, 10).replace(/-/g, "")
    : new Date(date.getTime() - 1000).toISOString().replace(/[-:]/g, "").slice(0, 15);
  return [...parts, `UNTIL=${until}`].join(";");
}
