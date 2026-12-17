/**
 * Importing an .ics file once: Home Assistant reads the file (the same reader
 * as for subscribed calendars) and answers with drafts that already fit the
 * events' rules; the user picks; the picked drafts become ordinary events,
 * written through the replica like every other change.
 */

import type { Replica } from "./replica";
import type { Fields } from "./types";
import { ulid } from "./ulid";

export interface IcsDraft {
  /** stable per UID: the same file gives the same IDs */
  id: string;
  summary: string;
  description: string | null;
  location: string | null;
  start: string;
  end: string;
  tz: string | null;
  rrule: string | null;
  exdates: string[] | null;
  recurrence_of: string | null;
  recurrence_id: string | null;
  /** the file's rule is not one Hubbub can repeat: only the first date is kept */
  rule_dropped: boolean;
  /** the household has this event (live), had it (deleted), or never saw it (null) */
  known: "live" | "deleted" | null;
}

export interface IcsDrafts {
  events: IcsDraft[];
  /** events that could not be taken over */
  skipped: number;
}

/** Already in the calendar: imported before (and not deleted since). */
export const alreadyImported = (replica: Replica, draft: IcsDraft): boolean =>
  replica.get("events", draft.id) !== undefined ||
  (draft.known === "live" && !replica.isDeleted("events", draft.id));

/**
 * Write the chosen drafts as events; returns how many were written.
 *
 * New drafts keep their ID (stable per UID), so a later import of the same
 * file updates them instead of adding them twice. Events deleted since get a
 * fresh ID: writing a deleted ID again would be ignored. A changed occurrence
 * is written only with its series.
 */
export function importDrafts(
  replica: Replica,
  drafts: IcsDraft[],
  chosen: ReadonlySet<string>,
  participants: string[],
): number {
  const ids = new Map<string, string>();
  const records: [string, Fields][] = [];
  for (const draft of drafts) {
    if (!chosen.has(draft.id)) continue;
    let recurrenceOf: string | null = null;
    if (draft.recurrence_of) {
      recurrenceOf =
        ids.get(draft.recurrence_of) ??
        (replica.get("events", draft.recurrence_of)?.rrule ? draft.recurrence_of : null);
      if (recurrenceOf === null) continue;
    }
    const deleted = draft.known === "deleted" || replica.isDeleted("events", draft.id);
    const id = deleted && !replica.get("events", draft.id) ? ulid() : draft.id;
    ids.set(draft.id, id);
    const fields: Fields = {
      summary: draft.summary,
      description: draft.description,
      location: draft.location,
      start: draft.start,
      end: draft.end,
      tz: draft.tz,
      rrule: draft.rrule,
      exdates: draft.exdates,
      recurrence_of: recurrenceOf,
      recurrence_id: draft.recurrence_id,
    };
    if (participants.length) fields.participants = participants;
    records.push([id, fields]);
  }
  replica.putMany("events", records);
  return records.length;
}
