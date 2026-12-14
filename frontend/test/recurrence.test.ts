import { describe, expect, it } from "vitest";

import { nextAfter, nextDue, parseRule } from "../src/data/recurrence";

// Same vectors as tests/domain/test_recurrence.py – keep them in step.
const VECTORS: [string, string, string][] = [
  ["FREQ=DAILY", "2026-12-31", "2027-01-01"],
  ["FREQ=DAILY;INTERVAL=3", "2026-12-14", "2026-12-17"],
  ["FREQ=WEEKLY", "2026-12-14", "2026-12-21"],
  ["FREQ=WEEKLY;INTERVAL=2", "2026-12-14", "2026-12-28"],
  ["FREQ=WEEKLY;BYDAY=MO,TH", "2026-12-14", "2026-12-17"],
  ["FREQ=WEEKLY;BYDAY=TH,MO", "2026-12-17", "2026-12-21"],
  ["FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,TH", "2026-12-17", "2026-12-28"],
  ["FREQ=MONTHLY;BYMONTHDAY=15", "2026-12-15", "2027-01-15"],
  ["FREQ=MONTHLY;BYMONTHDAY=15", "2026-12-03", "2026-12-15"],
  ["FREQ=MONTHLY;BYMONTHDAY=31", "2027-01-31", "2027-02-28"],
  ["FREQ=MONTHLY;BYMONTHDAY=31", "2027-02-28", "2027-03-31"],
  ["FREQ=MONTHLY;BYMONTHDAY=-1", "2028-01-31", "2028-02-29"],
  ["FREQ=MONTHLY;INTERVAL=3;BYMONTHDAY=1", "2026-11-01", "2027-02-01"],
];

describe("recurrence", () => {
  it.each(VECTORS)("%s after %s is %s", (rule, current, expected) => {
    expect(nextAfter(parseRule(rule)!, current)).toBe(expected);
  });

  it("skips missed occurrences", () => {
    const weekly = parseRule("FREQ=WEEKLY")!;
    expect(nextDue(weekly, "2026-12-07", "2026-12-05")).toBe("2026-12-14");
    expect(nextDue(weekly, "2026-12-07", "2026-12-09")).toBe("2026-12-14");
    expect(nextDue(weekly, "2026-12-07", "2026-12-23")).toBe("2026-12-28");
    expect(nextDue(weekly, "2026-12-07", "2026-12-21")).toBe("2026-12-21");
  });

  it("rejects what the server rejects", () => {
    for (const rule of ["", "FREQ=YEARLY", "FREQ=MONTHLY", "FREQ=DAILY;BYDAY=MO", "FREQ=WEEKLY;BYDAY=XX"]) {
      expect(parseRule(rule)).toBeNull();
    }
  });
});
