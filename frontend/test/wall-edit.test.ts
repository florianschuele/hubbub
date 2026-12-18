import { describe, expect, it } from "vitest";

import type { CalendarEvent } from "../src/data/types";
import { eventFields, mealFields, taskFields } from "../src/data/wall-edit";

const event = (start: string, end: string, tz: string | null = "Europe/London") =>
  ({ start, end, tz, summary: "x", participants: [] }) as unknown as CalendarEvent;

describe("events from the wall", () => {
  it("lasts an hour, or a day, when new", () => {
    expect(eventFields({ summary: "Dentist", day: "2026-12-21", time: "08:30", participants: ["a"] })).toEqual({
      summary: "Dentist",
      start: "2026-12-21T08:30:00",
      end: "2026-12-21T09:30:00",
      tz: "Europe/Berlin", // the device's zone (tests run in Berlin)
      participants: ["a"],
    });
    expect(eventFields({ summary: "Trip", day: "2026-12-21", time: null, participants: [] })).toMatchObject({
      start: "2026-12-21",
      end: "2026-12-22",
      tz: null,
    });
  });

  it("keeps its length and zone when changed, also across midnight", () => {
    const party = event("2026-12-19T22:00:00", "2026-12-20T01:30:00");
    expect(eventFields({ summary: "Party", day: "2026-12-26", time: "23:00", participants: [] }, party)).toMatchObject({
      start: "2026-12-26T23:00:00",
      end: "2026-12-27T02:30:00",
      tz: "Europe/London",
    });
    const holidays = event("2026-12-19", "2027-01-05", null);
    expect(eventFields({ summary: "Holidays", day: "2026-12-21", time: null, participants: [] }, holidays)).toMatchObject({
      start: "2026-12-21",
      end: "2027-01-07",
    });
    // from all day to a time: an hour
    expect(eventFields({ summary: "Holidays", day: "2026-12-21", time: "10:00", participants: [] }, holidays)).toMatchObject({
      end: "2026-12-21T11:00:00",
      tz: "Europe/Berlin",
    });
  });
});

describe("tasks from the wall", () => {
  it("is for the people chosen, or open to all", () => {
    expect(taskFields({ title: "Bins", due: "2026-12-21", assignees: ["a"] })).toEqual({
      title: "Bins",
      due: "2026-12-21",
      assignees: ["a"],
      assignment: "fixed",
    });
    expect(taskFields({ title: "Bins", due: null, assignees: [] }).assignment).toBe("open");
  });
});

describe("meals from the wall", () => {
  it("writes what the sheet shows and nothing else, so a recipe link stays", () => {
    const fields = mealFields({
      title: "  Lasagne ",
      day: "2026-12-22",
      slot: "lunch",
      cook: "tom",
      ingredients: " 500 g minced beef \n\n  lasagne sheets\n \n",
      notes: "  double the cheese ",
    });
    expect(fields).toEqual({
      title: "Lasagne",
      date: "2026-12-22",
      slot: "lunch",
      cook: "tom",
      ingredients: "500 g minced beef\nlasagne sheets",
      notes: "double the cheese",
    });
    expect(fields).not.toHaveProperty("url");
  });

  it("stores empty ingredients, notes and cook as none", () => {
    expect(
      mealFields({ title: "Soup", day: "2026-12-23", slot: "dinner", cook: null, ingredients: " \n ", notes: "  " }),
    ).toMatchObject({ cook: null, ingredients: null, notes: null });
  });
});
