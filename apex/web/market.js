// A small picture for every market, and the market picker that uses them: search, groups, live prices.
// It only sets the page's own market list (#symbol), so choosing here is the same as choosing there.

const F = { // flags, drawn on a 20 x 20 square and cut round
  USD: '<path fill="#fff" d="M0 0h20v20H0z"/><path fill="#c8313e" d="M0 0h20v2.900H0zM0 5.700h20v2.900H0zM0 11.400h20v2.900H0zM0 17.100h20V20H0z"/><path fill="#28407f" d="M0 0h11v11.400H0z"/><g fill="#fff"><circle cx="3.500" cy="4" r=".9"/><circle cx="7.500" cy="4" r=".9"/><circle cx="5.500" cy="6.300" r=".9"/><circle cx="3.500" cy="8.600" r=".9"/><circle cx="7.500" cy="8.600" r=".9"/></g>',
  EUR: `<path fill="#1c3f94" d="M0 0h20v20H0z"/><g fill="#ffcc00">${Array.from({ length: 10 }, (_, i) => `<circle cx="${(10 + 5.6 * Math.sin(i * Math.PI / 5)).toFixed(1)}" cy="${(10 - 5.6 * Math.cos(i * Math.PI / 5)).toFixed(1)}" r="1.050"/>`).join("")}</g>`,
  GBP: '<path fill="#1f3c88" d="M0 0h20v20H0z"/><path stroke="#fff" stroke-width="4" d="m0 0 20 20M20 0 0 20"/><path stroke="#cf2a3a" stroke-width="1.500" d="m0 0 20 20M20 0 0 20"/><path stroke="#fff" stroke-width="6.500" d="M10 0v20M0 10h20"/><path stroke="#cf2a3a" stroke-width="3.600" d="M10 0v20M0 10h20"/>',
  JPY: '<path fill="#fff" d="M0 0h20v20H0z"/><circle cx="10" cy="10" r="5" fill="#c8102e"/>',
  CHF: '<path fill="#d8232a" d="M0 0h20v20H0z"/><path fill="#fff" d="M8.200 4.500h3.600v3.700h3.700v3.600h-3.700v3.700H8.200v-3.700H4.500V8.200h3.700z"/>',
  AUD: '<path fill="#16306f" d="M0 0h20v20H0z"/><path stroke="#fff" stroke-width="2.600" d="M5 0v10M0 5h10"/><path stroke="#cf2a3a" stroke-width="1.300" d="M5 0v10M0 5h10"/><g fill="#fff"><circle cx="5.500" cy="14.500" r="1.700"/><circle cx="14" cy="5" r="1.100"/><circle cx="16.700" cy="9" r="1.100"/><circle cx="12" cy="10" r="1.100"/><circle cx="14" cy="15.500" r="1.100"/></g>',
  NZD: '<path fill="#16306f" d="M0 0h20v20H0z"/><path stroke="#fff" stroke-width="2.600" d="M5 0v10M0 5h10"/><path stroke="#cf2a3a" stroke-width="1.300" d="M5 0v10M0 5h10"/><g fill="#d8232a" stroke="#fff" stroke-width=".7"><circle cx="14" cy="5" r="1.300"/><circle cx="16.700" cy="9" r="1.300"/><circle cx="11.700" cy="10" r="1.300"/><circle cx="14" cy="15.500" r="1.300"/></g>',
  CAD: '<path fill="#fff" d="M0 0h20v20H0z"/><path fill="#d8232a" d="M0 0h5v20H0zM15 0h5v20h-5zM10 4.500l1.300 2.400 1.500-.5-.3 2.600 1.700-.3-1.700 2.800.3.900-2.400-.2V15h-.8v-2.800l-2.400.2.3-.9-1.700-2.800 1.700.3-.3-2.600 1.500.5z"/>',
  DE: '<path fill="#1a1a1a" d="M0 0h20v6.700H0z"/><path fill="#d8232a" d="M0 6.700h20v6.600H0z"/><path fill="#f7c600" d="M0 13.300h20V20H0z"/>',
};
const word = (bg, text, ink = "#fff", size = 11) => `<path fill="${bg}" d="M0 0h20v20H0z"/><text x="10" y="10.500" text-anchor="middle" dominant-baseline="central" font-size="${size}" font-weight="800" fill="${ink}">${text}</text>`;
const bar = (a, b, c) => `<path fill="${a}" d="M0 0h20v20H0z"/><path fill="${b}" d="M6.500 7h7l2.500 6.500H4z"/><path fill="${c}" d="M6.500 7h7l.7 1.800H5.800z"/>`;
const drop = (bg, ink) => `<path fill="${bg}" d="M0 0h20v20H0z"/><path fill="${ink}" d="M10 4c2.600 3.300 4 5.300 4 7.400a4 4 0 0 1-8 0C6 9.300 7.400 7.300 10 4z"/>`;
const ONE = {
  XAUUSD: bar("#f6e3a8", "#c9930c", "#e9bb3f"), XAGUSD: bar("#e4e8ec", "#8d98a5", "#b9c2cb"),
  XPTUSD: bar("#dfe6ea", "#5f7480", "#93a6b1"), COPPER: bar("#f3d3bf", "#b0562a", "#d58155"),
  USOIL: drop("#23272e", "#f2b705"), UKOIL: drop("#23272e", "#7db7e8"),
  NATGAS: '<path fill="#1d6fb8" d="M0 0h20v20H0z"/><path fill="#fff" d="M10.500 3.500c.4 2.700 3.700 4 3.700 7.700a4.200 4.200 0 0 1-8.400 0c0-1.700.8-2.900 1.700-3.800.2 1.100.7 1.700 1.300 2 .1-2.300.4-4.300 1.700-5.900z"/>',
  US30: F.USD, NAS100: F.USD, SPX500: F.USD, DXY: word("#28407f", "$"), GER40: F.DE,
  CRASH1000: '<path fill="#d6262f" d="M0 0h20v20H0z"/><path fill="none" stroke="#fff" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" d="M4 11l3-2 3-2.500 2 9 4-3"/>',
  BTCUSD: word("#f7931a", "₿", "#fff", 13), ETHUSD: '<path fill="#627eea" d="M0 0h20v20H0z"/><path fill="#fff" d="m10 3 4.300 7.200L10 12.700l-4.300-2.500z"/><path fill="#d5dcfa" d="m10 17-4.300-5.700L10 13.800l4.300-2.500z"/>',
  SOLUSD: '<path fill="#17181f" d="M0 0h20v20H0z"/><path fill="#19e0a5" d="M6.500 5.500h8l-1.600 2h-8z"/><path fill="#6c9cf0" d="M4.900 9h8l1.600 2h-8z"/><path fill="#b25cf2" d="M6.500 12.500h8l-1.600 2h-8z"/>',
  XRPUSD: word("#23292f", "X"), BNBUSD: '<path fill="#f0b90b" d="M0 0h20v20H0z"/><path fill="#fff" d="m10 4 2.500 2.500L10 9 7.500 6.500zM10 11l2.500 2.500L10 16l-2.500-2.500zM5.500 8.500 7 10l-1.500 1.500L4 10zM14.500 8.500 16 10l-1.500 1.500L13 10zM10 8.700 11.300 10 10 11.300 8.700 10z"/>',
  DOGEUSD: word("#c2a633", "Ð", "#fff", 12), ADAUSD: word("#1a4fd0", "₳", "#fff", 12), LTCUSD: word("#5a7fb0", "Ł", "#fff", 12),
};
const TINT = ["#3b5bdb", "#0b7285", "#a61e4d", "#5f3dc4", "#2b8a3e", "#c2410c", "#364fc7", "#495057"];
const svg = (inner, cls = "") => `<svg class="mi ${cls}" viewBox="0 0 20 20" aria-hidden="true">${inner}</svg>`;

export const flagIcon = (cur) => svg(F[cur] || word("#495057", String(cur || "?")[0]));

export function marketIcon(symbol) {
  const s = String(symbol || "").replace("DEMO:", "");
  if (ONE[s]) return svg(ONE[s]);
  const a = s.slice(0, 3), b = s.slice(3, 6);
  if (s.length === 6 && F[a] && F[b]) return `<span class="mi-pair">${svg(F[a])}${svg(F[b])}</span>`;
  const n = [...s].reduce((t, c) => t + c.charCodeAt(0), 0);
  return svg(word(TINT[n % TINT.length], /^[A-Z]/.test(s) ? s[0] : "?"));
}

export function initPicker({ select, api, fmt, decimals, escapeHtml, spark }) {
  const button = document.createElement("button");
  button.id = "market-btn"; button.type = "button";
  button.setAttribute("aria-haspopup", "dialog"); button.setAttribute("aria-expanded", "false");
  select.after(button);
  const last = localStorage.getItem("apex-symbol") || "XAUUSD"; // the market that is about to open, until the list is here
  button.innerHTML = `${marketIcon(last)}<span class="mb-name"><b>${escapeHtml(last.replace("DEMO:", ""))}</b><small>&nbsp;</small></span>`;
  select.classList.add("picked"); select.tabIndex = -1; select.setAttribute("aria-hidden", "true");

  const box = document.createElement("dialog");
  box.className = "picker"; box.setAttribute("aria-label", "Choose a market");
  box.innerHTML = `<div class="pk-top"><input id="pk-find" type="search" placeholder="Search a market" autocomplete="off" aria-label="Search a market"><button type="button" class="pk-x" aria-label="Close">×</button></div>
    <div class="pk-tabs" role="group" aria-label="Kind of market"></div><div class="pk-list"></div>`;
  document.body.appendChild(box);
  const find = box.querySelector("#pk-find"), tabs = box.querySelector(".pk-tabs"), list = box.querySelector(".pk-list");
  let group = "All", rows = {}, timer = null;

  const all = () => [...select.querySelectorAll("optgroup")].flatMap((g) => [...g.querySelectorAll("option")].map((o) => ({ symbol: o.value, group: g.label, name: o.textContent.replace(/^.*? · /, "") })));
  function sync() {
    const m = all().find((x) => x.symbol === select.value);
    if (!m) return;
    button.innerHTML = `${marketIcon(m.symbol)}<span class="mb-name"><b>${escapeHtml(m.symbol.replace("DEMO:", ""))}</b><small>${escapeHtml(m.name)}</small></span><svg class="mb-arrow" viewBox="0 0 12 12" aria-hidden="true"><path d="m2.500 4.500 3.500 3.500 3.500-3.500"/></svg>`;
    button.setAttribute("aria-label", `Market: ${m.symbol}, ${m.name}. Change it`);
  }
  function render() {
    const markets = all(), words = find.value.trim().toLowerCase();
    const groups = ["All", ...new Set(markets.map((m) => m.group))];
    if (!groups.includes(group)) group = "All";
    tabs.innerHTML = groups.map((g) => `<button type="button" data-g="${escapeHtml(g)}" class="${g === group ? "on" : ""}" aria-pressed="${g === group}">${escapeHtml(g)}</button>`).join("");
    const shown = markets.filter((m) => (words ? `${m.symbol} ${m.name}`.toLowerCase().includes(words) : group === "All" || m.group === group));
    list.innerHTML = shown.map((m) => {
      const r = rows[m.symbol] || {}, c = r.change_pct;
      return `<button type="button" data-s="${escapeHtml(m.symbol)}" class="${m.symbol === select.value ? "on" : ""}">${marketIcon(m.symbol)}
        <span class="pk-name"><b>${escapeHtml(m.symbol)}</b><small>${escapeHtml(m.name)}</small></span>${spark(r.spark || [], c >= 0)}
        <span class="pk-price"><b>${r.price == null ? "" : fmt(r.price, decimals(r.price))}</b><small class="${c > 0 ? "pos" : c < 0 ? "neg" : ""}">${c == null ? "" : `${c >= 0 ? "+" : "−"}${Math.abs(c).toFixed(2)}%`}</small></span></button>`;
    }).join("") || `<p class="muted">No market called "${escapeHtml(find.value.trim())}".</p>`;
  }
  async function load() {
    try { rows = Object.fromEntries((await api("/api/watchlist", null, 1)).markets.map((m) => [m.symbol, m])); } catch { return; }
    if (box.open) { const at = list.scrollTop, key = document.activeElement?.dataset?.s; render(); list.scrollTop = at; if (key) list.querySelector(`[data-s="${CSS.escape(key)}"]`)?.focus({ preventScroll: true }); }
  }
  function open() {
    find.value = ""; render(); box.showModal(); button.setAttribute("aria-expanded", "true");
    // On a phone the keyboard would cover half of the list: wait until the search box is tapped.
    if (matchMedia("(max-width: 700px)").matches) box.querySelector(".pk-list .on")?.focus(); else find.focus();
    list.querySelector(".on")?.scrollIntoView({ block: "center" });
    load(); timer = setInterval(load, 5000);
  }
  function choose(s) {
    box.close();
    if (s === select.value) return;
    select.value = s; select.dispatchEvent(new Event("change"));
  }
  box.addEventListener("close", () => { clearInterval(timer); button.setAttribute("aria-expanded", "false"); });
  button.addEventListener("click", open);
  box.querySelector(".pk-x").addEventListener("click", () => box.close());
  box.addEventListener("click", (e) => { if (e.target === box) box.close(); });
  tabs.addEventListener("click", (e) => { const g = e.target.closest("button")?.dataset.g; if (g) { group = g; find.value = ""; render(); list.scrollTop = 0; } });
  list.addEventListener("click", (e) => { const s = e.target.closest("[data-s]")?.dataset.s; if (s) choose(s); });
  find.addEventListener("input", () => { render(); list.scrollTop = 0; });
  box.addEventListener("keydown", (e) => {
    const items = [...list.querySelectorAll("[data-s]")], i = items.indexOf(document.activeElement);
    if (e.key === "Enter" && e.target === find) { e.preventDefault(); if (items[0]) choose(items[0].dataset.s); }
    else if (e.key === "ArrowDown") { e.preventDefault(); items[Math.min(i + 1, items.length - 1)]?.focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); if (i > 0) items[i - 1].focus(); else find.focus(); }
  });
  return { sync };
}
