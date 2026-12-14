/**
 * One replica per page, shared by all Hubbub cards on it: a dashboard with
 * five cards still syncs once.
 */

import type { HaConnection, HubbubInfo } from "../data/ha-transport";
import { HaTransport } from "../data/ha-transport";
import { Replica } from "../data/replica";
import { SyncEngine } from "../data/sync-engine";

export interface Store {
  replica: Replica;
  engine: SyncEngine;
  info?: HubbubInfo;
  error?: string;
  ready: Promise<void>;
}

const stores = new WeakMap<HaConnection, Store>();

export function storeFor(connection: HaConnection): Store {
  let store = stores.get(connection);
  if (store) return store;
  const replica = new Replica();
  const transport = new HaTransport(connection);
  const engine = new SyncEngine(replica, transport);
  const created: Store = { replica, engine, ready: Promise.resolve() };
  created.ready = (async () => {
    try {
      created.info = await transport.info();
    } catch {
      created.error = "not_loaded";
      // Hubbub may still be starting: try again with the next update
      setTimeout(() => stores.delete(connection), 30_000);
      return;
    }
    await engine.start();
  })();
  stores.set(connection, created);
  store = created;
  return store;
}
