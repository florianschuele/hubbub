import { describe, expect, it } from "vitest";

import { alreadyImported, importDrafts, type IcsDraft } from "../src/data/ics-import";
import { Replica } from "../src/data/replica";

const draft = (id: string, extra: Partial<IcsDraft> = {}): IcsDraft => ({
  id,
  summary: id,
  description: null,
  location: null,
  start: "2027-01-11T17:00:00",
  end: "2027-01-11T18:00:00",
  tz: "Europe/Berlin",
  rrule: null,
  exdates: null,
  recurrence_of: null,
  recurrence_id: null,
  rule_dropped: false,
  known: null,
  ...extra,
});

const SERIES = "01KS0000000000000000000001";
const MOVED = "01KS0000000000000000000002";
const OTHER = "01KS0000000000000000000003";

describe("importing an .ics file", () => {
  it("writes the chosen events, series before their changed occurrences", () => {
    const r = new Replica();
    const anna = r.create("members", { name: "Anna", kind: "adult" });
    const drafts = [
      draft(SERIES, { rrule: "FREQ=WEEKLY" }),
      draft(MOVED, { recurrence_of: SERIES, recurrence_id: "2027-01-18T17:00:00", start: "2027-01-19T17:00:00", end: "2027-01-19T18:00:00" }),
      draft(OTHER),
    ];
    expect(importDrafts(r, drafts, new Set([SERIES, MOVED]), [anna])).toBe(2);
    expect(r.get("events", SERIES)?.participants).toEqual([anna]);
    expect(r.get("events", MOVED)?.recurrence_of).toBe(SERIES);
    expect(r.get("events", OTHER)).toBeUndefined();
    // the same file again: recognized, and updated rather than added twice
    expect(drafts.map((d) => alreadyImported(r, d))).toEqual([true, true, false]);
    importDrafts(r, drafts, new Set([SERIES]), []);
    expect(r.list("events")).toHaveLength(2);
  });

  it("leaves out a changed occurrence without its series", () => {
    const r = new Replica();
    const drafts = [draft(SERIES, { rrule: "FREQ=WEEKLY" }), draft(MOVED, { recurrence_of: SERIES, recurrence_id: "2027-01-18T17:00:00" })];
    expect(importDrafts(r, drafts, new Set([MOVED]), [])).toBe(0);
    expect(r.pending).toBe(0);
  });

  it("gives events deleted since a fresh ID, keeping their changed occurrences attached", () => {
    const r = new Replica();
    const drafts = [
      draft(SERIES, { rrule: "FREQ=WEEKLY", known: "deleted" }),
      draft(MOVED, { recurrence_of: SERIES, recurrence_id: "2027-01-18T17:00:00" }),
    ];
    expect(alreadyImported(r, drafts[0])).toBe(false);
    importDrafts(r, drafts, new Set([SERIES, MOVED]), []);
    const [series] = r.list("events").filter((e) => e.rrule);
    expect(series.id).not.toBe(SERIES);
    expect(r.get("events", MOVED)?.recurrence_of).toBe(series.id);
  });
});

describe("the outbox", () => {
  it("sends a big import in round trips that fit the gateway", () => {
    const r = new Replica();
    const long = "ü".repeat(4000); // two bytes each
    const drafts = Array.from({ length: 120 }, (_, i) =>
      draft(`01KS00000000000000000${String(i).padStart(5, "0")}`, { description: long }),
    );
    importDrafts(r, drafts, new Set(drafts.map((d) => d.id)), []);
    const first = r.takeOutbox();
    expect(first.length).toBeGreaterThan(5);
    expect(first.length).toBeLessThan(120);
    expect(new TextEncoder().encode(JSON.stringify({ cursor: 12345, ops: first })).length).toBeLessThan(256 * 1024);
    // one op is always sent, however big
    expect(r.takeOutbox(500, 10)).toHaveLength(1);
  });
});
