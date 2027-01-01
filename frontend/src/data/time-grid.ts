/**
 * Where events go on a time grid (the wall's Day and Week views): minutes after
 * midnight, clipped to the day, and side by side where they overlap. And the
 * bars of the calendar's month and week views.
 */

import { addDays, byStart, covers, dayStart, lastDay, type Occurrence } from "./agenda";
import type { Member } from "./types";

export const DAY_MINUTES = 24 * 60;
/** A very short event still gets this much room, so its title fits. */
export const MIN_MINUTES = 20;

/** The part of a timed occurrence on a day, in minutes after local midnight; null if none. */
export function minutesOn(o: Occurrence, day: string): [number, number] | null {
  if (o.allDay) return null;
  const start = dayStart(day).getTime();
  const end = dayStart(addDays(day, 1)).getTime();
  const from = Math.max(o.start.getTime(), start);
  const to = Math.min(Math.max(o.end.getTime(), o.start.getTime()), end);
  // an event of no length still shows where it starts
  if (from >= end || to < from || (to === from && o.end.getTime() > o.start.getTime())) return null;
  const minutes = (t: number) => Math.min(DAY_MINUTES, Math.max(0, Math.round((t - start) / 60_000)));
  return [minutes(from), minutes(to)];
}

/** Whether an occurrence belongs above the hours on a day: all-day, or the whole day long. */
export function aboveTheHours(o: Occurrence, day: string): boolean {
  if (o.allDay) return covers(o, day);
  const span = minutesOn(o, day);
  return span !== null && span[0] === 0 && span[1] === DAY_MINUTES;
}

export interface Placed<T> {
  item: T;
  from: number;
  to: number;
  /** which of `lanes` side-by-side places it takes, from the left */
  lane: number;
  lanes: number;
}

/**
 * Overlapping items side by side: each takes the leftmost free lane, and every
 * item of a group that overlaps (directly or through others) gets that group's
 * number of lanes, so they all have the same width.
 */
export function sideBySide<T>(items: { item: T; from: number; to: number }[]): Placed<T>[] {
  const sorted = [...items].sort((a, b) => a.from - b.from || b.to - a.to);
  const placed: Placed<T>[] = [];
  let group: Placed<T>[] = [];
  let laneEnds: number[] = [];
  let groupEnd = -1;
  const close = () => {
    for (const p of group) p.lanes = laneEnds.length;
    group = [];
    laneEnds = [];
  };
  for (const { item, from, to } of sorted) {
    const end = Math.max(to, from + MIN_MINUTES);
    if (from >= groupEnd) close();
    let lane = laneEnds.findIndex((laneEnd) => laneEnd <= from);
    if (lane < 0) lane = laneEnds.push(end) - 1;
    else laneEnds[lane] = end;
    const p = { item, from, to, lane, lanes: 1 };
    group.push(p);
    placed.push(p);
    groupEnd = Math.max(groupEnd, end);
  }
  close();
  return placed;
}

function timedOn(occurrences: Occurrence[], day: string) {
  const timed: { item: Occurrence; from: number; to: number }[] = [];
  for (const o of occurrences) {
    if (aboveTheHours(o, day)) continue;
    const span = minutesOn(o, day);
    if (span) timed.push({ item: o, from: span[0], to: span[1] });
  }
  return timed;
}

export interface DayColumn {
  /** null: the column for what is for nobody in particular */
  member: Member | null;
  blocks: Placed<Occurrence>[];
}

/**
 * The Day view: a column per member with that member's events, an event for
 * several people in each of their columns; in front, a column for events for
 * nobody in particular, only if there are any.
 */
export function dayColumns(occurrences: Occurrence[], members: Member[], day: string): DayColumn[] {
  const timed = timedOn(occurrences, day);
  const nobody = timed.filter((t) => t.item.members.length === 0);
  const columns: DayColumn[] = members.map((member) => ({
    member,
    blocks: sideBySide(timed.filter((t) => t.item.members.includes(member.id))),
  }));
  return nobody.length ? [{ member: null, blocks: sideBySide(nobody) }, ...columns] : columns;
}

/** The Week view: the timed events of each day, side by side where they overlap. */
export function weekColumns(occurrences: Occurrence[], days: string[]): Placed<Occurrence>[][] {
  return days.map((day) => sideBySide(timedOn(occurrences, day)));
}

/** What sits above the hours on a day: birthdays first, then all-day events. */
export function allDayOn(occurrences: Occurrence[], day: string): Occurrence[] {
  return occurrences
    .filter((o) => aboveTheHours(o, day))
    .sort((a, b) => Number(b.kind === "birthday") - Number(a.kind === "birthday"));
}

/**
 * Where the hours start when the grid opens: an hour before now on today, else
 * half an hour before the first event, else at seven in the morning.
 */
export function firstMinute(blocks: { from: number }[], now: number | null): number {
  if (now !== null) return Math.max(0, now - 60);
  if (!blocks.length) return 7 * 60;
  return Math.max(0, Math.min(...blocks.map((b) => b.from)) - 30);
}

/** An occurrence as a bar in a week of the month view; columns are 0 (Monday) to 6. */
export interface WeekBar {
  occurrence: Occurrence;
  first: number;
  last: number;
  lane: number;
}

/**
 * The bars of the week starting on `monday`: one per occurrence, across all
 * days it covers. Those of several days come first, so they stay on top;
 * each takes the first lane that is free on all its days.
 */
export function weekBars(occurrences: Occurrence[], monday: string): WeekBar[] {
  const days = Array.from({ length: 7 }, (_, i) => addDays(monday, i));
  const spans = occurrences
    .filter((o) => o.startDay <= days[6] && lastDay(o) >= monday)
    .map((o) => ({ o, end: lastDay(o) }))
    .sort(
      (a, b) =>
        Number(b.end > b.o.startDay) - Number(a.end > a.o.startDay) ||
        a.o.startDay.localeCompare(b.o.startDay) ||
        (a.end > a.o.startDay ? b.end.localeCompare(a.end) : 0) ||
        byStart(a.o, b.o),
    );
  const lanes: boolean[][] = [];
  return spans.map(({ o, end }) => {
    const first = Math.max(0, days.indexOf(o.startDay));
    const last = end > days[6] ? 6 : days.indexOf(end);
    let lane = lanes.findIndex((taken) => !taken.slice(first, last + 1).some(Boolean));
    if (lane < 0) lane = lanes.push(Array<boolean>(7).fill(false)) - 1;
    lanes[lane].fill(true, first, last + 1);
    return { occurrence: o, first, last, lane };
  });
}

/** The calendar's week: bars across the days on top, and each day's other events below them. */
export interface WeekLayout {
  /** what takes a whole day, or goes on for several */
  bars: WeekBar[];
  /** the events within one day, by time, for each day from Monday */
  days: Occurrence[][];
}

export function weekLayout(occurrences: Occurrence[], monday: string): WeekLayout {
  const long = (o: Occurrence) => o.allDay || lastDay(o) > o.startDay;
  return {
    bars: weekBars(occurrences.filter(long), monday),
    days: Array.from({ length: 7 }, (_, i) => addDays(monday, i)).map((day) =>
      occurrences.filter((o) => !long(o) && o.startDay === day).sort(byStart),
    ),
  };
}
