import { describe, expect, it } from "vitest";

import { Replica } from "../src/data/replica";
import { hiddenCalendars, setCalendarHidden } from "../src/data/hidden-calendars";
import { partOfDay, todaySummary, weatherIcon } from "../src/data/today";

const at = (iso: string) => new Date(iso);

function household() {
  const r = new Replica();
  const anna = r.create("members", { name: "Anna", kind: "adult", birthday: "1990-12-17" });
  const mia = r.create("members", { name: "Mia", kind: "child" });
  r.create("events", { summary: "Breakfast", start: "2026-12-15T07:00:00", end: "2026-12-15T08:00:00", tz: "Europe/Berlin" });
  r.create("events", {
    summary: "Swimming", start: "2026-12-15T17:00:00", end: "2026-12-15T18:00:00",
    tz: "Europe/Berlin", participants: [mia],
  });
  r.create("events", { summary: "Trip", start: "2026-12-14", end: "2026-12-17" });
  r.create("events", {
    summary: "Dentist", start: "2026-12-16T09:00:00", end: "2026-12-16T10:00:00",
    tz: "Europe/Berlin", participants: [anna],
  });
  r.create("events", { summary: "Night shift", start: "2026-12-14T22:00:00", end: "2026-12-15T06:00:00", tz: "Europe/Berlin" });
  r.create("tasks", { title: "Bins", assignees: [anna], assignment: "fixed", due: "2026-12-14" });
  r.create("tasks", { title: "Tidy up", assignees: [mia], assignment: "fixed", due: "2026-12-15" });
  r.create("tasks", { title: "Later", assignees: [mia], assignment: "fixed", due: "2026-12-20" });
  return { r, anna, mia };
}

describe("todaySummary", () => {
  it("splits the day into what's left, what's over and tomorrow", () => {
    const { r } = household();
    const s = todaySummary(r, at("2026-12-15T10:00:00+01:00"), null);
    expect(s.day).toBe("2026-12-15");
    expect(s.today.map((o) => o.title)).toEqual(["Trip", "Swimming"]);
    expect(s.past.map((o) => o.title)).toEqual(["Night shift", "Breakfast"]);
    expect(s.tomorrow.map((o) => o.title)).toEqual(["Dentist"]);
    expect(s.tasks.map((t) => t.title)).toEqual(["Bins", "Tidy up"]);
    expect(s.birthdays.map((o) => [o.title, o.startDay, o.age])).toEqual([["Anna", "2026-12-17", 36]]);
  });

  it("filters by member; events without participants are for everyone", () => {
    const { r, anna, mia } = household();
    const forMia = todaySummary(r, at("2026-12-15T10:00:00+01:00"), mia);
    expect(forMia.today.map((o) => o.title)).toEqual(["Trip", "Swimming"]);
    expect(forMia.tomorrow).toEqual([]);
    expect(forMia.tasks.map((t) => t.title)).toEqual(["Tidy up"]);
    const forAnna = todaySummary(r, at("2026-12-15T10:00:00+01:00"), anna);
    expect(forAnna.today.map((o) => o.title)).toEqual(["Trip"]);
    expect(forAnna.tomorrow.map((o) => o.title)).toEqual(["Dentist"]);
  });

  it("knows the time of day and the weather symbols", () => {
    expect(partOfDay(new Date(2026, 11, 15, 7))).toBe("morning");
    expect(partOfDay(new Date(2026, 11, 15, 23, 30))).toBe("night");
    expect(weatherIcon("partlycloudy")).toBe("⛅");
    expect(weatherIcon("unknown-thing")).toBe("🌡️");
  });
});

describe("calendars hidden on this device", () => {
  class MemoryStorage {
    items = new Map<string, string>();
    getItem = (key: string) => this.items.get(key) ?? null;
    setItem = (key: string, value: string) => void this.items.set(key, value);
  }

  it("leaves out the hidden calendars' events, nobody else's", () => {
    const { r } = household();
    const holidays = r.create("external_calendars", { source: "school_holidays", region: "DE-BW", name: "Ferien" });
    const school = r.create("external_calendars", { entity_id: "calendar.school", name: "School" });
    r.create("external_events", { calendar_id: holidays, summary: "Weihnachtsferien", start: "2026-12-14", end: "2026-12-20" });
    r.create("external_events", { calendar_id: school, summary: "Concert", start: "2026-12-15T18:00:00+01:00", end: "2026-12-15T19:00:00+01:00" });
    const now = at("2026-12-15T10:00:00+01:00");
    const titles = (hidden: Set<string>) => todaySummary(r, now, null, hidden).today.map((o) => o.title);
    expect(titles(new Set())).toEqual(["Trip", "Weihnachtsferien", "Swimming", "Concert"]);

    const storage = new MemoryStorage() as unknown as Storage;
    expect(hiddenCalendars(storage)).toEqual(new Set());
    setCalendarHidden(holidays, true, storage);
    expect(titles(hiddenCalendars(storage))).toEqual(["Trip", "Swimming", "Concert"]);
    setCalendarHidden(holidays, false, storage);
    expect(hiddenCalendars(storage)).toEqual(new Set());
    // garbage from an older version does not break the calendar
    storage.setItem("hubbub.calendars.hidden", "{oops");
    expect(hiddenCalendars(storage)).toEqual(new Set());
  });
});
