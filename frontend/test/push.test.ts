import { describe, expect, it } from "vitest";

import { actionOp, notificationContent, whenLabel, type PushMessage } from "../src/data/push";
import { localizer } from "../src/localize";

const en = localizer("en");
const de = localizer("de-DE");
// Monday 14 December 2026, 18:30 in Berlin (the tests run in Europe/Berlin)
const now = new Date("2026-12-14T18:30:00+01:00");

describe("notification texts", () => {
  it("words a reminder in the phone's language", () => {
    const message: PushMessage = {
      k: "reminder",
      event: "E1",
      s: "Choir",
      start: "2026-12-14T19:00:00+01:00",
      allDay: false,
      min: 30,
      loc: "Church",
      who: ["Anna", "Mia"],
    };
    expect(notificationContent(message, en, now, "en-GB")).toEqual({
      title: "Choir",
      body: "Today 19:00 · in 30 min · Church · Anna, Mia",
      tag: "r-E1-2026-12-14T19:00:00+01:00",
      actions: [],
      view: "calendar",
    });
    expect(notificationContent(message, de, now, "de-DE").body).toBe(
      "Heute 19:00 · in 30 Min. · Church · Anna, Mia",
    );
    const allDay = { ...message, start: "2026-12-15", allDay: true, loc: undefined, who: undefined };
    expect(notificationContent(allDay, en, now, "en-GB").body).toBe("Tomorrow");
    expect(whenLabel("2026-12-21T17:00:00+01:00", now, en, "en-GB")).toBe("Mon 21 Dec 17:00");
  });

  it("puts the day into one notification", () => {
    const content = notificationContent(
      {
        k: "digest",
        day: "2026-12-14",
        events: [
          { s: "Holiday", start: "2026-12-14" },
          { s: "Choir", start: "2026-12-14T19:00:00+01:00" },
        ],
        more: 2,
        tasks: ["Bins", "Plants"],
        moreTasks: 1,
        overdue: 1,
        birthdays: [{ name: "Tom", age: 36 }],
      },
      en,
      now,
      "en-GB",
    );
    expect(content.title).toBe("Your day · Today");
    expect(content.body.split("\n")).toEqual([
      "Holiday",
      "19:00 Choir",
      "+2 more",
      "To do: Bins, Plants +1 more",
      "1 overdue",
      "🎂 Tom turns 36",
    ]);
  });

  it("offers Done and Approve", () => {
    const task = notificationContent(
      { k: "task", task: "T1", due: "2026-12-14", s: "Bins", points: 2 },
      de,
    );
    expect(task).toMatchObject({
      title: "Noch offen",
      body: "Bins · ★ 2",
      actions: [{ action: "done", title: "Erledigt" }],
      view: "tasks",
    });
    const ask = notificationContent(
      { k: "approval", c: "redemptions", id: "R1", who: "Mia", s: "Movie night", points: 50 },
      en,
    );
    expect(ask).toMatchObject({
      title: "Mia asks for Movie night",
      actions: [{ action: "approve", title: "Approve" }],
      view: "more",
    });
    const message = notificationContent({ k: "message", body: "Dinner!", view: "shopping" }, en);
    expect(message).toMatchObject({ title: "Hubbub", body: "Dinner!", view: "shopping" });
    expect(notificationContent({ k: "test" }, en).body).toBe("Notifications work on this phone.");
  });
});

describe("notification actions", () => {
  it("turns Done into a completion by this phone's member", () => {
    const op = actionOp({ k: "task", task: "T1", due: "2026-12-14", s: "Bins", points: 2 }, "done", "ANNA");
    expect(op).toMatchObject({
      type: "put",
      collection: "completions",
      fields: { task_id: "T1", member_id: "ANNA", due: "2026-12-14" },
    });
  });

  it("turns Approve into a decision on the request", () => {
    const op = actionOp(
      { k: "approval", c: "completions", id: "C1", who: "Mia", s: "Trash", points: 5 },
      "approve",
      "ANNA",
    );
    expect(op).toMatchObject({
      collection: "completions",
      record_id: "C1",
      fields: { status: "approved" },
    });
  });

  it("does nothing a message did not offer", () => {
    expect(actionOp({ k: "test" }, "done", "ANNA")).toBeNull();
    expect(actionOp({ k: "task", task: "T", due: null, s: "x", points: 0 }, "approve", "A")).toBeNull();
  });
});
