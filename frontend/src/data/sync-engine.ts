/**
 * Keeps a replica in sync with a transport: syncs after local edits, after
 * server nudges, after reconnects, and retries with backoff while offline.
 * A slow heartbeat sync is the safety net for screens that stay open for
 * weeks: if a nudge or a resubscription is ever lost, they still catch up.
 */

import type { Replica } from "./replica";
import type { Transport } from "./types";

export type SyncStatus = "idle" | "syncing" | "offline";

const MIN_RETRY_MS = 1_000;
const MAX_RETRY_MS = 60_000;
const DEBOUNCE_MS = 30;
export const HEARTBEAT_MS = 5 * 60_000;

export class SyncEngine extends EventTarget {
  status: SyncStatus = "idle";
  lastError: unknown = null;

  private running = false;
  private again = false;
  private retryMs = MIN_RETRY_MS;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private heartbeat: ReturnType<typeof setInterval> | undefined;
  private unsubscribe: (() => void) | undefined;
  private stopReconnect: (() => void) | undefined;
  private stopped = false;
  private readonly onLocalChange = () => this.schedule(DEBOUNCE_MS);
  private readonly onOnline = () => this.schedule(0);
  private readonly onVisible = () => {
    if (globalThis.document?.visibilityState === "visible") this.schedule(0);
  };

  constructor(
    readonly replica: Replica,
    private readonly transport: Transport,
    private readonly heartbeatMs = HEARTBEAT_MS,
  ) {
    super();
  }

  async start(): Promise<void> {
    this.stopped = false;
    this.replica.addEventListener("local-change", this.onLocalChange);
    globalThis.addEventListener?.("online", this.onOnline);
    globalThis.document?.addEventListener("visibilitychange", this.onVisible);
    this.stopReconnect = this.transport.onReconnect?.(() => void this.reconnected());
    if (this.heartbeatMs > 0) {
      this.heartbeat = setInterval(() => {
        if (!this.unsubscribe) void this.resubscribe();
        void this.syncNow();
      }, this.heartbeatMs);
    }
    await this.resubscribe();
    await this.syncNow();
  }

  stop(): void {
    this.stopped = true;
    this.replica.removeEventListener("local-change", this.onLocalChange);
    globalThis.removeEventListener?.("online", this.onOnline);
    globalThis.document?.removeEventListener("visibilitychange", this.onVisible);
    clearTimeout(this.timer);
    clearInterval(this.heartbeat);
    this.stopReconnect?.();
    this.unsubscribe?.();
    this.unsubscribe = undefined;
  }

  private async resubscribe(): Promise<void> {
    try {
      const unsubscribe = await this.transport.subscribe((cursor) => {
        if (cursor !== this.replica.cursor) this.schedule(0);
      });
      if (this.stopped) unsubscribe();
      else this.unsubscribe = unsubscribe;
    } catch (err) {
      this.lastError = err;
    }
  }

  private async reconnected(): Promise<void> {
    // HA resubscribes by itself; a subscription that failed before is retried
    if (!this.unsubscribe) await this.resubscribe();
    this.retryMs = MIN_RETRY_MS;
    await this.syncNow();
  }

  /** Run one round trip now, or right after the current one. */
  async syncNow(): Promise<void> {
    if (this.running) {
      this.again = true;
      return;
    }
    this.running = true;
    this.setStatus("syncing");
    try {
      do {
        this.again = false;
        const ops = this.replica.takeOutbox();
        const response = await this.transport.sync(this.replica.cursor, ops);
        await this.replica.applyResponse(ops, response);
        if (this.replica.pending > 0) this.again = true;
      } while (this.again);
      this.retryMs = MIN_RETRY_MS;
      this.lastError = null;
      this.setStatus("idle");
    } catch (err) {
      this.lastError = err;
      this.setStatus("offline");
      this.schedule(this.retryMs);
      this.retryMs = Math.min(this.retryMs * 2, MAX_RETRY_MS);
    } finally {
      this.running = false;
    }
  }

  private schedule(delay: number): void {
    if (this.stopped) return;
    clearTimeout(this.timer);
    this.timer = setTimeout(() => void this.syncNow(), delay);
  }

  private setStatus(status: SyncStatus): void {
    if (this.status === status) return;
    this.status = status;
    this.dispatchEvent(new Event("status"));
  }
}
