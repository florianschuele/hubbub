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
const DAY = 86_400_000;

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
  for (const event of events) {
    try {
      result.push(...occurrences(event, from, to, defaultTz, overridden));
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
  if (!event.rrule) {
    const o = make(base, null);
    return o ? [o] : [];
  }
  const rule = parseRule(event.rrule, base, tz);
  const skip = new Set((event.exdates ?? []).map(normalizeWhen));
  for (const id of overridden.get(event.id) ?? []) skip.add(id);
  const windowStart = new Date(wallOf(from, tz).getTime() - duration - DAY);
  const windowEnd = new Date(wallOf(to, tz).getTime() + DAY);
  const found: Occurrence[] = [];
  for (const wall of between(rule, windowStart, windowEnd)) {
    const id = formatFloating(wall, allDay);
    if (skip.has(id)) continue;
    const o = make(wall, id);
    if (o) found.push(o);
  }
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
