/**
 * Keeps a replica in sync with a transport: syncs after local edits, after
 * server nudges, and retries with backoff while offline.
 */

import type { Replica } from "./replica";
import type { Transport } from "./types";

export type SyncStatus = "idle" | "syncing" | "offline";

const MIN_RETRY_MS = 1_000;
const MAX_RETRY_MS = 60_000;
const DEBOUNCE_MS = 30;

export class SyncEngine extends EventTarget {
  status: SyncStatus = "idle";
  lastError: unknown = null;

  private running = false;
  private again = false;
  private retryMs = MIN_RETRY_MS;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private unsubscribe: (() => void) | undefined;
  private readonly onLocalChange = () => this.schedule(DEBOUNCE_MS);
  private readonly onOnline = () => this.schedule(0);

  constructor(
    readonly replica: Replica,
    private readonly transport: Transport,
  ) {
    super();
  }

  async start(): Promise<void> {
    this.replica.addEventListener("local-change", this.onLocalChange);
    globalThis.addEventListener?.("online", this.onOnline);
    try {
      this.unsubscribe = await this.transport.subscribe((cursor) => {
        if (cursor !== this.replica.cursor) this.schedule(0);
      });
    } catch (err) {
      this.lastError = err;
    }
    await this.syncNow();
  }

  stop(): void {
    this.replica.removeEventListener("local-change", this.onLocalChange);
    globalThis.removeEventListener?.("online", this.onOnline);
    clearTimeout(this.timer);
    this.unsubscribe?.();
    this.unsubscribe = undefined;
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
    clearTimeout(this.timer);
    this.timer = setTimeout(() => void this.syncNow(), delay);
  }

  private setStatus(status: SyncStatus): void {
    if (this.status === status) return;
    this.status = status;
    this.dispatchEvent(new Event("status"));
  }
}
