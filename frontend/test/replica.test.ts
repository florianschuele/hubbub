import { describe, expect, it, vi } from "vitest";

import { memoryPersistence, Replica } from "../src/data/replica";
import { SyncEngine } from "../src/data/sync-engine";
import { FakeServer } from "./fake-server";

const flush = () => new Promise((resolve) => setTimeout(resolve, 60));

async function client(server: FakeServer, persistence = memoryPersistence()) {
  const replica = new Replica(persistence);
  await replica.load();
  const engine = new SyncEngine(replica, server.transport());
  await engine.start();
  return { replica, engine };
}

describe("Replica", () => {
  it("shows local edits before they are synced", () => {
    const replica = new Replica();
    const listId = replica.create("shopping_lists", { name: "Food" });
    replica.create("shopping_items", { list_id: listId, name: "Milk" });
    expect(replica.list("shopping_items").map((i) => i.name)).toEqual(["Milk"]);
    expect(replica.pending).toBe(2);
  });

  it("cascades list deletion to items locally", () => {
    const replica = new Replica();
    const listId = replica.create("shopping_lists", { name: "Food" });
    replica.create("shopping_items", { list_id: listId, name: "Milk" });
    replica.delete("shopping_lists", listId);
    expect(replica.list("shopping_items")).toEqual([]);
  });

  it("survives a restart with pending operations", async () => {
    const persistence = memoryPersistence();
    const first = new Replica(persistence);
    first.create("shopping_lists", { name: "Food" });
    await flush();
    const second = new Replica(persistence);
    await second.load();
    expect(second.pending).toBe(1);
    expect(second.list("shopping_lists")[0].name).toBe("Food");
  });
});

describe("SyncEngine", () => {
  it("syncs two clients live", async () => {
    const server = new FakeServer();
    const a = await client(server);
    const b = await client(server);
    const listId = a.replica.create("shopping_lists", { name: "Food" });
    await flush();
    expect(b.replica.get("shopping_lists", listId)?.name).toBe("Food");
    b.replica.put("shopping_lists", listId, { name: "Groceries" });
    await flush();
    expect(a.replica.get("shopping_lists", listId)?.name).toBe("Groceries");
    expect(a.replica.pending + b.replica.pending).toBe(0);
    a.engine.stop();
    b.engine.stop();
  });

  it("keeps working offline and catches up", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const server = new FakeServer();
    const phone = await client(server);
    server.online = false;
    const listId = phone.replica.create("shopping_lists", { name: "Food" });
    phone.replica.create("shopping_items", { list_id: listId, name: "Milk" });
    await vi.advanceTimersByTimeAsync(100);
    expect(phone.engine.status).toBe("offline");
    expect(phone.replica.list("shopping_items")).toHaveLength(1);
    server.online = true;
    await vi.advanceTimersByTimeAsync(5_000);
    expect(phone.engine.status).toBe("idle");
    expect(phone.replica.pending).toBe(0);
    expect([...server.records.values()]).toHaveLength(2);
    phone.engine.stop();
    vi.useRealTimers();
  });

  it("drops rejected operations and reports them", async () => {
    const server = new FakeServer();
    const { replica, engine } = await client(server);
    const rejected = vi.fn();
    replica.addEventListener("rejected", rejected);
    const id = "01JZZZZZZZZZZZZZZZZZZZZZZZ";
    server.reject.add(id);
    replica.put("shopping_lists", id, { name: "Bad" });
    await flush();
    expect(rejected).toHaveBeenCalledOnce();
    expect(replica.get("shopping_lists", id)).toBeUndefined();
    expect(replica.pending).toBe(0);
    engine.stop();
  });

  it("a remote delete wins over a pending local edit", async () => {
    const server = new FakeServer();
    const a = await client(server);
    const b = await client(server);
    const listId = a.replica.create("shopping_lists", { name: "Food" });
    await flush();
    server.online = false;
    b.replica.put("shopping_lists", listId, { name: "Edited offline" });
    server.online = true;
    a.replica.delete("shopping_lists", listId);
    await flush();
    await b.engine.syncNow();
    expect(b.replica.get("shopping_lists", listId)).toBeUndefined();
    expect(a.replica.get("shopping_lists", listId)).toBeUndefined();
    a.engine.stop();
    b.engine.stop();
  });
});

describe("SyncEngine on a screen that stays open", () => {
  it("catches up by heartbeat when nudges are lost", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const server = new FakeServer();
    const wall = new Replica();
    const transport = server.transport();
    transport.subscribe = async () => () => undefined; // a subscription that never nudges
    const engine = new SyncEngine(wall, transport, 60_000);
    await engine.start();
    server.apply([{ id: "op1", type: "put", collection: "shopping_lists", record_id: "L1", fields: { name: "Food" } }]);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(wall.get("shopping_lists", "L1")).toBeUndefined();
    await vi.advanceTimersByTimeAsync(31_000);
    expect(wall.get("shopping_lists", "L1")?.name).toBe("Food");
    engine.stop();
    const calls = transport.calls;
    await vi.advanceTimersByTimeAsync(300_000);
    expect(transport.calls).toBe(calls); // stopped means stopped
    vi.useRealTimers();
  });

  it("resubscribes and syncs after a reconnect", async () => {
    const server = new FakeServer();
    const wall = new Replica();
    const transport = server.transport();
    let reconnect = () => {};
    let failSubscribe = true;
    const subscribe = transport.subscribe.bind(transport);
    transport.subscribe = async (onNudge) => {
      if (failSubscribe) throw new Error("not loaded yet");
      return subscribe(onNudge);
    };
    transport.onReconnect = (callback) => {
      reconnect = callback;
      return () => undefined;
    };
    const engine = new SyncEngine(wall, transport, 0);
    await engine.start();
    failSubscribe = false;
    server.apply([{ id: "op1", type: "put", collection: "shopping_lists", record_id: "L1", fields: { name: "Food" } }]);
    reconnect();
    await flush();
    expect(wall.get("shopping_lists", "L1")?.name).toBe("Food");
    // the new subscription delivers nudges again
    server.apply([{ id: "op2", type: "put", collection: "shopping_lists", record_id: "L2", fields: { name: "DIY" } }]);
    server.listeners.forEach((l) => l(server.seq));
    await flush();
    expect(wall.get("shopping_lists", "L2")?.name).toBe("DIY");
    engine.stop();
  });
});
