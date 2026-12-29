/* Service worker of the farmer app: opens without internet, shows notifications. Built by vite.config.ts. */
const VERSION = "__VERSION__";
const ASSETS = __ASSETS__;
const SHELL = "shell-" + VERSION;
const DATA = "data";                                   // last seen answers and small pictures, removed when logging out
const READABLE = /^\/api\/(public\/options|farmer\/(me|home|claims(\/[\w-]+)?|notifications))$/;
const PICTURES = /^\/api\/farmer\/(files\/[\w-]+\/(thumb|preview)|scans\/[\w-]+\/(photo|flood))$/;

self.addEventListener("install", (event) => event.waitUntil(caches.open(SHELL).then((c) => c.addAll(["/", ...ASSETS])).then(() => self.skipWaiting())));
self.addEventListener("activate", (event) => event.waitUntil(
  caches.keys().then((names) => Promise.all(names.filter((n) => n.startsWith("shell-") && n !== SHELL).map((n) => caches.delete(n)))).then(() => self.clients.claim())));

let logouts = 0;                                       // an answer that arrives after logging out must not be stored
async function newest(request, cacheName, key = request) {
  const before = logouts;
  try {
    const answer = await fetch(request);
    if (answer.ok && (cacheName !== DATA || before === logouts)) await (await caches.open(cacheName)).put(key, answer.clone());
    return answer;
  } catch (error) {
    const old = await caches.match(key, { cacheName });
    if (old) return old;
    throw error;
  }
}
async function stored(request, cacheName) {
  const old = await caches.match(request, { cacheName });
  if (old) return old;
  const before = logouts;
  const answer = await fetch(request);
  if (answer.ok && (cacheName !== DATA || before === logouts)) {
    const cache = await caches.open(cacheName);
    await cache.put(request, answer.clone());
    if (cacheName === DATA) {
      const pictures = (await cache.keys()).filter((r) => PICTURES.test(new URL(r.url).pathname));
      for (const r of pictures.slice(0, Math.max(0, pictures.length - 80))) await cache.delete(r);
    }
  }
  return answer;
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/officer")) return;
  const api = url.pathname.startsWith("/api/");
  if (request.mode === "navigate" && !api) return event.respondWith(newest(request, SHELL, "/"));
  if (url.pathname.startsWith("/assets/")) return event.respondWith(stored(request, SHELL));
  if (READABLE.test(url.pathname)) return event.respondWith(newest(request, DATA));
  if (PICTURES.test(url.pathname)) return event.respondWith(stored(request, DATA));
});

self.addEventListener("push", (event) => {
  let note = {};
  try { note = event.data.json(); } catch { /* show the general text */ }
  event.waitUntil(self.registration.showNotification(note.title || "CropShield", {
    body: note.body || "There is news about your claim.", icon: "/icons/icon-192.png", badge: "/icons/badge.png", tag: note.tag, data: { url: note.url || "/" },
  }));
});
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = new URL(event.notification.data?.url || "/", location.origin).href;
  event.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((all) => {
    const open = all.find((c) => !new URL(c.url).pathname.startsWith("/officer"));
    return open ? open.focus().then((c) => c.navigate(url)) : self.clients.openWindow(url);
  }));
});
self.addEventListener("message", (event) => { if (event.data === "forget") { logouts++; event.waitUntil(caches.delete(DATA)); } });
