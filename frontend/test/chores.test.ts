import { describe, expect, it } from "vitest";

import {
  balance,
  bucket,
  candidates,
  defaultDoer,
  mayCheckOff,
  reserved,
  responsible,
} from "../src/data/chores";
import { localToday } from "../src/data/recurrence";
import { Replica } from "../src/data/replica";
import type { Member, Task } from "../src/data/types";
import { buildRepeat } from "../src/views/tasks-view";

const base = { seq: 1, created_at: "2026-01-01T00:00:00Z", updated_at: "", deleted: false };
const task = (fields: Partial<Task>): Task => ({
  ...base,
  hof_group: null,
  id: "T",
  title: "Trash",
  notes: null,
  icon: null,
  assignees: [],
  assignment: "fixed",
  due: null,
  repeat: null,
  points: null,
  needs_approval: null,
  position: null,
  current_assignee: null,
  done: null,
  created_by: null,
  ...fields,
});
const member = (id: string): Member => ({
  ...base,
  id,
  name: id,
  color: null,
  avatar: null,
  kind: "child",
  birthday: null,
  ha_user_id: null,
  person_entity_id: null,
  has_pin: null,
});

describe("who does a task", () => {
  it("follows the assignment mode", () => {
    const rotating = task({ assignees: ["A", "B"], assignment: "rotating", current_assignee: "B" });
    expect(responsible(rotating, "B")).toBe(true);
    expect(responsible(rotating, "A")).toBe(false);
    expect(defaultDoer(rotating, "A")).toBe("B");
    const fixed = task({ assignees: ["A", "B"] });
    expect(defaultDoer(fixed, "A")).toBe("A");
    expect(defaultDoer(fixed, "C")).toBeNull(); // ask who did it
    expect(candidates(fixed, [member("A"), member("B"), member("C")]).map((m) => m.id)).toEqual([
      "A",
      "B",
    ]);
    expect(defaultDoer(task({ assignees: ["K"] }), "P")).toBe("K");
    expect(responsible(task({ assignment: "open" }), "anyone")).toBe(true);
  });

  it("lets a child tick off only their own task, on their turn", () => {
    const rotating = task({ assignees: ["A", "B"], assignment: "rotating", current_assignee: "B" });
    expect(mayCheckOff(rotating, "B", false)).toBe(true);
    expect(mayCheckOff(rotating, "A", false)).toBe(false); // not their turn
    expect(mayCheckOff(task({ assignees: ["K"] }), "P", false)).toBe(false); // a sibling's
    expect(mayCheckOff(task({ assignees: ["K"] }), "K", false)).toBe(true);
    expect(mayCheckOff(task({ assignment: "open" }), "P", false)).toBe(true);
    // "whoever is first" among the names, not anyone
    const firstOf = task({ assignees: ["A", "B"], assignment: "open" });
    expect(mayCheckOff(firstOf, "B", false)).toBe(true);
    expect(mayCheckOff(firstOf, "C", false)).toBe(false);
    expect(candidates(firstOf, [member("A"), member("B"), member("C")]).map((m) => m.id)).toEqual(["A", "B"]);
    expect(mayCheckOff(task({ assignees: ["K"] }), null, false)).toBe(false);
    // adults tick off for anyone
    expect(mayCheckOff(rotating, "A", true)).toBe(true);
    expect(mayCheckOff(task({ assignees: ["K"] }), null, true)).toBe(true);
  });

  it("sorts into buckets", () => {
    expect(bucket(task({ due: "2026-12-13" }), "2026-12-14")).toBe("overdue");
    expect(bucket(task({ due: "2026-12-14" }), "2026-12-14")).toBe("today");
    expect(bucket(task({ due: "2026-12-15" }), "2026-12-14")).toBe("upcoming");
    expect(bucket(task({}), "2026-12-14")).toBe("someday");
    expect(bucket(task({ done: true }), "2026-12-14")).toBe("done");
  });
});

describe("repeat editor", () => {
  it("builds rules", () => {
    expect(buildRepeat("", 1, [], null)).toBe("");
    expect(buildRepeat("WEEKLY", 2, ["MO", "TH"], "2026-12-14")).toBe(
      "FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,TH",
    );
    expect(buildRepeat("MONTHLY", 1, [], "2026-12-15")).toBe("FREQ=MONTHLY;BYMONTHDAY=15");
    expect(buildRepeat("MONTHLY", 1, [], "2027-02-28")).toBe("FREQ=MONTHLY;BYMONTHDAY=28");
    expect(buildRepeat("MONTHLY", 1, [], "2026-12-31")).toBe("FREQ=MONTHLY;BYMONTHDAY=-1");
  });
});

describe("offline check-off", () => {
  it("predicts the next date and turn until the server answers", async () => {
    const replica = new Replica();
    await replica.load();
    const today = localToday();
    const id = replica.create("tasks", {
      title: "Dishes",
      assignees: ["A", "B"],
      assignment: "rotating",
      current_assignee: "A",
      due: today,
      repeat: "FREQ=DAILY",
    });
    replica.create("completions", { task_id: id, member_id: "A", due: today });
    const predicted = replica.get("tasks", id)!;
    expect(predicted.due! > today).toBe(true);
    expect(predicted.current_assignee).toBe("B");

    const once = replica.create("tasks", { title: "Call grandma" });
    replica.create("completions", { task_id: once, member_id: "A" });
    expect(replica.get("tasks", once)!.done).toBe(true);
  });

  it("deleting a task removes its history", async () => {
    const replica = new Replica();
    await replica.load();
    const id = replica.create("tasks", { title: "x" });
    replica.create("completions", { task_id: id, member_id: "A" });
    replica.delete("tasks", id);
    expect(replica.list("completions")).toEqual([]);
  });

  it("derives balances from the ledger", async () => {
    const replica = new Replica();
    await replica.load();
    await replica.applyResponse([], {
      results: [],
      full: true,
      cursor: 3,
      changes: [
        { collection: "points", record: { ...base, id: "1", member_id: "A", delta: 10, reason: "task", ref_id: null, note: null, by: null } },
        { collection: "points", record: { ...base, id: "2", member_id: "A", delta: -4, reason: "reward", ref_id: null, note: null, by: null } },
        { collection: "redemptions", record: { ...base, id: "3", member_id: "A", reward_id: "R", status: "requested", cost: 5, decided_by: null } },
      ],
    });
    expect(balance(replica, "A")).toBe(6);
    expect(reserved(replica, "A")).toBe(5);
  });
});
