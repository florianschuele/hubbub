/**
 * Local replica of the household with an outbox of pending operations.
 *
 * The UI always renders from the replica. Local edits become operations in
 * the outbox and show up immediately (optimistically). A sync round trip sends
 * the outbox, applies whatever the server returns, and replays the operations
 * that are still pending on top. The server stays authoritative.
 */

import { localToday, nextDue, parseRule } from "./recurrence";
import type {
  AnyRecord,
  CollectionName,
  Fields,
  Op,
  RecordTypes,
  SyncResponse,
  Task,
} from "./types";
import { ulid } from "./ulid";

const encoder = new TextEncoder();

export const COLLECTIONS: CollectionName[] = [
  "members",
  "shopping_lists",
  "shopping_items",
  "tasks",
  "completions",
  "points",
  "rewards",
  "redemptions",
  "events",
  "external_calendars",
  "external_events",
  "weather",
  "meals",
  "notes",
  "hof_seasons",
  "hof_crops",
  "hof_jobs",
  "hof_log",
  "hof_plots",
  "hof_areas",
  "hof_plantings",
  "hof_groups",
  "hof_moves",
];

type Table = Record<string, AnyRecord>;
export type Tables = Record<CollectionName, Table>;

export interface ReplicaState {
  cursor: number | null;
  base: Tables;
  outbox: Op[];
  /** the features the server offers, from its last sync response */
  capabilities?: string[] | null;
}

/** Where a replica keeps its state between app starts. */
export interface Persistence {
  load(): Promise<ReplicaState | null>;
  save(state: ReplicaState): Promise<void>;
}

export const memoryPersistence = (): Persistence => {
  let saved: ReplicaState | null = null;
  return {
    load: async () => (saved ? structuredClone(saved) : null),
    save: async (state) => {
      saved = structuredClone(state);
    },
  };
};

const emptyTables = (): Tables =>
  Object.fromEntries(COLLECTIONS.map((name) => [name, {}])) as Tables;

/** Fields of a cascade delete: deleting a list also deletes its items. */
const CASCADE: Partial<Record<CollectionName, [CollectionName, string][]>> = {
  shopping_lists: [["shopping_items", "list_id"]],
  tasks: [["completions", "task_id"]],
  events: [["events", "recurrence_of"]],
  external_calendars: [["external_events", "calendar_id"]],
  hof_seasons: [
    ["hof_crops", "season_id"],
    ["hof_jobs", "season_id"],
    ["hof_log", "season_id"],
    ["hof_plantings", "season_id"],
  ],
  hof_crops: [
    ["hof_jobs", "crop_id"],
    ["hof_log", "crop_id"],
    ["hof_plantings", "crop_id"],
  ],
  hof_jobs: [["hof_log", "job_id"]],
  hof_plots: [["hof_areas", "plot_id"]],
  hof_areas: [
    ["hof_areas", "parent_id"],
    ["hof_plantings", "area_id"],
  ],
  hof_groups: [
    ["hof_moves", "group_id"],
    ["hof_jobs", "group_id"],
    ["hof_log", "group_id"],
  ],
};

export interface RejectedOp {
  op: Op;
  error: string;
}

const known = new Set<string>(COLLECTIONS);

export class Replica extends EventTarget {
  cursor: number | null = null;
  private capabilities: string[] | null = null;
  private base: Tables = emptyTables();
  private outbox: Op[] = [];
  private view: Tables = emptyTables();

  constructor(private readonly persistence: Persistence = memoryPersistence()) {
    super();
  }

  async load(): Promise<void> {
    const state = await this.persistence.load();
    if (state) {
      this.cursor = state.cursor;
      this.base = { ...emptyTables(), ...state.base };
      this.outbox = state.outbox;
      this.capabilities = state.capabilities ?? null;
    }
    this.rebuild();
  }

  // ------------------------------------------------------------- reading

  get<C extends CollectionName>(collection: C, id: string): RecordTypes[C] | undefined {
    const record = this.view[collection][id];
    return record && !record.deleted ? (record as RecordTypes[C]) : undefined;
  }

  /** Whether this device knows the record was deleted. */
  isDeleted(collection: CollectionName, id: string): boolean {
    return this.view[collection][id]?.deleted === true;
  }

  list<C extends CollectionName>(collection: C): RecordTypes[C][] {
    return Object.values(this.view[collection]).filter((r) => !r.deleted) as RecordTypes[C][];
  }

  /** Whether the server offers a feature ("meals", "pinboard", …); assumed until it says. */
  supports(feature: string): boolean {
    return this.capabilities === null || this.capabilities.includes(feature);
  }

  /**
   * Whether the server said it offers a module ("hof"). Unlike `supports`,
   * nothing is assumed: a module is off until a household switches it on.
   */
  offers(module: string): boolean {
    return this.capabilities?.includes(module) ?? false;
  }

  get pending(): number {
    return this.outbox.length;
  }

  // ------------------------------------------------------------- writing

  put<C extends CollectionName>(collection: C, recordId: string, fields: Fields): void {
    this.enqueue({ id: ulid(), type: "put", collection, record_id: recordId, fields });
  }

  /** Several puts at once (an import): one rebuild, one save. */
  putMany<C extends CollectionName>(collection: C, records: [string, Fields][]): void {
    if (!records.length) return;
    for (const [recordId, fields] of records) {
      this.outbox.push({ id: ulid(), type: "put", collection, record_id: recordId, fields });
    }
    this.rebuild();
    void this.persist();
    this.dispatchEvent(new Event("local-change"));
  }

  create<C extends CollectionName>(collection: C, fields: Fields): string {
    const id = ulid();
    this.put(collection, id, fields);
    return id;
  }

  delete(collection: CollectionName, recordId: string): void {
    this.enqueue({ id: ulid(), type: "delete", collection, record_id: recordId });
  }

  private enqueue(op: Op): void {
    this.outbox.push(op);
    this.rebuild();
    void this.persist();
    this.dispatchEvent(new Event("local-change"));
  }

  // ---------------------------------------------------------------- sync

  /**
   * Operations to send in the next round trip (a snapshot of the outbox): at
   * most `limit` and about `maxBytes` of JSON, so a big import still fits the
   * gateway's request limit (256 KB); the rest goes in the next round trip.
   */
  takeOutbox(limit = 500, maxBytes = 160 * 1024): Op[] {
    const ops: Op[] = [];
    let bytes = 0;
    for (const op of this.outbox) {
      if (ops.length >= limit) break;
      bytes += encoder.encode(JSON.stringify(op)).length + 1;
      if (ops.length && bytes > maxBytes) break;
      ops.push(op);
    }
    return ops;
  }

  /** Apply the server's answer to a round trip that sent `sent`. */
  async applyResponse(sent: Op[], response: SyncResponse): Promise<void> {
    const answered = new Map(response.results.map((r) => [r.id, r]));
    const rejected: RejectedOp[] = [];
    for (const op of sent) {
      const result = answered.get(op.id);
      if (result?.status === "rejected") rejected.push({ op, error: result.error ?? "rejected" });
    }
    this.outbox = this.outbox.filter((op) => !answered.has(op.id));

    if (response.full) this.base = emptyTables();
    for (const change of response.changes) {
      // a newer server may have collections this app does not know yet
      if (!known.has(change.collection)) continue;
      this.base[change.collection][change.record.id] = change.record;
    }
    if (Array.isArray(response.capabilities)) this.capabilities = response.capabilities;
    if (response.full) {
      // a full resync carries no tombstones; drop records the server no longer has
      for (const collection of COLLECTIONS) {
        for (const [id, record] of Object.entries(this.base[collection])) {
          if (record.deleted) delete this.base[collection][id];
        }
      }
    }
    this.cursor = response.cursor;
    this.rebuild();
    await this.persist();
    if (rejected.length) {
      this.dispatchEvent(new CustomEvent<RejectedOp[]>("rejected", { detail: rejected }));
    }
  }

  // ------------------------------------------------------------ internal

  private async persist(): Promise<void> {
    await this.persistence.save({
      cursor: this.cursor,
      base: this.base,
      outbox: this.outbox,
      capabilities: this.capabilities,
    });
  }

  /** view = base + pending operations, applied with the server's rules. */
  private rebuild(): void {
    const view = emptyTables();
    for (const collection of COLLECTIONS) view[collection] = { ...this.base[collection] };
    for (const op of this.outbox) applyOp(view, op);
    this.view = view;
    this.dispatchEvent(new Event("change"));
  }
}

function applyOp(tables: Tables, op: Op): void {
  const table = tables[op.collection];
  const existing = table[op.record_id];
  if (existing?.deleted) return; // deletions win
  if (op.type === "delete") {
    if (!existing) return;
    for (const [child, key] of CASCADE[op.collection] ?? []) {
      for (const record of Object.values(tables[child])) {
        if (!record.deleted && (record as unknown as Fields)[key] === op.record_id) {
          applyOp(tables, { ...op, collection: child, record_id: record.id });
        }
      }
    }
    table[op.record_id] = { ...existing, deleted: true };
    return;
  }
  if (!existing && op.collection === "completions") predictCompletion(tables, op.fields);
  table[op.record_id] = {
    ...(existing ?? {
      id: op.record_id,
      seq: 0,
      created_at: new Date().toISOString(),
      updated_at: "",
      deleted: false,
    }),
    ...op.fields,
  } as AnyRecord;
}

/**
 * What the server will do when a chore is checked off: a one-off task is
 * done, a recurring one moves to its next date and, if rotating, to the next
 * person. Points are left to the server. The prediction lives only in the
 * view and is replaced by the server's records on the next sync.
 */
function predictCompletion(tables: Tables, fields: Fields): void {
  const task = tables.tasks[fields.task_id as string] as Task | undefined;
  if (!task || task.deleted) return;
  const update: Partial<Task> = {};
  const rule = task.repeat ? parseRule(task.repeat) : null;
  if (!rule || !task.due) {
    update.done = true;
  } else {
    update.due = nextDue(rule, task.due, localToday());
    const assignees = task.assignees ?? [];
    if (task.assignment === "rotating" && assignees.length) {
      const index = assignees.indexOf(task.current_assignee ?? "");
      update.current_assignee = assignees[(index + 1) % assignees.length];
    }
  }
  tables.tasks[task.id] = { ...task, ...update };
}
