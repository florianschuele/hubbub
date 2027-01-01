import { describe, expect, it } from "vitest";

import type { Occurrence } from "../src/data/agenda";
import {
  allDayOn,
  aboveTheHours,
  dayColumns,
  firstMinute,
  minutesOn,
  sideBySide,
  weekBars,
  weekColumns,
  weekLayout,
} from "../src/data/time-grid";
import type { Member } from "../src/data/types";

// tests run in Europe/Berlin (vite.config.ts)
const at = (day: string, time: string) => new Date(`${day}T${time}:00`);

function timed(key: string, start: Date, end: Date, members: string[] = []): Occurrence {
  return {
    key,
    kind: "event",
    title: key,
    start,
    end,
    allDay: false,
    startDay: "",
    endDay: "",
    recurrenceId: null,
    color: null,
    location: null,
    members,
  };
}

function allDay(key: string, startDay: string, endDay: string, kind: Occurrence["kind"] = "event"): Occurrence {
  return {
    ...timed(key, at(startDay, "00:00"), at(endDay, "00:00")),
    kind,
    allDay: true,
    startDay,
    endDay,
  };
}

const member = (id: string): Member =>
  ({ id, name: id, color: null, kind: "adult" }) as unknown as Member;

describe("minutesOn", () => {
  const day = "2026-12-18";

  it("gives minutes after midnight", () => {
    expect(minutesOn(timed("a", at(day, "08:30"), at(day, "09:15")), day)).toEqual([510, 555]);
  });

  it("clips an event across midnight to each day", () => {
    const party = timed("p", at(day, "22:00"), at("2026-12-19", "01:30"));
    expect(minutesOn(party, day)).toEqual([1320, 1440]);
    expect(minutesOn(party, "2026-12-19")).toEqual([0, 90]);
    expect(minutesOn(party, "2026-12-20")).toBeNull();
  });

  it("does not put an event ending at midnight on the next day", () => {
    const late = timed("l", at(day, "22:00"), at("2026-12-19", "00:00"));
    expect(minutesOn(late, "2026-12-19")).toBeNull();
  });

  it("keeps an event without length where it starts", () => {
    expect(minutesOn(timed("z", at(day, "10:00"), at(day, "10:00")), day)).toEqual([600, 600]);
  });

  it("ignores all-day events", () => {
    expect(minutesOn(allDay("h", day, "2026-12-19"), day)).toBeNull();
  });
});

describe("above the hours", () => {
  const day = "2026-12-21";

  it("holds all-day events and events filling the whole day, birthdays first", () => {
    const holidays = allDay("holidays", "2026-12-19", "2027-01-05");
    const birthday = allDay("tom", day, "2026-12-22", "birthday");
    const trip = timed("trip", at("2026-12-20", "18:00"), at("2026-12-22", "10:00"));
    const lunch = timed("lunch", at(day, "12:00"), at(day, "13:00"));
    expect(aboveTheHours(trip, day)).toBe(true);
    expect(aboveTheHours(trip, "2026-12-22")).toBe(false);
    expect(allDayOn([holidays, lunch, trip, birthday], day).map((o) => o.key)).toEqual([
      "tom",
      "holidays",
      "trip",
    ]);
  });
});

describe("sideBySide", () => {
  const place = (spans: [string, number, number][]) =>
    sideBySide(spans.map(([item, from, to]) => ({ item, from, to })))
      .map((p) => `${p.item}:${p.lane}/${p.lanes}`)
      .sort();

  it("gives events that do not overlap the whole width", () => {
    expect(place([["a", 480, 540], ["b", 540, 600]])).toEqual(["a:0/1", "b:0/1"]);
  });

  it("puts overlapping events side by side, all of a group equally wide", () => {
    // a overlaps b, b overlaps c, a and c do not: two lanes for the three of them
    expect(place([["a", 480, 600], ["b", 570, 660], ["c", 610, 700]])).toEqual([
      "a:0/2",
      "b:1/2",
      "c:0/2",
    ]);
    expect(place([["a", 480, 600], ["b", 490, 600], ["c", 500, 600], ["d", 700, 760]])).toEqual([
      "a:0/3",
      "b:1/3",
      "c:2/3",
      "d:0/1",
    ]);
  });

  it("gives a very short event room for its title", () => {
    // b starts 10 minutes after a 0-minute a: still next to it
    expect(place([["a", 600, 600], ["b", 610, 660]])).toEqual(["a:0/2", "b:1/2"]);
  });
});

describe("columns", () => {
  const day = "2026-12-18";
  const anna = member("anna");
  const tom = member("tom");

  it("gives each member a column, an event for two in both, and nobody's in front", () => {
    const dentist = timed("dentist", at(day, "08:30"), at(day, "09:15"), ["anna"]);
    const market = timed("market", at(day, "15:00"), at(day, "18:00"), ["anna", "tom"]);
    const bins = timed("bins", at(day, "07:00"), at(day, "07:15"));
    const columns = dayColumns([dentist, market, bins], [anna, tom], day);
    expect(columns.map((c) => [c.member?.id ?? null, c.blocks.map((b) => b.item.key)])).toEqual([
      [null, ["bins"]],
      ["anna", ["dentist", "market"]],
      ["tom", ["market"]],
    ]);
    // without events for nobody, no such column
    expect(dayColumns([dentist], [anna, tom], day).map((c) => c.member?.id)).toEqual(["anna", "tom"]);
  });

  it("gives the week a column per day", () => {
    const party = timed("party", at(day, "22:00"), at("2026-12-19", "01:00"));
    const week = weekColumns([party], [day, "2026-12-19", "2026-12-20"]);
    expect(week.map((blocks) => blocks.map((b) => [b.from, b.to]))).toEqual([[[1320, 1440]], [[0, 60]], []]);
  });
});

describe("firstMinute", () => {
  it("starts an hour before now on today, else before the first event, else at seven", () => {
    expect(firstMinute([{ from: 600 }], 14 * 60 + 20)).toBe(13 * 60 + 20);
    expect(firstMinute([{ from: 600 }, { from: 510 }], null)).toBe(480);
    expect(firstMinute([], null)).toBe(420);
    expect(firstMinute([{ from: 10 }], null)).toBe(0);
  });
});

describe("weekBars", () => {
  const monday = "2026-12-21";
  const on = (key: string, day: string, from: string, to: string, endDay = day): Occurrence => ({
    ...timed(key, at(day, from), at(endDay, to)),
    startDay: day,
    endDay,
  });
  const bars = (...occurrences: Occurrence[]) =>
    weekBars(occurrences, monday).map((b) => [b.occurrence.key, b.first, b.last, b.lane]);

  it("draws an event of several days once, clipped to the week", () => {
    expect(bars(allDay("holidays", "2026-12-23", "2027-01-10"))).toEqual([["holidays", 2, 6, 0]]);
    expect(bars(allDay("trip", "2026-12-14", "2026-12-23"))).toEqual([["trip", 0, 1, 0]]);
    expect(bars(allDay("all", "2026-12-14", "2027-01-10"))).toEqual([["all", 0, 6, 0]]);
  });

  it("leaves out what is in other weeks", () => {
    expect(
      bars(allDay("before", "2026-12-20", "2026-12-21"), allDay("after", "2026-12-28", "2026-12-29")),
    ).toEqual([]);
  });

  it("puts long events on top and the day's others below, by time", () => {
    expect(
      bars(
        on("evening", "2026-12-23", "18:00", "19:00"),
        on("morning", "2026-12-23", "08:00", "09:00"),
        allDay("holidays", "2026-12-23", "2026-12-28"),
        on("monday", "2026-12-21", "08:00", "09:00"),
      ),
    ).toEqual([
      ["holidays", 2, 6, 0],
      ["monday", 0, 0, 0],
      ["morning", 2, 2, 1],
      ["evening", 2, 2, 2],
    ]);
  });

  it("spans a night shift over both days, but not an event ending at midnight", () => {
    expect(bars(on("night", "2026-12-21", "21:00", "06:00", "2026-12-22"))).toEqual([["night", 0, 1, 0]]);
    expect(bars(on("late", "2026-12-21", "21:00", "00:00", "2026-12-22"))).toEqual([["late", 0, 0, 0]]);
  });
});

describe("weekLayout", () => {
  const monday = "2026-12-21";
  const on = (key: string, day: string, from: string, to: string, endDay = day): Occurrence => ({
    ...timed(key, at(day, from), at(endDay, to)),
    startDay: day,
    endDay,
  });
  const layout = (...occurrences: Occurrence[]) => {
    const { bars, days } = weekLayout(occurrences, monday);
    return {
      bars: bars.map((b) => [b.occurrence.key, b.first, b.last, b.lane]),
      days: days.map((day) => day.map((o) => o.key)),
    };
  };

  it("puts whole days and several days on top as bars, the rest under its day by time", () => {
    expect(
      layout(
        on("evening", "2026-12-23", "18:00", "19:00"),
        on("morning", "2026-12-23", "08:00", "09:00"),
        allDay("holidays", "2026-12-23", "2026-12-28"),
        allDay("bins", "2026-12-22", "2026-12-23"),
        on("monday", "2026-12-21", "08:00", "09:00"),
      ),
    ).toEqual({
      bars: [
        ["holidays", 2, 6, 0],
        ["bins", 1, 1, 0],
      ],
      days: [["monday"], [], ["morning", "evening"], [], [], [], []],
    });
  });

  it("draws a night shift as a bar over both days, an event ending at midnight under its day", () => {
    expect(
      layout(
        on("night", "2026-12-21", "21:00", "06:00", "2026-12-22"),
        on("late", "2026-12-21", "21:00", "00:00", "2026-12-22"),
      ),
    ).toEqual({
      bars: [["night", 0, 1, 0]],
      days: [["late"], [], [], [], [], [], []],
    });
  });

  it("leaves out the days of other weeks", () => {
    expect(
      layout(on("before", "2026-12-20", "10:00", "11:00"), on("after", "2026-12-28", "10:00", "11:00")),
    ).toEqual({ bars: [], days: [[], [], [], [], [], [], []] });
  });
});
