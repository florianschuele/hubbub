/** What matters today: shared by the Today view, the wall and the cards. */

import {
  addDays,
  birthdayOccurrences,
  byStart,
  dayStart,
  expandEvents,
  externalOccurrences,
  localDay,
  type Occurrence,
} from "./agenda";
import { bucket, byDue, responsible } from "./chores";
import type { Replica } from "./replica";
import type { Task, Weather } from "./types";

/** Own events, mirrored calendars and birthdays overlapping [from, to). */
/** Everything in [from, to), without the external calendars hidden on this device. */
export function occurrencesBetween(
  replica: Replica,
  from: Date,
  to: Date,
  hidden: ReadonlySet<string> = new Set(),
): Occurrence[] {
  const calendars = new Map(
    replica.list("external_calendars").filter((c) => !hidden.has(c.id)).map((c) => [c.id, c]),
  );
  return [
    ...expandEvents(replica.list("events"), from, to),
    ...externalOccurrences(replica.list("external_events"), calendars, from, to),
    ...birthdayOccurrences(replica.list("members"), from, to),
  ].sort(byStart);
}

/** Events without participants are for everyone. */
export const concerns = (o: Occurrence, memberId: string | null) =>
  !memberId || o.members.length === 0 || o.members.includes(memberId);

/** Tasks that are overdue or due today (or without date) for a member, or for anyone. */
export function dueTasks(replica: Replica, today: string, memberId: string | null): Task[] {
  return replica
    .list("tasks")
    .filter((t) => {
      const b = bucket(t, today);
      return b === "overdue" || b === "today";
    })
    .filter((t) => !memberId || responsible(t, memberId))
    .sort(byDue);
}

export interface TodaySummary {
  day: string;
  /** today's events that have not ended yet, all-day ones first */
  today: Occurrence[];
  /** events that ended earlier today */
  past: Occurrence[];
  tomorrow: Occurrence[];
  tasks: Task[];
  /** birthdays in the next seven days (today included) */
  birthdays: Occurrence[];
}

export function todaySummary(
  replica: Replica,
  now: Date,
  memberId: string | null,
  hidden: ReadonlySet<string> = new Set(),
): TodaySummary {
  const day = localDay(now);
  const tomorrow = addDays(day, 1);
  const all = occurrencesBetween(replica, dayStart(day), dayStart(addDays(day, 2)), hidden).filter((o) =>
    concerns(o, memberId),
  );
  // everything here overlaps [today, the day after tomorrow)
  const events = all.filter((o) => o.kind !== "birthday");
  const todays = events.filter((o) => o.startDay <= day);
  return {
    day,
    today: todays.filter((o) => o.allDay || o.end > now),
    past: todays.filter((o) => !o.allDay && o.end <= now),
    tomorrow: events.filter((o) => o.startDay === tomorrow),
    tasks: dueTasks(replica, day, memberId),
    birthdays: birthdayOccurrences(replica.list("members"), dayStart(day), dayStart(addDays(day, 7))),
  };
}

export const weatherOf = (replica: Replica): Weather | undefined => replica.list("weather")[0];

/** Home Assistant's weather conditions as symbols. */
export const WEATHER_ICONS: Record<string, string> = {
  "clear-night": "🌙",
  cloudy: "☁️",
  exceptional: "⚠️",
  fog: "🌫️",
  hail: "🌨️",
  lightning: "🌩️",
  "lightning-rainy": "⛈️",
  partlycloudy: "⛅",
  pouring: "🌧️",
  rainy: "🌦️",
  snowy: "❄️",
  "snowy-rainy": "🌨️",
  sunny: "☀️",
  windy: "💨",
  "windy-variant": "💨",
};

export const weatherIcon = (condition: string | null | undefined) =>
  (condition && WEATHER_ICONS[condition]) || "🌡️";

/** A friendly greeting for the time of day. */
export function partOfDay(now: Date): "morning" | "afternoon" | "evening" | "night" {
  const h = now.getHours();
  if (h < 5) return "night";
  if (h < 12) return "morning";
  if (h < 18) return "afternoon";
  return h < 23 ? "evening" : "night";
}
