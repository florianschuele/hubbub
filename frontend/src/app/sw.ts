/// <reference lib="webworker" />
/**
 * Service worker: keeps the app shell available offline and shows push
 * notifications.
 *
 * A new version installs in the background and takes over on the next app
 * start, never in the middle of a session (DESIGN.md 6.3). API calls go to
 * the user's own gateway and are never cached.
 *
 * Built on its own as one classic script (vite.sw.config.ts): Firefox and
 * older Safari do not run module service workers.
 */

import { localizer } from "../localize";
import { kv } from "../data/idb";
import { loadIdentity } from "../data/identity";
import type { ReplicaState } from "../data/replica";
import {
  actionOp,
  loadPushPrefs,
  notificationContent,
  runAction,
  sendSubscription,
  fromB64url,
  type PushMessage,
  type View,
} from "../data/push";

declare const __BUILD_ID__: string;
const sw = self as unknown as ServiceWorkerGlobalScope;

const CACHE = `hubbub-app-${__BUILD_ID__}`;
const SHELL = ["./", "./manifest.webmanifest", "./app.css", "./icon.svg", "./icon-192.png"];

sw.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(CACHE);
      await cache.addAll(SHELL);
      // also cache the hashed bundles the shell refers to
      const html = await (await cache.match("./"))!.text();
      const assets = [...html.matchAll(/(?:src|href)="(\.\/assets\/[^"]+)"/g)].map((m) => m[1]);
      await cache.addAll(assets);
    })(),
  );
});

sw.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      for (const key of await caches.keys()) {
        if (key.startsWith("hubbub-app-") && key !== CACHE) await caches.delete(key);
      }
    })(),
  );
});

sw.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  const scope = new URL(sw.registration.scope);
  if (request.method !== "GET" || url.origin !== scope.origin) return;
  if (!url.pathname.startsWith(scope.pathname) || url.pathname.includes("/api/")) return;

  if (request.mode === "navigate") {
    // network first so a fresh deploy is picked up; the cached shell when
    // offline or when the server answers with an error (e.g. a proxy's 502)
    event.respondWith(
      (async () => {
        const shell = async () => {
          const cached = await caches.match("./", { ignoreSearch: true });
          if (!cached) throw new Error("no cached shell");
          return cached;
        };
        try {
          const response = await fetch(request);
          return response.ok ? response : await shell().catch(() => response);
        } catch {
          return shell();
        }
      })(),
    );
    return;
  }
  event.respondWith(
    (async () => (await caches.match(request)) ?? fetch(request))(),
  );
});

// --------------------------------------------------------- notifications

const ICON = "./icon-192.png";

sw.addEventListener("push", (event) => {
  event.waitUntil(
    (async () => {
      let message: PushMessage;
      try {
        message = event.data!.json() as PushMessage;
      } catch {
        message = { k: "test" };
      }
      const locale = navigator.language;
      const content = notificationContent(message, localizer(locale), new Date(), locale);
      // Every push must show a notification; browsers stop delivering otherwise.
      await sw.registration.showNotification(content.title, {
        body: content.body,
        tag: content.tag,
        icon: ICON,
        badge: ICON,
        data: { message, view: content.view },
        // not every browser knows actions (Safari does not)
        ...({ actions: content.actions } as object),
      });
    })(),
  );
});

sw.addEventListener("notificationclick", (event) => {
  const notification = event.notification;
  const { message, view } = (notification.data ?? {}) as { message?: PushMessage; view?: View };
  notification.close();
  event.waitUntil(
    (async () => {
      if (event.action && message) {
        const identity = await loadIdentity();
        const replica = await kv.get<ReplicaState>("replica");
        const op = identity?.memberId
          ? actionOp(message, event.action, identity.memberId, replica?.base)
          : null;
        if (identity && op) {
          try {
            if (await runAction(identity, op)) {
              await tellClients({ type: "sync" });
              return;
            }
          } catch {
            // fall through: open the app instead
          }
          const locale = navigator.language;
          await sw.registration.showNotification("Hubbub", {
            body: localizer(locale)("push.action_failed"),
            tag: notification.tag || undefined,
            icon: ICON,
            data: { view },
          });
          return;
        }
      }
      await openApp(view ?? "today");
    })(),
  );
});

async function tellClients(message: unknown): Promise<void> {
  for (const client of await sw.clients.matchAll({ type: "window" })) client.postMessage(message);
}

async function openApp(view: View): Promise<void> {
  const clients = await sw.clients.matchAll({ type: "window", includeUncontrolled: true });
  const scope = sw.registration.scope;
  const client = clients.find((c) => c.url.startsWith(scope));
  if (client) {
    client.postMessage({ type: "open", view });
    await client.focus();
    return;
  }
  await sw.clients.openWindow(`${scope}?view=${view}`);
}

// The browser replaced the subscription (Firefox does this now and then).
sw.addEventListener("pushsubscriptionchange", (event) => {
  const change = event as Event & { waitUntil(p: Promise<unknown>): void };
  change.waitUntil(
    (async () => {
      const [identity, prefs] = await Promise.all([loadIdentity(), loadPushPrefs()]);
      if (!identity || identity.status !== "active" || !prefs.enabled || !prefs.publicKey) return;
      const subscription = await sw.registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: fromB64url(prefs.publicKey),
      });
      await sendSubscription(identity, subscription.toJSON(), prefs.topics);
    })(),
  );
});
