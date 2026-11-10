/* Build placeholders are replaced by scripts/build-service-worker.mjs.
 * A release is installed atomically, including lazy chunks. It waits until all
 * old clients close: no forced reload, skipWaiting or clients.claim. */
const RELEASE = "__PWA_RELEASE__";
const PRECACHE = __PWA_PRECACHE__;
const CACHE_NAME = `inventario-release-${RELEASE}`;

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE_NAME);
    try {
      await cache.addAll(PRECACHE.map(path => new Request(path, { cache: "reload" })));
    } catch (error) {
      await caches.delete(CACHE_NAME);
      throw error;
    }
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const name of await caches.keys()) {
      if ((name.startsWith("inventario-release-") || name === "inventario-app-v1") && name !== CACHE_NAME) {
        await caches.delete(name);
      }
    }
  })());
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin ||
      url.pathname.startsWith("/api/") || request.headers.has("Authorization")) return;
  const path = request.mode === "navigate" ? "/index.html" : url.pathname;
  if (!PRECACHE.includes(path)) return;
  event.respondWith((async () => {
    const cache = await caches.open(CACHE_NAME);
    return (await cache.match(path)) || Response.error();
  })());
});
