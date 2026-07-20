const CACHE = "policy-review-shell-v12";
const SCOPE_URL = new URL("./", self.location.href);
const APP_SHELL = SCOPE_URL.toString();
const SHELL_URLS = ["./", "./icon.svg", "./manifest.webmanifest"]
  .map((path) => new URL(path, SCOPE_URL).toString());
self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(SHELL_URLS)).then(() => self.skipWaiting()),
  );
});
self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))),
    ).then(() => self.clients.claim()),
  );
});
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (
    event.request.method !== "GET" ||
    url.origin !== self.location.origin ||
    url.pathname.includes("/api/")
  ) return;

  // Network-first prevents an installed PWA from keeping an older hashed JS
  // bundle after a release. The cache remains only as an offline fallback.
  event.respondWith(
    fetch(event.request).then((response) => {
      if (response.ok) {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(event.request, copy));
      }
      return response;
    }).catch(async () => (await caches.match(event.request)) || (
      event.request.mode === "navigate" ? caches.match(APP_SHELL) : Response.error()
    )),
  );
});
