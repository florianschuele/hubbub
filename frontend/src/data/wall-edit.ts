/** What the wall's sheet for events and tasks writes (after an adult's PIN). */

import { addDays, deviceTimeZone, floating, formatFloating, isAllDay } from "./agenda";
import type { CalendarEvent, Fields } from "./types";

const HOUR_MS = 3_600_000;

/**
 * The fields an event gets from the wall's sheet. A new one lasts an hour (or
 * one day); a changed one keeps its length unless it changes between all day
 * and a time, as on the ESP32 display.
 */
export function eventFields(
  draft: { summary: string; day: string; time: string | null; participants: string[] },
  event?: CalendarEvent,
): Fields {
  const allDay = draft.time === null;
  let start: string;
  let end: string;
  if (allDay) {
    start = draft.day;
    const days =
      event && isAllDay(event.start)
        ? Math.max(1, Math.round((floating(event.end).getTime() - floating(event.start).getTime()) / (24 * HOUR_MS)))
        : 1;
    end = addDays(draft.day, days);
  } else {
    start = `${draft.day}T${draft.time}:00`;
    const length =
      event && !isAllDay(event.start)
        ? Math.max(0, floating(event.end).getTime() - floating(event.start).getTime())
        : HOUR_MS;
    end = formatFloating(new Date(floating(start).getTime() + length), false);
  }
  return {
    summary: draft.summary,
    start,
    end,
    tz: allDay ? null : event?.tz || deviceTimeZone(),
    participants: draft.participants,
  };
}

/** The fields a task gets from the wall's sheet: no points, approval or repeat when new. */
export function taskFields(draft: { title: string; due: string | null; assignees: string[] }): Fields {
  return {
    title: draft.title,
    due: draft.due,
    assignees: draft.assignees,
    assignment: draft.assignees.length ? "fixed" : "open",
  };
}
