// Animanoizing Deals — Lightweight Offline PWA Service Worker (v34)
// Cache-first for static assets; network-first for HTML; strictly bypasses /r/ and /api/.

const CACHE_NAME = "animanoizing-v34";
const PRECACHE_URLS = [
  "/",
  "/index.html",
  "/404.html",
  "/styles.css?v=obsidian34",
  "/app.js?v=obsidian34",
  "/icon.svg",
  "/icon-192.png",
  "/apple-touch-icon.png",
  "/manifest.json",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) =>
      Promise.all(
        PRECACHE_URLS.map((u) => cache.add(new Request(u, { cache: "reload" })).catch(() => {}))
      )
    ).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))
      )
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/r/") || url.pathname.startsWith("/api/")) return;

  if (
    url.pathname.endsWith(".css") ||
    url.pathname.endsWith(".js") ||
    url.pathname.endsWith(".svg") ||
    url.pathname.endsWith(".png") ||
    url.pathname.endsWith("manifest.json")
  ) {
    event.respondWith(
      caches.match(req).then((hit) => hit || fetch(req).then((res) => {
        if (res && res.ok) {
          const clone = res.clone();
          caches.open(CACHE_NAME).then((c) => c.put(req, clone)).catch(() => {});
        }
        return res;
      }))
    );
    return;
  }

  if (req.mode === "navigate" || (req.headers.get("Accept") || "").includes("text/html")) {
    event.respondWith(
      fetch(req).then((res) => {
        if (res && res.ok && !res.redirected) {
          const clone = res.clone();
          caches.open(CACHE_NAME).then((c) => c.put(req, clone)).catch(() => {});
        }
        return res;
      }).catch(() =>
        caches.match(req).then((hit) => hit || caches.match("/index.html") || caches.match("/404.html"))
      )
    );
  }
});
