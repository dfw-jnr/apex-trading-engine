// APEX's service worker. It shows the phone notifications the laptop sends (apex/webpush.py) and opens APEX when
// one is tapped. It also steps in when APEX itself doesn't answer (the PC is off, asleep or restarting, or the
// phone has no signal): a page that says so and opens APEX by itself when it's back, instead of a browser or ngrok
// error. It keeps a copy of the page's versioned files only (never the page itself or its data), so what you see
// in APEX is always fresh and a new version is picked up on the next reload.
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

const GONE = `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><meta name="theme-color" content="#08090b"><title>APEX · waiting for the PC</title>
<style>*{box-sizing:border-box}body{margin:0;min-height:100vh;min-height:100dvh;display:grid;place-content:center;justify-items:center;gap:10px;padding:28px;font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;text-align:center;color:#eef0f2;background:#08090b}svg{width:64px;height:64px;margin-bottom:10px}svg>*{animation:m 1.6s cubic-bezier(.2,.8,.2,1) infinite alternate backwards}svg>:nth-child(2){animation-delay:.12s}svg>:nth-child(3){animation-delay:.24s}@keyframes m{from{opacity:.2;transform:translateY(4px)}60%,to{opacity:1;transform:none}}h1{margin:0;font-size:24px;letter-spacing:-.02em}p{margin:0;max-width:36ch;color:#9aa1a9}button{margin-top:16px;padding:13px 26px;font:650 15px/1 inherit;font-family:inherit;color:#0e1013;background:#eef0f2;border:0;border-radius:10px}small{color:#9aa1a9}@media(prefers-reduced-motion:reduce){svg>*{animation:none}}</style></head>
<body><svg viewBox="0 0 64 64" aria-hidden="true"><g><path fill="#e8ae38" d="M32 2 21.6 21.4 32 26.4z"/><path fill="#b77a14" d="M32 2 42.4 21.4 32 26.4z"/></g><path fill="#eef0f2" d="M19.2 25.9 32 32v9L22 60H1z"/><path fill="#8a8d95" d="M44.8 25.9 32 32v9l10 19h21z"/></svg>
<h1 id="t">APEX isn't answering</h1><p id="p">The PC that runs APEX is off, asleep or restarting. This page opens APEX by itself as soon as it's back.</p><button onclick="location.reload()">Try now</button><small id="s" role="status"></small>
<script>const e=id=>document.getElementById(id);
function say(){const off=navigator.onLine===false;e("t").textContent=off?"You're offline":"APEX isn't answering";e("p").textContent=off?"This device has no internet connection. APEX opens by itself when the connection is back.":"The PC that runs APEX is off, asleep or restarting. This page opens APEX by itself as soon as it's back."}
async function look(){if(document.hidden)return;say();try{const r=await fetch("/api/health",{cache:"no-store",redirect:"manual"});if(r.type==="opaqueredirect"||(r.headers.get("content-type")||"").includes("json"))return location.reload()}catch{}e("s").textContent="Last checked "+new Date().toLocaleTimeString([],{hour:"2-digit",minute:"2-digit",second:"2-digit"})}
say();setInterval(look,8000);addEventListener("online",look);addEventListener("offline",say);document.addEventListener("visibilitychange",look)</script></body></html>`;
// ngrok's own error pages for a PC that is off (3200) or an APEX that isn't running (8012).
const gone = (r) => [502, 503, 504].includes(r.status) || /ERR_NGROK_(3200|8012)$/.test(r.headers.get("ngrok-error-code") || "");
// The page's own files carry their version in the name (?v=...), so a copy never goes stale: kept here, the
// phone opens APEX without asking the laptop for any of them. An old version's files are let go below.
const FILES = "apex-files-v1";
self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (e.request.method === "GET" && u.origin === self.location.origin && u.pathname.startsWith("/static/") && u.searchParams.has("v")) {
    e.respondWith(caches.open(FILES).then(async (box) => {
      const kept = await box.match(e.request);
      if (kept) return kept;
      const r = await fetch(e.request);
      if (r.ok && r.type === "basic") {
        box.put(e.request, r.clone()).catch(() => {});
        // the same file's older versions go
        box.keys().then((keys) => keys.forEach((k) => { const o = new URL(k.url); if (o.pathname === u.pathname && o.search !== u.search) box.delete(k); })).catch(() => {});
      }
      return r;
    }).catch(() => fetch(e.request)));
    return;
  }
  if (e.request.mode !== "navigate" || u.pathname !== "/") return; // everything else goes its usual way
  e.respondWith(fetch(e.request).then((r) => (gone(r) ? Promise.reject(r) : r)).catch(() => new Response(GONE, { status: 503, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } })));
});
