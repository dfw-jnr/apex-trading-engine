// APEX's service worker: it only shows the phone notifications the laptop sends (apex/webpush.py) and opens
// APEX when one is tapped. It caches nothing and never answers the page's requests, so APEX is always fresh.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("push", (e) => {
  let m = {};
  try { m = e.data ? e.data.json() : {}; } catch { m = { body: e.data ? e.data.text() : "" }; }
  e.waitUntil(self.registration.showNotification(m.title || "APEX", {
    body: m.body || "",
    tag: m.tag || "apex",
    icon: "/static/icon-192.png?v=2",
    badge: "/static/icon-192.png?v=2",
    requireInteraction: !!m.urgent,
    data: { url: m.url || "/" },
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = new URL(e.notification.data?.url || "/", self.location.origin).href;
  e.waitUntil((async () => {
    // APEX already open (in front or in the background): tell it where to go, then bring it forward. Closed:
    // open it at the link, which the page reads before it restores the last market.
    const open = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const here = open.find((c) => new URL(c.url).origin === self.location.origin);
    if (here) {
      here.postMessage({ type: "apex-open", url });
      try { await here.focus(); return; } catch { /* iPhone may refuse: open it instead */ }
    }
    await self.clients.openWindow(url);
  })());
});
