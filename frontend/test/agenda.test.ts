import { describe, expect, it } from "vitest";

import {
  between,
  birthdayOccurrences,
  checkSeries,
  expandEvents,
  externalOccurrences,
  floating,
  instantOf,
  isSupportedRule,
  parseRule,
  truncateRule,
  wallOf,
} from "../src/data/agenda";
import type { CalendarEvent, ExternalCalendar, ExternalEvent, Member } from "../src/data/types";

import vectors from "../../tests/fixtures/rrule_vectors.json";
import policy from "../../tests/fixtures/rrule_policy.json";

interface Vector {
  rrule: string;
  dtstart: string;
  after: string;
  before: string;
  expected: string[];
}
const VECTORS: Vector[] = vectors;

const base = { seq: 1, created_at: "", updated_at: "", deleted: false };
const event = (fields: Partial<CalendarEvent>): CalendarEvent => ({
  ...base,
  id: fields.id ?? "E",
  summary: "x",
  description: null,
  location: null,
  start: "2026-12-14",
  end: "2026-12-15",
  tz: "Europe/Berlin",
  rrule: null,
  exdates: null,
  participants: null,
  category: null,
  color: null,
  reminders: null,
  recurrence_of: null,
  recurrence_id: null,
  created_by: null,
  ...fields,
});
const at = (iso: string) => new Date(iso);

describe("rrule.js agrees with python-dateutil", () => {
  it.each(VECTORS.map((v) => [v.rrule, v] as const))("%s", (_, v) => {
    const rule = parseRule(v.rrule, floating(v.dtstart));
    const found = between(rule, floating(v.after), floating(v.before)).map((d) =>
      d.toISOString().slice(0, 19),
    );
    expect(found).toEqual(v.expected);
  });
});

describe("time zones", () => {
  it("converts wall time and instants", () => {
    expect(instantOf(floating("2027-03-22T08:00:00"), "Europe/Berlin").toISOString()).toBe(
      "2027-03-22T07:00:00.000Z",
    );
    expect(instantOf(floating("2027-03-29T08:00:00"), "Europe/Berlin").toISOString()).toBe(
      "2027-03-29T06:00:00.000Z",
    );
    expect(wallOf(at("2026-12-14T14:00:00Z"), "America/New_York").toISOString()).toBe(
      "2026-12-14T09:00:00.000Z",
    );
  });

  it("keeps the wall time of a weekly event across DST (same as the server)", () => {
    const swim = event({
      start: "2027-03-22T08:00:00",
      end: "2027-03-22T09:00:00",
      rrule: "FREQ=WEEKLY",
    });
    const found = expandEvents([swim], at("2027-03-20T00:00:00+01:00"), at("2027-04-07T00:00:00+02:00"));
    expect(found.map((o) => o.start.getUTCHours())).toEqual([7, 6, 6]);
    expect(found.map((o) => o.start.getHours())).toEqual([8, 8, 8]);
    expect(found[0].recurrenceId).toBe("2027-03-22T08:00:00");
  });

  it("respects a UTC UNTIL", () => {
    const course = event({
      start: "2026-12-14T18:00:00",
      end: "2026-12-14T19:00:00",
      rrule: "FREQ=DAILY;UNTIL=20261216T170000Z",
    });
    expect(expandEvents([course], at("2026-12-01T00:00:00Z"), at("2027-01-01T00:00:00Z"))).toHaveLength(3);
  });
});

describe("exceptions and all-day", () => {
  it("skips exdates and shows changed occurrences instead", () => {
    const series = event({
      id: "S",
      summary: "Piano",
      start: "2026-12-15T16:00:00",
      end: "2026-12-15T17:00:00",
      rrule: "FREQ=WEEKLY",
      exdates: ["2026-12-22T16:00"],
    });
    const moved = event({
      id: "M",
      summary: "Piano (moved)",
      start: "2026-12-30T10:00:00",
      end: "2026-12-30T11:00:00",
      recurrence_of: "S",
      recurrence_id: "2026-12-29T16:00:00",
    });
    const found = expandEvents([series, moved], at("2026-12-14T00:00:00+01:00"), at("2027-01-08T00:00:00+01:00"))
      .sort((a, b) => a.start.getTime() - b.start.getTime())
      .map((o) => [o.title, o.start.toISOString()]);
    expect(found).toEqual([
      ["Piano", "2026-12-15T15:00:00.000Z"],
      ["Piano (moved)", "2026-12-30T09:00:00.000Z"],
      ["Piano", "2027-01-05T15:00:00.000Z"],
    ]);
  });

  it("places all-day and multi-day events on local days", () => {
    const trip = event({ start: "2026-12-27", end: "2026-12-30" });
    const [o] = expandEvents([trip], at("2026-12-29T11:00:00Z"), at("2026-12-29T12:00:00Z"));
    expect([o.allDay, o.startDay, o.endDay]).toEqual([true, "2026-12-27", "2026-12-30"]);
    expect(expandEvents([trip], at("2026-12-29T23:00:00Z"), at("2026-12-30T23:00:00Z"))).toEqual([]);
  });

  it("does not break on bad records", () => {
    const broken = event({ start: "nonsense", end: "x", rrule: "FREQ=DAILY" });
    const ok = event({ id: "OK" });
    expect(expandEvents([broken, ok], at("2026-12-01T00:00:00Z"), at("2027-01-01T00:00:00Z"))).toHaveLength(1);
  });

  it("truncates a series like the server", () => {
    expect(truncateRule("FREQ=WEEKLY;COUNT=10", "2027-01-19T16:00:00")).toBe(
      "FREQ=WEEKLY;UNTIL=20270119T155959",
    );
    expect(truncateRule("FREQ=DAILY", "2027-01-19")).toBe("FREQ=DAILY;UNTIL=20270118");
  });
});

describe("other sources", () => {
  it("shows mirrored and birthday occurrences", () => {
    const calendar: ExternalCalendar = { ...base, id: "C", source: null, entity_id: "calendar.school", region: null, error: null, name: "School", color: "#44af69", member_id: "K" };
    const ext: ExternalEvent[] = [
      { ...base, id: "1", calendar_id: "C", summary: "Parents' evening", description: null, location: null, start: "2027-01-12T19:00:00+01:00", end: "2027-01-12T21:00:00+01:00" },
      { ...base, id: "2", calendar_id: "gone", summary: "Orphan", description: null, location: null, start: "2027-01-12", end: "2027-01-13" },
    ];
    const found = externalOccurrences(ext, new Map([["C", calendar]]), at("2027-01-01T00:00:00Z"), at("2027-02-01T00:00:00Z"));
    expect(found.map((o) => [o.title, o.color, o.members])).toEqual([["Parents' evening", "#44af69", ["K"]]]);

    const lea = { ...base, id: "L", name: "Lea", birthday: "2016-02-29" } as Member;
    const days = birthdayOccurrences([lea], at("2027-01-01T00:00:00+01:00"), at("2029-01-01T00:00:00+01:00"));
    expect(days.map((o) => [o.startDay, o.age])).toEqual([["2027-02-28", 11], ["2028-02-29", 12]]);
  });
});

describe("editor helpers", () => {
  it("splits and joins rules with an inclusive end day", async () => {
    const { joinRule, splitRule, weekStart } = await import("../src/views/calendar-view");
    expect(splitRule("FREQ=WEEKLY;UNTIL=20270131T235959")).toEqual({ base: "FREQ=WEEKLY", until: "2027-01-31" });
    expect(splitRule(null)).toEqual({ base: "", until: "" });
    expect(joinRule("", "2027-01-31", false)).toBeNull();
    expect(joinRule("FREQ=DAILY", "", true)).toBe("FREQ=DAILY");
    const rule = joinRule("FREQ=DAILY", "2027-01-03", false)!;
    const daily = event({ start: "2027-01-01T20:00:00", end: "2027-01-01T21:00:00", rrule: rule });
    expect(expandEvents([daily], at("2027-01-01T00:00:00Z"), at("2027-02-01T00:00:00Z"))).toHaveLength(3);
    const allDay = event({ start: "2027-01-01", end: "2027-01-02", rrule: joinRule("FREQ=DAILY", "2027-01-03", true) });
    expect(expandEvents([allDay], at("2026-12-31T00:00:00Z"), at("2027-02-01T00:00:00Z"))).toHaveLength(3);
    expect(weekStart("2026-12-20")).toBe("2026-12-14");
    expect(weekStart("2026-12-14")).toBe("2026-12-14");
  });
});

describe("repeat rules the server accepts (tests/fixtures/rrule_policy.json)", () => {
  it.each(policy.accept)("accepts %s", (rule) => expect(isSupportedRule(rule)).toBe(true));
  it.each(policy.reject)("refuses %s", (rule) => expect(isSupportedRule(rule)).toBe(false));

  // a day the rule takes from the start must exist in its months (security review 2, G2)
  it.each(policy.with_start.map((c) => [`${c.rrule} from ${c.start}`, c] as const))(
    "with its start: %s",
    (_, c) => {
      if (c.repeats) expect(() => checkSeries(c.rrule, c.start)).not.toThrow();
      else expect(() => checkSeries(c.rrule, c.start)).toThrow();
      const series = event({ start: c.start, end: c.start, rrule: c.rrule, tz: "UTC" });
      const begun = performance.now();
      const found = expandEvents([series], at("2100-01-01T00:00:00Z"), at("2101-01-01T00:00:00Z"), "UTC");
      expect(performance.now() - begun).toBeLessThan(200);
      if (!c.repeats) expect(found).toEqual([]);
    },
  );

  it.each(policy.series.map((c) => [c.rrule, c] as const))("old series %s", (_, c) => {
    const end = new Date(floating(c.start).getTime() + 3_600_000).toISOString().slice(0, 19);
    const series = event({ start: c.start, end, rrule: c.rrule, tz: "UTC" });
    const found = expandEvents([series], at(`${c.from}Z`), at(`${c.to}Z`), "UTC");
    expect(found.map((o) => o.start.toISOString().slice(0, 19))).toEqual(c.expected);
  });

  it("hostile series cost little", () => {
    const series = (summary: string, start: string, rrule: string) =>
      event({ id: summary, summary, start, end: start.includes("T") ? start : addDay(start), rrule });
    const addDay = (d: string) => new Date(Date.parse(`${d}T00:00:00Z`) + 86_400_000).toISOString().slice(0, 10);
    const everySecond =
      "FREQ=DAILY;BYHOUR=" + [...Array(24).keys()].join(",") + ";BYMINUTE=0,30;BYSECOND=0,30";
    const events = [
      series("a", "0001-01-01", "FREQ=DAILY"),
      series("b", "2026-01-01", "FREQ=DAILY;BYMONTH=2;BYMONTHDAY=30"),
      series("c", "2026-01-01", "FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=30"),
      series("d", "2020-01-01T00:00:00", everySecond),
      ...[...Array(200).keys()].map((i) => series(`e${i}`, "1900-01-01", "FREQ=DAILY;BYDAY=MO;COUNT=1000")),
      ...[...Array(200).keys()].map((i) => series(`f${i}`, "1900-01-01", "FREQ=MONTHLY")),
    ];
    const begun = performance.now();
    const found = expandEvents(events, at("2026-12-14T00:00:00Z"), at("2027-12-14T00:00:00Z"));
    expect(performance.now() - begun).toBeLessThan(2000);
    expect(found.filter((o) => "abcd".includes(o.title))).toEqual([]);
  });
});
