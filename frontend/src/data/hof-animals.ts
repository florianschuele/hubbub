/**
 * The Hof's animals: where each group is, and how long a run has rested.
 *
 * A group is the animals kept and moved together. Every move is kept
 * ("from 7 May on: Auslauf Nord"), so where a group is today, since when,
 * and how long an area has been empty are all worked out from the moves.
 */

import type { Replica } from "./replica";
import type { HofArea, HofGroup, HofMove } from "./types";

const DAY_MS = 86_400_000;
const days = (from: string, to: string) => Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / DAY_MS);

const byPosition = <T extends { position: number | null; created_at: string; id: string }>(a: T, b: T) =>
  (a.position ?? 0) - (b.position ?? 0) || a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id);

export function groupsOf(replica: Replica): HofGroup[] {
  return replica.list("hof_groups").sort(byPosition);
}

/** "4 Enten", "2 Völker", "Hund". */
export function headcount(group: HofGroup): string {
  if (typeof group.count !== "number") return group.name;
  return group.unit ? `${group.count} ${group.unit}` : group.count > 1 ? `${group.count} ${group.name}` : group.name;
}

export interface Stay {
  move: HofMove;
  /** the areas that still exist */
  areas: string[];
  from: string;
  /** the last day, or null while it lasts */
  to: string | null;
}

/** Where a group was and is, in order: each move ends the stay before it. */
export function staysOf(replica: Replica, groupId: string, today: string): Stay[] {
  const known = new Set(replica.list("hof_areas").map((a) => a.id));
  const moves = replica
    .list("hof_moves")
    .filter((m) => m.group_id === groupId && m.day <= today)
    .sort((a, b) => a.day.localeCompare(b.day) || a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id));
  return moves.map((move, index) => {
    const next = moves[index + 1];
    return {
      move,
      areas: (move.areas ?? []).filter((id) => known.has(id)),
      from: move.day,
      // moved again on the same day: the earlier stay had no day of its own
      to: next ? new Date(Date.parse(`${next.day}T00:00:00Z`) - DAY_MS).toISOString().slice(0, 10) : null,
    };
  });
}

/** Where a group is today, or undefined if it was never put anywhere. */
export function stayNow(replica: Replica, groupId: string, today: string): Stay | undefined {
  const stays = staysOf(replica, groupId, today);
  return stays[stays.length - 1];
}

/** The groups that are in an area today. */
export function occupants(replica: Replica, areaId: string, today: string): HofGroup[] {
  return groupsOf(replica).filter((group) => stayNow(replica, group.id, today)?.areas.includes(areaId));
}

/**
 * How many days an area has been empty: null while animals are in it, and
 * undefined if none ever were.
 */
export function restDays(replica: Replica, areaId: string, today: string): number | null | undefined {
  let last: string | undefined;
  for (const group of groupsOf(replica)) {
    for (const stay of staysOf(replica, group.id, today)) {
      if (!stay.areas.includes(areaId)) continue;
      if (stay.to === null) return null;
      if (stay.to >= stay.from && (!last || stay.to > last)) last = stay.to;
    }
  }
  return last ? Math.max(0, days(last, today) - 1) : undefined;
}

/** How long a group has been where it is. */
export function daysThere(stay: Stay, today: string): number {
  return Math.max(0, days(stay.from, today));
}

/** Whether it is time to move a group on: it has been there for its `rotate_days`. */
export function moveDue(replica: Replica, group: HofGroup, today: string): boolean {
  if (!group.rotate_days) return false;
  const stay = stayNow(replica, group.id, today);
  return !!stay && daysThere(stay, today) >= group.rotate_days;
}

/** Whether animals may enter an area today ("not among the beds before 25 June"). */
export function openToAnimals(area: HofArea, today: string): boolean {
  return !area.animals_from || today.slice(5) >= area.animals_from;
}

export interface Target {
  area: HofArea;
  /** animals may not enter yet */
  closed: boolean;
  /** other groups that are there */
  taken: HofGroup[];
  rest: number | null | undefined;
}

/** Where a group could be moved to: its areas but the ones it is in, each with its state. */
export function targetsOf(replica: Replica, group: HofGroup, today: string): Target[] {
  const areas = new Map(replica.list("hof_areas").map((a) => [a.id, a]));
  const here = new Set(stayNow(replica, group.id, today)?.areas ?? []);
  return (group.areas ?? [])
    .filter((id) => areas.has(id) && !here.has(id))
    .map((id) => {
      const area = areas.get(id)!;
      return {
        area,
        closed: !openToAnimals(area, today),
        taken: occupants(replica, id, today).filter((g) => g.id !== group.id),
        rest: restDays(replica, id, today),
      };
    });
}
