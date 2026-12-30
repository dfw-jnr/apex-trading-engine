// The chart the way you left it on every device: your drawings, the indicators you picked and their
// settings are kept on the laptop for your own sign-in (a guest has their own), and a change on one
// device shows on the others within seconds. The page keeps using localStorage as before; this copies
// the chart's keys to and from the laptop (apex.chart_store).

const SYNC = /^apex-(drawings:\S{1,40}|draw-opts|indicators|ind-set|ind-colors|clean-chart)$/;
const REV = "apex-sync-rev"; // the last revision this browser has (kept here only)
const store = window.localStorage;
const raw = { set: Storage.prototype.setItem, remove: Storage.prototype.removeItem };
let rev = +(store.getItem(REV) || 0), ready = false, pending = {}, timer = null, busy = false;
const hooks = [];
const home = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname); // the laptop itself, not the phone link

const put = (k, v) => (v == null ? raw.remove.call(store, k) : raw.set.call(store, k, v));
const queue = (k, v) => { pending[k] = v; if (ready) { clearTimeout(timer); timer = setTimeout(push, 400); } };
Storage.prototype.setItem = function (k, v) { raw.set.call(this, k, v); if (this === store && SYNC.test(k)) queue(k, String(v)); };
Storage.prototype.removeItem = function (k) { raw.remove.call(this, k); if (this === store && SYNC.test(k)) queue(k, null); };

async function push() {
  const changes = pending;
  if (!Object.keys(changes).length) return;
  pending = {};
  try {
    const r = await fetch("/api/my/chart", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ changes }) });
    if (r.status === 400) console.warn("APEX didn't keep a chart change:", (await r.json()).error);
    else if (!r.ok) throw new Error(r.status);
  } catch {
    pending = { ...changes, ...pending }; // offline: send it again shortly
    clearTimeout(timer); timer = setTimeout(push, 5000);
  }
}

// Drawings made on two devices before they ever shared: keep both, by id.
function joined(mine, theirs) {
  try {
    const a = JSON.parse(mine || "[]"), b = JSON.parse(theirs || "[]");
    const ids = new Set(b.map((d) => d.id));
    return JSON.stringify([...b, ...a.filter((d) => !d.id || !ids.has(d.id))]);
  } catch { return theirs; }
}

async function pull() {
  if (busy) return;
  busy = true;
  try {
    const first = !store.getItem(REV);
    const r = await fetch(`/api/my/chart?since=${first ? 0 : rev}`);
    if (!r.ok) return;
    const doc = await r.json(), changed = [];
    for (const [k, v] of Object.entries(doc.items || {})) {
      if (!SYNC.test(k) || k in pending && !first) continue; // this device's newer change goes up next
      let want = v;
      const here = store.getItem(k);
      if (first && v != null && k.startsWith("apex-drawings:") && here) want = joined(here, v);
      // The first time, the laptop's own browser keeps its picks over a phone that got there first.
      else if (first && home && here != null) want = here;
      delete pending[k];
      if (want !== v) pending[k] = want;
      if (store.getItem(k) !== want) { put(k, want); changed.push(k); }
    }
    if (first) for (let i = 0; i < store.length; i++) { const k = store.key(i); if (SYNC.test(k) && !(k in (doc.items || {}))) pending[k] = store.getItem(k); } // this browser's own go up
    rev = doc.rev || 0;
    raw.set.call(store, REV, String(rev));
    if (ready && Object.keys(pending).length) { clearTimeout(timer); timer = setTimeout(push, 400); } // a slow first look ends after the page started
    if (changed.length && ready) hooks.forEach((f) => { try { f(changed); } catch (e) { console.error("sync", e); } });
  } catch { /* offline: try again later */ } finally { busy = false; }
}

/** `f(keys)` runs when another device changed some of these keys. */
export const onSynced = (f) => hooks.push(f);

// Before the page reads its settings: what the laptop has (or carry on after 2 s without it).
await Promise.race([pull(), new Promise((r) => setTimeout(r, 2000))]);
ready = true;
if (Object.keys(pending).length) timer = setTimeout(push, 400);
let tick = 0;
setInterval(() => { tick += 1; if (!document.hidden || tick % 6 === 0) pull(); }, 5000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) pull(); });
