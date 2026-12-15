// Minimal service worker: always try the network first (fresh data)
// and fall back to the last saved copy when the phone is offline.
const CACHE = "bragancapaulistaagora-v1";

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET" || new URL(request.url).origin !== location.origin) return;
  const key = request.url.split("?")[0];  // ignore cache-busting query strings
  event.respondWith(
    fetch(request)
      .then((response) => {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(key, copy));
        return response;
      })
      .catch(() => caches.match(key))
  );
});
