/** A tiny in-memory server with the same rules as the Python household. */

import type { AnyRecord, Change, CollectionName, Op, SyncResponse, Transport } from "../src/data/types";

export class FakeServer {
  seq = 0;
  records = new Map<string, { collection: CollectionName; record: AnyRecord }>();
  seen = new Set<string>();
  listeners = new Set<(cursor: number) => void>();
  online = true;
  reject = new Set<string>();

  apply(ops: Op[]) {
    const results = ops.map((op) => {
      if (this.seen.has(op.id)) return { id: op.id, status: "duplicate" as const };
      this.seen.add(op.id);
      if (this.reject.has(op.record_id))
        return { id: op.id, status: "rejected" as const, error: "invalid" };
      const key = `${op.collection}/${op.record_id}`;
      const existing = this.records.get(key);
      if (existing?.record.deleted) return { id: op.id, status: "ignored" as const };
      if (op.type === "delete") {
        if (!existing) return { id: op.id, status: "ignored" as const };
        existing.record = { ...existing.record, deleted: true, seq: ++this.seq };
      } else {
        const base = existing?.record ?? {
          id: op.record_id, created_at: "", updated_at: "", deleted: false, seq: 0,
        };
        this.records.set(key, {
          collection: op.collection,
          record: { ...base, ...op.fields, seq: ++this.seq } as AnyRecord,
        });
      }
      return { id: op.id, status: "applied" as const };
    });
    if (results.some((r) => r.status === "applied")) {
      for (const l of this.listeners) l(this.seq);
    }
    return results;
  }

  transport(): Transport & { calls: number } {
    const server = this;
    return {
      calls: 0,
      async sync(cursor, ops): Promise<SyncResponse> {
        this.calls++;
        if (!server.online) throw new Error("offline");
        const results = server.apply(ops);
        const full = cursor === null || cursor > server.seq;
        const changes: Change[] = [...server.records.values()]
          .filter(({ record }) => (full ? !record.deleted : record.seq > (cursor ?? 0)))
          .map(({ collection, record }) => ({ collection, record }));
        return { results, changes, full, cursor: server.seq };
      },
      async subscribe(onNudge) {
        server.listeners.add(onNudge);
        return () => server.listeners.delete(onNudge);
      },
    };
  }
}
