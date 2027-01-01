/**
 * Push notifications: what the server sends, how it reads, what a tap does.
 *
 * The server sends small structured messages (see domain/notifications.py);
 * the phone words them in its own language. Used by the service worker and
 * by the app's settings, so nothing here touches the DOM.
 */

import type { Localize } from "../localize";
import { signedFetch } from "./gateway-transport";
import type { Identity } from "./identity";
import { kv } from "./idb";
import { responsible } from "./chores";
import type { ReplicaState, Tables } from "./replica";
import type { Op, Task } from "./types";
import { ulid } from "./ulid";

export const PUSH_TOPICS = ["reminders", "digest", "tasks", "approvals", "shopping"] as const;
export type PushTopic = (typeof PUSH_TOPICS)[number];
export type PushTopics = Record<PushTopic, boolean>;
export const ALL_TOPICS: PushTopics = {
  reminders: true,
  digest: true,
  tasks: true,
  approvals: true,
  shopping: true,
};

export type View = "today" | "calendar" | "tasks" | "shopping" | "more" | "hof";

export type PushMessage =
  | {
      k: "reminder";
      event: string;
      s: string;
      start: string;
      allDay: boolean;
      min: number;
      loc?: string;
      who?: string[];
    }
  | {
      k: "digest";
      day: string;
      events: { s: string; start: string }[];
      more: number;
      tasks: string[];
      moreTasks: number;
      overdue: number;
      birthdays: { name: string; age: number }[];
    }
  | { k: "task"; task: string; due: string | null; s: string; points: number }
  | { k: "tasks"; n: number; titles: string[] }
  | {
      k: "approval";
      c: "completions" | "redemptions";
      id: string;
      who: string;
      s: string;
      points: number;
    }
  // a parent's answer to a reward request, sent only to the child who asked
  | { k: "answer"; c: "redemptions"; id: string; s: string; ok: boolean; points: number }
  // new items on a shopping list, put there by somebody else
  | { k: "shopping"; list: string; name: string; items: string[]; more: number; who?: string }
  | { k: "message"; body: string; title?: string; view?: View }
  | { k: "test" };

export interface NotificationContent {
  title: string;
  body: string;
  tag?: string;
  actions: { action: string; title: string }[];
  view: View;
}

// ------------------------------------------------------------- the words

const isDate = (value: string) => /^\d{4}-\d{2}-\d{2}$/.test(value);

function dayKey(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(
    date.getDate(),
  ).padStart(2, "0")}`;
}

function dayLabel(day: string, now: Date, t: Localize, locale: string): string {
  const tomorrow = new Date(now);
  tomorrow.setDate(now.getDate() + 1);
  if (day === dayKey(now)) return t("push.today");
  if (day === dayKey(tomorrow)) return t("push.tomorrow");
  const [y, m, d] = day.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(locale, {
    weekday: "short",
    day: "numeric",
    month: "short",
  });
}

const clock = (date: Date, locale: string) =>
  date.toLocaleTimeString(locale, { hour: "numeric", minute: "2-digit" });

/** "Today 19:00", "Tomorrow", "Mon, 21 Dec 17:00" */
export function whenLabel(start: string, now: Date, t: Localize, locale: string): string {
  if (isDate(start)) return dayLabel(start, now, t, locale);
  const date = new Date(start);
  return `${dayLabel(dayKey(date), now, t, locale)} ${clock(date, locale)}`;
}

function untilLabel(start: string, now: Date, t: Localize): string | undefined {
  if (isDate(start)) return undefined;
  const minutes = Math.round((new Date(start).getTime() - now.getTime()) / 60_000);
  if (minutes <= 0 || minutes >= 24 * 60) return undefined;
  if (minutes < 90) return t("push.in_minutes", { n: String(minutes) });
  return t("push.in_hours", { n: String(Math.round(minutes / 60)) });
}

/** Turn a message into what the phone shows. */
export function notificationContent(
  message: PushMessage,
  t: Localize,
  now: Date = new Date(),
  locale: string = "en",
): NotificationContent {
  switch (message.k) {
    case "reminder": {
      const parts = [
        whenLabel(message.start, now, t, locale),
        untilLabel(message.start, now, t),
        message.loc,
        message.who?.join(", "),
      ].filter(Boolean);
      return {
        title: message.s,
        body: parts.join(" · "),
        tag: `r-${message.event}-${message.start}`,
        actions: [],
        view: "calendar",
      };
    }
    case "digest": {
      const lines = message.events.map((e) =>
        isDate(e.start) ? e.s : `${clock(new Date(e.start), locale)} ${e.s}`,
      );
      if (message.more) lines.push(t("push.more", { n: String(message.more) }));
      if (message.tasks.length) {
        const list = message.tasks.join(", ");
        const more = message.moreTasks ? ` ${t("push.more", { n: String(message.moreTasks) })}` : "";
        lines.push(t("push.todo", { list: list + more }));
      }
      if (message.overdue) lines.push(t("push.overdue", { n: String(message.overdue) }));
      for (const b of message.birthdays) {
        lines.push(t("push.birthday", { name: b.name, age: String(b.age) }));
      }
      return {
        title: `${t("push.your_day")} · ${dayLabel(message.day, now, t, locale)}`,
        body: lines.join("\n"),
        tag: "digest",
        actions: [],
        view: "today",
      };
    }
    case "task":
      return {
        title: t("push.still_open"),
        body: message.points ? `${message.s} · ★ ${message.points}` : message.s,
        tag: `t-${message.task}`,
        actions: [{ action: "done", title: t("push.done") }],
        view: "tasks",
      };
    case "tasks":
      return {
        title: t("push.still_open_n", { n: String(message.n) }),
        body: message.titles.join(", "),
        tag: "tasks",
        actions: [],
        view: "tasks",
      };
    case "approval":
      return message.c === "completions"
        ? {
            title: t("push.did", { who: message.who, title: message.s }),
            body: t("push.approve_points", { n: String(message.points) }),
            tag: `a-${message.id}`,
            // No button: approving from the lock screen would need no unlock
            // (a child with a parent's phone), and the message could name any
            // record. Tapping opens the app, where the parent sees what it is.
            actions: [],
            view: "tasks",
          }
        : {
            title: t("push.asks_for", { who: message.who, title: message.s }),
            body: `★ ${message.points}`,
            tag: `a-${message.id}`,
            actions: [],
            view: "more",
          };
    case "answer":
      return {
        title: t(message.ok ? "push.granted" : "push.declined", { title: message.s }),
        body: message.ok ? `★ ${message.points}` : t("push.points_kept"),
        tag: `a-${message.id}`,
        actions: [],
        view: "more",
      };
    case "shopping": {
      const more = message.more ? ` ${t("push.more", { n: String(message.more) })}` : "";
      const items = message.items.join(", ") + more;
      return {
        title: `🛒 ${message.name}`,
        body: message.who ? `${message.who}: ${items}` : items,
        actions: [],
        view: "shopping",
      };
    }
    case "message":
      return {
        title: message.title || "Hubbub",
        body: message.body,
        actions: [],
        view: message.view ?? "today",
      };
    default:
      return { title: "Hubbub", body: t("push.test"), tag: "test", actions: [], view: "today" };
  }
}

/**
 * The operation behind a notification button, sent as this phone's member:
 * only "done" on a chore that this phone's own copy of the data shows open
 * for the member on that date. The push message alone is not trusted. On a
 * child's device the member is the child, so the server decides as for the
 * child: a chore that needs approval waits for a parent.
 */
export function actionOp(
  message: PushMessage,
  action: string,
  memberId: string,
  tables: Partial<Tables> | null | undefined,
): Op | null {
  if (action !== "done" || message.k !== "task") return null;
  const task = tables?.tasks?.[message.task] as Task | undefined;
  if (!task || task.deleted || task.done || task.due !== message.due) return null;
  if (!responsible(task, memberId)) return null;
  return {
    id: ulid(),
    type: "put",
    collection: "completions",
    record_id: ulid(),
    fields: { task_id: task.id, member_id: memberId, due: task.due },
  };
}

/** Send one operation without pulling changes; true if done (or done by someone else). */
export async function runAction(identity: Identity, op: Op): Promise<boolean> {
  const response = await signedFetch(identity, "POST", "/sync", { ops: [op], pull: false });
  const body = (await response.json()) as { results: { status: string; error?: string }[] };
  const [result] = body.results;
  return (
    result.status === "applied" ||
    result.status === "duplicate" ||
    result.error === "already_done"
  );
}

// ------------------------------------------------------ the subscription

export interface PushPrefs {
  enabled: boolean;
  topics: PushTopics;
  publicKey?: string; // the server's, for re-subscribing in the service worker
}

export interface ServerPushState {
  public_key: string;
  endpoint: string | null;
  topics: Partial<PushTopics> | null;
}

const PREFS = "push";
export async function loadPushPrefs(): Promise<PushPrefs> {
  const saved = await kv.get<PushPrefs>(PREFS);
  // a topic that is newer than the saved choice is on
  return saved
    ? { ...saved, topics: { ...ALL_TOPICS, ...saved.topics } }
    : { enabled: false, topics: { ...ALL_TOPICS } };
}
export const savePushPrefs = (prefs: PushPrefs) => kv.set(PREFS, prefs);

export async function serverPushState(identity: Identity): Promise<ServerPushState> {
  return (await signedFetch(identity, "GET", "/push/subscribe")).json() as Promise<ServerPushState>;
}

/** Whether the server at home sends news of the shopping list (an older one does not). */
export async function shoppingPushOffered(): Promise<boolean> {
  const replica = await kv.get<ReplicaState>("replica");
  return replica?.capabilities?.includes("push_shopping") ?? false;
}

/** The topics as the server at home takes them: an older one refuses a topic it does not know. */
export async function topicsForServer(topics: PushTopics): Promise<Partial<PushTopics>> {
  if (await shoppingPushOffered()) return topics;
  const { shopping: _, ...known } = topics;
  return known;
}

export async function sendSubscription(
  identity: Identity,
  subscription: PushSubscriptionJSON | null,
  topics: PushTopics,
): Promise<ServerPushState> {
  const response = await signedFetch(identity, "POST", "/push/subscribe", {
    subscription,
    topics: await topicsForServer(topics),
  });
  return response.json() as Promise<ServerPushState>;
}

export function fromB64url(text: string): Uint8Array<ArrayBuffer> {
  const binary = atob(text.replace(/-/g, "+").replace(/_/g, "/"));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

/** Drop this browser's push subscription, if any. */
export async function unsubscribePush(): Promise<void> {
  if (!("serviceWorker" in navigator)) return;
  const registration = await navigator.serviceWorker.getRegistration();
  await (await registration?.pushManager.getSubscription())?.unsubscribe();
}

/** Subscribe (or reuse the subscription) and tell the server. */
export async function subscribe(
  registration: ServiceWorkerRegistration,
  identity: Identity,
  topics: PushTopics,
): Promise<void> {
  const server = await serverPushState(identity);
  let subscription = await registration.pushManager.getSubscription();
  const key = fromB64url(server.public_key);
  if (subscription && !sameKey(subscription.options.applicationServerKey, key)) {
    await subscription.unsubscribe();
    subscription = null;
  }
  subscription ??= await registration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: key,
  });
  await sendSubscription(identity, subscription.toJSON(), topics);
  await savePushPrefs({ enabled: true, topics, publicKey: server.public_key });
}

function sameKey(a: ArrayBuffer | null | undefined, b: Uint8Array): boolean {
  if (!a) return false;
  const left = new Uint8Array(a);
  return left.length === b.length && left.every((value, i) => value === b[i]);
}
