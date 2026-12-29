import { describe, expect, it } from "vitest";

import { actionOp, notificationContent, whenLabel, type PushMessage } from "../src/data/push";
import type { Tables } from "../src/data/replica";
import type { Task } from "../src/data/types";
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

  it("offers Done, and no Approve", () => {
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
    expect(ask).toMatchObject({ title: "Mia asks for Movie night", actions: [], view: "more" });
    const message = notificationContent({ k: "message", body: "Dinner!", view: "shopping" }, en);
    expect(message).toMatchObject({ title: "Hubbub", body: "Dinner!", view: "shopping" });
    expect(notificationContent({ k: "test" }, en).body).toBe("Notifications work on this phone.");
  });

  it("tells a child the answer to their wish", () => {
    const answer = { k: "answer", c: "redemptions", id: "R1", s: "Movie night", points: 5 } as const;
    expect(notificationContent({ ...answer, ok: true }, en)).toEqual({
      title: "Wish granted: Movie night",
      body: "★ 5",
      tag: "a-R1",
      actions: [],
      view: "more",
    });
    expect(notificationContent({ ...answer, ok: false }, de)).toMatchObject({
      title: "Diesmal nicht: Movie night",
      body: "Deine Punkte behältst du.",
      actions: [],
    });
    expect(actionOp({ ...answer, ok: true }, "done", "MIA", null)).toBeNull();
  });
});

describe("new shopping items", () => {
  const message: PushMessage = {
    k: "shopping", list: "L1", name: "Groceries", items: ["Milk", "Bread"], more: 0, who: "Tom",
  };

  it("names the list, who added and what", () => {
    expect(notificationContent(message, en, now, "en-GB")).toEqual({
      title: "🛒 Groceries",
      body: "Tom: Milk, Bread",
      actions: [],
      view: "shopping",
    });
  });

  it("counts what does not fit, and needs nobody's name", () => {
    const many: PushMessage = { ...message, more: 3, who: undefined };
    expect(notificationContent(many, de, now, "de-DE").body).toBe("Milk, Bread +3 weitere");
  });
});

describe("notification actions", () => {
  const bins = { k: "task", task: "T1", due: "2026-12-14", s: "Bins", points: 2 } as const;
  const task = (fields: Partial<Task> = {}): Task =>
    ({
      id: "T1",
      deleted: false,
      done: false,
      due: "2026-12-14",
      assignees: ["ANNA"],
      assignment: "fixed",
      current_assignee: null,
      ...fields,
    }) as Task;
  const tables = (t: Task) => ({ tasks: { [t.id]: t } }) as Partial<Tables>;

  it("turns Done into a completion by this phone's member", () => {
    const op = actionOp(bins, "done", "ANNA", tables(task()));
    expect(op).toMatchObject({
      type: "put",
      collection: "completions",
      fields: { task_id: "T1", member_id: "ANNA", due: "2026-12-14" },
    });
  });

  it("only for a chore the phone itself knows to be open for the member", () => {
    expect(actionOp(bins, "done", "ANNA", null)).toBeNull();
    expect(actionOp(bins, "done", "ANNA", tables(task({ done: true })))).toBeNull();
    expect(actionOp(bins, "done", "ANNA", tables(task({ deleted: true })))).toBeNull();
    expect(actionOp(bins, "done", "ANNA", tables(task({ due: "2026-12-21" })))).toBeNull();
    expect(actionOp(bins, "done", "BEN", tables(task()))).toBeNull();
    expect(actionOp({ ...bins, task: "OTHER" }, "done", "ANNA", tables(task()))).toBeNull();
  });

  it("on a child's device, Done is the child's own", () => {
    const mine = task({ assignees: ["MIA"] });
    expect(actionOp(bins, "done", "MIA", tables(mine))).toMatchObject({
      fields: { task_id: "T1", member_id: "MIA" },
    });
    // a sibling's chore, or not the child's turn: nothing is sent
    expect(actionOp(bins, "done", "MIA", tables(task({ assignees: ["BEN"] })))).toBeNull();
    const turn = task({ assignees: ["MIA", "BEN"], assignment: "rotating", current_assignee: "BEN" });
    expect(actionOp(bins, "done", "MIA", tables(turn))).toBeNull();
  });

  it("never approves from a notification", () => {
    const ask = { k: "approval", c: "completions", id: "C1", who: "Mia", s: "Trash", points: 5 } as const;
    expect(actionOp(ask, "approve", "ANNA", tables(task()))).toBeNull();
    expect(actionOp({ k: "test" }, "done", "ANNA", tables(task()))).toBeNull();
  });
});
