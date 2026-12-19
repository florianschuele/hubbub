/** Helpers for tasks, points and rewards, shared by the panel, the app and the wall. */

import type { Replica } from "./replica";
import { parseRule, WEEKDAYS } from "./recurrence";
import type { Completion, Member, Task } from "./types";
import type { Key, Localize } from "../localize";

/** Whether a task is on this member's plate (same rule as the server). */
export function responsible(task: Task, memberId: string): boolean {
  const assignees = task.assignees ?? [];
  if (task.assignment === "rotating" && assignees.length) return task.current_assignee === memberId;
  if (task.assignment === "open") return !assignees.length || assignees.includes(memberId);
  return assignees.includes(memberId);
}

/** Who gets the credit by default when a task is checked off. */
export function defaultDoer(task: Task, me: string | null): string | null {
  const assignees = task.assignees ?? [];
  if (task.assignment === "rotating" && task.current_assignee) return task.current_assignee;
  if (me && (!assignees.length || assignees.includes(me))) return me;
  if (assignees.length === 1) return assignees[0];
  return null;
}

/**
 * Whether this user may tick a task off. Adults may for anyone; everyone else
 * (a child's login or device) only for themselves, on their own task and turn,
 * as the server checks.
 */
export function mayCheckOff(task: Task, me: string | null, isAdult: boolean): boolean {
  return isAdult || (me !== null && defaultDoer(task, me) === me);
}

/** Members who may be credited for a task: its names, or anyone if it has none (as the server checks). */
export function candidates(task: Task, members: Member[]): Member[] {
  const assignees = task.assignees ?? [];
  if (!assignees.length) return members;
  return members.filter((m) => assignees.includes(m.id));
}

export type Bucket = "overdue" | "today" | "upcoming" | "someday" | "done";

export function bucket(task: Task, today: string): Bucket {
  if (task.done) return "done";
  if (!task.due) return "someday";
  if (task.due < today) return "overdue";
  if (task.due === today) return "today";
  return "upcoming";
}

export const byDue = (a: Task, b: Task) =>
  (a.due ?? "9999").localeCompare(b.due ?? "9999") ||
  (a.position ?? 0) - (b.position ?? 0) ||
  a.title.localeCompare(b.title);

export function balance(replica: Replica, memberId: string): number {
  return replica
    .list("points")
    .filter((p) => p.member_id === memberId)
    .reduce((sum, p) => sum + p.delta, 0);
}

export function reserved(replica: Replica, memberId: string): number {
  return replica
    .list("redemptions")
    .filter((r) => r.member_id === memberId && r.status === "requested")
    .reduce((sum, r) => sum + (r.cost ?? 0), 0);
}

export function pendingCompletions(replica: Replica): Completion[] {
  return replica.list("completions").filter((c) => c.status === "pending");
}

/** "Every week on Mon, Thu" and so on. */
export function describeRepeat(repeat: string | null, t: Localize): string {
  if (!repeat) return "";
  const rule = parseRule(repeat);
  if (!rule) return repeat;
  const freq = rule.freq.toLowerCase();
  const unit =
    rule.interval === 1
      ? t(`repeat.${freq}_1` as Key)
      : t(`repeat.${freq}` as Key, { n: String(rule.interval) });
  if (rule.weekdays.length) {
    return `${unit}: ${rule.weekdays.map((d) => t(`weekday.${WEEKDAYS[d]}` as Key)).join(", ")}`;
  }
  if (rule.monthday !== null) {
    return `${unit}: ${rule.monthday === -1 ? t("repeat.last_day") : `${rule.monthday}.`}`;
  }
  return unit;
}

export function memberName(replica: Replica, id: string | null): string {
  return (id && replica.get("members", id)?.name) || "?";
}

export function initials(name: string): string {
  return name
    .split(/\s+/)
    .map((p) => p[0] ?? "")
    .join("")
    .slice(0, 2)
    .toUpperCase();
}
