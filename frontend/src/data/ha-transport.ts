/** Transport over Home Assistant's WebSocket (HA panel and wall tablet). */

import type { CreatedFeed, Feed, FeedScope } from "./feeds";
import type { HomeApi, HomeThing } from "./home";
import type { IcsDrafts } from "./ics-import";
import type { Added } from "./shopping";
import type { Op, OpResult, PointsEntry, SyncResponse, Transport } from "./types";

/** The part of home-assistant-js-websocket's Connection we use. */
export interface HaConnection {
  sendMessagePromise<T>(message: Record<string, unknown>): Promise<T>;
  subscribeMessage<T>(
    callback: (message: T) => void,
    message: Record<string, unknown>,
  ): Promise<() => Promise<void>>;
  addEventListener?(event: "ready" | "disconnected", callback: () => void): void;
  removeEventListener?(event: "ready" | "disconnected", callback: () => void): void;
}

export interface HubbubInfo {
  household_name: string;
  api_version: number;
  capabilities: string[];
  is_admin: boolean;
  is_adult: boolean;
  member_id: string | null;
  user_id: string;
}

export interface WallSession {
  token: string;
  member_id: string;
  is_adult: boolean;
}

/** An error from Home Assistant's WebSocket API. */
export interface HaError {
  code: string;
  message: string;
}

/** Acting as the member selected on the wall tablet (any HA user). */
export class HaWall {
  constructor(private readonly connection: HaConnection) {}

  unlock = (memberId: string, pin?: string) =>
    this.connection.sendMessagePromise<WallSession>({
      type: "hubbub/wall/unlock",
      member_id: memberId,
      ...(pin ? { pin } : {}),
    });
  act = (token: string, ops: Op[]) =>
    this.connection.sendMessagePromise<{ results: OpResult[] }>({
      type: "hubbub/wall/act",
      token,
      ops,
    });
  lock = (token: string) =>
    this.connection.sendMessagePromise<null>({ type: "hubbub/wall/lock", token });
  /** Puts something on a list for whoever tapped their face (no PIN: it is a name, not a right). */
  addItem = (memberId: string | undefined, listId: string, name: string) =>
    this.connection.sendMessagePromise<{ status: Added }>({
      type: "hubbub/wall/add_item",
      member_id: memberId ?? null,
      list_id: listId,
      name,
    });
}

/**
 * Lights and heating on the wall tablet: what an admin picked for the phones,
 * over Home Assistant's WebSocket, as the user logged in there.
 */
export class HaHome implements HomeApi {
  constructor(private readonly connection: HaConnection) {}

  /** The things now and whenever they change; returns the unsubscribe. */
  subscribe(onThings: (things: HomeThing[]) => void): Promise<() => Promise<void>> {
    return this.connection.subscribeMessage<{ things: HomeThing[] }>((m) => onThings(m.things), {
      type: "hubbub/home/subscribe",
    });
  }

  things = () =>
    new Promise<HomeThing[]>((resolve, reject) => {
      let stop: (() => Promise<void>) | undefined;
      let first: HomeThing[] | undefined;
      this.subscribe((things) => {
        first ??= things;
        resolve(things);
        void stop?.();
      }).then((unsubscribe) => {
        stop = unsubscribe;
        if (first) void unsubscribe();
      }, reject);
    });

  private act = (body: Record<string, unknown>) =>
    this.connection
      .sendMessagePromise<{ things: HomeThing[] }>({ type: "hubbub/home/act", ...body })
      .then((r) => r.things);

  switchTo = (id: string, on: boolean) => this.act({ entity_id: id, on });
  setTemperature = (id: string, temperature: number) => this.act({ entity_id: id, temperature });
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

  onReconnect(callback: () => void): () => void {
    const listener = () => callback();
    this.connection.addEventListener?.("ready", listener);
    return () => this.connection.removeEventListener?.("ready", listener);
  }

  info(): Promise<HubbubInfo> {
    return this.connection.sendMessagePromise<HubbubInfo>({ type: "hubbub/info" });
  }

  users(): Promise<HaUser[]> {
    return this.connection.sendMessagePromise<HaUser[]>({ type: "hubbub/users" });
  }

  readIcs(text: string): Promise<IcsDrafts> {
    return this.connection.sendMessagePromise<IcsDrafts>({ type: "hubbub/calendar/read_ics", text });
  }
}

// ------------------------------------------------------------ administration

export interface GatewaySettings {
  enabled: boolean;
  public_url: string | null;
  allow_central_app: boolean;
  serve_local_app: boolean;
}

export interface DeviceInfo {
  id: string;
  member_id: string;
  name: string;
  status: "pending" | "active" | "revoked";
  created_at: string;
  app_origin: string | null;
  check: string | null;
  last_seen: string | null;
  last_ip: string | null;
  confirmed_at: string | null;
  push: {
    service: string;
    topics: Record<string, boolean>;
    since: string | null;
    last_ok: string | null;
    failures: number;
    last_error: string | null;
  } | null;
}

export interface NotificationTimes {
  digest_time: string | null;
  tasks_time: string | null;
}

export interface GatewaySnapshot {
  settings: GatewaySettings;
  app_url: string | null;
  central_app_origin: string;
  devices: DeviceInfo[];
  pairing: {
    member_id: string;
    code: string | null; // null once used up
    expires_at: string;
    attempts_left: number;
    link: string | null;
  } | null;
  selfcheck: { checked_at: string; status: "ok" | "exposed" | "unreachable"; findings: string[] } | null;
}

export interface AuditEntry {
  id: string;
  at: string;
  kind: string;
  device_id: string | null;
  source_ip: string | null;
  detail: string | null;
}

/** A country or one of its regions, as offered for school and public holidays. */
export interface HolidayRegion {
  code: string;
  name: string;
}

/** A light, switch or thermostat an admin could pick for the phones. */
export interface HomeCandidate {
  entity_id: string;
  name: string;
  area: string | null;
  domain: string;
}

/** What an admin picked for phones, the wall and displays, and what could be. */
export interface HomeChoice {
  entity_ids: string[];
  /** thermostats acting as one row; the first one is the row */
  groups: string[][];
  /** switches shown with the heating */
  heating: string[];
  /** rows' own names */
  names: Record<string, string>;
  candidates: HomeCandidate[];
}

/** Shopping lists that take their items from another to-do list (a voice assistant's). */
export interface ShoppingSources {
  /** shopping list id -> to-do entity */
  sources: Record<string, string>;
  /** shopping list id -> why it gets nothing at the moment */
  problems: Record<string, "unavailable" | "unsupported" | "failed" | "rejected">;
  candidates: { entity_id: string; name: string }[];
}

export class HaAdmin {
  constructor(private readonly connection: HaConnection) {}

  private call<T>(type: string, data: Record<string, unknown> = {}): Promise<T> {
    return this.connection.sendMessagePromise<T>({ type, ...data });
  }

  get = () => this.call<GatewaySnapshot>("hubbub/gateway/get");
  update = (settings: Partial<GatewaySettings>) =>
    this.call<GatewaySnapshot>("hubbub/gateway/update", settings);
  selfcheck = () => this.call<GatewaySnapshot>("hubbub/gateway/selfcheck");
  openPairing = (memberId: string) =>
    this.call<GatewaySnapshot>("hubbub/pairing/open", { member_id: memberId });
  closePairing = () => this.call<GatewaySnapshot>("hubbub/pairing/close");
  device = (deviceId: string, action: "confirm" | "revoke" | "remove" | "rename", name?: string) =>
    this.call<GatewaySnapshot>("hubbub/device/update", { device_id: deviceId, action, name });
  audit = () => this.call<AuditEntry[]>("hubbub/audit");
  /** Switch parts of Hubbub on and off for the household ("hof"). */
  setModules = (modules: string[]) =>
    this.call<{ modules: string[] }>("hubbub/modules/update", { modules });
  setPin = (memberId: string, pin: string | null) =>
    this.call<null>("hubbub/member/set_pin", { member_id: memberId, pin });
  /** Countries, or the regions of one; `country` is Home Assistant's own. */
  holidayRegions = (country?: string) =>
    this.call<{ regions: HolidayRegion[]; country: string | null }>(
      "hubbub/holidays/regions",
      country ? { country } : {},
    );
  feeds = () => this.call<{ feeds: Feed[] }>("hubbub/feeds/list");
  createFeed = (memberId: string, scope: FeedScope, name?: string) =>
    this.call<CreatedFeed & { feeds: Feed[] }>("hubbub/feeds/create", {
      member_id: memberId,
      scope,
      ...(name ? { name } : {}),
    });
  revokeFeed = (feedId: string) =>
    this.call<{ feeds: Feed[] }>("hubbub/feeds/revoke", { feed_id: feedId });
  /** Show a calendar from an .ics address (the address stays on the server). */
  subscribeCalendar = (data: {
    url: string;
    calendar_id?: string;
    name?: string;
    color?: string;
    member_id?: string | null;
  }) => this.call<{ calendar_id: string }>("hubbub/calendars/subscribe", data);
  selectWeather = (entityId: string | null) =>
    this.call<{ entity_id: string | null }>("hubbub/weather/select", { entity_id: entityId });
  /** What the phones show on their Home tab, and what could be picked. */
  homeGet = () => this.call<HomeChoice>("hubbub/home/get");
  /** Groups, switches with the heating and names stay as they are when not given. */
  homeSelect = (entityIds: string[], extras: Partial<Pick<HomeChoice, "groups" | "heating" | "names">> = {}) =>
    this.call<Omit<HomeChoice, "candidates">>("hubbub/home/select", {
      entity_ids: entityIds,
      ...Object.fromEntries(Object.entries(extras).filter(([, value]) => value !== undefined)),
    });
  shoppingSources = () => this.call<ShoppingSources>("hubbub/shopping/sources/get");
  selectShoppingSource = (listId: string, entityId: string | null) =>
    this.call<ShoppingSources>("hubbub/shopping/sources/select", {
      list_id: listId,
      entity_id: entityId,
    });
  notificationTimes = () => this.call<NotificationTimes>("hubbub/notifications/get");
  setNotificationTimes = (times: Partial<NotificationTimes>) =>
    this.call<NotificationTimes>("hubbub/notifications/update", times);
  testPush = (deviceId: string) =>
    this.call<{ sent: boolean; error: string | null }>("hubbub/notifications/test", {
      device_id: deviceId,
    });
  adjustPoints = (memberId: string, delta: number, note?: string) =>
    this.call<PointsEntry>("hubbub/points/adjust", { member_id: memberId, delta, note });

  subscribe(onChange: () => void): Promise<() => Promise<void>> {
    return this.connection.subscribeMessage(onChange, { type: "hubbub/gateway/subscribe" });
  }
}
