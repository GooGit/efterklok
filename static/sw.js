const CACHE_NAME = "efterklok-shell-v21";
const SHELL_FILES = [
  "/",
  "/index.html",
  "/styles.css?v=21",
  "/i18n.js?v=21",
  "/app.js?v=21",
  "/manifest.json",
  "/icons/icon.svg"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_FILES))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.request ? event.request.request.url : event.request.url);
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/images/")) {
    return;
  }
  event.respondWith(
    fetch(event.request).catch(() => caches.match(event.request))
  );
});
