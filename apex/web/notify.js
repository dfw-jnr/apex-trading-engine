// Notifications with sound: a card at the top of the page, a short tone made in the browser (no sound files),
// and a Windows/phone-browser notification when APEX isn't the tab being looked at.
// Settings are kept in this browser (localStorage "apex-sounds").

const KEY = "apex-sounds";
const KINDS = {
  alert: { icon: "⏰", tone: "bell", label: "Price alerts" },
  tp: { icon: "✓", tone: "good", label: "Take profit / wins" },
  sl: { icon: "✕", tone: "bad", label: "Stop loss / losses" },
  warn: { icon: "⚠", tone: "urgent", label: "Challenge and Algo Trading warnings", urgent: true },
  info: { icon: "•", tone: "info", label: "Signals, bot trades, news" },
};
const DEFAULTS = { on: true, vol: 0.7, desk: true, kinds: { alert: true, tp: true, sl: true, warn: true, info: true } };

export function settings() {
  try {
    const s = JSON.parse(localStorage.getItem(KEY)) || {};
    return { ...DEFAULTS, ...s, kinds: { ...DEFAULTS.kinds, ...(s.kinds || {}) } };
  } catch { return structuredClone(DEFAULTS); }
}
function save(s) { localStorage.setItem(KEY, JSON.stringify(s)); }

// ---------------------------------------------------------------- sound
let ctx = null;
function audio() {
  if (!ctx) { try { ctx = new (window.AudioContext || window.webkitAudioContext)(); } catch { return null; } }
  if (ctx.state === "suspended") ctx.resume().catch(() => {});
  return ctx;
}
// iPhone and Chrome only allow sound after a tap: wake the audio on the first one.
const unlock = () => {
  const a = audio();
  if (a) { const o = a.createOscillator(), g = a.createGain(); g.gain.value = 0; o.connect(g).connect(a.destination); o.start(); o.stop(a.currentTime + 0.01); }
  window.removeEventListener("pointerdown", unlock); window.removeEventListener("keydown", unlock);
};
window.addEventListener("pointerdown", unlock); window.addEventListener("keydown", unlock);

function beep(a, vol, freq, at, len, type = "sine") {
  const o = a.createOscillator(), g = a.createGain();
  o.type = type; o.frequency.value = freq;
  const t = a.currentTime + at;
  g.gain.setValueAtTime(0.0001, t);
  g.gain.exponentialRampToValueAtTime(Math.max(0.0002, vol), t + 0.015);
  g.gain.exponentialRampToValueAtTime(0.0001, t + len);
  o.connect(g).connect(a.destination);
  o.start(t); o.stop(t + len + 0.05);
}
const TONES = {
  good: (a, v) => [523, 659, 784, 1047].forEach((f, i) => beep(a, v * 0.5, f, i * 0.09, 0.35)), // rising chime
  bad: (a, v) => [0, 0.22].forEach((t) => beep(a, v * 0.35, 262, t, 0.18, "triangle")), // low double beep
  urgent: (a, v) => [0, 0.16, 0.32].forEach((t) => beep(a, v * 0.28, 988, t, 0.12, "square")), // urgent triple
  bell: (a, v) => { beep(a, v * 0.45, 880, 0, 0.5); beep(a, v * 0.4, 1319, 0.14, 0.7); }, // alarm bell
  info: (a, v) => beep(a, v * 0.35, 1175, 0, 0.3), // soft ping
};
export function play(kind) {
  const s = settings();
  if (!s.on || !s.kinds[kind]) return false;
  const a = audio();
  if (!a) return false;
  TONES[KINDS[kind]?.tone || "info"](a, Math.min(1, Math.max(0, s.vol)));
  return true;
}

// ---------------------------------------------------------------- cards
let stack = null;
function box() {
  if (!stack) { stack = document.createElement("div"); stack.id = "notes"; stack.setAttribute("aria-live", "polite"); document.body.append(stack); }
  return stack;
}
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

// notify({ kind, title, text, icon (market icon html), action: { label, run }, urgent, tag })
export function notify({ kind = "info", title = "APEX", text = "", icon = "", action = null, urgent, tag } = {}) {
  const k = KINDS[kind] ? kind : "info";
  urgent = urgent ?? !!KINDS[k].urgent;
  const s = settings();
  const card = document.createElement("div");
  card.className = `note n-${k}${urgent ? " urgent" : ""}`;
  card.setAttribute("role", urgent ? "alert" : "status");
  const time = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  card.innerHTML = `<div class="n-side">${KINDS[k].icon}</div><div class="n-body">
      <div class="n-head"><b>${icon ? `<span class="n-mi">${icon}</span>` : ""}${esc(title)}</b><button class="n-x" aria-label="Close">×</button></div>
      <div class="n-text">${esc(text)}</div>
      <div class="n-foot">${action ? `<a href="#" class="n-act">${esc(action.label)}</a>` : "<span></span>"}<small>${time}</small></div></div>`;
  const close = () => { card.classList.add("out"); setTimeout(() => card.remove(), 250); };
  card.querySelector(".n-x").onclick = close;
  if (action) card.querySelector(".n-act").onclick = (e) => { e.preventDefault(); try { action.run(); } finally { close(); } };
  const list = box();
  list.prepend(card);
  while (list.children.length > 4) list.lastElementChild.remove();
  if (!urgent) setTimeout(close, 10_000);
  play(k);
  // The tab is in the background: a Windows (or phone browser) notification too.
  if (s.desk && document.hidden && "Notification" in window && Notification.permission === "granted") {
    try {
      const n = new Notification(title, { body: text, tag: tag || `${k}-${title}`, requireInteraction: urgent, silent: false });
      n.onclick = () => { window.focus(); action?.run(); n.close(); };
    } catch { /* some phones only allow notifications from an installed app */ }
  }
  return card;
}

// ---------------------------------------------------------------- settings box
// owner: { telegram: bool, ready: bool, set(on) } for the private Telegram chat, or null for guests.
export function renderSettings(el, owner = null) {
  const s = settings();
  const perm = "Notification" in window ? Notification.permission : "unsupported";
  el.innerHTML = `<div class="sounds">
    <h3>Sounds and notifications</h3>
    <label class="row-check"><input type="checkbox" data-s="on" ${s.on ? "checked" : ""}> Play sounds</label>
    <label class="vol">Volume <input type="range" min="0" max="1" step="0.05" data-s="vol" value="${s.vol}"></label>
    <div class="kinds">${Object.entries(KINDS).map(([k, v]) => `<label><input type="checkbox" data-k="${k}" ${s.kinds[k] ? "checked" : ""}> ${v.icon} ${v.label}
      <button class="ghost tiny" data-try="${k}" title="Hear it">▶</button></label>`).join("")}</div>
    <label class="row-check"><input type="checkbox" data-s="desk" ${s.desk ? "checked" : ""}> Windows notification when APEX is in the background
      ${perm === "granted" ? '<small class="pos">allowed</small>' : perm === "denied" ? '<small class="neg">blocked in the browser settings</small>' : perm === "unsupported" ? '<small class="muted">not in this browser</small>' : '<button class="ghost tiny" data-act="perm">Allow</button>'}</label>
    <p class="muted small-note">On iPhone, notifications from a web page only come when APEX is added to the Home Screen (Share → Add to Home Screen) and opened from there. Sounds play while the page is open.</p>
    ${owner ? `<label class="row-check"><input type="checkbox" data-act="tg" ${owner.telegram ? "checked" : ""} ${owner.ready ? "" : "disabled"}> Also send the important ones (challenge, Algo Trading off, stop loss / take profit, price alerts) to my private chat with the Telegram bot</label>
      ${owner.ready ? "" : '<p class="muted small-note">Needs the Telegram bot set up on the laptop.</p>'}` : ""}
    <button class="ghost" data-act="test">Test sound and notification</button>
  </div>`;
  el.onchange = async (e) => {
    const t = e.target, cur = settings();
    if (t.dataset.s === "on" || t.dataset.s === "desk") cur[t.dataset.s] = t.checked;
    else if (t.dataset.k) cur.kinds[t.dataset.k] = t.checked;
    else if (t.dataset.act === "tg" && owner) { try { await owner.set(t.checked); } catch { t.checked = !t.checked; } return; }
    else return;
    save(cur);
  };
  el.oninput = (e) => { if (e.target.dataset.s === "vol") { const cur = settings(); cur.vol = +e.target.value; save(cur); } };
  el.onclick = async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    e.preventDefault();
    if (b.dataset.try) { audio(); play(b.dataset.try) || notifyOff(); }
    else if (b.dataset.act === "perm") { await askPermission(); renderSettings(el, owner); }
    else if (b.dataset.act === "test") {
      await askPermission();
      notify({ kind: "alert", title: "Test notification", text: "This is how APEX alerts look and sound." });
      if ("Notification" in window && Notification.permission === "granted") {
        try { new Notification("APEX test", { body: "Windows notifications from APEX work.", tag: "apex-test" }); } catch { /* not allowed here */ }
      }
    }
  };
  function notifyOff() { const n = el.querySelector("[data-s=on]"); n?.focus(); }
}
async function askPermission() {
  if (!("Notification" in window) || Notification.permission !== "default") return;
  try { await Notification.requestPermission(); } catch { /* old Safari: callback form only */ }
}
