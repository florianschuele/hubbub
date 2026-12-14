/** Transport over Home Assistant's WebSocket (HA panel and wall tablet). */

import type { Op, SyncResponse, Transport } from "./types";

/** The part of home-assistant-js-websocket's Connection we use. */
export interface HaConnection {
  sendMessagePromise<T>(message: Record<string, unknown>): Promise<T>;
  subscribeMessage<T>(
    callback: (message: T) => void,
    message: Record<string, unknown>,
  ): Promise<() => Promise<void>>;
}

export interface HubbubInfo {
  household_name: string;
  api_version: number;
  capabilities: string[];
  is_admin: boolean;
  member_id: string | null;
  user_id: string;
}

export interface HaUser {
  id: string;
  name: string;
  is_admin: boolean;
}

export class HaTransport implements Transport {
  constructor(private readonly connection: HaConnection) {}

  sync(cursor: number | null, ops: Op[]): Promise<SyncResponse> {
    return this.connection.sendMessagePromise<SyncResponse>({ type: "hubbub/sync", cursor, ops });
  }

  async subscribe(onNudge: (cursor: number) => void): Promise<() => void> {
    const unsubscribe = await this.connection.subscribeMessage<{ cursor: number }>(
      (event) => onNudge(event.cursor),
      { type: "hubbub/subscribe" },
    );
    return () => void unsubscribe().catch(() => undefined);
  }

  info(): Promise<HubbubInfo> {
    return this.connection.sendMessagePromise<HubbubInfo>({ type: "hubbub/info" });
  }

  users(): Promise<HaUser[]> {
    return this.connection.sendMessagePromise<HaUser[]>({ type: "hubbub/users" });
  }
}
