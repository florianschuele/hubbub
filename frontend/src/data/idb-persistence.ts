import { kv } from "./idb";
import type { Persistence, ReplicaState } from "./replica";

const KEY = "replica";

/** Keeps the phone's replica and outbox across app starts. */
export const idbPersistence = (): Persistence => ({
  load: async () => (await kv.get<ReplicaState>(KEY)) ?? null,
  save: async (state) => {
    await kv.set(KEY, state);
  },
});
