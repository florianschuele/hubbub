/// <reference lib="webworker" />
/**
 * Service worker: keeps the app shell available offline.
 *
 * A new version installs in the background and takes over on the next app
 * start, never in the middle of a session (DESIGN.md 6.3). API calls go to
 * the user's own gateway and are never cached.
 */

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
