import { onSynced } from "/static/sync.js?v=20261231ze";
import { initDrawing } from "/static/draw.js?v=20270103t3";
import { initAlerts } from "/static/alerts.js?v=20270103u";
import { initContextMenu } from "/static/ctx.js?v=20261231za";
import { initPicker, marketIcon } from "/static/market.js?v=20261230aa";
import { initPanes } from "/static/panes.js?v=20270103zz";
import { createChart, initZone, offset, stamp } from "/static/tz.js?v=20261230w";
import { previousDays, smartMoney } from "/static/smc.js?v=20270102s";
import { FX4_FORM, FX4_START, fx4 } from "/static/fx4.js?v=20261231h";
import { KZP_FORM, KZP_ORIGINAL, KZP_START, kzp, kzpProblems } from "/static/kzp.js?v=20261231h";
import { SHOWS, openSettings } from "/static/indset.js?v=20261231q";
import { notify, renderSettings } from "/static/notify.js?v=20270102r";
import { calm, flash, pulse, reveal, roll } from "/static/motion.js?v=20270102w";
import { initLink } from "/static/link.js?v=20270102w";
import { initPalette } from "/static/palette.js?v=20270102w";
let orderDrag = null; // a pending order being dragged on the chart
const mt5 = { login: "", label: "", real: false, orders: [], here: null, accounts: [] }; // the MetaTrader account the trade bar trades, if any
// APEX web terminal. Plain ES modules, no build step.
const LW = window.LightweightCharts;
const $ = (id) => document.getElementById(id);

let BASE_MIN = 15; // the engine's base timeframe in minutes, read from /api/config at start-up

const state = {
  symbol: null,
  candles: [], // base (15m) candles currently "known" (all of them, or up to the replay cursor)
  allCandles: [], // full history (replay reveals it gradually)
  analysis: null, // {series, latest}
  displayMin: 15,
  ws: null,
  replay: null, // {cursor, timer}
  lineTool: false,
  userLines: [],
  config: null,
};

// ------------------------------------------------------------------ helpers

// Safe to ask twice: they only work something out. Anything else that changes something is sent once: when the
// connection drops after it arrived, a second try would do it again (close a trade, place an order, make a map).
const REPEATABLE = new Set(["/api/analyze", "/api/risk/size", "/api/desk", "/api/backtest", "/api/evaluate"]);
const link = initLink({ back: () => refreshAll() });
// Candles arrive as whole-number steps from the candle before (pack_candles in api.py): a third of the download.
function unpack({ n, ...cols }) {
  const names = Object.keys(cols), full = names.map((k) => {
    const { d, v } = cols[k];
    if (d == null) return v;
    const by = 10 ** d;
    let sum = 0;
    return v.map((x) => (sum += x) / by);
  });
  return Array.from({ length: n }, (_, i) => { const c = {}; names.forEach((k, j) => { c[k] = full[j][i]; }); return c; });
}
const api = async (path, body, tries = !body || REPEATABLE.has(path) ? 3 : 1, wait = 300_000) => {
  // A dropped phone connection or APEX restarting on the laptop shows up as a failed fetch or a
  // non-JSON page from the tunnel: wait a moment and try again before giving up.
  for (let i = 1; ; i++) {
    let res, data;
    try {
      // Never wait forever: a request that hangs (tunnel stalled, APEX busy) would leave the page stuck.
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), wait); // the first look at a market can take minutes
      try {
        const asked = body ? path + JSON.stringify(body) : path;
        const early = i === 1 && window.apexEarly?.[asked]; // already asked for by index.html
        if (early) delete window.apexEarly[asked];
        res = early ? await early : await fetch(path, { signal: ctl.signal, ...(body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}) });
        data = await res.json();
        if (data?.cols) data.candles = unpack(data.cols);
        link.ok();
      } finally {
        clearTimeout(timer);
      }
    } catch {
      link.fail();
      if (i < tries) { await new Promise((r) => setTimeout(r, 2000 * i)); continue; }
      throw new Error("Couldn't reach APEX on the laptop (connection dropped or it was restarting). Try again in a few seconds.");
    }
    if (!res.ok) throw new Error(data.error || res.statusText);
    return data;
  }
};
const fmt = (v, d) => (v == null || Number.isNaN(v) ? "-" : Number(v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d }));
const decimals = (p) => (p >= 1000 ? 2 : p >= 10 ? 3 : 5);
// A notification card with its sound. symbol adds the market icon and an "Open chart" link.
function note(kind, title, text, { symbol, action, urgent, tag } = {}) {
  const open = symbol && symbol !== state.symbol ? { label: "Open chart", run: () => { localStorage.setItem("apex-symbol", symbol); loadSymbol(symbol); } } : null;
  return notify({ kind, title, text, icon: symbol ? marketIcon(symbol) : "", action: action || open, urgent, tag });
}
const toast = (msg) => {
  const el = $("toast");
  el.textContent = msg;
  if (msg && !calm()) el.animate([{ opacity: 0, translate: "0 10px", scale: .97 }, { opacity: 1, translate: "0 0", scale: 1 }], { duration: 220, easing: "cubic-bezier(.2, .8, .2, 1)" }); clearTimeout(toast.t); toast.t = setTimeout(() => ($("toast").textContent = ""), 4000);
};
// Any error nobody caught: logged for debugging and said once in a while, instead of the page silently
// stopping half way (a blank panel or buttons that do nothing).
let lastPageError = 0;
function pageError(what) {
  console.error("APEX page error:", what);
  if (Date.now() - lastPageError < 30_000) return;
  lastPageError = Date.now();
  const msg = String(what?.message ?? what ?? "unknown error").slice(0, 120);
  try { toast(`Something went wrong on the page (${msg}). Reload it if anything looks stuck.`); } catch { /* the page isn't ready yet */ }
}
window.addEventListener("error", (e) => { if (e.error || e.message) pageError(e.error ?? e.message); });
window.addEventListener("unhandledrejection", (e) => pageError(e.reason));
const parseTf = (tf) => { const m = /^(\d+)\s*(min|h|d)$/i.exec(tf) || [0, 15, "min"]; return +m[1] * ({ min: 1, h: 60, d: 1440 })[m[2].toLowerCase()]; };
const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
// A theme color made see-through, e.g. tint("--up", .25), for the chart library (which needs real colors).
const tint = (name, alpha) => {
  const h = cssVar(name).replace("#", "");
  const n = parseInt(h.length === 3 ? h.replace(/./g, "$&$&") : h, 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${alpha})`;
};
const isoDay = (sec) => new Date(sec * 1000).toISOString().slice(0, 10);

function aggregate(candles, minutes) {
  if (minutes === BASE_MIN) return candles;
  const size = minutes * 60;
  const out = [];
  for (const c of candles) {
    const t = Math.floor(c.time / size) * size;
    const last = out[out.length - 1];
    if (last && last.time === t) {
      last.high = Math.max(last.high, c.high);
      last.low = Math.min(last.low, c.low);
      last.close = c.close;
      last.volume += c.volume;
    } else out.push({ ...c, time: t });
  }
  return out;
}

// ------------------------------------------------------------------ chart

const chartEl = $("chart");
// The APEX mark in the chart's bottom-right corner (inside the price and time axes), so screenshots of the
// screen and the camera button's pictures carry it. It never takes clicks.
const LOGO = [["M32 2 21.6 21.4 32 26.4z", "#e8ae38", 1], ["M32 2 42.4 21.4 32 26.4z", "#b77a14", 1], ["M19.2 25.9 32 32v9L22 60H1z", null, 1], ["M44.8 25.9 32 32v9l10 19h21z", null, .5]]; // path, its own colour, strength
const APEX_LOGO = `<svg viewBox="0 0 64 64" aria-hidden="true">${LOGO.map(([d, c, o]) => `<path d="${d}" fill="${c || "currentColor"}" opacity="${o}"/>`).join("")}</svg>`;
const marked = [];
function markChart(container, ch) {
  const el = document.createElement("div");
  el.className = "apex-mark";
  el.innerHTML = `${APEX_LOGO}<span>APEX</span>`;
  container.appendChild(el);
  marked.push([el, ch]);
}
function placeMarks() {
  for (const [el, ch] of marked) {
    if (!el.isConnected) continue;
    try {
      el.style.right = `${(ch.priceScale("right").width() || 60) + 10}px`;
      el.style.bottom = `${(ch.timeScale().height() || 28) + 10}px`;
    } catch { /* that chart was removed */ }
  }
}
setInterval(() => { if (!document.hidden) placeMarks(); }, 1000);
// Copy what's drawn over the chart (the drawings layer, smart-money and trade boxes, their labels) onto a picture.
async function overlaysOnto(g, root, ox, oy, k) {
  const base = root.getBoundingClientRect();
  g.save();
  g.beginPath(); g.rect(ox, oy, base.width * k, base.height * k); g.clip();
  const X = (v) => ox + (v - base.left) * k, Y = (v) => oy + (v - base.top) * k;
  for (const el of root.querySelectorAll(".box-layer *")) {
    const mix = getComputedStyle(el.closest(".box-layer")).mixBlendMode;
    g.globalCompositeOperation = mix === "normal" ? "source-over" : mix;
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    const lw = parseFloat(cs.borderLeftWidth) || 0;
    if (!r.width || !r.height || cs.display === "none" || cs.visibility === "hidden") continue;
    g.globalAlpha = Number(cs.opacity) || 1;
    const bg = cs.backgroundColor, bw = parseFloat(cs.borderTopWidth) || 0;
    if (bg && !/rgba\(.*,\s*0\)$|transparent/.test(bg)) { g.fillStyle = bg; g.fillRect(X(r.left), Y(r.top), r.width * k, r.height * k); }
    else if (cs.backgroundImage.includes("gradient") && bw) { g.fillStyle = cs.borderTopColor; g.globalAlpha *= 0.14; g.fillRect(X(r.left), Y(r.top), r.width * k, r.height * k); g.globalAlpha = Number(cs.opacity) || 1; }
    if (bw && cs.borderTopStyle !== "none") {
      g.strokeStyle = cs.borderTopColor; g.lineWidth = bw * k;
      g.setLineDash(cs.borderTopStyle === "dashed" ? [4 * k, 3 * k] : cs.borderTopStyle === "dotted" ? [1.5 * k, 2.5 * k] : []);
      g.strokeRect(X(r.left) + (bw * k) / 2, Y(r.top) + (bw * k) / 2, r.width * k - bw * k, r.height * k - bw * k);
      g.setLineDash([]);
    }
    if (lw && !bw && cs.borderLeftStyle !== "none") {
      g.strokeStyle = cs.borderLeftColor; g.lineWidth = lw * k;
      g.setLineDash(cs.borderLeftStyle === "dashed" ? [4 * k, 3 * k] : cs.borderLeftStyle === "dotted" ? [1.5 * k, 2.5 * k] : []);
      g.beginPath(); g.moveTo(X(r.left) + (lw * k) / 2, Y(r.top)); g.lineTo(X(r.left) + (lw * k) / 2, Y(r.bottom)); g.stroke(); g.setLineDash([]);
    }
    for (const n of el.childNodes) {
      if (n.nodeType !== 3 || !n.textContent.trim()) continue;
      const range = document.createRange(); range.selectNodeContents(n);
      const t = range.getBoundingClientRect();
      g.font = `${cs.fontWeight} ${parseFloat(cs.fontSize) * k}px ${cs.fontFamily}`;
      g.fillStyle = cs.color; g.textAlign = "left"; g.textBaseline = "middle";
      g.fillText(n.textContent.trim(), X(t.left), Y(t.top + t.height / 2));
    }
  }
  g.globalAlpha = 1; g.globalCompositeOperation = "source-over";
  for (const svg of root.querySelectorAll("svg.draw-layer")) {
    const r = svg.getBoundingClientRect();
    if (!r.width || !svg.childElementCount) continue;
    const copy = svg.cloneNode(true), from = svg.querySelectorAll("*"), to = copy.querySelectorAll("*");
    from.forEach((el, i) => {
      const cs = getComputedStyle(el);
      for (const prop of ["mix-blend-mode", "fill", "stroke", "stroke-width", "stroke-dasharray", "opacity", "fill-opacity", "stroke-opacity", "font-size", "font-family", "font-weight", "text-anchor", "dominant-baseline", "display"]) to[i].style.setProperty(prop, cs.getPropertyValue(prop));
    });
    copy.setAttribute("xmlns", "http://www.w3.org/2000/svg");
    copy.setAttribute("width", r.width); copy.setAttribute("height", r.height);
    const img = new Image();
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(new XMLSerializer().serializeToString(copy));
    try { await img.decode(); const mix = getComputedStyle(svg).mixBlendMode; g.globalCompositeOperation = mix === "normal" ? "source-over" : mix; g.drawImage(img, X(r.left), Y(r.top), r.width * k, r.height * k); } catch { /* skip drawings that can't be copied */ }
    g.globalCompositeOperation = "source-over";
  }
  g.restore();
}

// A downloaded picture of the chart, framed like a shared chart: a title line with the market, timeframe and the
// last candle's prices, a big faint timeframe and market in the middle, the drawings and boxes, and a footer with
// the market and time on the left and the APEX logo on the right.
async function stampPicture(shot) {
  const k = shot.width / chartEl.clientWidth, pad = 14 * k, foot = 64 * k;
  const out = document.createElement("canvas");
  out.width = shot.width + 2 * pad; out.height = shot.height + pad + foot;
  const g = out.getContext("2d");
  const bg = cssVar("--surface") || "#1a1f1c", ink = cssVar("--text") || "#e6e8e6", muted = cssVar("--muted") || "#8a948e";
  const font = (w, s) => `${w} ${Math.round(s * k)}px Inter, system-ui, -apple-system, "Segoe UI", sans-serif`;
  g.fillStyle = bg; g.fillRect(0, 0, out.width, out.height);
  g.drawImage(shot, pad, pad);
  const plotW = chart.timeScale().width() * k, plotH = (chart.panes()[0]?.getHeight() ?? chartEl.clientHeight) * k;
  // the big faint timeframe and market in the middle
  g.save(); g.globalAlpha = 0.07; g.fillStyle = ink; g.textAlign = "center"; g.textBaseline = "middle";
  g.font = font(700, 84); g.fillText(tfLabel(state.displayMin).replace(/m$/, ""), pad + plotW / 2, pad + plotH / 2 - 44 * k);
  g.font = font(700, 54); g.fillText(marketName(state.symbol), pad + plotW / 2, pad + plotH / 2 + 30 * k);
  g.restore();
  await overlaysOnto(g, chartEl, pad, pad, k);
  // title line: market · timeframe · APEX   O H L C  change, in the candle colours
  const bars = viewBars(), b = bars.at(-1), prev = bars.at(-2);
  g.save();
  g.fillStyle = bg; g.globalAlpha = 0.85; g.fillRect(pad, pad, Math.min(plotW, 560 * k), 30 * k); g.globalAlpha = 1;
  let x = pad + 10 * k;
  const put = (text, color, w = 500, s = 13) => { g.font = font(w, s); g.fillStyle = color; g.fillText(text, x, pad + 15 * k); x += g.measureText(text).width + 6 * k; };
  g.textBaseline = "middle"; g.textAlign = "left";
  put(`${marketName(state.symbol)} · ${tfLabel(state.displayMin).replace(/m$/, "")} · APEX`, ink, 700);
  if (b) {
    const d = decimals(b.close), ch = prev ? b.close - prev.close : 0;
    const tone = cssVar(b.close >= b.open ? "--up" : "--down");
    for (const [l, v] of [["O", b.open], ["H", b.high], ["L", b.low], ["C", b.close]]) { put(l, muted); x -= 4 * k; put(fmt(v, d), tone); }
    put(`${ch >= 0 ? "+" : ""}${fmt(ch, d)} (${ch >= 0 ? "+" : ""}${prev ? ((100 * ch) / prev.close).toFixed(2) : "0.00"}%)`, tone);
  }
  g.restore();
  // footer: market, timeframe and time on the left; the APEX logo, big, on the right
  const fy = pad + shot.height + foot / 2;
  const when = new Date().toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }).replace(",", "");
  g.textBaseline = "middle";
  g.font = font(600, 15); g.fillStyle = muted; g.textAlign = "left";
  g.fillText(`${marketName(state.symbol)} · ${tfLabel(state.displayMin)} · ${when}`, pad, fy);
  g.font = font(800, 32); g.fillStyle = ink; g.textAlign = "right";
  const right = out.width - pad;
  g.fillText("APEX", right, fy + 1 * k);
  const w = g.measureText("APEX").width, s = 34 * k, lx = right - w - s - 10 * k;
  g.translate(lx, fy - s / 2); g.scale(s / 64, s / 64);
  for (const [d, c, o] of LOGO) { g.fillStyle = c || ink; g.globalAlpha = o; g.fill(new Path2D(d)); }
  return out;
}
const smallScreen = matchMedia("(max-width: 700px)").matches; // a phone: more candles, less empty room beside them
const chart = createChart(LW, chartEl, {
  autoSize: true,
  layout: { background: { color: "#0c1018" }, textColor: "#8b98a8", panes: { separatorColor: "#232d3a" } },
  grid: { vertLines: { color: "#161e2a" }, horzLines: { color: "#161e2a" } },
  rightPriceScale: { borderColor: "#232d3a" },
  // Zooming out stops at the first candle instead of leaving empty room on the left that squashes the candles.
  timeScale: { borderColor: "#232d3a", timeVisible: true, secondsVisible: false, fixLeftEdge: true, lockVisibleTimeRangeOnResize: true, ...(smallScreen ? { rightOffset: 16, barSpacing: 4.5 } : { rightOffset: 30 }) },
  crosshair: { mode: LW.CrosshairMode.Normal },
  // Like the big chart platforms: a flick keeps the chart gliding, with a mouse too; the wheel zooms at the pointer,
  // a sideways trackpad swipe pans, dragging the time or price scale zooms it, a double click on a scale fits it again.
  kineticScroll: { mouse: true, touch: true },
  handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: { time: true, price: true }, axisDoubleClickReset: { time: true, price: true } },
});
// Smaller price and time labels on laptop screens (same sizes as the compact rule in style.css).
const compactScreen = matchMedia("(min-width: 901px) and (max-width: 1500px), (min-width: 901px) and (max-height: 800px)");
const sizeChartText = () => chart.applyOptions({ layout: { fontSize: compactScreen.matches ? 11 : 12 } });
compactScreen.addEventListener("change", sizeChartText);
sizeChartText();
const candleSeries = chart.addSeries(LW.CandlestickSeries, {
  upColor: "#36d399", downColor: "#f2545b", borderVisible: false, wickUpColor: "#36d399", wickDownColor: "#f2545b",
});
const volumeSeries = chart.addSeries(LW.HistogramSeries, { priceFormat: { type: "volume" }, priceScaleId: "vol", lastValueVisible: false, priceLineVisible: false });
chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.85, bottom: 0 } });
// The APEX score stays off the chart (it is in the top bar): kept as a hidden series so the code that feeds it still works.
const scoreSeries = chart.addSeries(LW.HistogramSeries, { priceLineVisible: false, lastValueVisible: false, visible: false, priceScaleId: "apex-score" });
chart.priceScale("apex-score").applyOptions({ visible: false });
const markers = LW.createSeriesMarkers(candleSeries, []);

// 5-minute, daily and weekly candles come from the server as they are (they can't be built from
// 15-minute candles); the others are built here from the engine's 15-minute candles.
const VIEW_TF = { 5: "5min" };
const tfLabel = (m) => (m >= 10080 ? "1W" : m >= 1440 ? "1D" : m >= 60 ? `${m / 60}h` : `${m}m`);
function viewBars() {
  const v = state.view;
  if (!state.replay && VIEW_TF[state.displayMin] && v?.symbol === state.symbol && v.min === state.displayMin && v.candles.length) return v.candles;
  return aggregate(state.candles, state.displayMin);
}
// The start of the shown candle that contains time t (daily and weekly candles don't start on round UTC times).
function barStart(t, bars = viewBars()) {
  if (!bars.length || t < bars[0].time) return null;
  let lo = 0, hi = bars.length - 1;
  while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (bars[mid].time <= t) lo = mid; else hi = mid - 1; }
  return bars[lo].time;
}
let viewLoading = false;
async function loadView() {
  const min = state.displayMin, symbol = state.symbol, tf = VIEW_TF[min];
  if (!tf || state.replay || viewLoading) return;
  viewLoading = true;
  const at = Date.now();
  try {
    const { candles } = await api(`/api/candles?symbol=${encodeURIComponent(symbol)}&timeframe=${tf}&limit=3000`);
    if (state.symbol === symbol && state.displayMin === min) state.view = { symbol, min, candles, at };
  } catch (e) { toast("Couldn't load 5m candles, trying again"); }
  viewLoading = false;
}

function renderChart(fit = false) {
  const bars = viewBars();
  const d = decimals(bars.at(-1)?.close ?? 1);
  candleSeries.applyOptions({ priceFormat: { type: "price", precision: d, minMove: 1 / 10 ** d } });
  candleSeries.setData(bars.map(({ time, open, high, low, close }) => ({ time, open, high, low, close })));
  // Spot forex has no real volume (the server sends a constant), so hide the histogram.
  state.noVolume = bars.length > 1 && bars.every((b) => b.volume === bars[0].volume);
  if (state.noVolume) volumeSeries.setData([]);
  else volumeSeries.setData(bars.map((b) => ({ time: b.time, value: b.volume, color: b.close >= b.open ? tint("--up", .25) : tint("--down", .25) })));
  renderSignals();
  renderIndicators();
  if (fit) {
    // A new market (or timeframe): undo any manual zoom or drag of the price axis, which would
    // otherwise keep the old market's price range and leave the chart looking empty.
    chart.priceScale("right").applyOptions({ autoScale: true });
    if (!panes.fit()) {
      chart.timeScale().resetTimeScale();
      chart.timeScale().scrollToRealTime();
    }
  }
  updatePrices();
}

// Scrolling back past the oldest candle brings older ones from MetaTrader, 2,000 at a time, for the chart
// alone (the bot's candles are never touched), without moving what's on screen. About a year at most per
// market; switching market lets them go.
const older = { busy: false, done: new Set() };
chart.timeScale().subscribeVisibleLogicalRangeChange((r) => { if (r && r.from < 15) loadOlder(); });
async function loadOlder() {
  const symbol = state.symbol, key = `${symbol}|${state.loadedAt}`;
  if (older.busy || older.done.has(key) || state.replay || state.meta?.source !== "mt5" || VIEW_TF[state.displayMin] || !state.allCandles.length) return;
  if (state.allCandles.length >= 36000) { older.done.add(key); return; }
  older.busy = true;
  try {
    const res = await api(`/api/candles/older?symbol=${encodeURIComponent(symbol)}&skip=${Math.max(1, state.allCandles.length - 100)}&count=2000`);
    if (state.symbol !== symbol || state.replay || `${symbol}|${state.loadedAt}` !== key) return;
    const first = state.allCandles[0].time, add = (res.candles || []).filter((b) => b.time < first);
    if (!add.length || res.done) older.done.add(key);
    if (add.length) {
      const ts = chart.timeScale(), before = viewBars().length, r = ts.getVisibleLogicalRange();
      state.allCandles = add.concat(state.allCandles);
      state.candles = state.allCandles;
      renderChart(false);
      const shift = viewBars().length - before;
      if (r) ts.setVisibleLogicalRange({ from: r.from + shift, to: r.to + shift });
    }
  } catch { /* no older candles this time: scrolling back again tries again */ } finally { older.busy = false; }
}

function showBar(b) {
  candleSeries.update({ time: b.time, open: b.open, high: b.high, low: b.low, close: b.close });
  if (!state.noVolume) volumeSeries.update({ time: b.time, value: b.volume, color: b.close >= b.open ? tint("--up", .25) : tint("--down", .25) });
}

function knownSignals() {
  if (!state.analysis) return [];
  const last = state.candles.at(-1)?.time ?? 0;
  return state.analysis.series.filter((s) => s.time <= last);
}

function renderSignals() {
  const bars = viewBars();
  const sigs = knownSignals();
  const scoreByBar = new Map();
  for (const s of sigs) { const bt = barStart(s.time, bars); if (s.score != null && bt != null) scoreByBar.set(bt, s.score); }
  scoreSeries.setData([...scoreByBar].map(([time, v]) => ({ time, value: v, color: v >= 0 ? tint("--up", .7) : tint("--down", .7) })));

  // A marker each time the signal flips into BUY or SELL.
  const out = [];
  let prev = "HOLD", named = 0; // arrows close together share one word, so the words never pile up
  const word = (time, text) => (time - named < 8 * state.displayMin * 60 ? "" : ((named = time), text));
  if (indOn.has("signals")) for (const s of sigs) { // off until asked for: they buried the candles
    if (s.signal !== prev && s.signal !== "HOLD") {
      const time = barStart(s.time, bars);
      if (time != null && out.at(-1)?.time !== time) {
        out.push(s.signal === "BUY"
          ? { time, position: "belowBar", color: cssVar("--up"), shape: "arrowUp", text: word(time, "BUY") }
          : { time, position: "aboveBar", color: cssVar("--down"), shape: "arrowDown", text: word(time, "SELL") });
      }
    }
    prev = s.signal;
  }
  // Past trades are not drawn on the chart (they cluttered it); they are listed in the Account tab.
  out.sort((a, b) => a.time - b.time);
  markers.setMarkers(out);
}

chart.subscribeCrosshairMove((p) => {
  const bar = p?.seriesData?.get(candleSeries) ?? viewBars().at(-1);
  if (!bar) return;
  const d = decimals(bar.close);
  $("legend").innerHTML = `<b>${state.symbol ?? ""}</b> O ${fmt(bar.open, d)} H ${fmt(bar.high, d)} L ${fmt(bar.low, d)} C ${fmt(bar.close, d)}`;
});

// ------------------------------------------------------------------ look: light/dark and the person's own colors

const CANDLES = [
  ["Classic (blue / hollow)", "classic"],
  ["Green / red", "#089981", "#f23645"],
  ["Blue / grey", "#2962ff", "#787b86"],
  ["Teal / orange", "#26a69a", "#ff7043"],
  ["Blue / red", "#3d7bfd", "#e5484d"],
  ["Green / purple", "#22c55e", "#a855f7"],
  ["Black / white", "#131722", "#b2b5be"],
];
const ACCENTS = ["#4c7dff", "#7c5cff", "#0ea5e9", "#14b8a6", "#f59e0b", "#ec4899"];
// "classic": the look of the big charting sites: solid blue rising candles and hollow falling ones.
const lookDefault = { theme: "light", up: null, down: null, accent: null, candles: "classic" };
let look = { ...lookDefault, theme: localStorage.getItem("apex-theme") || "light" };
try { Object.assign(look, JSON.parse(localStorage.getItem("apex-look")) || {}); } catch { /* keep defaults */ }

function applyLook(changes = {}) {
  Object.assign(look, changes);
  localStorage.setItem("apex-look", JSON.stringify(look));
  localStorage.setItem("apex-theme", look.theme);
  const root = document.documentElement;
  root.dataset.theme = look.theme;
  for (const k of ["up", "down", "accent"]) {
    if (look[k]) root.style.setProperty(`--${k}`, look[k]);
    else root.style.removeProperty(`--${k}`);
  }
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", cssVar("--bar")); // the phone's own bar at the top
  root.toggleAttribute("data-accent", !!look.accent); // theme.css: a picked highlight color also shows on the black bars
  // Black or white text on the buy, sell and highlight colors, whichever reads better on the picked color.
  for (const k of ["up", "down", "accent"]) {
    const [r, g, b] = (cssVar(`--${k}`).match(/[0-9a-f]{2}/gi) || []).map((x) => (parseInt(x, 16) / 255) ** 2.2);
    root.style.setProperty(`--on-${k}`, 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.3 ? "#0b0f14" : "#ffffff");
  }
  const light = look.theme === "light", minimal = look.theme === "minimal";
  const up = cssVar("--up"), down = cssVar("--down");
  chart.applyOptions({
    layout: { background: { color: cssVar("--bg") }, textColor: cssVar("--muted"), fontFamily: getComputedStyle(document.body).fontFamily, panes: { separatorColor: cssVar("--line") } },
    grid: { vertLines: { visible: !minimal, color: light ? "#f3f3f1" : "#1a1d21" }, horzLines: { visible: !minimal, color: light ? "#f3f3f1" : "#1a1d21" } },
    rightPriceScale: { borderColor: cssVar("--line") },
    timeScale: { borderColor: cssVar("--line") },
  });
  // Black/white candles: draw rising candles hollow so they still read on a white chart.
  const hollow = look.up && look.up.toLowerCase() === "#131722";
  if (minimal && look.candles === "classic") {
    // Minimal look: quiet candles, off-white up and grey-green down, so drawings and levels stand out.
    candleSeries.applyOptions({ upColor: "#e6e8e6", downColor: "#4a5550", borderVisible: false, wickUpColor: "#e6e8e6", wickDownColor: "#4a5550" });
  } else if (look.candles === "classic") {
    // Only the candles change: buy/sell buttons and profit keep their green and red.
    const ink = light ? "#131722" : "#d1d4dc", blue = light ? "#1e3fae" : "#3d6bff";
    candleSeries.applyOptions({ upColor: blue, downColor: cssVar("--bg"), borderVisible: true, borderUpColor: blue, borderDownColor: ink, wickUpColor: ink, wickDownColor: ink });
  } else {
    candleSeries.applyOptions({
      upColor: hollow && light ? "#ffffff" : up, downColor: down, borderVisible: hollow, borderUpColor: up, borderDownColor: down,
      wickUpColor: up, wickDownColor: down,
    });
  }
  // On first load the rest of the page isn't set up yet; later changes redraw everything in the new colors.
  try { if (state.candles?.length) renderChart(); drawPositionLines(); } catch { /* still starting up */ }
  renderLookMenu();
  try { panes.look(); } catch { /* still starting up */ }
}

const lookMenu = document.createElement("div");
lookMenu.className = "look-menu hidden";
document.body.appendChild(lookMenu);
// A colour field sends a new colour many times a second while it is dragged: only the newest one per frame counts.
const perFrame = (fn) => {
  let latest = null;
  return (...args) => {
    if (!latest) requestAnimationFrame(() => { const a = latest; latest = null; fn(...a); });
    latest = args;
  };
};
// Built once, then only marked: replacing a colour field while its picker is open closes the picker.
function renderLookMenu() {
  const cur = (k) => (look[k] || cssVar(`--${k}`)).toLowerCase();
  if (lookMenu.firstElementChild) {
    for (const b of lookMenu.querySelectorAll(".lm-theme button")) b.classList.toggle("on", b.dataset.theme === look.theme);
    for (const b of lookMenu.querySelectorAll(".lm-candles button")) b.classList.toggle("on", b.dataset.classic ? look.candles === "classic" : look.candles !== "classic" && cur("up") === b.dataset.up && cur("down") === b.dataset.down);
    for (const b of lookMenu.querySelectorAll(".lm-accents button")) b.classList.toggle("on", b.dataset.accent === cur("accent"));
    for (const i of lookMenu.querySelectorAll("[data-pick]")) if (i.value !== cur(i.dataset.pick)) i.value = cur(i.dataset.pick);
    return;
  }
  lookMenu.innerHTML = `
    <div class="lm-row"><b>Look</b><button class="lm-x" data-act="close" aria-label="Close">✕</button></div>
    <div class="seg lm-theme">
      <button data-theme="light" class="${look.theme === "light" ? "on" : ""}">☀ Light</button>
      <button data-theme="dark" class="${look.theme === "dark" ? "on" : ""}">☾ Dark</button>
      <button data-theme="minimal" class="${look.theme === "minimal" ? "on" : ""}" title="Near-black, quiet candles, no grid">◐ Minimal</button>
    </div>
    <h4>Candles</h4>
    <div class="lm-candles">${CANDLES.map(([name, u, d]) => u === "classic" ? `
      <button data-classic="1" class="${look.candles === "classic" ? "on" : ""}" title="${name}">
        <i style="background:#1e3fae"></i><i style="background:#fff;border-color:#131722"></i><span>Classic</span></button>` : `
      <button data-up="${u}" data-down="${d}" class="${look.candles !== "classic" && cur("up") === u && cur("down") === d ? "on" : ""}" title="${name}">
        <i style="background:${u}"></i><i style="background:${d}"></i><span>${name}</span></button>`).join("")}
    </div>
    <div class="lm-custom">
      <label>Rising <input type="color" data-pick="up" value="${cur("up")}"></label>
      <label>Falling <input type="color" data-pick="down" value="${cur("down")}"></label>
    </div>
    <h4>Highlight color</h4>
    <div class="lm-accents">${ACCENTS.map((c) => `<button data-accent="${c}" class="${cur("accent") === c ? "on" : ""}" style="background:${c}" aria-label="${c}"></button>`).join("")}
      <input type="color" data-pick="accent" value="${cur("accent")}" title="Any color">
    </div>
    <button class="ghost lm-reset" data-act="reset">Back to the original colors</button>`;
}
lookMenu.addEventListener("click", (e) => {
  e.stopPropagation(); // the outside-click check below must not see this click
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.act === "close") lookMenu.classList.add("hidden");
  else if (b.dataset.act === "reset") applyLook({ up: null, down: null, accent: null, candles: "classic" });
  else if (b.dataset.theme) { if (b.dataset.theme !== look.theme) reveal(() => applyLook({ theme: b.dataset.theme }), lookMenu.classList.contains("hidden") ? $("theme") : b); }
  else if (b.dataset.classic) applyLook({ candles: "classic" });
  else if (b.dataset.up) applyLook({ up: b.dataset.up, down: b.dataset.down, candles: null });
  else if (b.dataset.accent) applyLook({ accent: b.dataset.accent });
});
const pickLook = perFrame((k, color) => applyLook({ [k]: color, ...(k === "accent" ? {} : { candles: null }) }));
lookMenu.addEventListener("input", (e) => { const k = e.target.dataset.pick; if (k) pickLook(k, e.target.value); });
$("theme").addEventListener("click", (e) => {
  e.stopPropagation();
  lookMenu.style.top = `${document.querySelector(".topbar").getBoundingClientRect().bottom + 6}px`;
  lookMenu.classList.toggle("hidden");
});
document.addEventListener("click", (e) => { if (!lookMenu.contains(e.target) && e.target !== $("theme")) lookMenu.classList.add("hidden"); });
applyLook();
// The charts draw their own text: once the page's typeface has arrived, draw it again.
document.fonts?.load('12px "Archivo Variable"').then(() => applyLook()).catch(() => { /* the system font stays */ });

// Drawing tools (trend line, rectangle, long/short position, ruler, text...), kept per market.
let barsMemo = { key: "", bars: [] };
const displayBars = () => {
  const k = `${state.symbol}|${state.displayMin}|${state.candles.length}|${state.candles.at(-1)?.time}`;
  if (k !== barsMemo.key || VIEW_TF[state.displayMin]) barsMemo = { key: k, bars: viewBars() };
  return barsMemo.bars;
};
const drawing = initDrawing({
  chart, series: candleSeries, wrap: $("panes"), chartEl, bars: displayBars,
  symbol: () => state.symbol, minutes: () => state.displayMin, toast, decimals, timeframes: () => TFS,
  onAlert: (p) => { const d = decimals(p); addAlert(state.symbol, +p.toFixed(d)); },
  // Long and short boxes: lots and money at the trade bar's risk % of the practice account.
  onSize: {
    pct: () => Math.min(+$("risk").value || 1, 100 * (state.config?.risk?.max_risk_per_trade ?? 0.02)),
    key(entry, stop) { return state.symbol && !watchOnly.has(state.symbol) ? `${state.symbol}|${entry}|${stop}|${this.pct()}|${Math.round(account.equity() / 50)}` : null; },
    async ask(entry, stop) {
      const symbol = state.symbol, z = await api("/api/risk/size", { symbol, equity: account.equity(), entry, stop, risk_pct: this.pct() });
      return z.too_small || !z.volume ? null : { lots: fmt(z.volume / contractSize(symbol), 2), cash: z.risk_cash };
    },
  },
});

// ------------------------------------------------------------------ indicators (drawn on the chart, worked out in the page)

const IND = {
  ema9: { name: "EMA 9", group: "Moving averages", color: "#f5a623" },
  ema20: { name: "EMA 20", group: "Moving averages", color: "#2962ff" },
  ema50: { name: "EMA 50", group: "Moving averages", color: "#9c27b0" },
  ema200: { name: "EMA 200", group: "Moving averages", color: "#e91e63" },
  sma20: { name: "SMA 20", group: "Moving averages", color: "#00897b" },
  sma50: { name: "SMA 50", group: "Moving averages", color: "#795548" },
  bb: { name: "Bollinger Bands (20, 2)", group: "Bands and levels", color: "#2196f3" },
  vwap: { name: "VWAP (resets daily)", group: "Bands and levels", color: "#ff6d00" },
  pdhl: { name: "Previous day high / low", group: "Bands and levels", color: "#787b86" },
  rsi: { name: "RSI 14", group: "Below the chart", color: "#7e57c2", pane: true },
  macd: { name: "MACD (12, 26, 9)", group: "Below the chart", color: "#2962ff", pane: true },
  stoch: { name: "Stochastic (14, 3)", group: "Below the chart", color: "#00897b", pane: true },
  atr: { name: "ATR 14", group: "Below the chart", color: "#ff6d00", pane: true },
  kzp: { name: "KZP [TFO]: ICT killzones and pivots", group: "From TradingView", smc: true, set: true },
  fx4: { name: "FX4°: day, accumulation and Asian ranges", group: "From TradingView", smc: true, set: true },
  volume: { name: "Volume", group: "Below the chart", color: "#787b86" },
  signals: { name: "Past BUY and SELL signals: arrows", group: "APEX", smc: true },
  smc_bos: { name: "BOS / CHoCH", group: "Smart money (drawn for you)", color: "#7c9cff", smc: true },
  smc_liq: { name: "Liquidity: EQH/EQL, PDH/PDL, Asia, sweeps", group: "Smart money (drawn for you)", color: "#f5a623", smc: true },
  smc_fvg: { name: "Fair value gaps and IFVGs", group: "Smart money (drawn for you)", color: "#26a69a", smc: true },
  smc_ob: { name: "Order blocks", group: "Smart money (drawn for you)", color: "#ab47bc", smc: true },
};
// Colours chosen in the Indicators menu (swatches are colour pickers), kept on this device.
const SMC_COLORS = {
  kzp: [], fx4: [], signals: [],
  smc_bos: [["bull", "Up", "#26a69a"], ["bear", "Down", "#ef5350"]],
  smc_liq: [["liq", "Lines", "#f5a623"]],
  smc_fvg: [["fbull", "Bullish", "#26a69a"], ["fbear", "Bearish", "#ef5350"]],
  smc_ob: [["obull", "Demand", "#7c9cff"], ["obear", "Supply", "#ce93d8"]],
};
const indColors = JSON.parse(localStorage.getItem("apex-ind-colors") || "{}");
const indColor = (id) => indColors[id] || IND[id]?.color;
function applySmcColors() {
  const root = document.documentElement.style;
  for (const list of Object.values(SMC_COLORS)) for (const [k, , def] of list) root.setProperty(`--smc-${k}`, indColors[`smc:${k}`] || def);
  root.setProperty("--smc-alpha", `${indColors["smc:alpha"] ?? 16}%`);
}
const indOn = new Set(JSON.parse(localStorage.getItem("apex-indicators") || '["volume"]'));
if (!localStorage.getItem("apex-clean-chart")) { // once: these two name the same highs and lows as the killzones, on top of them
  localStorage.setItem("apex-clean-chart", "1");
  if (indOn.delete("smc_liq")) indOn.add("kzp");
  if (indOn.delete("smc_ses")) indOn.add("kzp");
  indOn.delete("smc_bos");
  localStorage.setItem("apex-indicators", JSON.stringify([...indOn]));
}
const indSeries = {}; // id -> [series...]
const ema = (v, n) => { const k = 2 / (n + 1); const out = []; let e; v.forEach((x, i) => { e = i === 0 ? x : x * k + e * (1 - k); out.push(i >= n - 1 ? e : null); }); return out; };
const sma = (v, n) => { const out = []; let s = 0; v.forEach((x, i) => { s += x; if (i >= n) s -= v[i - n]; out.push(i >= n - 1 ? s / n : null); }); return out; };
const stdev = (v, n, m) => v.map((_, i) => { if (i < n - 1) return null; let s = 0; for (let j = i - n + 1; j <= i; j++) s += (v[j] - m[i]) ** 2; return Math.sqrt(s / n); });
function rsi(v, n = 14) {
  const out = [null]; let up = 0, dn = 0;
  for (let i = 1; i < v.length; i++) {
    const d = v[i] - v[i - 1], u = Math.max(d, 0), w = Math.max(-d, 0);
    if (i <= n) { up += u / n; dn += w / n; out.push(i === n ? 100 - 100 / (1 + up / (dn || 1e-12)) : null); continue; }
    up = (up * (n - 1) + u) / n; dn = (dn * (n - 1) + w) / n;
    out.push(100 - 100 / (1 + up / (dn || 1e-12)));
  }
  return out;
}
function indicatorData(id, b) {
  const c = b.map((x) => x.close), t = b.map((x) => x.time);
  const pts = (vals) => vals.map((v, i) => (v == null || !Number.isFinite(v) ? { time: t[i] } : { time: t[i], value: v }));
  if (id.startsWith("ema")) return [pts(ema(c, +id.slice(3)))];
  if (id.startsWith("sma")) return [pts(sma(c, +id.slice(3)))];
  if (id === "bb") { const m = sma(c, 20), s = stdev(c, 20, m); return [pts(m), pts(m.map((x, i) => x == null ? null : x + 2 * s[i])), pts(m.map((x, i) => x == null ? null : x - 2 * s[i]))]; }
  if (id === "vwap") {
    let day = null, pv = 0, vol = 0;
    const out = b.map((x) => { const d = Math.floor(x.time / 86400); if (d !== day) { day = d; pv = 0; vol = 0; } const w = x.volume || 1; pv += ((x.high + x.low + x.close) / 3) * w; vol += w; return pv / vol; });
    return [pts(out)];
  }
  if (id === "pdhl") {
    const days = new Map(); for (const x of b) { const d = Math.floor(x.time / 86400); const r = days.get(d) || { h: -Infinity, l: Infinity }; r.h = Math.max(r.h, x.high); r.l = Math.min(r.l, x.low); r.n = (r.n || 0) + 1; days.set(d, r); }
    const before = previousDays(days), prev = (x) => days.get(before.get(Math.floor(x.time / 86400)));
    return [pts(b.map((x) => prev(x)?.h)), pts(b.map((x) => prev(x)?.l))];
  }
  if (id === "rsi") return [pts(rsi(c))];
  if (id === "macd") {
    const f = ema(c, 12), s = ema(c, 26), m = f.map((x, i) => (x == null || s[i] == null ? null : x - s[i]));
    const first = m.findIndex((x) => x != null);
    const sig = Array(first).fill(null).concat(ema(m.slice(first), 9));
    const hist = m.map((x, i) => (x == null || sig[i] == null ? null : x - sig[i]));
    return [hist.map((v, i) => (v == null ? { time: t[i] } : { time: t[i], value: v, color: v >= 0 ? tint("--up", .55) : tint("--down", .55) })), pts(m), pts(sig)];
  }
  if (id === "stoch") {
    const k = b.map((x, i) => { if (i < 13) return null; let hi = -Infinity, lo = Infinity; for (let j = i - 13; j <= i; j++) { hi = Math.max(hi, b[j].high); lo = Math.min(lo, b[j].low); } return hi > lo ? (100 * (x.close - lo)) / (hi - lo) : 50; });
    const ks = sma(k.map((x) => x ?? 0), 3).map((x, i) => (k[i] == null || i < 15 ? null : x));
    const ds = sma(ks.map((x) => x ?? 0), 3).map((x, i) => (ks[i] == null || i < 17 ? null : x));
    return [pts(ks), pts(ds)];
  }
  if (id === "atr") {
    const tr = b.map((x, i) => (i ? Math.max(x.high - x.low, Math.abs(x.high - b[i - 1].close), Math.abs(x.low - b[i - 1].close)) : x.high - x.low));
    return [pts(rsiLikeAvg(tr, 14))];
  }
  return [];
}
function rsiLikeAvg(v, n) { const out = []; let a = 0; v.forEach((x, i) => { a = i < n ? a + x / n : (a * (n - 1) + x) / n; out.push(i >= n - 1 ? a : null); }); return out; }
function makeSeries(id) {
  const spec = IND[id];
  const line = (color, extra = {}, pane = 0) => chart.addSeries(LW.LineSeries, { color, lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, ...extra }, pane);
  if (id === "volume" || spec.smc) return [];
  if (!spec.pane) {
    if (id === "bb") return [line(indColor(id), { lineStyle: LW.LineStyle.Dashed, lineWidth: 1 }), line(indColor(id), { lineWidth: 1 }), line(indColor(id), { lineWidth: 1 })];
    if (id === "pdhl") return [line(cssVar("--up"), { lineStyle: LW.LineStyle.Dotted, lineWidth: 1, title: "PDH" }), line(cssVar("--down"), { lineStyle: LW.LineStyle.Dotted, lineWidth: 1, title: "PDL" })];
    return [line(indColor(id), { title: "" })];
  }
  const pane = chart.panes().length;
  let out;
  if (id === "macd") out = [chart.addSeries(LW.HistogramSeries, { priceLineVisible: false, lastValueVisible: false, title: "MACD" }, pane), line("#2962ff", {}, pane), line("#ff6d00", {}, pane)];
  else if (id === "stoch") out = [line("#2962ff", { title: "Stoch %K", lastValueVisible: true }, pane), line("#ff6d00", {}, pane)];
  else out = [line(indColor(id), { title: spec.name.split(" ")[0], lastValueVisible: true }, pane)];
  if (id === "rsi" || id === "stoch") for (const lvl of [70, 30].map((v) => (id === "stoch" ? (v === 70 ? 80 : 20) : v))) out[0].createPriceLine({ price: lvl, color: cssVar("--muted"), lineStyle: LW.LineStyle.Dashed, lineWidth: 1, axisLabelVisible: false });
  chart.panes()[pane]?.setHeight(90);
  return out;
}
// A change made on your other device (apex/web/sync.js): drawings and indicators follow at once.
onSynced((keys) => {
  if (keys.some((k) => k === `apex-drawings:${state.symbol}`)) drawing.load();
  if (keys.includes("apex-draw-opts")) drawing.reloadOpts(); // a look picked on another device
  let ind = false;
  if (keys.includes("apex-indicators")) {
    const on = new Set(JSON.parse(localStorage.getItem("apex-indicators") || "[]"));
    for (const id of [...indOn]) if (!on.has(id)) { indOn.delete(id); indSeries[id]?.forEach((s) => chart.removeSeries(s)); delete indSeries[id]; }
    for (const id of on) indOn.add(id);
    ind = true;
  }
  if (keys.includes("apex-ind-colors")) {
    for (const k of Object.keys(indColors)) delete indColors[k];
    Object.assign(indColors, JSON.parse(localStorage.getItem("apex-ind-colors") || "{}"));
    for (const k of Object.keys(indSeries)) if (!IND[k]?.smc) { indSeries[k].forEach((s) => chart.removeSeries(s)); delete indSeries[k]; }
    applySmcColors();
    ind = true;
  }
  if (keys.includes("apex-ind-set")) {
    for (const k of Object.keys(overSets)) delete overSets[k];
    Object.assign(overSets, JSON.parse(localStorage.getItem("apex-ind-set") || "{}"));
    overRev++;
    ind = true;
  }
  if (ind) { renderIndicators(); renderIndMenu(); renderSignals(); drawBoxes(); }
});
function renderIndicators() {
  const b = viewBars();
  for (const id of Object.keys(IND)) {
    const want = indOn.has(id);
    if (!want && indSeries[id]) { indSeries[id].forEach((s) => chart.removeSeries(s)); delete indSeries[id]; }
    if (want && !indSeries[id]) indSeries[id] = makeSeries(id);
    if (want && b.length) indicatorData(id, b).forEach((data, i) => indSeries[id][i]?.setData(data));
  }
  volumeSeries.applyOptions({ visible: indOn.has("volume") });
}
const GEAR = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M6.2 3.5h7.6L17.5 10l-3.7 6.5H6.2L2.5 10z"/><circle cx="10" cy="10" r="2.6"/></svg>';
const indMenu = document.createElement("div");
indMenu.className = "look-menu ind-menu hidden";
document.body.appendChild(indMenu);
function renderIndMenu() {
  const groups = {};
  for (const [id, s] of Object.entries(IND)) (groups[s.group] ??= []).push([id, s]);
  indMenu.innerHTML = `<div class="lm-row"><b>Indicators</b><button class="lm-x" data-act="close" aria-label="Close">✕</button></div>` +
    Object.entries(groups).map(([g, list]) => `<h4>${g}</h4>${list.map(([id, s]) => `<div class="ind-row"><label><input type="checkbox" data-ind="${id}" ${indOn.has(id) ? "checked" : ""}>${s.name}</label><span class="ind-colors">${
      (SMC_COLORS[id] || [[null, "Colour", indColor(id)]]).map(([k, name, def]) => `<input type="color" title="${name}: tap to change" aria-label="${s.name} ${name} colour" data-color="${k ? `smc:${k}` : id}" value="${k ? indColors[`smc:${k}`] || def : indColor(id)}">`).join("")}${s.set ? `<button class="ind-gear" data-gear="${id}" title="Settings" aria-label="${s.name}: settings">${GEAR}</button>` : ""}</span></div>`).join("")}`).join("") +
    `<h4>Smart money boxes</h4><label class="ind-row">Fill <input type="range" min="5" max="45" step="1" data-alpha value="${indColors["smc:alpha"] ?? 16}"></label>` +
    `<button class="ghost ind-reset" data-act="reset-colors">Reset colours</button>`;
}
indMenu.addEventListener("click", (e) => {
  e.stopPropagation();
  if (e.target.closest("[data-act=close]")) indMenu.classList.add("hidden");
  const gear = e.target.closest("[data-gear]")?.dataset.gear;
  if (gear) { indMenu.classList.add("hidden"); indSettings(gear); }
  if (e.target.closest("[data-act=reset-colors]")) { for (const k of Object.keys(indColors)) delete indColors[k]; saveColors(); renderIndMenu(); }
});
function saveColors(id) {
  localStorage.setItem("apex-ind-colors", JSON.stringify(indColors));
  applySmcColors();
  // lines take a new colour by being made again
  for (const k of id ? [id] : Object.keys(indSeries)) if (indSeries[k] && !IND[k]?.smc) { indSeries[k].forEach((s) => chart.removeSeries(s)); delete indSeries[k]; }
  renderIndicators();
  drawBoxes();
}
const pickInd = perFrame((c, color) => { indColors[c] = color; saveColors(c.startsWith("smc:") ? null : c); });
indMenu.addEventListener("input", (e) => {
  const c = e.target.dataset.color;
  if (c) pickInd(c, e.target.value);
  if (e.target.dataset.alpha != null) { indColors["smc:alpha"] = +e.target.value; saveColors(); }
});
indMenu.addEventListener("change", (e) => {
  const id = e.target.dataset.ind; if (!id) return;
  if (e.target.checked) indOn.add(id); else indOn.delete(id);
  localStorage.setItem("apex-indicators", JSON.stringify([...indOn]));
  renderIndicators();
  if (id === "signals") renderSignals();
  drawBoxes();
});
$("ind-btn").addEventListener("click", (e) => {
  e.stopPropagation();
  renderIndMenu();
  indMenu.style.top = `${document.querySelector(".topbar").getBoundingClientRect().bottom + 6}px`;
  indMenu.classList.toggle("hidden");
  lookMenu.classList.add("hidden");
});
document.addEventListener("click", (e) => { if (!indMenu.contains(e.target)) indMenu.classList.add("hidden"); });
applySmcColors();

// ------------------------------------------------------------------ quick bar on top of the chart

const chartBar = document.createElement("div");
chartBar.className = "chart-bar";
chartBar.innerHTML = `
  <div class="cb-tf"><button data-cb="tf" title="Candle size"><b id="cb-tf-label">15m</b> ▾</button>
    <div class="cb-menu hidden">${[5, 15, 30, 60, 240].map((m) => `<button data-tfmin="${m}">${tfLabel(m)}</button>`).join("")}</div></div>
  <span class="cb-sep"></span>
  <button data-cb="ind" title="Indicators"><i>ƒx</i></button>
  <button data-cb="undo" title="Undo drawing (Ctrl+Z)"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M7 4 3.5 7.5 7 11M4 7.5h7.5a4.5 4.5 0 0 1 0 9H8"/></svg></button>
  <button data-cb="fit" title="Back to the latest candles"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3 10h10M9.5 6 13.5 10l-4 4M17 4v12"/></svg></button>
  <button data-cb="replay" title="Bar replay: pick a candle and trade forward from it"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 4v12M8 6l7 4-7 4z"/></svg></button>
  <button data-cb="full" title="Full screen"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3 7V3h4M13 3h4v4M17 13v4h-4M7 17H3v-4"/></svg></button>
  <button data-cb="shot" title="Save a picture of the chart"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3 6.5h3L7.5 4h5L14 6.5h3v10H3z"/><circle cx="10" cy="11" r="3"/></svg></button>`;
chartEl.parentElement.appendChild(chartBar);
chartBar.addEventListener("click", (e) => {
  e.stopPropagation();
  const b = e.target.closest("button"); if (!b) return;
  const menu = chartBar.querySelector(".cb-menu");
  if (b.dataset.cb === "tf") { menu.classList.toggle("hidden"); return; }
  menu.classList.add("hidden");
  if (b.dataset.tfmin) document.querySelector(`#tf button[data-tf="${b.dataset.tfmin}"]`)?.click();
  else if (b.dataset.cb === "ind") $("ind-btn").click();
  else if (b.dataset.cb === "undo") drawing.undo();
  else if (b.dataset.cb === "replay") startSelectBar();
  else if (b.dataset.cb === "fit") { chart.priceScale("right").applyOptions({ autoScale: true }); chart.timeScale().scrollToRealTime(); }
  else if (b.dataset.cb === "full") {
    const el = $("panes");
    if (document.fullscreenElement) document.exitFullscreen(); else el.requestFullscreen?.().catch(() => toast("Full screen isn't available here"));
  } else if (b.dataset.cb === "shot") {
    stampPicture(chart.takeScreenshot()).then((pic) => {
      const a = document.createElement("a");
      a.href = pic.toDataURL("image/png");
      a.download = `${marketName(state.symbol)}-${new Date().toISOString().slice(0, 16).replace(":", "")}.png`;
      a.click();
    }).catch((e) => toast(`Couldn't make the picture: ${e.message || e}`));
  }
});
document.addEventListener("click", () => chartBar.querySelector(".cb-menu").classList.add("hidden"));
// One, two, three or four markets on the screen.
let chartsShown = 1;
markChart(chartEl.parentElement, chart);
const panes = initPanes({
  mark: markChart, LW, chart, series: candleSeries, root: $("panes"), main: chartEl.parentElement, button: $("layout-btn"),
  base: () => BASE_MIN, api, aggregate, decimals, fmt, tfLabel,
  current: () => ({ symbol: state.symbol, min: state.displayMin, rows: state.candles, bars: viewBars() }),
  // With three or more charts the score pane goes (the score is in the top bar) and so does the side
  // panel, until it is opened again: the candles need the room.
  arranged: (n) => {
    const few = n < 3;
    if (!few && chartsShown < 3 && !isPhone()) closePanel();
    chartsShown = n;
  },
  setMin: (min) => document.querySelector(`#tf button[data-tf="${min}"]`)?.click(),
  show: (symbol, min) => {
    document.querySelectorAll("#tf button").forEach((b) => b.classList.toggle("on", +b.dataset.tf === min));
    state.displayMin = min;
    localStorage.setItem("apex-tf", min);
    syncChartBar();
    volumeSeries.setData([]);
    $("symbol").value = symbol;
    localStorage.setItem("apex-symbol", symbol);
    loadSymbol(symbol);
  },
});
function syncChartBar() { $("cb-tf-label").textContent = tfLabel(state.displayMin); }

// ------------------------------------------------------------------ data loading

// On 5m / 1D / 1W charts, fold each live price into the shown candle (and refresh 5m candles).
let viewBusy = false;
// How many candles to ask for to miss none since `at` (the page asleep, the phone locked): at least the last three.
const missedSince = (at, min) => Math.min(6000, Math.max(3, Math.ceil((Date.now() - at) / (min * 60_000)) + 2));
async function updateViewBar(c) {
  const v = state.view;
  if (!v || v.symbol !== state.symbol || v.min !== state.displayMin) {
    // The 5m candles didn't load (say the laptop was busy): keep trying instead of showing 15m ones.
    loadView().then(() => { if (state.view?.min === state.displayMin) renderChart(true); });
    return;
  }
  if (state.displayMin === 5) {
    if (viewBusy) return;
    viewBusy = true;
    try {
      const at = Date.now();
      const { candles } = await api(`/api/candles?symbol=${encodeURIComponent(v.symbol)}&timeframe=5min&limit=${missedSince(v.at, 5)}`);
      if (state.view !== v || v.symbol !== state.symbol || v.min !== state.displayMin || state.replay) return; // another market or candle size by now
      let added = 0;
      for (const n of candles) { const i = v.candles.findLastIndex((x) => x.time === n.time); if (i >= 0) v.candles[i] = n; else if (!v.candles.length || n.time > v.candles.at(-1).time) { v.candles.push(n); added++; } }
      v.at = at;
      if (added > 1) renderChart(); else if (v.candles.length) showBar(v.candles.at(-1)); // the chart can only add one candle at a time
    } catch { /* next time */ } finally { viewBusy = false; }
    return;
  }
  const last = v.candles.at(-1);
  if (!last) return;
  // A new day or week has begun: its candle comes from the server, instead of growing yesterday's for ever.
  if (c.time >= last.time + v.min * 60 && Date.now() - v.at > 60_000) {
    v.at = Date.now();
    loadView().then(() => { if (state.view && state.view !== v && state.view.min === state.displayMin) renderChart(); });
    return;
  }
  last.close = c.close; last.high = Math.max(last.high, c.high); last.low = Math.min(last.low, c.low);
  showBar(last);
}

function onLiveBar(c, closedPrev) {
  if (state.replay) return;
  const last = state.candles.at(-1);
  if (last && last.time === c.time) state.candles[state.candles.length - 1] = c;
  else if (!last || c.time > last.time) state.candles.push(c);
  else return;
  state.allCandles = state.candles;
  if (!VIEW_TF[state.displayMin]) showBar(aggregate(state.candles.slice(-Math.ceil(state.displayMin / BASE_MIN) - 1), state.displayMin).at(-1));
  else updateViewBar(c);
  account.onBar(c);
  updatePrices();
  clearTimeout(onLiveBar.ind); onLiveBar.ind = setTimeout(renderIndicators, 500); // keep indicators on the live candle
  if (closedPrev) analyze(); // a bar closed: re-run the engine
}

function stopLive() {
  const ws = state.ws;
  state.ws = null; // first, so its closing doesn't open a new one
  ws?.close();
  clearInterval(state.poll);
  state.poll = state.pollNow = null;
}

function startLive(symbol, meta) {
  stopLive();
  let fresh = state.loadedAt ?? Date.now(); // up to when this market's candles are complete
  const catchUp = async () => {
    const at = Date.now();
    const { candles } = await api(`/api/candles?symbol=${encodeURIComponent(symbol)}&limit=${missedSince(fresh, BASE_MIN)}`, null, 1, 20_000); // a stalled phone link must not freeze the price: give up and ask again
    if (state.replay || state.symbol !== symbol) return; // switched market while this was in flight
    const before = state.candles.at(-1)?.time;
    candles.forEach((c) => onLiveBar(c, false));
    fresh = at;
    if (state.candles.at(-1)?.time !== before) analyze();
  };
  if (meta.source === "binance") {
    // Real-time crypto ticks straight from Binance's public stream.
    const connect = (again) => {
      const ws = new WebSocket(`wss://stream.binance.com:9443/ws/${meta.ticker.toLowerCase()}@kline_${BASE_MIN}m`);
      ws.onmessage = (ev) => {
        const k = JSON.parse(ev.data).k;
        onLiveBar({ time: k.t / 1000, open: +k.o, high: +k.h, low: +k.l, close: +k.c, volume: +k.v }, k.x);
        if (!again) fresh = Date.now();
      };
      if (again) ws.onopen = () => catchUp().then(() => { again = false; }, () => {}); // what was missed while it was gone
      // Binance drops every stream within a day, and a phone that sleeps loses it: open it again.
      ws.onclose = () => { if (state.ws === ws) setTimeout(() => { if (state.ws === ws) connect(true); }, 5000); };
      state.ws = ws;
    };
    connect(false);
  } else if (meta.source !== "demo" && meta.source !== "csv") {
    // Other feeds: poll the server. MetaTrader runs on the laptop and Deriv has no limit that matters, so ask every 2 seconds; web feeds
    // are cached on the server for 30 seconds, so asking more often would gain nothing.
    let busy = false; // a slow answer must not pile up more requests behind it
    state.pollNow = async () => {
      if (busy || document.hidden || state.replay || state.symbol !== symbol) return;
      busy = true;
      try {
        await Promise.all([catchUp(), refreshQuote(symbol)]);
      } catch { /* keep the last data on a failed poll */ } finally { busy = false; }
    };
    state.poll = setInterval(state.pollNow, ["mt5", "deriv"].includes(meta.source) ? 2_000 : 30_000);
  }
}

// Live bid/ask, so practice trades buy at the ask and sell at the bid like a real account.
const quotes = {};
async function refreshQuote(symbol) {
  try { quotes[symbol] = { ...(await api(`/api/quote?symbol=${encodeURIComponent(symbol)}`, null, 2, 20_000)), at: Date.now() }; } catch { /* keep the old one */ }
  return quotes[symbol];
}

// Asks for a market's candles and signal together, before anything needs them: api() picks the answers up.
const candlesPath = (symbol) => `/api/candles?symbol=${encodeURIComponent(symbol)}&limit=6000&cols=1`;
const warmed = {};
function warm(symbol) {
  if (!symbol || Date.now() - (warmed[symbol] || 0) < 5000) return;
  warmed[symbol] = Date.now();
  const early = (window.apexEarly ??= {}), body = JSON.stringify({ symbol });
  const asks = { [candlesPath(symbol)]: undefined, [`/api/analyze${body}`]: { method: "POST", headers: { "Content-Type": "application/json" }, body } };
  for (const [key, opt] of Object.entries(asks)) {
    if (early[key]) continue;
    const ask = (early[key] = fetch(opt ? "/api/analyze" : key, opt));
    ask.catch(() => {});
    setTimeout(() => { if (early[key] === ask) delete early[key]; }, 10_000); // nobody came for it: too old
  }
}
// With a mouse, from the moment the button goes down (a touch may only be a scroll).
document.addEventListener("pointerdown", (e) => {
  if (e.pointerType !== "mouse" || e.button) return;
  const b = e.target.closest?.("[data-mkt], [data-watch], .pk-list [data-s]"), s = b && (b.dataset.mkt || b.dataset.watch || b.dataset.s);
  if (s && s !== state.symbol) warm(s);
}, { passive: true });
// The chart while a market loads: the old candles step back at once, and the mark shows if it takes a moment.
function chartBusy(text) {
  const wrap = chartEl.parentElement;
  wrap.classList.toggle("loading", !!text);
  if (text) $("chart-load").lastElementChild.textContent = text;
}
// The connection is back after a break: everything on the page at once, instead of when its turn comes.
function refreshAll() {
  if (!state.symbol) return;
  if (state.meta) setModeBadge();
  if (!state.allCandles.length) loadSymbol(state.symbol, true); else state.pollNow?.();
  loadBot(); loadActive();
  if (inView("home")) loadHomeWatch();
  if (inView("watch-list")) loadWatch();
}
// Back in the app after looking away: the price now, not at the next turn of the clock.
document.addEventListener("visibilitychange", () => { if (!document.hidden) { state.pollNow?.(); loadBot(); if (state.symbol && inView("home")) loadHomeWatch(); } });

const SOURCE_LABEL = { binance: "Binance", yahoo: "Yahoo Finance", twelvedata: "Twelve Data", mt5: "MetaTrader 5", deriv: "Deriv" };

const lastSignal = {}; // what the top bar said for each market this visit
const seenCandles = new Map();
// This device's copy of each market's last candles (the last 2,000, up to 8 markets), kept between visits.
const CANDLE_BOX = "apex-candles-v1";
async function keptCandles(symbol) {
  try {
    const r = await Promise.race([caches.match(`/kept/${encodeURIComponent(symbol)}`, { cacheName: CANDLE_BOX }), new Promise((ok) => setTimeout(ok, 300))]);
    const d = r && (await r.json());
    return d && Date.now() - d.at < 7 * 86400_000 && d.candles?.length ? d.candles : null;
  } catch { return null; }
}
let keepTimer = null;
function keepCandles(symbol, candles) {
  if (!window.caches || state.replay) return;
  clearTimeout(keepTimer);
  keepTimer = setTimeout(async () => { // out of the way of the first paint
    try {
      const box = await caches.open(CANDLE_BOX), key = `/kept/${encodeURIComponent(symbol)}`;
      await box.put(key, new Response(JSON.stringify({ at: Date.now(), candles: candles.slice(-2000) }), { headers: { "Content-Type": "application/json" } }));
      const keys = await box.keys();
      for (const k of keys.slice(0, Math.max(0, keys.length - 8))) if (!k.url.endsWith(key)) await box.delete(k);
    } catch { /* private window or no room: next time */ }
  }, 3000);
}
async function loadSymbol(symbol, again = false) {
  // In a bar replay, a new market opens at the same moment, with the same practice balance and trades.
  if (state.replay) for (const t of account.open.filter((x) => x.symbol === state.symbol)) {
    account.close(t.id, account.exitPrice(t, state.candles.at(-1).close), "closed: market changed in the replay");
  }
  // The real practice account goes back in its place meanwhile: saving, pulling and the other markets' watch
  // all work on `account`, and would otherwise write the replay's money over it.
  if (state.replay) {
    state.carry = { at: state.candles.at(-1).time, acct: { balance: account.balance, open: account.open, closed: account.closed } };
    pauseReplay(); state.replay = null; $("replay-bar").classList.add("hidden");
    if (liveAccount) Object.assign(account, liveAccount);
    liveAccount = null;
  }
  clearPlan();
  stopLive();
  state.symbol = symbol;
  warm(symbol);
  chartBusy(`Loading ${marketName(symbol)}`);
  marketPicker.sync();
  document.body.classList.toggle("watch-only", watchOnly.has(symbol));
  panes.changed();
  state.analysis = null;
  $("sltp").textContent = "SL / TP from ATR"; // not the last market's distances
  // The first look at a market can take up to half a minute: say so instead of an empty panel.
  // Until then the top bar shows this market's own last signal, dimmed, and never the last market's prices.
  const known = lastSignal[symbol];
  $("signal-pill").className = known ? `${known.className} old` : "pill";
  $("signal-pill").innerHTML = known ? known.html : "…";
  renderHero(null);
  $("bid").textContent = $("ask").textContent = "-";
  $("spread").textContent = "";
  scoreSeries.setData([]); markers.setMarkers([]);
  $("q-price").textContent = "-"; $("q-change").textContent = "";
  $("tf-scores").innerHTML = ""; $("vote-count").textContent = ""; $("ai-box").innerHTML = "";
  $("odds-box").innerHTML = $("dollar-box").innerHTML = ""; // the last market's odds aren't this one's
  $("vote-bar").innerHTML = "";
  $("votes").innerHTML = `<p class="muted wide">Working out the signal for ${escapeHtml(symbol)}… Right after APEX starts, the first look at a market can take a few minutes.</p>${'<div class="skeleton"></div>'.repeat(10)}`;
  state.candles = []; // never price the new market with the old market's candles
  state.allCandles = [];
  renderAccount(); // drop the old market's position lines right away
  $("mode").className = "badge loading";
  $("mode").textContent = "Loading...";
  state.view = null;
  const viewSoon = VIEW_TF[state.displayMin] ? loadView() : null; // 5m candles come alongside, not after
  // A market looked at a moment ago shows its last candles at once, as a picture only (nothing is priced
  // from them), while the fresh ones load.
  // Opening APEX: the candles this device kept from last time, so the chart is there before the link answers.
  const seen = !state.carry && !VIEW_TF[state.displayMin] && (seenCandles.get(symbol) || await keptCandles(symbol));
  if (seen && state.symbol === symbol && !state.allCandles.length) {
    const bars = aggregate(seen, state.displayMin);
    candleSeries.setData(bars.map(({ time, open, high, low, close }) => ({ time, open, high, low, close })));
    volumeSeries.setData([]);
    chart.priceScale("right").applyOptions({ autoScale: true });
    chartBusy("");
  }
  let meta;
  const asked = Date.now();
  try {
    const res = await api(candlesPath(symbol));
    if (state.symbol !== symbol) return; // the user switched again while loading
    seenCandles.delete(symbol); seenCandles.set(symbol, res.candles);
    keepCandles(symbol, res.candles);
    if (seenCandles.size > 4) seenCandles.delete(seenCandles.keys().next().value); // the last 4 markets only
    state.allCandles = res.candles;
    meta = res.meta;
  } catch (e) {
    if (state.symbol !== symbol) return;
    if (!again) toast(e.message);
    if (state.carry) { state.carry = null; coach?.end(); toast("The backtest ended: that market didn't load."); }
    $("mode").className = "badge"; $("mode").textContent = "No data";
    chartBusy(`No prices for ${marketName(symbol)} yet. Trying again…`);
    setTimeout(() => { if (state.symbol === symbol && !state.allCandles.length) loadSymbol(symbol, true); }, 20_000); // APEX may just be restarting
    return;
  }
  state.meta = meta;
  state.loadedAt = asked;
  state.candles = state.allCandles;
  setModeBadge();
  await viewSoon;
  if (VIEW_TF[state.displayMin] && !(state.view?.symbol === symbol && state.view.min === state.displayMin)) await loadView();
  if (state.symbol !== symbol) return;
  renderChart(true);
  chartBusy("");
  renderAccount();
  setupReplayDates();
  startLive(symbol, meta);
  const carry = state.carry;
  state.carry = null;
  if (carry) {
    const i = state.allCandles.findIndex((c) => c.time > carry.at);
    startReplayAt(i < 0 ? state.allCandles.length - 1 : i, carry.acct);
  }
  refreshQuote(symbol).then(updatePrices);
  drawing.load();
  loadMaps();
  await analyze();
}

function setModeBadge() {
  const m = state.meta || {};
  const badge = $("mode");
  if (m.source === "demo" || m.source === "csv") {
    badge.className = "badge";
    badge.textContent = m.source === "demo" ? "Demo data" : "CSV file";
  } else {
    badge.className = `badge ${m.realtime ? "live" : "delayed"}`;
    badge.textContent = `${m.realtime ? "Live" : "Delayed"} · ${SOURCE_LABEL[m.source] ?? m.source}`;
  }
  badge.title = m.note || (m.ticker ? `Source ticker: ${m.ticker}` : "");
}

// ------------------------------------------------------------------ analysis + panels

// Markets that are only there to watch (DXY): the analysis shows, but no order buttons. The server refuses
// their orders too.
const watchOnly = new Set();
const practiceOnly = new Set(); // Crash 1000: practice accounts, the bot and Telegram, never a broker

// Gold and the dollar index usually move opposite each other: a card on both markets' signal panels.
async function loadDollarGold() {
  const symbol = state.symbol, box = $("dollar-box");
  if (symbol === "CRASH1000") {
    box.innerHTML = '<div><small>About Crash 1000</small>A computer at Deriv makes this price: it climbs in small steps and drops suddenly, on average once every 1,000 ticks. No news or buyers move it, so the signal and odds here can\'t tell when the next drop comes.<br><span class="muted">Trades here use practice money only, never a real account. A drop can jump past your stop, so a stopped Buy can lose more than the amount you risked.</span></div>';
    return;
  }
  if (!["XAUUSD", "DXY"].includes(symbol)) { box.innerHTML = ""; return; }
  try {
    const c = await api("/api/correlation", null, 1);
    if (state.symbol !== symbol) return;
    const tone = c.corr == null ? "" : c.corr <= -0.3 ? "neg" : c.corr >= 0.3 ? "pos" : "";
    box.innerHTML = `<div><small>Gold vs dollar index (DXY)</small>${c.corr == null ? "" : `<b class="${tone}">${c.corr > 0 ? "+" : ""}${c.corr.toFixed(2)}</b> `}${escapeHtml(c.text)}${symbol === "DXY" ? '<br><span class="muted">DXY is for watching only: it can\'t be traded.</span>' : ""}</div>`;
  } catch { box.innerHTML = ""; }
}

// Honest odds from past prices (apex.odds): information only, never traded on. The server works them
// out in the background, so the first ask may just say it's working; ask again shortly after.
let oddsTimer = null;
async function loadOdds() {
  const symbol = state.symbol, box = $("odds-box");
  clearTimeout(oddsTimer);
  try {
    const o = await api(`/api/odds?symbol=${encodeURIComponent(symbol)}`, null, 1);
    if (state.symbol !== symbol) return;
    if (o.working || o.updating) oddsTimer = setTimeout(() => { if (state.symbol === symbol) loadOdds(); }, 25000);
    if (o.working) { box.innerHTML = '<div><small>Odds from past prices</small><span class="muted">Working them out from past prices…</span></div>'; return; }
    if (o.error) { box.innerHTML = `<div><small>Odds from past prices</small><span class="muted">${escapeHtml(o.error)}</span></div>`; return; }
    box.innerHTML = oddsHtml(o, symbol);
  } catch { box.innerHTML = ""; }
}

function oddsHtml(o, symbol) {
  const pct = (v) => (v == null ? "–" : `${v}%`);
  const tone = (v, usual) => (v == null || usual == null ? "" : v >= usual + 5 ? "pos" : v <= usual - 5 ? "neg" : "");
  const low = (x) => (x.low_confidence ? ' <span class="muted">(few cases: low confidence)</span>' : "");
  const d = decimals(state.candles?.at(-1)?.close ?? 1000);
  const parts = [];
  const s = o.similar;
  if (s) {
    parts.push(`<div><small>Similar setups before</small>${escapeHtml(s.setup)}.<br>` +
      `It happened <b>${s.n}</b> times. A BUY reached +2R first <b class="${tone(s.buy_pct, s.usual_buy_pct)}">${pct(s.buy_pct)}</b> of the time (usual ${pct(s.usual_buy_pct)}), ` +
      `a SELL <b class="${tone(s.sell_pct, s.usual_sell_pct)}">${pct(s.sell_pct)}</b> (usual ${pct(s.usual_sell_pct)}).${low(s)}</div>`);
  }
  const m = o.model;
  if (m?.available) {
    const rec = (r) => r.n ? `when it said ${r.said}%+ it came true ${r.came_true}% (${r.n} times)` : `it never said ${r.said}%+`;
    const b = m.big_move;
    parts.push(`<div><small>AI model (all technical analysis)</small>` +
      `BUY reaching +2R: <b class="${tone(m.buy.pct, m.buy.usual_pct)}">${m.buy.pct}%</b> (usual ${m.buy.usual_pct}%) · SELL: <b class="${tone(m.sell.pct, m.sell.usual_pct)}">${m.sell.pct}%</b> (usual ${m.sell.usual_pct}%)<br>` +
      `<span class="muted">Its record on ${m.checked_on.toLocaleString()} candles it never learned from: BUY ${rec(m.buy.record.at(-1))}; SELL ${rec(m.sell.record.at(-1))}.</span><br>` +
      `${b.flag ? '<b class="warn">Big move likely in the next 4 hours</b>' : "No big move expected in the next 4 hours"} ` +
      `<span class="muted">(${b.pct}%, usual ${b.usual_pct}%; ${rec(b.record[0])})</span></div>`);
  }
  const L = o.levels;
  if (L && (L.pdh || L.pdl || L.text)) {
    const lv = (name, x) => !x ? "" : x.already ? `${name}: already passed today.` :
      `${name} (${x.atr_away} ATR away): reached before 21:00 GMT <b>${pct(x.pct)}</b> of the time from this far with this long left (${x.n} times).${low(x)}`;
    parts.push(`<div><small>Yesterday's high and low</small>${L.text ? escapeHtml(L.text) : [lv("High", L.pdh), lv("Low", L.pdl)].filter(Boolean).join("<br>")}</div>`);
  }
  const R = o.range;
  if (R && (R["4h"] || R.day)) {
    const r = (name, x) => x ? `${name}: usually about ${x.usual.toFixed(d)} from high to low, 8 in 10 under ${x.high.toFixed(d)}` : "";
    parts.push(`<div><small>Expected range</small>${[r("Next 4 hours", R["4h"]), r("Next day", R.day)].filter(Boolean).join("<br>")}</div>`);
  }
  parts.push(`<div class="muted">From ${o.candles.toLocaleString()} past 15-minute candles since ${escapeHtml(o.since)}. ${escapeHtml(o.risk_note)} Odds, not a forecast: the bot doesn't use them.${o.updating ? " Updating…" : ""}</div>`);
  return parts.join("");
}

async function analyze(attempt = 1) {
  const symbol = state.symbol;
  try {
    // The server already has this market's candles: send only the name (uploading ~6,000 candles from a
    // phone was the slowest part of opening a market).
    const res = await api("/api/analyze", { symbol });
    if (state.symbol !== symbol) return; // an older market's answer arriving after a switch
    state.analysis = res;
  } catch (e) {
    if (state.symbol !== symbol) return;
    toast(`Analysis failed: ${e.message}`);
    // Nothing shown yet for this market: say what went wrong in the panel and try again, instead of
    // leaving "Working out the signal" up until the next candle closes.
    if (!state.analysis) {
      const wait = Math.min(5 * 2 ** (attempt - 1), 60);
      $("votes").innerHTML = `<p class="neg wide">Couldn't work out the signal for ${escapeHtml(symbol)}: ${escapeHtml(e.message)}</p><p class="muted wide">Trying again in ${wait} seconds…</p>`;
      setTimeout(() => { if (state.symbol === symbol && !state.analysis) analyze(attempt + 1); }, wait * 1000);
    }
    return;
  }
  try {
    renderSignals();
    renderSignalPanel();
    updatePrices();
  } catch (e) {
    console.error(e);
    $("votes").innerHTML = `<p class="neg wide">The signal arrived but couldn't be shown: ${escapeHtml(e.message)}. Reload the page.</p>`;
  }
  // The small cards come last, so working them out never holds up the signal itself.
  loadDollarGold();
  loadOdds();
  if (!$("panel").querySelector('[data-panel="desk"]').classList.contains("hidden")) runDesk();
}

// Exness contract sizes (units per 1 lot), read from MetaTrader. Sizes are shown in lots.
const CONTRACT = { XAUUSD: 100, XAGUSD: 5000, XPTUSD: 100, USOIL: 1000, UKOIL: 1000, NATGAS: 10000, COPPER: 1,
  US30: 1, NAS100: 1, SPX500: 1, GER40: 1, BTCUSD: 1, ETHUSD: 1, SOLUSD: 10, XRPUSD: 1, BNBUSD: 10, DOGEUSD: 5000, ADAUSD: 1000, LTCUSD: 1 };
function contractSize(symbol) {
  const s = (symbol || "").replace("DEMO:", "");
  return CONTRACT[s] ?? (/^[A-Z]{6}$/.test(s) ? 100000 : 1);
}
const lots = (symbol, volume) => `${fmt(volume / contractSize(symbol), 2)} lots`;

const toApi = (c) => ({ time: new Date(c.time * 1000).toISOString(), open: c.open, high: c.high, low: c.low, close: c.close, volume: c.volume });

function currentSignal() {
  const known = knownSignals();
  return known.at(-1);
}

function renderSignalPanel() {
  const sig = currentSignal();
  if (!sig) {
    // Never leave "Working out the signal" up once the answer is in.
    $("signal-pill").className = "pill"; $("signal-pill").innerHTML = "-"; renderHero(null);
    $("smart-box").innerHTML = "";
    $("tf-scores").innerHTML = ""; $("vote-count").textContent = ""; $("vote-bar").innerHTML = "";
    $("votes").innerHTML = `<p class="muted wide">No signal yet for the candles on the chart. It appears when the next candle closes.</p>`;
    return;
  }
  const pill = $("signal-pill");
  const before = lastSignal[state.symbol]?.className;
  if (!state.replay && before && !before.includes(`p-${sig.signal.toLowerCase()}`) && (sig.signal === "BUY" || sig.signal === "SELL")) {
    note("info", `${sig.signal} signal on ${marketName(state.symbol)}`, `Confidence ${(Math.abs(sig.score ?? 0) * 100).toFixed(0)}%`, { symbol: state.symbol, tag: `sig-${state.symbol}` });
  }
  pill.className = `pill p-${sig.signal.toLowerCase()}`;
  pill.innerHTML = `${sig.signal} <span>${(sig.score ?? 0).toFixed(2)}</span>`;
  if (!state.replay) lastSignal[state.symbol] = { className: pill.className, html: pill.innerHTML };
  renderHero(sig);

  renderAiBox();
  renderSmartMoney();
  // The detailed breakdown is for the latest bar of the full analysis (live mode).
  const latest = state.replay ? null : state.analysis.latest;
  if (latest) {
    $("tf-scores").innerHTML = Object.entries(latest.timeframe_scores)
      .map(([tf, v]) => `<div><small class="muted">${tf}</small><b class="${v > 0 ? "pos" : v < 0 ? "neg" : ""}">${v == null ? "-" : v.toFixed(2)}</b></div>`).join("");
    const votes = Object.entries(latest.votes);
    const up = votes.filter(([, v]) => v > 0).length, down = votes.filter(([, v]) => v < 0).length;
    $("vote-bar").innerHTML = `<i class="up" style="flex:${up}"></i><i class="flat" style="flex:${votes.length - up - down}"></i><i class="down" style="flex:${down}"></i>`;
    $("vote-count").textContent = `${up} up · ${down} down · ${votes.length - up - down} flat`;
    $("votes").innerHTML = votes.map(([name, v]) =>
      `<div class="vote ${v > 0 ? "up" : v < 0 ? "down" : "flat"}"><span>${label(name)}</span><b>${v > 0 ? "▲" : v < 0 ? "▼" : "•"}</b></div>`).join("");
  } else {
    $("tf-scores").innerHTML = "";
    $("vote-count").textContent = ""; $("vote-bar").innerHTML = "";
    $("votes").innerHTML = `<p class="muted wide">During replay the panel shows the blended score only. Open the Desk for the full breakdown of the current bar.</p>`;
  }
}

// The price at the top, and its move over the last 24 hours of candles.
function renderQuote(price, d) {
  const all = state.candles, from = (all.at(-1)?.time ?? 0) - 86400;
  const then = all.findLast((c) => c.time <= from);
  const move = then ? (price / then.close - 1) * 100 : null;
  const shown = fmt(price, d), box = $("q-price");
  if (box.textContent !== shown) {
    if (box.dataset.symbol === state.symbol && box.dataset.price) { // green or red for a moment, the way it moved
      box.classList.remove("tick-up", "tick-down"); void box.offsetWidth;
      box.classList.add(price >= +box.dataset.price ? "tick-up" : "tick-down");
    }
    roll(box, shown, box.dataset.symbol === state.symbol ? price - box.dataset.price : 0);
    box.dataset.symbol = state.symbol; box.dataset.price = price;
  }
  $("q-change").textContent = move == null ? "" : `${move >= 0 ? "+" : "−"}${Math.abs(move).toFixed(2)}% 24h`;
  $("q-change").className = move > 0 ? "pos" : move < 0 ? "neg" : "";
}

// The scale under the signal: bars that climb away from Hold, lit from the middle to today's score.
const TICKS = 41;
function renderGauge(score) {
  const ticks = $("gauge-ticks");
  // Made once, then only lit: the light runs out from the middle to the score (motion.css).
  if (ticks.childElementCount !== TICKS) ticks.innerHTML = Array.from({ length: TICKS }, (_, i) => {
    const x = Math.abs((i / (TICKS - 1)) * 2 - 1);
    return `<i style="height:${Math.round(16 + 84 * x ** 1.4)}%;--n:${Math.round(x * 20)}"></i>`;
  }).join("");
  [...ticks.children].forEach((t, i) => {
    const x = (i / (TICKS - 1)) * 2 - 1, lit = score && x * score >= 0 && Math.abs(x) <= Math.abs(score) + 0.001;
    t.className = lit ? (score > 0 ? "up" : "down") : "";
  });
  $("gauge-fill").style.left = `${(score + 1) * 50}%`;
}

function renderHero(sig) {
  const score = sig?.score ?? 0, word = sig?.signal ?? "…";
  renderGauge(score);
  $("hero").className = `hero h-${word === "…" ? "wait" : word.toLowerCase()}`;
  const shown = $("hero-word");
  if (shown.textContent !== word) {
    shown.textContent = word;
    if (word !== "…" && !calm()) shown.animate([{ opacity: 0, transform: "translateY(12px)" }, { opacity: 1, transform: "none" }], { duration: 320, easing: "cubic-bezier(.2, .8, .2, 1)" });
  }
  $("hero-score").textContent = sig ? `${score >= 0 ? "+" : "−"}${Math.abs(score).toFixed(2)}` : "";
  $("hero-note").textContent = !sig ? "Waiting for the signal" : word !== "HOLD" ? `${Math.abs(score) >= 0.5 ? "Strong" : "Moderate"} ${word.toLowerCase()} score`
    : Math.abs(score) < 0.1 ? "No clear direction" : `Leaning ${score > 0 ? "up" : "down"}, no trade`;
}

function renderAiBox() {
  const a = state.analysis;
  if (!a?.strategy || state.replay) { $("ai-box").innerHTML = ""; return; }
  const n = a.news || {};
  const next = n.blocked ?? n.upcoming?.[0];
  const when = (iso) => new Date(iso).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" });
  $("ai-box").innerHTML = [
    `<div><small>In charge on this market</small><b>${escapeHtml(a.strategy.name)}</b><br><span class="muted">${escapeHtml(a.strategy.reason)}</span></div>`,
    a.regime?.now ? `<div><small>Market mood</small>${a.regime.text}</div>` : "",
    a.ml_score != null ? `<div><small>Learning model</small>Leans <b class="${a.ml_score > 0.1 ? "pos" : a.ml_score < -0.1 ? "neg" : ""}">${a.ml_score > 0.1 ? "up" : a.ml_score < -0.1 ? "down" : "nowhere"}</b> over the next 4 hours (${a.ml_score >= 0 ? "+" : ""}${a.ml_score.toFixed(2)})</div>` : "",
    next ? `<div><small>${n.blocked ? "News: no new trades now" : "Next big release"}</small>${escapeHtml(next.currency)} ${escapeHtml(next.title)}, ${when(next.time)}</div>` : `<div><small>News</small>No high-impact releases in the next 24 hours.</div>`,
  ].join("");
  renderStrategyTable();
}

// The smart-money checklist: four checks, 25% each, on the newest candle.
function renderSmartMoney() {
  const s = state.analysis?.strategy?.smart_money;
  if (!s || state.replay) { $("smart-box").innerHTML = ""; return; }
  const cls = s.signal === "BUY" ? "buy" : s.signal === "SELL" ? "sell" : "wait";
  const tag = s.signal === "BUY" ? "BUY ↑" : s.signal === "SELL" ? "SELL ↓" : s.side ? `${s.side === "BUY" ? "Buy" : "Sell"} side, not ready` : "No setup";
  $("smart-box").innerHTML = `<div class="smart s-${cls}">
    <div class="smart-top"><small>Smart-money checklist</small><span class="smart-tag">${tag}</span></div>
    <div class="smart-pct"><b>${s.pct}%</b><span>${s.met}/${s.total} criteria</span></div>
    ${s.checks.map((c) => `<div class="smart-row ${c.ok ? "ok" : ""}"><span>${c.name}</span><b aria-label="${c.ok ? "met" : "not met"}">${c.ok ? "✓" : "–"}</b></div>`).join("")}
    ${s.trades ? "" : `<p class="muted">For your information. The bot does not trade on this checklist.</p>`}
  </div>`;
}

function renderStrategyTable() {
  const st = state.analysis?.strategy;
  if (!st) return;
  const rows = st.table.map((r) => `<div class="row ${r.variant === st.variant ? "chosen" : ""}"><span>${r.name}</span><span>${r.trades}</span><span class="${r.return_pct >= 0 ? "pos" : "neg"}">${r.return_pct}%</span><span>${r.profit_factor ?? "-"}</span></div>`).join("");
  $("strategy-table").innerHTML = rows ? `<p class="muted" style="font-size:11px">Each approach traded the same unseen candles${st.tested_from ? ` since ${st.tested_from.slice(0, 10)}` : ""}, with the same stops and risk. The plain rules stay in charge unless another clearly does better. Rechecked every 6 hours.</p><div class="table st-table"><div class="row head"><span>Approach</span><span>Trades</span><span>Return</span><span>PF</span></div>${rows}</div>` : "";
}

const LABELS = {
  sma_20_50_cross: "SMA 20/50", ema_9_21_cross: "EMA 9/21", price_vs_ema_200: "EMA 200", price_vs_wma_20: "WMA 20",
  hma_21_slope: "Hull MA", dema_21_slope: "DEMA", tema_21_slope: "TEMA", macd_signal_cross: "MACD cross",
  macd_zero_line: "MACD zero", rsi_14: "RSI", stochastic_14_3: "Stochastic", stoch_rsi_14: "Stoch RSI", cci_20: "CCI",
  williams_r_14: "Williams %R", roc_12: "ROC", momentum_10: "Momentum", awesome_oscillator: "Awesome Osc.",
  adx_di_14: "ADX / DI", aroon_25: "Aroon", ichimoku_cloud: "Ichimoku cloud", ichimoku_tk_cross: "Ichimoku TK",
  parabolic_sar: "Parabolic SAR", supertrend_10_3: "Supertrend", bollinger_20_2: "Bollinger", keltner_20_2: "Keltner",
  donchian_20_breakout: "Donchian", obv_vs_ema_20: "OBV", mfi_14: "MFI", cmf_20: "CMF", price_vs_vwap: "VWAP",
};
const label = (n) => LABELS[n] ?? n;

let deskAsked = 0;
async function runDesk() {
  const symbol = state.symbol, replay = state.replay, turn = ++deskAsked;
  // The last verdict for this market stays up while a new one is worked out.
  if ($("desk-list").dataset.symbol !== `${symbol}${replay ? "r" : ""}`) $("desk-list").innerHTML = `<p class="muted">The analysts are reading the chart...</p>`;
  try {
    const res = await api("/api/desk", { symbol, ...(state.replay ? { candles: state.candles.map(toApi) } : {}), equity: account.equity() });
    if (turn !== deskAsked || state.symbol !== symbol || state.replay !== replay) return; // an older answer: not this chart's
    const cls = { BUY: "v-buy", SELL: "v-sell", WAIT: "v-wait", "STAND ASIDE": "v-stand" }[res.verdict];
    $("desk-verdict").className = `verdict ${cls}`;
    $("desk-verdict").innerHTML = `<small class="muted">Verdict at ${new Date(res.time).toLocaleString()}</small><b>${escapeHtml(res.verdict)}</b>${escapeHtml(res.summary)}`;
    if (watchOnly.has(state.symbol)) { clearPlan(); $("desk-plan").innerHTML = `<p class="muted">${escapeHtml(state.symbol)} is for watching only, so there's no trade plan.</p>`; }
    else renderPlan(res);
    $("desk-list").dataset.symbol = `${symbol}${replay ? "r" : ""}`;
    $("desk-list").innerHTML = res.opinions.map((o) => `
      <article class="opinion">
        <header><i class="face ${o.stance}">${o.analyst[0]}</i><span>${o.analyst}</span><span class="stance ${o.stance}">${o.stance}</span></header>
        <p>${escapeHtml(o.argument)}</p>
        ${o.evidence.length ? `<details><summary>Evidence</summary>${o.evidence.map((e) => `<div>${escapeHtml(e)}</div>`).join("")}</details>` : ""}
      </article>`).join("");
  } catch (e) {
    if (turn === deskAsked) $("desk-list").innerHTML = `<p class="neg">${escapeHtml(e.message)}</p>`;
  }
}

// ------------------------------------------------------------------ desk plan drawn on the chart

let planLines = [];
let currentPlan = null;
function clearPlan() {
  planLines.forEach((l) => candleSeries.removePriceLine(l));
  planLines = [];
  currentPlan = null;
  $("desk-plan").innerHTML = "";
}

function renderPlan(res) {
  clearPlan();
  const d = decimals(res.price);
  const line = (price, color, title, style = LW.LineStyle.Solid) =>
    planLines.push(candleSeries.createPriceLine({ price, color, title, lineWidth: 1, lineStyle: style, axisLabelVisible: true }));
  res.levels.resistance.forEach((p, i) => line(p, "#5b6676", `R${i + 1}`, LW.LineStyle.Dotted));
  res.levels.support.forEach((p, i) => line(p, "#5b6676", `S${i + 1}`, LW.LineStyle.Dotted));
  const plan = res.plan;
  if (!plan) return;
  currentPlan = plan;
  line(plan.entry, cssVar("--text"), `Plan ${plan.side}`);
  line(plan.stop_loss, cssVar("--down"), "Plan SL", LW.LineStyle.Dashed);
  line(plan.take_profit, cssVar("--up"), "Plan TP", LW.LineStyle.Dashed);
  $("desk-plan").innerHTML = `
    <div class="plan">
      <b class="${plan.side === "BUY" ? "pos" : "neg"}">Proposed ${plan.side}</b>
      <div class="grid">
        <span>Entry</span><b>${fmt(plan.entry, d)}</b>
        <span>Stop loss</span><b class="neg">${fmt(plan.stop_loss, d)}</b>
        <span>Take profit</span><b class="pos">${fmt(plan.take_profit, d)}</b>
        <span>Size</span><b id="plan-size">${lots(state.symbol, plan.volume)}</b>
        <span>Risk</span><b id="plan-risk">${fmt(plan.risk_cash, 2)} (${plan.reward_risk}R target)</b>
      </div>
      <div class="actions"><button class="accept" id="plan-accept">Accept</button><button id="plan-reject">Reject</button></div>
    </div>`;
  const symbol = state.symbol, replay = state.replay, dir = plan.side === "BUY" ? 1 : -1;
  // Sized like the Buy and Sell buttons: whole 0.01 lots, and in dollars on markets that aren't priced in them.
  const size = (entry, stop) => api("/api/risk/size", { symbol, equity: account.equity(), entry, stop, risk_pct: Math.min(+$("risk").value || 1, state.config.risk.max_risk_per_trade * 100) });
  size(plan.entry, plan.stop_loss).then((z) => {
    if (currentPlan !== plan) return;
    $("plan-size").textContent = lots(symbol, z.volume);
    $("plan-risk").textContent = `${fmt(z.risk_cash, 2)} (${plan.reward_risk}R target)`;
  }, () => {});
  $("plan-accept").onclick = async () => {
    if (!state.candles.length) return toast("Waiting for data...");
    $("plan-accept").disabled = true; // one tap, one trade
    try {
      const q = replay ? quotes[symbol] : await refreshQuote(symbol);
      const spread = q ? Math.max(0, q.ask - q.bid) : 0, bid = account.price(symbol);
      const price = dir > 0 ? bid + spread : bid;
      // Re-anchor the stop and target to the live price, keeping the plan's distances.
      const shift = price - plan.entry, stop = plan.stop_loss + shift;
      const z = await size(price, stop);
      if (currentPlan !== plan || state.symbol !== symbol || state.replay !== replay) return; // another market by now
      if (z.too_small) return toast(`Too small: even 0.01 lot risks ${fmt(z.min_risk, 2)}. Raise the risk %.`);
      account.sync();
      account.open.push({ id: crypto.randomUUID().slice(0, 6), symbol, by: "you", side: plan.side, dir, entry: price,
        stop, target: plan.take_profit + shift, volume: z.volume, spread, usd: z.usd_per_unit, time: state.candles.at(-1).time });
      account.save();
      toast(`Accepted: ${plan.side} ${lots(symbol, z.volume)} @ ${fmt(price, d)}`);
      clearPlan();
      renderAccount();
    } catch (e) { toast(e.message); } finally { if ($("plan-accept")) $("plan-accept").disabled = false; }
  };
  $("plan-reject").onclick = () => { clearPlan(); toast("Plan rejected"); };
}

// ------------------------------------------------------------------ auto-trader

// The bot trades live markets only, from the laptop (see the Bot panel). It never trades inside a replay:
// those trades are yours, and only your taps, stops and targets open or close them.

// ------------------------------------------------------------------ practice account (client side)

const account = {
  start: 10_000,
  balance: 10_000,
  open: [],
  pending: [], // buy/sell limit and stop orders waiting for their price
  closed: [],
  prices: {}, // last known price of every market, so positions on other markets are valued correctly
  alerts: [], // price alerts, watched by the laptop and sent to your phone
  ntfy: null, // your own ntfy topic for phone notifications (the owner's comes from the laptop)
  price(symbol = state.symbol) {
    if (symbol === state.symbol && state.candles.length) return state.candles.at(-1).close;
    return this.prices[symbol];
  },
  // Each position is valued at its own market's price. Without a known price (or for old positions
  // saved before markets were recorded) it counts at its entry price, so it adds nothing.
  // Candles are bid prices. A long sells back at the bid; a short buys back at the ask (bid + spread).
  // Profit on a non-dollar market (yen, euros) is turned into dollars with the rate saved at entry.
  exitPrice(t, bid) { return bid + (t.dir < 0 ? (t.spread || 0) : 0); },
  pnlAt(t, exit) { return (exit - t.entry) * t.volume * t.dir * (t.usd || 1); },
  unrealized(t) { const p = this.price(t.symbol); return p == null ? 0 : this.pnlAt(t, this.exitPrice(t, p)); },
  equity() { return this.balance + this.open.reduce((s, t) => s + this.unrealized(t), 0); },
  mark() {
    const p = state.candles.at(-1)?.close;
    if (p && state.symbol && !state.replay) this.prices[state.symbol] = p;
  },
  // The trade a tap would open right now: prices, size and money. trade() places exactly this, and
  // "What this trade means" (coach.js) explains it.
  async plan(side, at = null) {
    const symbol = state.symbol, replay = state.replay, risk = state.analysis?.risk;
    const bid = this.price();
    const sig = currentSignal();
    if (!bid || !sig?.atr) return { error: "Waiting for data..." };
    const dir = side === "BUY" ? 1 : -1;
    const r = state.config.risk;
    // Like a real account: buy at the ask, sell at the bid. The spread comes from MetaTrader when
    // it is the source, otherwise a typical spread for the market.
    const q = replay ? quotes[symbol] : (await refreshQuote(symbol));
    const spread = q ? Math.max(0, q.ask - q.bid) : 0;
    const price = at ?? (dir > 0 ? bid + spread : bid); // a pending order: its own price
    const mr = { ...r, ...(risk || {}) }; // this market's stop and target sizes
    const stopDist = sig.atr * mr.stop_atr_multiple;
    const stop = price - dir * stopDist;
    const target = price + dir * stopDist * mr.reward_risk_ratio;
    const riskPct = Math.min(+$("risk").value || 1, r.max_risk_per_trade * 100);
    const equity = this.equity();
    const sized = await api("/api/risk/size", { symbol, equity, entry: price, stop, risk_pct: riskPct });
    if (state.symbol !== symbol || !!state.replay !== !!replay) return { error: "The market changed meanwhile, so nothing was opened." };
    return { dir, price, stop, target, spread, riskPct, equity, sized };
  },
  async trade(side, by = "you") {
    if (watchOnly.has(state.symbol)) { toast(`${state.symbol} is for watching only. It can't be traded.`); return false; }
    if (state.replay && coach?.ended()) { toast("This challenge try has ended. Start the next one on the replay bar."); return false; }
    const symbol = state.symbol, replay = !!state.replay;
    await this.pull(); // pick up trades made on your other device first
    if (state.symbol !== symbol || !!state.replay !== replay) { toast("The market changed meanwhile, so nothing was opened."); return false; }
    this.sync();
    const p = await this.plan(side);
    if (p.error) { toast(p.error); return false; }
    const { dir, price, stop, target, spread, riskPct, sized } = p;
    if (sized.too_small) {
      toast(`Too small: even 0.01 lot risks ${fmt(sized.min_risk, 2)}, more than your ${riskPct}% (${fmt(sized.wanted_risk, 2)}). Raise the risk %.`);
      return false;
    }
    this.sync(); // another tab may have traded while the size was being worked out
    this.open.push({ id: crypto.randomUUID().slice(0, 6), symbol: state.symbol, by, side, dir, entry: price, stop, target,
      volume: sized.volume, spread, usd: sized.usd_per_unit, strategy: state.analysis?.strategy?.name, time: state.candles.at(-1).time });
    toast(`${side} ${lots(state.symbol, sized.volume)} @ ${fmt(price, decimals(price))}, risking ${fmt(sized.risk_cash, 2)}${spread ? `, spread ${fmt(spread, decimals(price))}` : ""}`);
    this.save();
    renderAccount();
    if (state.replay) renderBtStats();
    return true;
  },
  // Buy limit, sell limit, buy stop, sell stop: waits for its price, then opens like a market trade
  // (the laptop fills it too, with every page closed). Stop and target keep their distance from the fill.
  async placeOrder(side, kind) {
    if (watchOnly.has(state.symbol)) { toast(`${state.symbol} is for watching only. It can't be traded.`); return false; }
    if (state.replay) { toast("Limit and stop orders work on the practice account, not in Replay."); return false; }
    const at = parseFloat(String($("oprice").value).replace(/,/g, ""));
    if (!(at > 0)) { toast("Type the price for the order first."); $("oprice").focus(); return false; }
    const symbol = state.symbol, q = await refreshQuote(symbol), bid = q?.bid ?? this.price(), ask = q?.ask ?? bid;
    if (!bid) { toast("Waiting for data..."); return false; }
    const dir = side === "BUY" ? 1 : -1, now = dir > 0 ? ask : bid, name = `${side === "BUY" ? "Buy" : "Sell"} ${kind}`;
    const below = (dir > 0) === (kind === "limit"); // a buy limit and a sell stop wait for the price to come down
    if (below ? at >= now : at <= now) {
      toast(`A ${name.toLowerCase()} goes ${below ? "below" : "above"} the ${dir > 0 ? "ask" : "bid"} (${fmt(now, decimals(now))}). ${below ? "Lower" : "Raise"} the price, or use ${kind === "limit" ? "Stop" : "Limit"}.`);
      return false;
    }
    await this.pull();
    if (state.symbol !== symbol) return false;
    const p = await this.plan(side, at);
    if (p.error) { toast(p.error); return false; }
    if (p.sized.too_small) { toast(`Too small: even 0.01 lot risks ${fmt(p.sized.min_risk, 2)}, more than your ${p.riskPct}%. Raise the risk %.`); return false; }
    const day = new Date(); day.setUTCHours(24, 0, 0, 0);
    this.sync();
    this.pending.push({ id: crypto.randomUUID().slice(0, 6), symbol, by: "you", side, dir, kind, price: at, stop: p.stop, target: p.target,
      volume: p.sized.volume, spread: p.spread, usd: p.sized.usd_per_unit, strategy: state.analysis?.strategy?.name,
      time: Math.floor(Date.now() / 1000), expires: $("oexp").value === "day" ? Math.floor(day / 1000) : null });
    toast(`${name} ${lots(symbol, p.sized.volume)} @ ${fmt(at, decimals(at))} placed${$("oexp").value === "day" ? ", for today" : ""}`);
    this.save();
    renderAccount();
    return true;
  },
  cancelOrder(id) {
    this.sync();
    const o = this.pending.find((x) => x.id === id);
    if (!o) return;
    this.pending = this.pending.filter((x) => x.id !== id);
    this.save(); renderAccount(); toast(`${o.side === "BUY" ? "Buy" : "Sell"} ${o.kind} cancelled`);
  },
  moveOrder(id, price) {
    this.sync();
    const o = this.pending.find((x) => x.id === id);
    if (!o || !(price > 0)) return;
    const shift = price - o.price;
    Object.assign(o, { price, stop: o.stop + shift, target: o.target + shift });
    this.save(); renderAccount();
  },
  close(id, price, reason = "closed by you", time = null) {
    this.sync();
    const i = this.open.findIndex((t) => t.id === id);
    if (i < 0) return;
    const [t] = this.open.splice(i, 1);
    // Without a given price it closes at the market: the bid for a long, the ask for a short.
    price ??= this.exitPrice(t, this.price(t.symbol) ?? t.entry);
    // Never settle a trade at another market's price (e.g. gold closed at a Nasdaq quote).
    if (!plausible(t.entry, price)) price = this.exitPrice(t, this.price(t.symbol) ?? t.entry);
    time ??= t.symbol === state.symbol && state.candles.length ? state.candles.at(-1).time : Math.floor(Date.now() / 1000);
    const pnl = this.pnlAt(t, price);
    this.balance += pnl;
    this.closed.push({ ...t, exit: price, exitTime: time, pnl, reason });
    this.save();
    renderAccount();
    renderSignals();
    if (state.replay) renderBtStats();
  },
  onBar(bar, symbol = state.symbol) {
    if (!state.replay) this.fillOrders(bar, symbol);
    // Same rules as the Python PaperBroker: if stop and target are both inside the bar the stop wins,
    // and a bar that opens beyond the stop fills at the open.
    // The bot's trades are closed by the laptop, which follows the bot's own stops (and their moves):
    // judging them here too, on this page's candles, closed AUDUSD at prices it never traded (2026-12-16).
    for (const t of this.open.filter((t) => t.symbol === symbol && t.by !== "bot")) {
      if (bar.time < t.time) continue; // a bar from before the trade was opened
      // In the bar the trade was opened in, the high and low may have come before the entry,
      // so only the current price counts there.
      const fresh = bar.time === t.time;
      const sp = t.dir < 0 ? (t.spread || 0) : 0; // a short is closed at the ask
      // The candle the trade opened in must contain its entry; if not, these prices came from
      // another feed (MetaTrader briefly unavailable) and must not close the trade.
      const slack = 0.25 * Math.abs(t.entry - t.stop) + 2 * (t.spread || 0);
      if (fresh && (t.entry < bar.low - slack || t.entry > bar.high + slack)) continue;
      const high = (fresh ? bar.close : bar.high) + sp, low = (fresh ? bar.close : bar.low) + sp, open = bar.open + sp;
      // A stop moved by profit protection counts only from the moment it moved.
      const moved = t.stop_at && bar.time <= t.stop_at;
      const sHigh = moved ? bar.close + sp : high, sLow = moved ? bar.close + sp : low;
      const hitStop = t.dir > 0 ? sLow <= t.stop : sHigh >= t.stop;
      const hitTarget = t.dir > 0 ? high >= t.target : low <= t.target;
      const gapped = !fresh && (open - t.stop) * t.dir < 0;
      // Crash 1000 falls past a stop in one tick. Live, the laptop closes the buy where the drop landed;
      // in Replay the candle's low is the closest there is.
      const jumps = t.dir > 0 && practiceOnly.has(symbol);
      if (hitStop && jumps && !state.replay) continue;
      if (hitStop && jumps) this.close(t.id, Math.min(t.stop, open, low), "stop loss", bar.time);
      else if (hitStop) this.close(t.id, gapped ? open : t.stop, "stop loss", bar.time);
      else if (hitTarget) this.close(t.id, t.target, "take profit", bar.time);
    }
    renderAccount();
  },
  // The same rules as the laptop's (apex/practice.py fill_order): the candle the order was placed in
  // only counts its close; a limit that a candle opens past fills better, a stop worse.
  fillOrders(bar, symbol) {
    const step = BASE_MIN * 60, now = Math.floor(Date.now() / 1000);
    let done = false;
    for (const o of this.pending.filter((x) => x.symbol === symbol)) {
      if (o.expires && now >= o.expires) { this.pending = this.pending.filter((x) => x.id !== o.id); done = true; continue; }
      if (bar.time + step <= o.time) continue;
      const fresh = bar.time <= o.time, sp = o.dir > 0 ? (o.spread || 0) : 0;
      const op = (fresh ? bar.close : bar.open) + sp, hi = (fresh ? bar.close : bar.high) + sp, lo = (fresh ? bar.close : bar.low) + sp;
      const below = (o.dir > 0) === (o.kind === "limit");
      if (!(below ? lo <= o.price : hi >= o.price)) continue;
      const gapped = !fresh && (below ? op < o.price : op > o.price), price = gapped ? op : o.price, shift = price - o.price;
      this.pending = this.pending.filter((x) => x.id !== o.id);
      this.open.push({ id: o.id, symbol, by: "you", side: o.side, dir: o.dir, entry: price, stop: o.stop + shift, target: o.target + shift,
        volume: o.volume, spread: o.spread, usd: o.usd, strategy: o.strategy, time: Math.max(bar.time, o.time), order: o.kind });
      toast(`${o.side === "BUY" ? "Buy" : "Sell"} ${o.kind} filled: ${o.side} ${lots(symbol, o.volume)} @ ${fmt(price, decimals(price))}`);
      done = true;
    }
    if (done) { this.save(); renderAccount(); }
  },
  reset() { this.balance = this.start; this.open = []; this.closed = []; this.save(); renderAccount(); renderSignals(); },
  // Pick up changes another open tab saved, so two tabs never overwrite each other's trades.
  sync() {
    if (state.replay) return;
    try {
      const s = JSON.parse(localStorage.getItem("apex-account"));
      if (s) Object.assign(this, { balance: s.balance, open: s.open, closed: s.closed, pending: s.pending ?? [], alerts: s.alerts ?? this.alerts, ntfy: s.ntfy ?? this.ntfy, prices: { ...s.prices, ...this.prices }, rev: Math.max(s.rev ?? 0, this.rev) });
    } catch { /* ignore */ }
  },
  save() {
    if (state.replay) return;
    localStorage.setItem("apex-account", this.stored());
    clearTimeout(this.pushTimer);
    this.pushTimer = setTimeout(() => this.push(), 300);
  },
  // The account also lives on the laptop, so your phone and laptop show the same one.
  rev: 0,
  shared() { return JSON.stringify([this.balance, this.open, this.closed, this.alerts, this.ntfy, this.pending]); },
  stored() { return JSON.stringify({ balance: this.balance, open: this.open, closed: this.closed, pending: this.pending, prices: this.prices, alerts: this.alerts, ntfy: this.ntfy, rev: this.rev }); },
  adopt(doc) {
    Object.assign(this, { balance: doc.balance ?? this.start, open: doc.open ?? [], closed: doc.closed ?? [], pending: doc.pending ?? [], alerts: doc.alerts ?? [], ntfy: doc.ntfy ?? null,
      prices: { ...(doc.prices || {}), ...this.prices }, rev: doc.rev });
    this.ownerNotifications = !!doc.owner_notifications;
    this.lastPushed = this.shared();
    localStorage.setItem("apex-account", this.stored());
    renderAccount();
    renderSignals();
  },
  async push() {
    if (state.replay) return;
    const trades = this.shared();
    if (trades === this.lastPushed) return; // only price marks changed: nothing to share
    try {
      const res = await fetch("/api/practice", { method: "PUT", headers: { "Content-Type": "application/json" },
        body: this.stored() });
      const doc = await res.json();
      if (state.replay) { // a backtest began meanwhile: its money is in `this` now, so only note the new number
        if (res.ok) {
          this.rev = doc.rev; this.lastPushed = trades;
          localStorage.setItem("apex-account", JSON.stringify({ ...JSON.parse(localStorage.getItem("apex-account")), rev: doc.rev }));
        }
        return;
      }
      if (res.ok) { this.rev = doc.rev; this.lastPushed = trades; localStorage.setItem("apex-account", this.stored()); }
      else if (res.status === 409) {
        // Someone else changed the account first (your other device, or the laptop closing a trade at
        // its stop). Keep both: their version plus what this device did since.
        const mine = { open: this.open, closed: this.closed, alerts: this.alerts, ntfy: this.ntfy, pending: this.pending };
        const base = this.lastPushed ? JSON.parse(this.lastPushed) : null; // what both sides last agreed on
        this.adopt(doc);
        if (mergeAccount(this, mine, base && { open: base[1], closed: base[2], alerts: base[3], ntfy: base[4], pending: base[5] })) { this.lastPushed = null; this.push(); }
        else toast("Updated with changes from your other device");
      }
    } catch { /* offline: the next save or check sends it */ }
  },
  async pull() {
    if (state.replay) return;
    try {
      const res = await fetch("/api/practice");
      const doc = await res.json();
      if (!res.ok || state.replay) return; // a backtest began meanwhile
      this.ownerNotifications = !!doc.owner_notifications;
      if (doc.rev > this.rev) this.adopt(doc);
      else if (doc.rev === 0 && (this.open.length || this.closed.length)) this.push(); // first time: move this browser's account up
    } catch { /* try again later */ }
  },
  load() {
    try { Object.assign(this, JSON.parse(localStorage.getItem("apex-account")) || {}); } catch { /* ignore */ }
    this.rev ??= 0;
    this.pending ??= [];
    if (repairAccount(this)) this.save();
    this.pull();
    let tick = 0; // in the background only every 30 s: enough to notice an alert being reached
    setInterval(() => { tick += 1; if (!document.hidden || tick % 3 === 0) this.pull(); }, 10_000);
  },
};

// Combine the server's account with trades this device made or closed that the server hasn't seen.
// `base` is what both last agreed on: it tells a new trade or alert from one the other side removed.
function mergeAccount(acct, mine, base) {
  const known = new Set([...acct.open, ...acct.closed].map((t) => t.id));
  const closedIds = new Set(acct.closed.map((t) => t.id));
  let changed = false;
  for (const t of mine.closed) {
    if (closedIds.has(t.id)) continue;
    acct.open = acct.open.filter((p) => p.id !== t.id);
    acct.closed.push(t);
    acct.balance += t.pnl;
    changed = true;
  }
  const ids = (list) => new Set((list || []).map((x) => x.id));
  const agreed = ids(base?.open), alertsAgreed = ids(base?.alerts), alertsMine = ids(mine.alerts), alertsThere = ids(acct.alerts);
  for (const t of mine.open) if (!known.has(t.id) && !agreed.has(t.id)) { acct.open.push(t); changed = true; }
  for (const x of mine.alerts) if (!alertsThere.has(x.id) && !alertsAgreed.has(x.id)) { acct.alerts.push(x); changed = true; }
  const gone = (x) => alertsAgreed.has(x.id) && !alertsMine.has(x.id); // deleted on this device
  if (acct.alerts.some(gone)) { acct.alerts = acct.alerts.filter((x) => !gone(x)); changed = true; }
  // Pending orders the same way; one that became a trade on either side is no longer pending.
  acct.pending ??= [];
  const ordersAgreed = ids(base?.pending), ordersMine = ids(mine.pending), ordersThere = ids(acct.pending), traded = ids([...acct.open, ...acct.closed, ...mine.open, ...mine.closed]);
  for (const o of mine.pending || []) if (!ordersThere.has(o.id) && !ordersAgreed.has(o.id) && !traded.has(o.id)) { acct.pending.push(o); changed = true; }
  const dropped = (o) => traded.has(o.id) || (ordersAgreed.has(o.id) && !ordersMine.has(o.id));
  if (acct.pending.some(dropped)) { acct.pending = acct.pending.filter((o) => !dropped(o)); changed = true; }
  if (!base) return changed;
  // Edited here (a note, a moved stop or alert) and untouched there: this device's version stands.
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  for (const k of ["open", "closed", "alerts"]) {
    const was = new Map((base[k] || []).map((x) => [x.id, x])), here = new Map(mine[k].map((x) => [x.id, x]));
    acct[k] = acct[k].map((x) => {
      const b = was.get(x.id), m = here.get(x.id);
      if (!b || !m || same(m, b) || same(m, x)) return x;
      if (same(x, b)) { changed = true; return m; }
      if (m.note !== b.note && x.note === b.note) { changed = true; return { ...x, note: m.note }; }
      return x;
    });
  }
  if (mine.ntfy !== base.ntfy && acct.ntfy === base.ntfy) { acct.ntfy = mine.ntfy; changed = true; }
  return changed;
}

// A price more than 25% away from the entry cannot be the same market a few hours later.
function plausible(entry, price) { return price > 0 && entry > 0 && price / entry < 1.25 && entry / price < 1.25; }

// Trades saved by older versions had no market recorded ("?"), and some were closed at another
// market's price. Work out each one's market from the last known prices, and cancel closes whose
// price clearly belongs to a different market, taking their made-up profit back out of the balance.
// A copy of the account from before the repair is kept under "apex-account-backup".
function repairAccount(acct) {
  const known = Object.entries(acct.prices || {}).filter(([, p]) => p > 0);
  const guess = (entry) => {
    let best = null, gap = Infinity;
    for (const [sym, p] of known) {
      const g = Math.abs(Math.log(p / entry));
      if (g < gap) { gap = g; best = sym; }
    }
    return plausible(entry, entry * Math.exp(gap)) ? best : null;
  };
  let changed = false;
  const before = JSON.stringify({ balance: acct.balance, open: acct.open, closed: acct.closed, prices: acct.prices });
  for (const t of [...acct.open, ...acct.closed]) {
    if (!t.symbol) { const s = guess(t.entry); if (s) { t.symbol = s; changed = true; } else t.symbol = null; }
  }
  for (const t of acct.closed) {
    if (t.voided || typeof t.exit !== "number" || plausible(t.entry, t.exit)) continue;
    acct.balance -= t.pnl;
    t.voidedPnl = t.pnl;
    t.pnl = 0;
    t.exit = t.entry;
    t.voided = true;
    t.reason = "cancelled: closed at another market's price";
    changed = true;
  }
  if (changed && !localStorage.getItem("apex-account-backup")) localStorage.setItem("apex-account-backup", before);
  return changed;
}

let positionLines = [];
const mapState = { items: [], lines: [] };
// Open positions are drawn as boxes (risk shaded red, reward shaded green) from the moment they were
// opened, instead of full-width lines. Only the entry keeps a label on the price axis.
function drawPositionLines() {
  positionLines.forEach((l) => candleSeries.removePriceLine(l));
  positionLines = [];
  for (const t of account.open.filter((t) => t.symbol === state.symbol)) {
    positionLines.push(candleSeries.createPriceLine({ price: t.entry, color: cssVar("--accent"), lineVisible: false, axisLabelVisible: true, title: "" }));
  }
  drawBoxes();
}

// Smart-money drawings (smc.js): worked out again only when the candles change, drawn on every frame.
const SMC_OF = { bos: "smc_bos", liq: "smc_liq", level: "smc_liq", fvg: "smc_fvg", ifvg: "smc_fvg", ob: "smc_ob" };
let smcCache = { key: "", shapes: null };
let smcFault = null;
function drawSmartMoney(html, xOf, yOf, W, vb) {
  if (state.replay && !vb.length) return;
  if (!["smc_bos", "smc_liq", "smc_fvg", "smc_ob"].some((id) => indOn.has(id)) || vb.length < 30) return;
  const key = `${state.symbol}|${state.displayMin}|${vb.length}|${vb.at(-1).time}|${vb.at(-1).close}`;
  if (smcCache.key !== key) {
    try { smcCache = { key, shapes: smartMoney(vb) }; } catch (e) { console.warn("smart-money drawings", e); smcCache = { key, shapes: null }; }
  }
  const s = smcCache.shapes;
  if (!s) return;
  const on = (cls) => indOn.has(SMC_OF[cls.split(" ")[0]]);
  const x = (time) => (time == null ? W : xOf(time));
  // labels that would sit on top of another one are left off (the shape stays), so the chart stays readable
  const used = [];
  const label = (y, text) => { if (used.some((u) => Math.abs(u - y) < 11)) return ""; used.push(y); return `<span>${text}</span>`; };
  for (const bx of s.boxes) {
    if (!on(bx.cls)) continue;
    const x0 = x(bx.t0), x1 = x(bx.t1), y1 = yOf(bx.top), y2 = yOf(bx.bot);
    if (x0 == null || x1 == null || y1 == null || y2 == null || x0 >= W) continue;
    const left = Math.max(0, x0);
    html.push(`<div class="smc-box ${bx.cls}" style="left:${left}px;top:${Math.min(y1, y2)}px;width:${Math.max(2, x1 - left)}px;height:${Math.max(2, Math.abs(y2 - y1))}px">${x1 >= W - 1 ? label(Math.min(y1, y2), bx.label) : `<span>${bx.label}</span>`}</div>`);
  }
  for (const ln of s.lines) {
    if (!on(ln.cls)) continue;
    const roomy = (from, to) => to - from > ln.label.length * 5.5 + 6; // a short line keeps its shape and drops its name
    const x0 = x(ln.t0), x1 = x(ln.t1), y = yOf(ln.price);
    if (x0 == null || x1 == null || y == null || x0 >= W || x1 <= 0) continue;
    const left = Math.max(0, x0);
    html.push(`<div class="smc-line ${ln.cls}" style="left:${left}px;top:${y}px;width:${Math.max(4, x1 - left)}px">${x1 >= W - 1 ? label(y - 10, ln.label) : roomy(left, x1) ? `<span>${ln.label}</span>` : ""}</div>`);
  }
  if (indOn.has("smc_liq")) for (const m of s.marks) {
    const mx = xOf(m.t), my = yOf(m.price);
    if (mx == null || my == null || mx < 0 || mx >= W) continue;
    html.push(`<div class="smc-mark ${m.dir > 0 ? "bull" : "bear"}" style="left:${mx}px;top:${my}px">${m.label}</div>`);
  }
}

// Indicators with a settings window (kzp.js, fx4.js): worked out when the candles or settings change, drawn on every frame.
const TFS = [[5, "5 minutes"], [15, "15 minutes"], [30, "30 minutes"], [60, "1 hour"], [240, "4 hours"]];
const OVER = {
  kzp: { title: "KZP [TFO]", form: KZP_FORM, start: KZP_START, presets: [["Your starting settings", KZP_START], ["Original settings", KZP_ORIGINAL]], problems: kzpProblems, run: (b, v, m, how) => kzp(b, v, m, how) },
  fx4: { title: "FX4°", form: FX4_FORM, start: FX4_START, presets: [["Your starting settings", FX4_START]], run: (b, v, m, how) => fx4(b, v, m, how) },
};
const overSets = JSON.parse(localStorage.getItem("apex-ind-set") || "{}"), overCache = {}, overTold = new Set();
const overSet = (id) => ({ v: { ...OVER[id].start, ...overSets[id]?.v }, show: { ...Object.fromEntries(SHOWS.map(([k]) => [k, true])), ...overSets[id]?.show }, tfs: overSets[id]?.tfs || TFS.map(([m]) => m) });
let overRev = 0;
function indSettings(id) {
  if (!indOn.has(id)) { indOn.add(id); localStorage.setItem("apex-indicators", JSON.stringify([...indOn])); } // settings of a hidden one would change nothing you can see
  const o = OVER[id];
  openSettings({ title: o.title, form: o.form, set: overSet(id), presets: o.presets, timeframes: TFS, problems: o.problems, change: (s) => {
    overSets[id] = JSON.parse(JSON.stringify(s)); overRev++;
    localStorage.setItem("apex-ind-set", JSON.stringify(overSets));
    drawBoxes();
  } });
  drawBoxes();
}
// How this market keeps time: one that trades on Saturdays never closes, currencies open at 17:00 New York, the rest at 18:00.
function marketDay(vb) {
  const always = /BTC|ETH|SOL|XRP|CRASH|BOOM/.test(state.symbol) || vb.some((c) => new Date(c.time * 1000).getUTCDay() === 6 && c.time % 86400 >= 43200);
  const fx = /^(EUR|GBP|AUD|NZD|USD|CAD|CHF|JPY){2}$/.test(marketName(state.symbol));
  return { always, opens: always ? 24 + offset(vb.at(-1).time, "America/New_York") / 3600 : fx ? 17 : 18, fmt: (p) => fmt(p, decimals(state.candles.at(-1)?.close ?? p)) };
}
const LABEL_PX = { Tiny: 9.5, Small: 11, Normal: 13, Large: 16, Huge: 20 };
function drawOver(id, html, xOf, yOf, W, H, vb) {
  const { v, show, tfs } = overSet(id);
  if (!vb.length || !tfs.includes(state.displayMin)) return;
  const last = vb.at(-1), key = `${state.symbol}|${state.displayMin}|${vb.length}|${last.time}|${last.close}|${last.high}|${last.low}|${overRev}|${overCache[id]?.s.table?.live ? Math.floor(Date.now() / 1000) : ""}`;
  if (overCache[id]?.key !== key) {
    overCache[id] = { key, s: OVER[id].run(vb, v, state.displayMin, { ...marketDay(vb), now: state.replay ? last.time + state.displayMin * 60 : Date.now() / 1000 }) };
    for (const a of overCache[id].s.alerts) {
      const k = `${id}|${state.symbol}|${a}|${last.time}`;
      if (!overTold.has(k) && !state.replay) toast(`🔔 ${marketName(state.symbol)} broke the ${a}`);
      overTold.add(k);
    }
  }
  const s = overCache[id].s, x = (t) => (t == null ? W : xOf(t)), ink = (c) => c || "var(--text)";
  const border = (l) => `${l.width}px ${l.style.toLowerCase()} ${ink(l.color)}`;
  if (show.boxes) for (const q of s.boxes) {
    const a = x(q.t0), z = x(q.t1), y1 = yOf(q.top), y2 = yOf(q.bot);
    if (a == null || z == null || y1 == null || y2 == null || a >= W || z <= 0) continue;
    const left = Math.max(0, a), half = chart.timeScale().options().barSpacing / 2;
    html.push(`<div class="ov-box" style="left:${left}px;top:${y1}px;width:${Math.max(2, Math.min(W, z + half) - left)}px;height:${Math.max(1, y2 - y1)}px;background:color-mix(in srgb, ${ink(q.color)} ${q.alpha}%, transparent)"></div>`);
  }
  if (show.lines) {
    for (const q of s.lines) {
      const a = x(q.t0), z = x(q.t1), y = yOf(q.price);
      if (a == null || z == null || y == null || a >= W || z <= 0) continue;
      const left = Math.max(0, a);
      html.push(`<div class="ov-line" style="left:${left}px;top:${y - q.width / 2}px;width:${Math.max(1, Math.min(W, z) - left)}px;border-top:${border(q)}"></div>`);
    }
    for (const q of s.vlines) { const a = xOf(q.t); if (a != null && a >= 0 && a < W) html.push(`<div class="ov-vline" style="left:${a}px;height:${H}px;border-left:${border(q)}"></div>`); }
  }
  if (show.labels) {
    const used = (html.used ||= []); // shared, so the two indicators' names don't cover each other
    for (const q of s.labels) {
      const a = x(q.t), y = yOf(q.price), px = LABEL_PX[q.size] || 10, w = q.text.length * px * 0.58 + 6;
      if (a == null || y == null || a > W || a < 0) continue;
      let left = q.side === "right" ? a + 4 : a - w / 2;
      const top = q.side === "right" ? y - px * 0.65 : q.side === "up" ? y - px * 1.35 : y + 2;
      for (const u of used) if (Math.abs(u.top - top) < px && left < u.left + u.w && left + w > u.left) left = u.left + u.w; // beside the one already there
      if (left + w > W) left = Math.max(0, W - w); // no room on the right: over the line's end
      used.push({ left, top, w });
      html.push(`<div class="ov-label" title="${escapeHtml(q.tip)}" style="left:${left}px;top:${top}px;font-size:${px}px;color:${ink(q.color)}">${escapeHtml(q.text)}</div>`);
    }
    for (const q of s.days) { const a = xOf(q.t); if (a != null && a >= 0 && a < W) html.push(`<div class="ov-label" style="left:${a + 3}px;${q.top ? "top:4px" : "bottom:4px"};font-size:10px;color:var(--text)">${q.text}</div>`); }
  }
  if (show.tables && s.table) {
    const [vert, side] = s.table.at.toLowerCase().split(" ");
    html.push(`<table class="ov-table ${vert} ${side}" style="font-size:${LABEL_PX[s.table.size]}px">${s.table.rows.map((r) => `<tr>${r.map((c) => `<td ${c.span ? `colspan="${c.span}"` : ""} title="${escapeHtml(c.tip || "")}" style="${c.bg != null ? `background:color-mix(in srgb, ${ink(c.bg)} ${c.head || c.span ? 34 : 22}%, transparent);` : ""}${c.ink ? `color:${c.ink}` : ""}">${escapeHtml(c.t)}</td>`).join("")}</tr>`).join("")}</table>`);
  }
}
// Their names under the market's, each with settings and off.
const overNames = document.createElement("div");
overNames.className = "ov-names";
chartEl.parentElement.appendChild(overNames);
overNames.addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  e.stopPropagation();
  if (b.dataset.gear) indSettings(b.dataset.gear);
  else { indOn.delete(b.dataset.off); localStorage.setItem("apex-indicators", JSON.stringify([...indOn])); drawBoxes(); }
});
function nameOver() {
  const html = Object.keys(OVER).filter((id) => indOn.has(id)).map((id) => {
    const { v, show } = overSet(id);
    if (!show.inputs) return "";
    const line = OVER[id].form.flatMap(([, ...rows]) => rows.flat()).filter((c) => ["num", "text", "times", "pick"].includes(c.type)).map((c) => v[c.k]).join(" ");
    return `<div><b>${OVER[id].title}</b><span>${escapeHtml(line)}</span><button data-gear="${id}" title="Settings" aria-label="${OVER[id].title} settings">${GEAR}</button><button data-off="${id}" title="Take it off the chart" aria-label="Remove ${OVER[id].title}">✕</button></div>`;
  }).join("");
  if (html !== nameOver.shown) { overNames.innerHTML = html; nameOver.shown = html; }
}

const boxLayer = document.createElement("div");
boxLayer.className = "box-layer";
// The boxes' colours lie on their own sheet, blended with the chart, so a wick or candle inside a box stays sharp.
const boxTint = document.createElement("div");
boxTint.className = "box-layer box-tint";
chartEl.append(boxTint, boxLayer);
function drawBoxes() {
  const pane = chart.panes()[0];
  const ts = chart.timeScale();
  const W = ts.width(), H = pane?.getHeight() ?? chartEl.clientHeight;
  for (const l of [boxLayer, boxTint]) { l.style.width = `${W}px`; l.style.height = `${H}px`; }
  const vb = viewBars();
  const xOf = (time) => {
    const bt = barStart(time, vb);
    const x = bt == null ? null : ts.timeToCoordinate(bt);
    if (x != null) return x;
    const first = state.candles[0]?.time;
    return first != null && time < first ? 0 : null;
  };
  const yOf = (p) => candleSeries.priceToCoordinate(p);
  const f = (p) => fmt(p, decimals(p));
  const html = [], tints = [];
  const box = (x, y1, y2, cls, label) => {
    if (x == null || y1 == null || y2 == null) return;
    const top = Math.min(y1, y2), h = Math.max(2, Math.abs(y2 - y1)), left = Math.max(0, x);
    if (left >= W) return;
    const far = y2 < y1 ? "far-top" : "far-bottom"; // label at the end away from the entry
    if (!cls.startsWith("zone")) tints.push(`<div class="pbox ${cls.split(" ")[0]}" style="left:${left}px;top:${top}px;width:${W - left}px;height:${h}px"></div>`);
    html.push(`<div class="pbox ${cls} ${far}${h < 34 ? " slim" : ""}" style="left:${left}px;top:${top}px;width:${W - left}px;height:${h}px">${label ? `<span>${label}</span>` : ""}</div>`);
  };
  // A fault in the smart-money drawings must not stop the trade boxes, or repeat four times a second.
  try { drawSmartMoney(html, xOf, yOf, W, vb); } catch (e) {
    if (smcFault !== String(e)) { smcFault = String(e); pageError(e); }
  }
  for (const id of Object.keys(OVER)) if (indOn.has(id)) {
    try { drawOver(id, html, xOf, yOf, W, H, vb); } catch (e) { if (smcFault !== String(e)) { smcFault = String(e); pageError(e); } }
  }
  nameOver();
  // the latest map's zone
  const m = mapState.items[0];
  if (m && !state.replay && m.symbol === state.symbol) {
    box(xOf(Date.parse(m.time) / 1000), yOf(m.zone.high), yOf(m.zone.low), m.zone.side === "sell" ? "zone-sell" : "zone-buy", `${m.zone.side === "sell" ? "Sell-side" : "Buy-side"} zone`);
  }
  const mine = account.open.filter((t) => t.symbol === state.symbol);
  // The newest position gets the full risk/reward box; older ones on this market only a thin entry line,
  // so several trades don't bury the chart.
  const entry = (t, label, cls = "") => {
    const x = xOf(t.time), ye = yOf(t.entry);
    if (x != null && ye != null && x < W) html.push(`<div class="pentry ${cls}" style="left:${Math.max(0, x)}px;top:${ye}px;width:${W - Math.max(0, x)}px">${label ? `<span>${label}</span>` : ""}</div>`);
  };
  mine.slice(0, -1).forEach((t) => entry(t, "", "old"));
  const t = mine.at(-1);
  if (t) {
    const x = xOf(t.time);
    const r = Math.abs(t.target - t.entry) / Math.abs(t.entry - t.stop);
    // Once profits are protected the stop sits on the winning side: its label moves to the left, away from
    // the target's, and the reward-to-risk figure no longer means anything.
    const safe = (t.stop - t.entry) * (t.target - t.entry) > 0;
    box(x, yOf(t.entry), yOf(t.stop), safe ? "risk safe" : "risk", `SL ${f(t.stop)}${safe ? " · in profit" : ""}`);
    box(x, yOf(t.entry), yOf(t.target), "reward", `TP ${f(t.target)}${safe ? "" : ` · ${r.toFixed(1)}R`}`);
    if (state.replay) { // in a backtest the stop and target can be dragged
      for (const [k, price] of [["stop", t.stop], ["target", t.target]]) {
        const y = yOf(price);
        if (y != null) html.push(`<div class="bt-handle ${k}" data-k="${k}" data-id="${t.id}" style="top:${y}px" title="Drag to move the ${k === "stop" ? "stop loss" : "take profit"}"></div>`);
      }
    }
    const total = mine.reduce((a, p) => a + p.volume / contractSize(p.symbol), 0);
    let live = "";
    if (state.replay && state.candles.length) {
      const pl = account.pnlAt(t, account.exitPrice(t, state.candles.at(-1).close));
      const risk = Math.abs(t.entry - (t.stop0 ?? t.stop)) * (t.vol0 ?? t.volume) * (t.usd || 1);
      live = ` · ${pl >= 0 ? "+" : "−"}${fmt(Math.abs(pl), 2)}${risk ? ` (${(pl / risk).toFixed(2)}R)` : ""}`;
    }
    entry(t, (mine.length > 1 ? `${t.side} ${lots(t.symbol, t.volume)} · ${mine.length} open` : `${t.side} ${lots(t.symbol, t.volume)}`) + live);
  }
  // pending orders on this market: a dashed line, dragged to move it, ✕ to cancel
  for (const o of (account.pending || []).filter((x) => x.symbol === state.symbol)) {
    const price = orderDrag?.id === o.id && orderDrag.price != null ? orderDrag.price : o.price, y = yOf(price);
    if (y == null) continue;
    const name = `${o.side} ${o.kind.toUpperCase()}`, shift = price - o.price;
    html.push(`<div class="porder ${o.dir > 0 ? "buy" : "sell"}" style="top:${y}px;width:${W}px"><span data-order="${o.id}" title="Drag to move the order">${name} ${lots(o.symbol, o.volume)} · ${f(price)} · SL ${f(o.stop + shift)} · TP ${f(o.target + shift)}<i data-cancel-order="${o.id}" title="Cancel the order">✕</i></span></div>`);
  }
  // waiting orders on the MetaTrader account picked in the trade bar: the same line, id "m<ticket>"
  for (const o of (mt5.login ? mt5.orders : []).filter((x) => x.symbol === mt5.here)) {
    const id = "m" + o.ticket, price = orderDrag?.id === id && orderDrag.price != null ? orderDrag.price : o.price, y = yOf(price);
    if (y == null) continue;
    const shift = price - o.price, sl = o.sl ? f(o.sl + shift) : "-", tp = o.tp ? f(o.tp + shift) : "-";
    html.push(`<div class="porder mt5 ${o.side === "BUY" ? "buy" : "sell"}" style="top:${y}px;width:${W}px"><span data-order="${id}" title="Drag to move the order on MetaTrader">${mt5.real ? "REAL " : ""}${o.side} ${o.kind.toUpperCase()} ${o.volume} lot · ${f(price)} · SL ${sl} · TP ${tp}<i data-cancel-order="${id}" title="Cancel the order on MetaTrader">✕</i></span></div>`);
  }
  // price alerts on this market: a thin dashed line with a bell
  for (const x of account.alerts.filter((x) => x.symbol === state.symbol && !x.triggered)) {
    const y = yOf(chartAlerts.priceOf(x));
    if (y != null) html.push(chartAlerts.html(x, y, W));
  }
  for (const [l, h] of [[boxLayer, html.join("")], [boxTint, tints.join("")]]) if (l.shown !== h) { l.innerHTML = h; l.shown = h; } // left alone under the pointer
}
const chartAlerts = initAlerts({
  chart, series: candleSeries, chartEl, layer: boxLayer,
  on: {
    active: () => !state.replay && !!state.symbol, price: (p) => fmt(p, decimals(p)), name: () => marketName(state.symbol), toast, redraw: () => drawBoxes(),
    find: (id) => account.alerts.find((x) => x.id === id),
    add: (p) => addAlert(state.symbol, +p.toFixed(decimals(p))),
    line: (p) => drawing.level(p),
    // moved: a new alert, because which side the price must come from can change
    move(id, p, note) { const { symbol } = this.find(id); account.alerts = account.alerts.filter((x) => x.id !== id); addAlert(symbol, +p.toFixed(decimals(p)), note, true); },
    remove: (id) => { removeAlert(id); toast("Alert removed"); },
  },
});
// Dragging a backtest trade's stop or target: the price follows the pointer, on the right side of the entry only.
let btDrag = null;
boxLayer.addEventListener("pointerdown", (e) => {
  const h = e.target.closest(".bt-handle"); if (!h || !state.replay) return;
  e.preventDefault(); e.stopPropagation();
  btDrag = { id: h.dataset.id, k: h.dataset.k };
  document.documentElement.classList.add("drawing-drag"); // the hand stays while dragging
});
document.addEventListener("pointermove", (e) => {
  if (!btDrag) return;
  const t = account.open.find((x) => x.id === btDrag.id); if (!t) { btDrag = null; return; }
  const p = candleSeries.coordinateToPrice(e.clientY - chartEl.getBoundingClientRect().top);
  if (p == null) return;
  const last = state.candles.at(-1).close;
  if (btDrag.k === "stop") { if (t.stop0 == null) t.stop0 = t.stop; if ((last - p) * t.dir > 0) t.stop = p; }
  else if ((p - last) * t.dir > 0) t.target = p;
  drawBoxes();
});
document.addEventListener("pointerup", () => { if (btDrag) document.documentElement.classList.remove("drawing-drag"); btDrag = null; });
// Pending orders on the chart: drag the label to a new price, ✕ cancels.
orderDrag = null;
boxLayer.addEventListener("pointerdown", (e) => {
  const x = e.target.closest("[data-cancel-order]");
  if (x) { e.preventDefault(); e.stopPropagation(); cancelAny(x.dataset.cancelOrder); return; }
  const tag = e.target.closest("[data-order]");
  if (!tag || e.button) return;
  e.preventDefault(); e.stopPropagation();
  orderDrag = { id: tag.dataset.order, y: e.clientY, price: null };
  document.documentElement.classList.add("drawing-drag");
});
document.addEventListener("pointermove", (e) => {
  if (!orderDrag || (orderDrag.price == null && Math.abs(e.clientY - orderDrag.y) < 4)) return;
  const p = candleSeries.coordinateToPrice(e.clientY - chartEl.getBoundingClientRect().top);
  if (p > 0) { orderDrag.price = p; drawBoxes(); }
});
document.addEventListener("pointerup", () => {
  const d = orderDrag; orderDrag = null;
  if (!d) return;
  document.documentElement.classList.remove("drawing-drag");
  if (d.price == null) return;
  if (d.id.startsWith("m")) { mt5Move(+d.id.slice(1), +d.price.toFixed(decimals(d.price))); return; }
  const o = account.pending.find((x) => x.id === d.id), now = account.price(o?.symbol);
  const p = +d.price.toFixed(decimals(d.price));
  const below = o && (o.dir > 0) === (o.kind === "limit");
  if (o && now && (below ? p >= now : p <= now)) { toast(`A ${o.side === "BUY" ? "buy" : "sell"} ${o.kind} must stay ${below ? "below" : "above"} the price. Left where it was.`); drawBoxes(); return; }
  account.moveOrder(d.id, p);
  toast(`Order moved to ${fmt(p, decimals(p))}`);
});
chart.timeScale().subscribeVisibleLogicalRangeChange(() => requestAnimationFrame(drawBoxes));
new ResizeObserver(() => requestAnimationFrame(drawBoxes)).observe(chartEl);
// The price scale can move (auto-scale, dragging) without an event, so keep the boxes in step.
// Only when it did move: redrawing every box 4 times a second for nothing kept the PC busy.
let boxesAt = "";
setInterval(() => {
  if (document.hidden) return;
  const p = state.candles.at(-1)?.close ?? 1, r = chart.timeScale().getVisibleLogicalRange();
  const at = [candleSeries.priceToCoordinate(p), candleSeries.priceToCoordinate(p * 1.01), r?.from, r?.to, chartEl.clientWidth, chartEl.clientHeight].join();
  if (at !== boxesAt) { boxesAt = at; drawBoxes(); }
}, 250);
// While a button is held on the chart (dragging the price scale), on every frame that moved.
let boxesHeld = false;
chartEl.addEventListener("pointerdown", () => { boxesHeld = true; }, true);
let boxesQueued = false;
document.addEventListener("mousemove", () => { if (boxesHeld && !boxesQueued) { boxesQueued = true; requestAnimationFrame(() => { boxesQueued = false; drawBoxes(); }); } });
for (const k of ["pointerup", "pointercancel"]) document.addEventListener(k, () => { boxesHeld = false; requestAnimationFrame(drawBoxes); });
chartEl.addEventListener("wheel", () => requestAnimationFrame(drawBoxes), { passive: true, capture: true });

const marketName = (symbol) => (symbol ? symbol.replace("DEMO:", "") : "?");

function renderAccount() {
  const eq = account.equity();
  $("equity").textContent = fmt(eq, 2);
  const upnl = eq - account.balance;
  $("upnl").textContent = fmt(upnl, 2);
  $("upnl").className = upnl > 0 ? "pos" : upnl < 0 ? "neg" : "";
  const ids = state.symbol + account.open.map((t) => t.id).join();
  if (ids !== renderAccount.ids) { renderAccount.ids = ids; drawPositionLines(); }
  const counted = account.closed.filter((t) => !t.voided); // cancelled trades are not wins or losses
  const wins = counted.filter((t) => t.pnl > 0).length;
  const pnl = counted.reduce((s, t) => s + t.pnl, 0);
  $("acct").innerHTML = [
    ["Balance", fmt(account.balance, 2)], ["Equity", fmt(eq, 2)],
    ["Closed P&L", fmt(pnl, 2), pnl >= 0 ? "pos" : "neg"], ["Win rate", counted.length ? `${Math.round((100 * wins) / counted.length)}%` : "-"],
  ].map(([k, v, c]) => `<div><small>${k}</small><b class="${c ?? ""}">${v}</b></div>`).join("");
  $("positions").innerHTML = account.open.length ? account.open.map((t) => {
    const u = account.unrealized(t);
    return `<div class="row"><b class="${t.dir > 0 ? "pos" : "neg"}">${t.side}</b><span>${marketIcon(t.symbol)}<b>${marketName(t.symbol)}</b>${t.by === "bot" ? ` <small class="muted">bot</small>` : ""} ${lots(t.symbol, t.volume)} @ ${fmt(t.entry, decimals(t.entry))}</span><span class="${u >= 0 ? "pos" : "neg"}">${fmt(u, 2)}</span><button data-close="${t.id}">Close</button></div>`;
  }).join("") : `<p class="muted">No open positions.</p>`;
  if (account.pending.length) $("positions").insertAdjacentHTML("beforeend", account.pending.map((o) => `<div class="row pending"><b class="${o.dir > 0 ? "pos" : "neg"}">${o.side} ${o.kind.toUpperCase()}</b><span>${marketIcon(o.symbol)}<b>${marketName(o.symbol)}</b> ${lots(o.symbol, o.volume)} @ ${fmt(o.price, decimals(o.price))}${o.expires ? ` <small class="muted">today</small>` : ""}</span><span class="muted">pending</span><button data-cancel-order="${o.id}">Cancel</button></div>`).join(""));
  if (mt5.login && mt5.orders.length) $("positions").insertAdjacentHTML("beforeend", mt5.orders.map((o) => `<div class="row pending"><b class="${o.side === "BUY" ? "pos" : "neg"}">${o.side} ${o.kind.toUpperCase()}</b><span><b>${escapeHtml(o.symbol)}</b> ${o.volume} lot @ ${o.price}${o.day ? ` <small class="muted">today</small>` : ""}<br><small class="muted">MetaTrader ${escapeHtml(mt5.label)}</small></span><span class="muted">waiting</span><button data-cancel-order="m${o.ticket}">Cancel</button></div>`).join(""));
  const pend = state.symbol + JSON.stringify(account.pending.map((o) => [o.id, o.price])) + JSON.stringify(mt5.orders.map((o) => [o.ticket, o.price]));
  if (pend !== renderAccount.pend) { renderAccount.pend = pend; drawBoxes(); }
  renderAlerts();
  announceAlerts();
  if (!document.activeElement?.dataset?.noteText) renderJournal();
}

// ------------------------------------------------------------------ price alerts

function addAlert(symbol, price, note = "", moved = false) {
  const now = account.price(symbol) ?? price;
  account.alerts.push({ id: crypto.randomUUID().slice(0, 6), symbol, price, dir: price >= now ? "above" : "below", note: note.slice(0, 60), created: Math.floor(Date.now() / 1000) });
  account.save();
  renderAccount();
  drawBoxes();
  toast(`${moved ? "Alert moved" : "Alert set"}: ${marketName(symbol)} ${price >= now ? "rises to" : "falls to"} ${fmt(price, decimals(price))}`);
}
function removeAlert(id) {
  account.alerts = account.alerts.filter((x) => x.id !== id);
  account.save(); renderAccount(); drawBoxes();
}
function renderAlerts() {
  const list = [...account.alerts].sort((x, y) => (x.triggered ? 1 : 0) - (y.triggered ? 1 : 0) || y.created - x.created);
  $("alerts").innerHTML = list.map((x) => `<div class="alert-row ${x.triggered ? "done" : ""}">
      <span>${x.triggered ? "✓" : "🔔"}</span>
      <span class="grow"><b>${marketName(x.symbol)}</b> ${x.dir === "above" ? "rises to" : "falls to"} ${fmt(x.price, decimals(x.price))}${x.note ? ` <span class="muted">· ${escapeHtml(x.note)}</span>` : ""}
      ${x.triggered ? `<br><small class="muted">reached ${new Date(x.triggered * 1000).toLocaleString()}</small>` : ""}</span>
      <button data-alert-del="${x.id}" aria-label="Delete alert">✕</button></div>`).join("") || `<p class="muted">No alerts.</p>`;
  if (!$("notify-box").contains(document.activeElement)) showSoundSettings();
}
// Sounds and notifications (kept in this browser); the owner also has the private Telegram switch.
let ownerAlerts = null;
async function showSoundSettings() {
  if (!state.config?.guest && !ownerAlerts) { try { ownerAlerts = await api("/api/alerts"); } catch { ownerAlerts = null; } }
  const owner = ownerAlerts && !state.config?.guest ? { ...ownerAlerts, set: async (on) => { ownerAlerts = await api("/api/alerts", { telegram: on }); toast(on ? "Important alerts go to your private Telegram chat" : "Telegram alerts off"); } } : null;
  renderSettings($("notify-box"), owner);
}
const escapeHtml = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
$("alert-add").addEventListener("click", () => {
  const p = parseFloat($("alert-price").value);
  if (!(p > 0)) { toast("Type a price first"); return; }
  addAlert(state.symbol, p, $("alert-note").value);
  $("alert-price").value = ""; $("alert-note").value = "";
});
$("alerts").addEventListener("click", (e) => {
  const id = e.target.closest("[data-alert-del]")?.dataset.alertDel;
  if (!id) return;
  removeAlert(id);
});
// The laptop marks alerts as reached; tell this page too when it is open.
let seenTriggered = null;
function announceAlerts() {
  const done = account.alerts.filter((x) => x.triggered).map((x) => x.id);
  if (seenTriggered) for (const x of account.alerts) if (x.triggered && !seenTriggered.has(x.id)) {
    note("alert", `Alert on ${marketName(x.symbol)}`, `${marketName(x.symbol)} crossing ${fmt(x.price, decimals(x.price))}${x.note ? ` · ${x.note}` : ""}`,
      { symbol: x.symbol, tag: `alert-${x.id}`, action: { label: "Edit alert", run: () => openPanel("account") } });
  }
  seenTriggered = new Set(done);
}

// ------------------------------------------------------------------ journal

const journalState = { days: 30, noteOpen: null };
function stats(trades) {
  const n = trades.length, wins = trades.filter((t) => t.pnl > 0);
  const gross = wins.reduce((s, t) => s + t.pnl, 0), loss = -trades.filter((t) => t.pnl <= 0).reduce((s, t) => s + t.pnl, 0);
  const rs = trades.map((t) => { const risk = Math.abs(t.entry - (t.stop0 ?? t.stop)) * (t.vol0 ?? t.volume) * (t.usd || 1); return risk ? t.pnl / risk : 0; });
  return { n, win: n ? Math.round((100 * wins.length) / n) : null, pnl: gross - loss, pf: loss ? gross / loss : gross ? Infinity : null, r: n ? rs.reduce((s, x) => s + x, 0) / n : null };
}
function statRows(groups) {
  return Object.entries(groups).sort((a, b) => b[1].length - a[1].length).map(([k, list]) => {
    const s = stats(list);
    return `<tr><td>${k}</td><td class="n">${s.n}</td><td class="n">${s.win}%</td><td class="n ${s.pnl >= 0 ? "pos" : "neg"}">${fmt(s.pnl, 0)}</td><td class="n">${s.r?.toFixed(2)}R</td></tr>`;
  }).join("");
}
function group(list, key) { const g = {}; for (const t of list) (g[key(t)] ??= []).push(t); return g; }
function renderJournal() {
  const since = journalState.days ? Date.now() / 1000 - journalState.days * 86400 : 0;
  const list = account.closed.filter((t) => !t.voided && (t.exitTime ?? t.time) >= since);
  const s = stats(list);
  const best = list.reduce((b, t) => (!b || t.pnl > b.pnl ? t : b), null), worst = list.reduce((b, t) => (!b || t.pnl < b.pnl ? t : b), null);
  const head = `<table class="j-table"><tr><th></th><th class="n">Trades</th><th class="n">Won</th><th class="n">P&L</th><th class="n">Avg</th></tr>`;
  const hourName = (h) => `${String(h).padStart(2, "0")}:00–${String((h + 3) % 24).padStart(2, "0")}:00`;
  $("journal").innerHTML = list.length ? `
    <div class="j-cards">
      <div><small>Trades</small><b>${s.n}</b></div>
      <div><small>Won</small><b>${s.win}%</b></div>
      <div><small>P&L</small><b class="${s.pnl >= 0 ? "pos" : "neg"}">${fmt(s.pnl, 0)}</b></div>
      <div><small>Profit factor</small><b>${s.pf === Infinity ? "∞" : s.pf?.toFixed(2) ?? "-"}</b></div>
      <div><small>Average</small><b>${s.r?.toFixed(2)}R</b></div>
      <div><small>Best / worst</small><b><span class="pos">${fmt(best.pnl, 0)}</span> / <span class="neg">${fmt(worst.pnl, 0)}</span></b></div>
    </div>
    <div class="j-sub">By market</div>${head}${statRows(group(list, (t) => marketName(t.symbol)))}</table>
    <div class="j-sub">By time of day (your clock, when the trade opened)</div>${head}${statRows(group(list, (t) => hourName(Math.floor(new Date(t.time * 1000).getHours() / 3) * 3)))}</table>
    <div class="j-sub">By who traded and how</div>${head}${statRows(group(list, (t) => `${t.by === "bot" ? "Bot" : "You"}${t.strategy ? ` · ${t.strategy}` : ""}`))}</table>
    <div class="j-sub">By how it ended</div>${head}${statRows(group(list, (t) => t.reason === "manual" ? "closed by you" : t.reason))}</table>`
    : `<p class="muted">No closed trades in this period.</p>`;
  $("history").innerHTML = list.slice(-40).reverse().map((t) => {
    const open = journalState.noteOpen === t.id;
    return `<div class="trade-row"><div class="top"><b class="${t.dir > 0 ? "pos" : "neg"}">${t.side}</b>
      <span class="grow"><b>${marketName(t.symbol)}</b> ${lots(t.symbol, t.volume)} · ${t.by === "bot" ? "bot" : "you"} · ${t.reason === "manual" ? "closed" : t.reason}</span>
      <span class="${t.pnl >= 0 ? "pos" : "neg"}">${fmt(t.pnl, 2)}</span></div>
      <div class="meta">${new Date(t.time * 1000).toLocaleString([], { dateStyle: "short", timeStyle: "short" })} · ${fmt(t.entry, decimals(t.entry))} → ${fmt(t.exit, decimals(t.exit))}
        <button class="ghost note-btn" data-note="${t.id}">${t.note ? "✎ note" : "+ note"}</button></div>
      ${t.note && !open ? `<div class="meta">📝 ${escapeHtml(t.note)}</div>` : ""}
      ${open ? `<textarea data-note-text="${t.id}" placeholder="Why you took it, what you'd do differently...">${escapeHtml(t.note || "")}</textarea>` : ""}</div>`;
  }).join("") || `<p class="muted">No trades yet.</p>`;
}
$("j-range").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  journalState.days = +b.dataset.days;
  $("j-range").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
  renderJournal();
});
$("history").addEventListener("click", (e) => {
  const id = e.target.closest("[data-note]")?.dataset.note; if (!id) return;
  journalState.noteOpen = journalState.noteOpen === id ? null : id;
  renderJournal();
  document.querySelector(`[data-note-text="${id}"]`)?.focus();
});
$("history").addEventListener("change", (e) => {
  const id = e.target.dataset.noteText; if (!id) return;
  const t = account.closed.find((x) => x.id === id); if (!t) return;
  t.note = e.target.value.trim().slice(0, 500);
  journalState.noteOpen = null;
  account.save(); renderJournal();
});

// Positions on markets that aren't on screen still need their stops and targets watched,
// and their profit valued at a fresh price.
// While no page was open (phone locked, laptop asleep) nothing watched the stops, so the first round
// after opening catches up on every candle since each trade was opened, on every market.
let caughtUp = false;
async function watchOtherMarkets() {
  if (state.replay) return;
  const all = !caughtUp;
  const symbols = [...new Set(account.open.map((t) => t.symbol).filter((s) => s && (all || s !== state.symbol)))];
  for (const symbol of symbols) {
    try {
      const oldest = Math.min(...account.open.filter((t) => t.symbol === symbol).map((t) => t.time));
      const limit = all ? Math.min(2000, Math.ceil((Date.now() / 1000 - oldest) / (BASE_MIN * 60)) + 2) : 3;
      const { candles } = await api(`/api/candles?symbol=${encodeURIComponent(symbol)}&limit=${Math.max(3, limit)}`);
      if (state.replay || (!all && symbol === state.symbol) || !candles.length) continue;
      if (symbol !== state.symbol) account.prices[symbol] = candles.at(-1).close;
      for (const c of candles) account.onBar(c, symbol);
      account.save();
    } catch { /* try again on the next round */ }
  }
  caughtUp = true;
  renderAccount();
}

window.addEventListener("storage", (e) => {
  if (e.key !== "apex-account" || state.replay) return;
  account.sync();
  renderAccount();
  renderSignals();
});

function updatePrices() {
  panes.tick();
  const p = account.price();
  if (!p) return;
  account.mark();
  const d = decimals(p);
  const q = quotes[state.symbol];
  const spread = q && !state.replay ? Math.max(0, q.ask - q.bid) : 0;
  $("bid").textContent = fmt(p, d);
  $("ask").textContent = fmt(p + spread, d);
  $("spread").textContent = `spread ${fmt(spread, d)}`;
  renderQuote(p, d);
  const sig = currentSignal();
  if (sig?.atr && state.config) {
    const mr = { ...state.config.risk, ...(state.analysis?.risk || {}) };
    const dist = sig.atr * mr.stop_atr_multiple;
    $("sltp").textContent = `SL ${fmt(dist, d)} · TP ${fmt(dist * mr.reward_risk_ratio, d)} away`;
  }
  renderAccount();
}

// ------------------------------------------------------------------ replay

let liveAccount = null;
let coach = null; // prop-firm rules on the replay, and what a trade means (coach.js)

function setupReplayDates() {
  const input = $("replay-date");
  const days = [...new Set(state.allCandles.map((c) => isoDay(c.time)))];
  // Keep at least ~3 days of history before the replay start so indicators are warmed up.
  input.min = days[Math.min(3, days.length - 1)];
  input.max = days.at(-2) ?? days.at(-1);
  input.value = days.at(-4) ?? input.max;
}

function startReplay() {
  const day = $("replay-date").value;
  startReplayAt(state.allCandles.findIndex((c) => isoDay(c.time) >= day));
}

function startReplayAt(startIdx, carryAcct = null) {
  clearPlan();
  if (startIdx < 50) { if (carryAcct) coach?.end(); return toast("Pick a later candle so there is enough history before it."); }
  exitReplay(false); // one is running: finish and keep it first, so its money is never taken for the real account
  stopLive();
  liveAccount = { balance: account.balance, open: account.open, closed: account.closed };
  Object.assign(account, carryAcct ?? { balance: account.start, open: [], closed: [] });
  state.replay = { cursor: startIdx, start: startIdx, timer: null };
  state.candles = state.allCandles.slice(0, startIdx);
  $("mode").className = "badge replay";
  $("mode").textContent = "Backtest";
  $("replay-bar").classList.remove("hidden");
  $("replay-summary").innerHTML = "";
  if (isPhone()) closePanel(); // the chart needs the screen
  renderChart(true);
  renderSignalPanel();
  renderAccount();
  replayTime();
  coach?.start(!!carryAcct);
  renderBtStats();
}

function replayStep() {
  const r = state.replay;
  if (!r) return;
  if (r.cursor >= state.allCandles.length) { pauseReplay(); toast("End of data"); return finishReplay(); }
  const bar = state.allCandles[r.cursor++];
  state.candles.push(bar);
  const before = account.closed.length;
  coach?.candle(bar);
  account.onBar(bar);
  coach?.after(bar);
  const hit = account.closed.slice(before).filter((t) => t.reason === "stop loss" || t.reason === "take profit");
  const shown = aggregate(state.candles.slice(-Math.ceil(state.displayMin / BASE_MIN) - 1), state.displayMin).at(-1);
  showBar(shown);
  renderSignals();
  renderSignalPanel();
  updatePrices();
  replayTime();
  renderBtStats();
  // A trade hit its stop or target: stop right on that candle, so the result can be looked at.
  if (hit.length && $("rb-autopause").checked) {
    pauseReplay();
    const t = hit.at(-1);
    const risk = Math.abs(t.entry - (t.stop0 ?? t.stop)) * (t.vol0 ?? t.volume) * (t.usd || 1);
    const R = risk ? t.pnl / risk : 0;
    const be = Math.abs(R) < 0.05;
    note(t.reason === "take profit" || R > 0.05 ? "tp" : be ? "info" : "sl", `${t.reason === "take profit" ? "TP hit" : be ? "Breakeven stop hit" : "SL hit"} · ${marketName(t.symbol)}`,
      `${R >= 0 ? "+" : "−"}${Math.abs(R).toFixed(1)}R / ${t.pnl >= 0 ? "+" : "−"}$${Math.abs(t.pnl).toFixed(2)}. Press ▶ or place the next trade.`, { tag: "replay-hit" });
  }
}

// Back one candle (only while no trade is open, so a result can't be undone).
function replayBack() {
  const r = state.replay;
  if (!r) return;
  pauseReplay();
  if (coach?.on()) return toast("No going back in a challenge: the real one can't either.");
  if (account.open.some((t) => t.symbol === state.symbol)) return toast("Close your open trade before going back.");
  if (state.candles.length <= 51) return;
  state.candles.pop(); r.cursor--;
  renderChart(); renderSignalPanel(); updatePrices(); replayTime();
}

// Managing the open backtest trade: close half, move the stop to the entry, or close it.
function btTrade() { return account.open.filter((x) => x.symbol === state.symbol).at(-1); }
function btHalf() {
  const t = btTrade(); if (!t) return;
  const price = account.exitPrice(t, account.price(t.symbol) ?? t.entry);
  if (t.vol0 == null) t.vol0 = t.volume;
  const half = { ...t, volume: t.volume / 2 };
  t.volume /= 2;
  const pnl = account.pnlAt(half, price);
  account.balance += pnl;
  account.closed.push({ ...half, id: `${t.id}h${account.closed.length}`, exit: price, exitTime: state.candles.at(-1).time, pnl, reason: "half closed" });
  renderAccount(); renderBtStats(); toast(`Half closed: ${pnl >= 0 ? "+" : ""}${fmt(pnl, 2)}`);
}
function btBreakeven() {
  const t = btTrade(); if (!t) return;
  const last = state.candles.at(-1).close;
  if ((last - t.entry) * t.dir <= 0) return toast("The trade isn't in profit yet.");
  if (t.stop0 == null) t.stop0 = t.stop;
  t.stop = t.entry; drawBoxes(); toast("Stop moved to the entry");
}
function btClose() { const t = btTrade(); if (t) account.close(t.id); }

// Backtest results: from this session's own practice balance.
function btStats() {
  const t = account.closed, n = t.length;
  const wins = t.filter((x) => x.pnl > 0), losses = t.filter((x) => x.pnl <= 0);
  const pnl = t.reduce((s, x) => s + x.pnl, 0);
  const gw = wins.reduce((s, x) => s + x.pnl, 0), gl = -losses.reduce((s, x) => s + x.pnl, 0);
  const rs = t.map((x) => { const risk = Math.abs(x.entry - (x.stop0 ?? x.stop)) * (x.vol0 ?? x.volume) * (x.usd || 1); return risk ? x.pnl / risk : 0; });
  let peak = account.start, bal = account.start, dd = 0;
  for (const x of t) { bal += x.pnl; peak = Math.max(peak, bal); dd = Math.max(dd, peak - bal); }
  return { n, wins: wins.length, pnl, pf: gl ? gw / gl : (gw ? Infinity : 0), avgR: n ? rs.reduce((s, v) => s + v, 0) / n : 0, dd, rs };
}
function renderBtStats() {
  if (!state.replay) return;
  const s = btStats();
  $("rb-stats").textContent = s.n ? `${s.n} trades · ${Math.round((100 * s.wins) / s.n)}% won · ${s.pnl >= 0 ? "+" : "−"}${fmt(Math.abs(s.pnl), 2)}` : "No trades yet";
  $("rb-trade").classList.toggle("hidden", !account.open.some((x) => x.symbol === state.symbol));
  coach?.check();
  finishReplay();
}

const replayTime = () => ($("rb-time").textContent = stamp(state.candles.at(-1).time, true));
function playReplay() { const r = state.replay; if (!r || r.timer) return; r.timer = setInterval(replayStep, +$("rb-speed").value); $("rb-play").textContent = "⏸"; }
function pauseReplay() { const r = state.replay; if (!r?.timer) return; clearInterval(r.timer); r.timer = null; $("rb-play").textContent = "▶"; }

function finishReplay() {
  const s = btStats(), t = account.closed;
  const pf = s.pf === Infinity ? "∞" : fmt(s.pf, 2);
  let bal = account.start; const pts = [bal, ...t.map((x) => (bal += x.pnl))];
  const lo = Math.min(...pts), hi = Math.max(...pts), sp = hi - lo || 1;
  const curveSvg = t.length ? `<svg class="bt-curve" viewBox="0 0 100 40" preserveAspectRatio="none" aria-label="Balance curve"><path class="${pts.at(-1) >= pts[0] ? "pos" : "neg"}" d="${pts.map((v, i) => `${i ? "L" : "M"}${((i / (pts.length - 1)) * 100).toFixed(1)} ${(38 - ((v - lo) / sp) * 36).toFixed(1)}`).join("")}"/></svg>` : "";
  $("replay-summary").innerHTML = curveSvg + `<div class="metrics"><div><small>Trades</small><b>${s.n}</b></div><div><small>Win rate</small><b>${s.n ? Math.round((100 * s.wins) / s.n) : 0}%</b></div><div><small>Result</small><b class="${s.pnl >= 0 ? "pos" : "neg"}">${fmt(s.pnl, 2)}</b></div><div><small>Average R</small><b>${fmt(s.avgR, 2)}</b></div><div><small>Profit factor</small><b>${pf}</b></div><div><small>Worst drop</small><b>${fmt(s.dd, 2)}</b></div></div>`
    + (t.length ? `<div class="bt-trades">${t.slice().reverse().map((x, i) => `<div><span class="${x.dir > 0 ? "pos" : "neg"}">${x.side}</span><span>${fmt(x.entry, decimals(x.entry))} → ${fmt(x.exit, decimals(x.exit))}</span><span class="${x.pnl >= 0 ? "pos" : "neg"}">${x.pnl >= 0 ? "+" : ""}${fmt(x.pnl, 2)} (${fmt(s.rs[t.length - 1 - i], 1)}R)</span></div>`).join("")}</div>` : "");
}

// Finished backtests are kept on this device, newest first.
function saveBacktest() {
  const s = btStats();
  if (!s.n || !state.replay) return;
  const list = JSON.parse(localStorage.getItem("apex-backtests") || "[]");
  list.unshift({ at: Date.now(), symbol: state.symbol, from: state.allCandles[state.replay.start ?? 0]?.time, to: state.candles.at(-1)?.time, n: s.n, wins: s.wins, pnl: s.pnl, avgR: s.avgR });
  localStorage.setItem("apex-backtests", JSON.stringify(list.slice(0, 20)));
  // each trade also goes to the Journal, tagged "backtest"
  const jt = JSON.parse(localStorage.getItem("apex-backtest-trades") || "[]");
  for (const x of account.closed) jt.unshift({ key: `bt-${x.id}-${x.time}`, tag: "backtest", by: "you", symbol: x.symbol, side: x.side, open: x.time, close: x.exitTime, minutes: ((x.exitTime ?? x.time) - x.time) / 60, pnl: x.pnl, entry: x.entry, exit: x.exit });
  localStorage.setItem("apex-backtest-trades", JSON.stringify(jt.slice(0, 500)));
}
function renderBtHistory() {
  const list = JSON.parse(localStorage.getItem("apex-backtests") || "[]");
  const day = (t) => (t ? new Date(t * 1000).toISOString().slice(0, 10) : "?");
  $("bt-history").innerHTML = list.length ? `<h3>Your past backtests</h3><div class="bt-trades">${list.map((b) => `<div><span>${escapeHtml(b.symbol)}</span><span>${day(b.from)} → ${day(b.to)}</span><span class="${b.pnl >= 0 ? "pos" : "neg"}">${b.n} trades · ${Math.round((100 * b.wins) / b.n)}% · ${b.pnl >= 0 ? "+" : ""}${fmt(b.pnl, 2)}</span><button type="button" class="ghost" data-bt-remove="${b.at}" title="Remove this backtest and its trades">Remove</button></div>`).join("")}</div>` : "";
}
renderBtHistory();

function exitReplay(reload = true) {
  if (!state.replay) return;
  pauseReplay();
  finishReplay();
  saveBacktest();
  renderBtHistory();
  state.replay = null;
  coach?.end();
  if (liveAccount) Object.assign(account, liveAccount);
  liveAccount = null;
  $("replay-bar").classList.add("hidden");
  state.candles = state.allCandles;
  if (reload) {
    setModeBadge();
    renderChart(true);
    renderSignalPanel();
    renderAccount();
    startLive(state.symbol, state.meta || {});
  }
}

// ------------------------------------------------------------------ backtest

let equityChart = null;
async function runBacktest() {
  $("bt-metrics").innerHTML = `<p class="muted">Running...</p>`;
  try {
    const res = await api("/api/backtest", { symbol: state.symbol, candles: state.allCandles.map(toApi), spread: +$("bt-spread").value || 0 });
    const m = res.metrics;
    const cell = (k, v, cls = "") => `<div><small>${k}</small><b class="${cls}">${v}</b></div>`;
    $("bt-metrics").innerHTML = [
      cell("Return", `${m.total_return_pct}%`, m.total_return_pct >= 0 ? "pos" : "neg"),
      cell("Trades", m.trades), cell("Win rate", `${m.win_rate_pct}%`), cell("Profit factor", m.profit_factor ?? "-"),
      cell("Max drawdown", `${m.max_drawdown_pct}%`, "neg"), cell("Sharpe", m.sharpe),
      cell("Avg win", fmt(m.avg_win, 2), "pos"), cell("Avg loss", fmt(m.avg_loss, 2), "neg"),
    ].join("") + (m.halted_reason ? `<div style="grid-column: span 2"><small>Loss protection</small><b class="neg">${m.halted_reason}</b></div>` : "");
    if (!equityChart) {
      equityChart = LW.createChart($("bt-equity"), { autoSize: true, layout: { background: { color: cssVar("--surface") }, textColor: cssVar("--muted"), attributionLogo: false }, grid: { vertLines: { visible: false }, horzLines: { color: cssVar("--line") } }, timeScale: { visible: false, minBarSpacing: 0.01 }, rightPriceScale: { borderVisible: false } });
      equityChart.line = equityChart.addSeries(LW.AreaSeries, { lineColor: cssVar("--accent"), topColor: tint("--accent", .35), bottomColor: tint("--accent", 0), lineWidth: 2 });
    }
    equityChart.line.setData(res.equity);
    requestAnimationFrame(() => equityChart.timeScale().fitContent());
  } catch (e) {
    $("bt-metrics").innerHTML = `<p class="neg">${e.message}</p>`;
  }
}

// ------------------------------------------------------------------ accuracy report

async function runEvaluate() {
  const out = $("ev-out");
  if (!state.allCandles.length) { out.innerHTML = `<p class="muted">Load a market first.</p>`; return; }
  out.innerHTML = `<p class="muted">Testing ${state.allCandles.length.toLocaleString()} candles. This takes 10 to 30 seconds...</p>`;
  $("ev-run").disabled = true;
  try {
    const r = await api("/api/evaluate", { symbol: state.symbol, candles: state.allCandles.map(toApi), spread: +$("ev-spread").value || 0 });
    const o = r.overall;
    const cell = (k, v, cls = "") => `<div><small>${k}</small><b class="${cls}">${v}</b></div>`;
    const ret = (v) => `<span class="${v >= 0 ? "pos" : "neg"}">${v}%</span>`;
    const rows = r.walk_forward.map((w) => `<div class="row"><b>${w.window}</b><span>${w.from} to ${w.to}</span><span>${w.fixed.trades}</span>${ret(w.fixed.total_return_pct)}<span>${w.tuned ? ret(w.tuned.total_return_pct) : "-"}</span></div>`).join("");
    const hits = r.hit_rates.map((h) => cell(`Direction right after ${h.horizon_bars} bars`, `${h.hit_rate_pct ?? "-"}% <small style="display:inline">vs ${h.chance_pct}% chance</small>`, h.significant ? "pos" : "")).join("");
    out.innerHTML = `
      <div class="ev-verdict ${r.verdict.level}"><b>${r.verdict.label}</b>${r.verdict.detail}</div>
      <div class="metrics">
        ${cell("Return (all windows)", `${o.total_return_pct}%`, o.total_return_pct >= 0 ? "pos" : "neg")}
        ${cell("Buy and hold", `${r.buy_and_hold_pct}%`)}
        ${cell("Trades", o.trades)}${cell("Win rate", `${o.win_rate_pct}%`)}
        ${cell("Profit factor", o.profit_factor ?? "-")}${cell("Max drawdown", `${o.max_drawdown_pct}%`, "neg")}
        ${cell("Beats random entries", `${r.random_baseline.beats_pct ?? "-"}% of ${r.random_baseline.runs} runs`)}
        ${cell("Random median return", `${r.random_baseline.median_return_pct ?? "-"}%`)}
        ${hits}
      </div>
      <h3>Walk-forward windows</h3>
      <div class="table ev"><div class="row head"><span>#</span><span>Period</span><span>Trades</span><span>Return</span><span>Tuned</span></div>${rows}</div>
      <p class="muted" style="font-size:11px">"Tuned" picks the signal threshold on the previous window only, then trades this one. Every trade risks the same amount, so the signals are judged on their own. Past results don't guarantee future ones.</p>`;
  } catch (e) {
    out.innerHTML = `<p class="neg">${e.message}</p>`;
  } finally {
    $("ev-run").disabled = false;
  }
}

// ------------------------------------------------------------------ wiring

const isPhone = () => window.matchMedia("(max-width: 700px)").matches;

// Where a tapped phone notification points: /?sym=XAUUSD&view=chart, /?view=challenge or /?view=account.
// Also sent by the service worker (sw.js) when APEX was already open.
async function openLink(href) {
  const u = new URL(href, location.origin), sym = u.searchParams.get("sym"), view = u.searchParams.get("view");
  const rail = (name) => document.querySelector(`.rail button[data-open="${name}"]`);
  const show = (name) => { const b = rail(name); if (b && !b.classList.contains("on")) b.click(); return b; };
  if (sym && [...$("symbol").options].some((o) => o.value === sym)) {
    if (sym !== state.symbol) { localStorage.setItem("apex-symbol", sym); $("symbol").value = sym; loadSymbol(sym); }
    if (!view || view === "chart") $("panel-close").click(); // the chart itself, on the phone too
  }
  if (view === "account") show("account");
  if (view === "challenge") {
    for (let i = 0; i < 25 && !rail("me"); i++) await new Promise((r) => setTimeout(r, 200)); // mine.js adds it
    if (!show("me")) return;
    for (let i = 0; i < 25; i++) {
      const t = document.querySelector('.mine-tabs [data-tab="challenge"]');
      if (t) { if (!t.classList.contains("on")) t.click(); break; }
      await new Promise((r) => setTimeout(r, 200));
    }
  }
}
navigator.serviceWorker?.addEventListener("message", (e) => { if (e.data?.type === "apex-open") openLink(e.data.url); });

function closePanel() {
  $("panel").classList.add("closed");
  $("home").classList.add("hidden");
  document.querySelectorAll(".rail button").forEach((b) => b.classList.remove("on"));
}

// A tap shows its answer (the button lit, the page open) in the next frame; the heavier work of filling
// it in runs just after that frame, so no button waits on it.
function afterPaint(fn) {
  let done = false;
  const go = () => { if (!done) { done = true; fn(); } };
  requestAnimationFrame(() => setTimeout(go, 0));
  setTimeout(go, 100); // a hidden page gets no frames
}
const scrollKeep = { moved: 0 };
function openPanel(name) {
  scrollKeep.moved = Date.now(); // a new page may open at its top
  // Clicking the open button again closes its panel, which leaves more room for the charts.
  if (document.querySelector(`.rail button.on[data-open="${name}"]`)) {
    closePanel();
    return;
  }
  document.querySelectorAll(".rail button").forEach((b) => b.classList.toggle("on", b.dataset.open === name));
  $("home").classList.toggle("hidden", name !== "home");
  if (name === "home") { $("panel").classList.add("closed"); $("home").scrollTop = 0; afterPaint(() => { loadHome(); loadHomeWatch(); }); return; }
  document.querySelectorAll(".panel-body").forEach((p) => p.classList.toggle("hidden", p.dataset.panel !== name));
  $("panel").classList.remove("closed");
  $("panel").scrollTop = 0; // every page opens at its top, not where the last one was left
  afterPaint(() => {
    if (!document.querySelector(`.rail button.on[data-open="${name}"]`)) return; // already left for another page
    if (name === "watch") loadWatch();
    // Maps used to wait until the chart and its signal had loaded (seconds over the phone link): opened
    // before that, they load now.
    if (name === "maps" && mapState.loaded !== state.symbol) loadMaps();
    if (name === "desk") runDesk();
    if (name === "account") { renderAccount(); import("/static/guestbroker.js?v=20270103ln").then((m) => m.show(window.apex)).catch((e) => console.error("guestbroker.js", e)); }
  });
}

document.querySelectorAll(".rail button[data-open]").forEach((b) => b.addEventListener("click", () => openPanel(b.dataset.open)));

// A safety net for every page: a refresh that rebuilds a page shrinks it for a moment, and the browser then
// drops the scroll position to the top. Without a touch, a wheel, a key or a page change just before, the
// position comes back. (On the phone Home jumped to the top every 10 seconds.)
for (const ev of ["touchstart", "touchmove", "wheel", "keydown", "pointerdown"]) addEventListener(ev, () => { scrollKeep.moved = Date.now(); }, { passive: true, capture: true });
for (const el of [$("home"), $("panel")]) {
  let last = 0, lastAt = 0;
  el.addEventListener("scroll", () => {
    const top = el.scrollTop, now = Date.now(), quiet = now - lastAt > 250; // a fling's glide scrolls every frame
    lastAt = now;
    if (top < last - 40 && quiet && now - scrollKeep.moved > 1000) {
      requestAnimationFrame(() => { if (el.scrollHeight - el.clientHeight >= last) el.scrollTop = last; else last = el.scrollTop; });
      return;
    }
    last = top;
  }, { passive: true });
}
document.querySelectorAll("#tf button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll("#tf button").forEach((x) => x.classList.toggle("on", x === b));
  state.displayMin = +b.dataset.tf;
  localStorage.setItem("apex-tf", state.displayMin);
  syncChartBar();
  const min = state.displayMin;
  afterPaint(() => {
    if (state.displayMin !== min) return; // tapped another one already
    panes.changed();
    if (VIEW_TF[min] && !state.replay) loadView().then(() => renderChart(true));
    else renderChart(true);
  });
}));
const marketPicker = initPicker({ select: $("symbol"), api, fmt, decimals, escapeHtml, spark });
$("symbol").addEventListener("change", (e) => { localStorage.setItem("apex-symbol", e.target.value); loadSymbol(e.target.value); });
// One tap, one trade: a double tap (or a slow answer) must not open the same trade twice.
let trading = false;
async function tapTrade(side) {
  if (trading) return;
  trading = true;
  try { if (window.apexBeforeTrade && !(await window.apexBeforeTrade(side))) { trading = false; return; } } // the pre-trade checklist (mine.js)
  catch (e) { trading = false; toast(e.message); return; }
  $("buy").disabled = $("sell").disabled = true;
  const had = account.open.length;
  if (mt5.login) {
    try { await mt5Trade(side, orderKind); } catch (e) { toast(e.message); } finally { setTimeout(() => { trading = false; $("buy").disabled = $("sell").disabled = false; }, 800); }
    return;
  }
  if (orderKind !== "market") {
    try { await account.placeOrder(side, orderKind); } catch (e) { toast(e.message); } finally { setTimeout(() => { trading = false; $("buy").disabled = $("sell").disabled = false; }, 800); }
    return;
  }
  try { await account.trade(side); if (account.open.length > had) pulse($(side.toLowerCase())); } catch (e) { toast(e.message); } finally { setTimeout(() => { trading = false; $("buy").disabled = $("sell").disabled = false; }, 800); }
}
// Market, limit or stop: the two trade buttons say which, and a price box comes up for the last two.
let orderKind = "market";
document.querySelector(".otype").addEventListener("click", (e) => {
  const k = e.target.closest("[data-otype]")?.dataset.otype;
  if (!k) return;
  orderKind = k;
  document.querySelectorAll(".otype button").forEach((b) => b.classList.toggle("on", b.dataset.otype === k));
  document.querySelector(".oprice").classList.toggle("hidden", k === "market");
  const word = k === "market" ? "" : ` ${k.toUpperCase()}`;
  $("buy").firstChild.textContent = `BUY${word}`; $("sell").firstChild.textContent = `SELL${word}`;
  if (k !== "market" && !$("oprice").value) { const p = account.price(); if (p) $("oprice").value = p.toFixed(decimals(p)); }
  if (k !== "market") $("oprice").focus();
});
// ------------------------------------------------------------------ your own MetaTrader accounts from the trade bar
// Picking one of them in the trade bar makes BUY / SELL (market, limit or stop) go to that account: MetaTrader
// checks the order, you confirm the size and risk it shows, then it's sent. Its waiting orders are drawn on the chart.
function cancelAny(id) { if (String(id).startsWith("m")) mt5Cancel(+String(id).slice(1)); else account.cancelOrder(id); }
async function mt5Accounts() {
  let got;
  try { got = await api("/api/mt5/orders"); } catch { return; } // guests: their own page has theirs
  mt5.accounts = got.accounts || [];
  if (!mt5.accounts.length) return;
  const sel = $("oacct");
  sel.innerHTML = `<option value="">Practice</option>` + mt5.accounts.map((a) => `<option value="${escapeHtml(a.login)}">${a.prop ? "Challenge" : escapeHtml(a.broker || "MetaTrader")} ${escapeHtml(a.login)}${a.kind === "real" ? " · REAL" : a.kind ? ` · ${escapeHtml(a.kind)}` : ""}</option>`).join("");
  document.querySelector(".oacct").classList.remove("hidden");
  const keep = localStorage.getItem("apex-oacct") || "";
  sel.value = mt5.accounts.some((a) => a.login === keep) ? keep : "";
  pickMt5(sel.value);
}
function pickMt5(login) {
  const a = mt5.accounts.find((x) => x.login === login);
  Object.assign(mt5, { login: a ? login : "", label: a ? `${a.prop ? "Challenge" : a.broker || ""} ${a.login}`.trim() : "", real: a?.kind === "real", orders: [], here: null });
  localStorage.setItem("apex-oacct", mt5.login);
  document.querySelector(".oacct").classList.toggle("real", mt5.real);
  renderAccount(); drawBoxes();
  if (mt5.login) refreshMt5();
}
async function refreshMt5() {
  if (!mt5.login) return;
  const login = mt5.login;
  try {
    const got = await api(`/api/mt5/orders?login=${encodeURIComponent(login)}&symbol=${encodeURIComponent(state.symbol || "")}`);
    if (mt5.login !== login) return;
    mt5.orders = got.orders; mt5.here = got.here;
  } catch (e) { if (mt5.login === login) { mt5.orders = []; mt5.here = null; } }
  renderAccount(); drawBoxes();
}
async function mt5Trade(side, kind) {
  if (watchOnly.has(state.symbol)) { toast(`${state.symbol} is for watching only. It can't be traded.`); return; }
  if (state.replay) { toast("Replay trades the practice account. Pick Practice in the trade bar."); return; }
  const at = kind === "market" ? null : parseFloat(String($("oprice").value).replace(/,/g, ""));
  if (kind !== "market" && !(at > 0)) { toast("Type the price for the order first."); $("oprice").focus(); return; }
  const p = await account.plan(side, at); // the stop and target, from this market's usual move
  if (p.error) { toast(p.error); return; }
  const d = decimals(p.price);
  const body = { action: "place", login: mt5.login, symbol: state.symbol, side, kind, price: at, sl: +p.stop.toFixed(d), tp: +p.target.toFixed(d), risk_pct: p.riskPct, expiry: $("oexp").value };
  const c = await api("/api/mt5/orders", body); // MetaTrader's check only: nothing is sent yet
  const what = `${side}${kind === "market" ? "" : ` ${kind.toUpperCase()} at ${c.price}${body.expiry === "day" ? " (today only)" : ""}`} ${c.volume} lot ${c.symbol}
Stop loss ${c.sl} · Take profit ${c.tp || "-"}
Risk if the stop is hit: ${fmt(c.risk, 2)} ${c.currency} (${c.risk_pct}% of the balance)`;
  if (!confirm(`${c.real ? "REAL MONEY on" : "Order on"} ${mt5.label}:

${what}

MetaTrader checked it. Send it?`)) return;
  await api("/api/mt5/orders", { ...body, confirm: true });
  toast(kind === "market" ? `${side} ${c.volume} lot ${c.symbol} sent to MetaTrader` : `${side} ${kind} placed on MetaTrader, waiting for ${c.price}`);
  refreshMt5();
}
async function mt5Cancel(ticket) {
  const o = mt5.orders.find((x) => x.ticket === ticket); if (!o) return;
  if (!confirm(`Cancel the ${o.side.toLowerCase()} ${o.kind} ${o.volume} lot ${o.symbol} @ ${o.price} on ${mt5.label}?`)) return;
  try { await api("/api/mt5/orders", { action: "cancel", login: mt5.login, ticket }); toast("Order cancelled on MetaTrader"); } catch (e) { toast(e.message); }
  refreshMt5();
}
async function mt5Move(ticket, price) {
  const o = mt5.orders.find((x) => x.ticket === ticket); if (!o) { drawBoxes(); return; }
  const shift = price - o.price, sl = o.sl ? +(o.sl + shift).toFixed(decimals(price)) : 0, tp = o.tp ? +(o.tp + shift).toFixed(decimals(price)) : 0;
  if (!confirm(`${mt5.real ? "REAL MONEY: move" : "Move"} the ${o.side.toLowerCase()} ${o.kind} on ${mt5.label} to ${price}?
Stop loss ${sl || "-"} · Take profit ${tp || "-"}`)) { drawBoxes(); return; }
  try { await api("/api/mt5/orders", { action: "modify", login: mt5.login, ticket, price, sl, tp }); toast(`Order moved to ${price} on MetaTrader`); } catch (e) { toast(e.message); }
  refreshMt5();
}
$("oacct").addEventListener("change", (e) => pickMt5(e.target.value));
$("symbol").addEventListener("change", () => { if (mt5.login) { mt5.here = null; setTimeout(refreshMt5, 300); } });
setInterval(() => { if (mt5.login && !document.hidden) refreshMt5(); }, 10_000);
setTimeout(mt5Accounts, 1500);
$("buy").addEventListener("click", () => tapTrade("BUY"));
$("sell").addEventListener("click", () => tapTrade("SELL"));
$("risk-up").addEventListener("click", () => ($("risk").value = Math.min(2, +$("risk").value + 0.1).toFixed(1)));
document.querySelector(".risk-chips")?.addEventListener("click", (e) => {
  const v = e.target.closest("[data-risk]")?.dataset.risk;
  if (v) { $("risk").value = v; document.querySelectorAll(".risk-chips button").forEach((b) => b.classList.toggle("on", b.dataset.risk === v)); }
});
$("risk-down").addEventListener("click", () => ($("risk").value = Math.max(0.1, +$("risk").value - 0.1).toFixed(1)));
$("positions").addEventListener("click", (e) => { const id = e.target.dataset.close; if (id) account.close(id); if (e.target.dataset.cancelOrder) cancelAny(e.target.dataset.cancelOrder); });
$("acct-reset").addEventListener("click", () => {
  if (state.replay || confirm("Reset your practice account to 10,000? Its open trades and history are cleared.")) account.reset();
});
$("desk-run").addEventListener("click", runDesk);
// ------------------------------------------------------------------ always-on bot (runs on the laptop)

const serverBot = { state: null, symbols: [] };
function announceBot(old, s) {
  if (!old || !s) return;
  const was = new Set(old.open.map((t) => t.id)), now = new Set(s.open.map((t) => t.id));
  for (const t of s.open) if (!was.has(t.id)) note("info", `Bot opened ${t.side} ${t.symbol}`, `${lots(t.symbol, t.volume)} @ ${fmt(t.entry, decimals(t.entry))}`, { symbol: t.symbol, tag: `bot-${t.id}` });
  for (const t of old.open) if (!now.has(t.id)) {
    const c = s.closed.find((x) => x.id === t.id) || t;
    const pnl = c.pnl ?? 0, why = c.reason || "closed";
    const kind = why === "take profit" || (why !== "stop loss" && pnl > 0) ? "tp" : pnl < 0 || why === "stop loss" ? "sl" : "info";
    note(kind, `${why === "take profit" ? "TP hit" : why === "stop loss" ? "SL hit" : "Bot closed"} · ${t.symbol}`,
      `${t.side} ${why}, ${pnl >= 0 ? "+" : "−"}${fmt(Math.abs(pnl), 2)}`, { symbol: t.symbol, tag: `bot-${t.id}-x` });
  }
}
async function loadBot() {
  try {
    const old = serverBot.state;
    serverBot.state = await api("/api/bot");
    announceBot(old, serverBot.state);
    renderBot();
  } catch { /* keep the last view */ }
}
async function postBot(body) {
  try {
    serverBot.state = await api("/api/bot", body);
    renderBot();
    return true;
  } catch (e) { toast(e.message); renderBot(); return false; } // the switches go back to how the bot really is
}
function setBot(on) {
  postBot({ enabled: on }).then((ok) => ok && toast(on ? "Auto-trader on (practice money, runs on the laptop)" : "Auto-trader off"));
}
function renderBot() {
  const s = serverBot.state;
  if (!s) return;
  // Only the owner may change the bot: everyone else sees it read-only.
  const locked = s.can_control === false;
  $("bot-locked").classList.toggle("hidden", !locked);
  document.querySelector('[data-panel="bot"]').classList.toggle("read-only", locked);
  document.querySelectorAll("#bot-mode button").forEach((x) => x.classList.toggle("on", (x.dataset.mode === "on") === s.enabled));
  $("bot-state").textContent = s.enabled ? "ON" : "OFF";
  $("bot-state").className = s.enabled ? "bot-state on" : "bot-state";
  if (document.activeElement !== $("bot-risk")) $("bot-risk").value = s.risk_pct;
  $("bot-protect").checked = s.protect !== false;
  $("bot-protect").disabled = locked;
  const chosen = new Set(s.symbols);
  const live = serverBot.symbols.filter((m) => !m.symbol.startsWith("DEMO:") && m.category !== "Your files" && !m.watch_only);
  $("bot-markets").innerHTML = live.map((m) => `<label title="${m.name}"><input type="checkbox" value="${m.symbol}" ${chosen.has(m.symbol) ? "checked" : ""} ${locked ? "disabled" : ""}/>${m.symbol}</label>`).join("");
  $("bot-risk").disabled = locked;
  $("bot-acct").innerHTML = [["Balance", fmt(s.balance, 2)], ["Equity", fmt(s.equity, 2)],
    ["Closed P&L", fmt(s.closed_pnl, 2), s.closed_pnl >= 0 ? "pos" : "neg"], ["Win rate", s.win_rate_pct == null ? "-" : `${s.win_rate_pct}%`]]
    .map(([k, v, c]) => `<div><small>${k}</small><b class="${c ?? ""}">${v}</b></div>`).join("");
  // Weekend hours, the same as apex/hours.py: everything but crypto is closed from Friday 21:00 to Sunday 22:00 GMT.
  const now = new Date(), day = now.getUTCDay(), hour = now.getUTCHours();
  const weekend = (day === 5 && hour >= 21) || day === 6 || (day === 0 && hour < 22);
  const crypto = new Set(serverBot.symbols.filter((m) => m.category === "Crypto" || m.practice).map((m) => m.symbol));
  $("bot-paused").innerHTML = (s.paused || []).map((p) => `<p class="muted">⏸ ${escapeHtml(p.symbol)}: ${escapeHtml(p.strategy)} has been losing, so real money sits it out until ${new Date(p.until).toLocaleDateString()}. Practice trades continue.</p>`).join("");
  $("bot-status").innerHTML = s.symbols.map((sym) => {
    const m = s.markets[sym] || {};
    const sig = m.signal ?? "-";
    const note = m.error ? `<span class="neg">${escapeHtml(m.error)}</span>` : s.enabled && typeof m.closed === "string" ? escapeHtml(m.closed) : s.enabled && weekend && !crypto.has(sym) ? "Closed for the weekend, opens Sunday 22:00 GMT" : m.news_block ? `Paused: ${escapeHtml(m.news_block.currency)} ${escapeHtml(m.news_block.title)}` : `${m.strategy ?? (s.enabled ? "starting..." : "bot is off")}${m.regime ? ` · ${m.regime}` : ""}`;
    return `<div class="row"><b class="with-mi">${marketIcon(sym)}${sym}</b><b class="${sig === "BUY" ? "pos" : sig === "SELL" ? "neg" : ""}">${sig}</b><span class="muted">${note}</span></div>`;
  }).join("") || `<p class="muted">Pick at least one market.</p>`;
  $("bot-telegram").classList.toggle("hidden", !s.telegram);
  $("bot-learning").innerHTML = s.learning ? learningHtml(s.learning) : "";
  $("bot-trial").innerHTML = (s.trials || []).map(trialHtml).join("");
  $("bot-positions").innerHTML = s.open.length ? s.open.map((t) => `<div class="row"><b class="${t.dir > 0 ? "pos" : "neg"}">${t.side}</b><span>${marketIcon(t.symbol)}<b>${t.symbol}</b> ${lots(t.symbol, t.volume)} @ ${fmt(t.entry, decimals(t.entry))}</span><span class="${t.pnl >= 0 ? "pos" : "neg"}">${fmt(t.pnl, 2)}</span><button data-bot-close="${t.id}">Close</button></div>`).join("") : `<p class="muted">No open positions.</p>`;
  $("bot-history").innerHTML = s.closed.slice(0, 15).map((t) => `<div class="row"><b class="${t.dir > 0 ? "pos" : "neg"}">${t.side}</b><span>${marketIcon(t.symbol)}<b>${t.symbol}</b> ${t.reason}</span><span class="${t.pnl >= 0 ? "pos" : "neg"}">${fmt(t.pnl, 2)}</span><span></span></div>`).join("") || `<p class="muted">No trades yet.</p>`;
  $("bot-log").innerHTML = s.log.map((l) => `<div><span class="muted">${new Date(l.time).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}</span> ${escapeHtml(l.msg)}</div>`).join("") || `<p class="muted">Nothing yet.</p>`;
  $("bot-notify").textContent = s.notifications ? "Phone notifications are on for every trade." : "";
}
// What the bot learned from its own trades (apex/lessons.py): a practice account only, never copied.
function learningHtml(l) {
  const head = "<h3>What the bot has learned</h3>";
  if (!l.ready) return `${head}<p class="muted">Reading the trades so far. This takes a few minutes after APEX starts.</p>`;
  const r = (x) => `<span class="${x >= 0 ? "pos" : "neg"}">${x >= 0 ? "+" : ""}${x.toFixed(1)}R</span>`;
  const row = (x, tag) => `<p><b>${tag}</b> ${escapeHtml(x.text)} <span class="muted">(${x.trades} trades, ${x.wins} won, ${r(x.total_r)})</span></p>`;
  const n = l.recorded, acct = (name, a) => `<div><small>${name}</small><b>${fmt(a.balance, 2)}</b><small>${a.trades} trades, ${a.wins} won, ${r(a.total_r)}</small></div>`;
  return `${head}
    <p class="muted">${n.total} trades recorded, won and lost: ${n.bot} by the bot, ${n.telegram} Telegram signals, ${n.broker} on broker accounts, ${n.you} by you, ${n.trial} in trials. <a class="muted" href="/api/diary.csv">Download them all</a></p>
    ${l.lessons.map((x) => row(x, x.action === "skip" ? "Skip:" : "Trade bigger:")).join("") || `<p>No lesson is proven yet. ${l.markets_checked ? "" : "Older prices are still being checked. "}The bot keeps trading as normal.</p>`}
    ${l.watching.length ? `<details><summary>Still watching (${l.watching.length})</summary>${l.watching.map((x) => row(x, x.way < 0 ? "Losing so far:" : "Winning so far:")).join("")}<p class="muted">These become lessons only if older prices show the same. The learning model can't be checked on older prices yet, so it is only watched.</p></details>` : ""}
    <div class="metrics">${acct("Bot as it is", l.plain)}${acct("Bot with lessons", l.learned)}</div>
    <p class="muted">The same new trades on two $10,000 practice balances. Practice only: lessons never change what is copied to your accounts. 1R is the amount risked on one trade.</p>`;
}
// A practice trial (apex/trial.py, apex/asia_trial.py, apex/structure_trial.py): its own trades, never copied to an account.
function trialHtml(t) {
  const r = (x) => `<span class="${x >= 0 ? "pos" : "neg"}">${x >= 0 ? "+" : ""}${x.toFixed(1)}R</span>`;
  const row = (x, text) => `<div class="row"><b class="${x.dir > 0 ? "pos" : "neg"}">${x.side}</b><span><b>${escapeHtml(x.symbol)}</b> ${text}</span>${r(x.r)}<span></span></div>`;
  return `<h3>Practice trial: ${escapeHtml(t.name)}</h3>
    <p class="muted">${t.markets.map(escapeHtml).join(", ")} only, never copied to your accounts. ${t.trades ? `${t.trades} closed, ${t.wins} won, total ${r(t.total_r)}.` : "No closed trades yet."} 1R is the amount risked on one trade.</p>
    ${t.by_market?.length ? `<p>${t.by_market.map((m) => `${escapeHtml(m.symbol)} ${r(m.total_r)} <span class="muted">(${m.trades})</span>`).join(" · ")}</p>` : ""}
    <div class="table">${t.open.map((x) => row(x, `open @ ${fmt(x.entry, decimals(x.entry))}`)).join("")}${t.closed.map((x) => row(x, escapeHtml(x.reason))).join("")}</div>`;
}
$("bot-markets").addEventListener("change", () => postBot({ symbols: [...document.querySelectorAll("#bot-markets input:checked")].map((i) => i.value) }));
$("bot-risk").addEventListener("change", (e) => postBot({ risk_pct: +e.target.value || 1 }));
$("bot-positions").addEventListener("click", async (e) => {
  const id = e.target.dataset.botClose;
  if (!id) return;
  try { serverBot.state = await api(`/api/bot/positions/${id}/close`, {}); renderBot(); } catch (err) { toast(err.message); }
});
$("bot-reset").addEventListener("click", async () => {
  if (!confirm("Reset the bot's practice account to 10,000? Its trades and history are cleared.")) return;
  try { serverBot.state = await api("/api/bot/reset", {}); renderBot(); } catch (e) { toast(e.message); }
});
document.querySelectorAll("#bot-mode button").forEach((b) => b.addEventListener("click", () => setBot(b.dataset.mode === "on")));
$("bt-run").addEventListener("click", runBacktest);
$("panel-close").addEventListener("click", closePanel);
if (isPhone()) closePanel(); // start with the chart in full view
$("ev-run").addEventListener("click", runEvaluate);
$("replay-start").addEventListener("click", startReplay);
$("rb-play").addEventListener("click", () => (state.replay?.timer ? pauseReplay() : playReplay()));
$("rb-step").addEventListener("click", () => { pauseReplay(); replayStep(); });
$("rb-speed").addEventListener("change", () => { if (state.replay?.timer) { pauseReplay(); playReplay(); } });
$("rb-autopause").checked = localStorage.getItem("apex-bt-autopause") !== "0";
$("rb-autopause").addEventListener("change", (e) => localStorage.setItem("apex-bt-autopause", e.target.checked ? "1" : "0"));
$("rb-exit").addEventListener("click", () => exitReplay());
$("rb-back").addEventListener("click", replayBack);
$("rb-half").addEventListener("click", btHalf);
$("rb-be").addEventListener("click", btBreakeven);
$("rb-close").addEventListener("click", btClose);
// Select bar (like a chart replay's scissors): a line follows the pointer with the candle's date and the
// future greyed out; a click cuts the chart there. Works again at any time during a replay.
let pickingStart = false;
const scissor = document.createElement("div");
scissor.className = "bt-scissor hidden";
scissor.innerHTML = '<i></i><span></span>';
chartEl.appendChild(scissor);
function startSelectBar() {
  if (state.replay) exitReplay();
  pickingStart = true;
  document.body.classList.add("bt-picking");
  if (isPhone()) closePanel();
  toast("Move to the candle where the replay should start, then click it");
}
function stopSelectBar() { pickingStart = false; document.body.classList.remove("bt-picking"); scissor.classList.add("hidden"); }
$("bt-pick").addEventListener("click", startSelectBar);
chart.subscribeCrosshairMove((p) => {
  if (!pickingStart) return;
  if (!p.point || p.time == null) { scissor.classList.add("hidden"); return; }
  scissor.classList.remove("hidden");
  scissor.style.left = `${p.point.x}px`;
  scissor.querySelector("span").textContent = stamp(p.time, true);
});
chart.subscribeClick((p) => {
  if (!pickingStart || p.time == null) return;
  stopSelectBar();
  replayFrom(p.time);
});
function replayFrom(t) {
  const idx = state.allCandles.findIndex((c) => c.time > t);
  startReplayAt(idx < 0 ? state.allCandles.length - 1 : idx);
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && pickingStart) stopSelectBar(); });
$("rb-select").addEventListener("click", startSelectBar);
// The control bar can be dragged by its label.
{
  const bar = $("replay-bar"); let d = null;
  bar.querySelector(".rb-label").addEventListener("pointerdown", (e) => {
    const r = bar.getBoundingClientRect(), pr = bar.offsetParent.getBoundingClientRect();
    d = { dx: e.clientX - r.left, dy: e.clientY - r.top, pr }; e.preventDefault();
  });
  document.addEventListener("pointermove", (e) => {
    if (!d) return;
    Object.assign(bar.style, { left: `${e.clientX - d.pr.left - d.dx}px`, top: `${e.clientY - d.pr.top - d.dy}px`, bottom: "auto", transform: "none" });
  });
  document.addEventListener("pointerup", () => { d = null; });
}
document.querySelector(".bt-tabs").addEventListener("click", (e) => {
  const t = e.target.closest("[data-bttab]")?.dataset.bttab; if (!t) return;
  document.querySelectorAll("[data-bttab]").forEach((b) => b.classList.toggle("on", b.dataset.bttab === t));
  $("bt-manual").classList.toggle("hidden", t !== "manual");
  $("bt-auto").classList.toggle("hidden", t !== "auto");
});
document.addEventListener("keydown", (e) => {
  if (!state.replay || e.ctrlKey || e.metaKey || e.altKey || e.target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
  if (e.key === "ArrowRight") { pauseReplay(); replayStep(); }
  if (e.key === "ArrowLeft") replayBack();
  if (e.key === "b" || e.key === "B") $("buy").click();
  if (e.key === "s" || e.key === "S") $("sell").click();
  if (e.key === " ") { e.preventDefault(); state.replay.timer ? pauseReplay() : playReplay(); }
});

// ------------------------------------------------------------------ maps (zones to watch, every 4 hours)

const OUTCOME = { held: "Held", broke: "Broke", reached: "Reached", "not reached": "Not reached" };
async function loadMaps() {
  if (state.replay) return;
  const symbol = state.symbol;
  try {
    const { maps, score } = await api(`/api/maps?symbol=${encodeURIComponent(symbol)}`);
    if (state.symbol !== symbol) return; // the last market's maps
    mapState.items = maps;
    mapState.loaded = symbol;
    const pct = (a, b) => (b ? `${Math.round((100 * a) / b)}%` : "-");
    $("map-score").innerHTML = !score.graded ? `<p class="muted" style="grid-column:1/-1;font-size:11px;margin:0">Scores appear once maps are a day old.</p>` : [["Maps checked", score.graded], ["Zone reached", pct(score.reached, score.graded)],
      ["Held after reaching", pct(score.held, score.reached)], ["Broke through", pct(score.broke, score.reached)]]
      .map(([k, v]) => `<div><small>${k}</small><b>${v}</b></div>`).join("");
    const when = (iso) => new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
    drawMapZone();
    if (mapState.open && maps.some((m) => m.id === mapState.open)) return openMap(mapState.open);
    mapState.open = null;
    $("map-list").innerHTML = maps.map((m, i) => {
      const o = m.outcome?.status;
      const tag = i === 0 && !o ? `<span class="tag held">Active</span>` : o ? `<span class="tag ${o === "held" ? "held" : o === "broke" ? "broke" : "wait"}">${OUTCOME[o]}</span>` : `<span class="tag wait">Open</span>`;
      return `<div class="map" data-map="${m.id}"><div class="meta"><span>Map · ${when(m.time)} · leans ${m.lean === "sell" ? "down" : "up"}</span>${tag}</div>${m.text}${m.targets ? `<div class="more">Open the map ›</div>` : ""}</div>`;
    }).join("") || `<p class="muted">No maps for this market yet. Tap "Map now" or wait for the next 4-hour mark.</p>`;
    drawMapZone();
  } catch { /* try again later */ }
}
function drawMapZone() {
  mapState.lines.forEach((l) => candleSeries.removePriceLine(l));
  mapState.lines = [];
  drawBoxes();
}

// A map's own page: a snapshot of the chart when it was written, the plan in words, and the levels.
function mapChart(m) {
  const W = 340, H = 210, padR = 52, bars = m.bars || [];
  if (!bars.length) return "";
  const levels = [m.zone.low, m.zone.high, m.invalidation, m.price, ...m.targets.map((t) => t.price)];
  let lo = Math.min(...bars.map((b) => b[3]), ...levels), hi = Math.max(...bars.map((b) => b[2]), ...levels);
  const pad = (hi - lo) * 0.06; lo -= pad; hi += pad;
  const y = (p) => ((hi - p) / (hi - lo)) * H;
  const bw = (W - padR) / bars.length;
  const f = (p) => fmt(p, m.digits ?? decimals(p));
  const candles = bars.map(([, o, h, l, c], i) => {
    const x = i * bw + bw / 2, up = c >= o, col = up ? cssVar("--up") : cssVar("--down");
    return `<line x1="${x}" x2="${x}" y1="${y(h)}" y2="${y(l)}" stroke="${col}" stroke-width="1"/><rect x="${x - bw * 0.35}" y="${y(Math.max(o, c))}" width="${bw * 0.7}" height="${Math.max(1, Math.abs(y(o) - y(c)))}" fill="${col}"/>`;
  }).join("");
  const sell = m.zone.side === "sell", zc = sell ? "242,84,91" : "54,211,153";
  const x0 = (W - padR) * 0.62;
  // Labels never overlap: each one is pushed down until it clears the one above it.
  const used = { left: [], right: [] };
  const slot = (side, want) => { let yy = want; for (const u of used[side].sort((a, b) => a - b)) if (Math.abs(yy - u) < 10) yy = u + 10; used[side].push(yy); return yy; };
  const line = (p, color, label, dash) => `<line x1="${x0}" x2="${W - padR}" y1="${y(p)}" y2="${y(p)}" stroke="${color}" stroke-dasharray="${dash}"/>${label ? `<text x="${x0 - 3}" y="${slot("left", y(p) + 3)}" fill="${color}" font-size="8.5" text-anchor="end">${label}</text>` : ""}<text x="${W - padR + 4}" y="${slot("right", y(p) + 3)}" fill="${color}" font-size="8.5">${f(p)}</text>`;
  return `<svg viewBox="0 0 ${W} ${H}" class="map-chart">${candles}
    <rect x="${x0}" y="${y(m.zone.high)}" width="${W - padR - x0}" height="${Math.max(2, y(m.zone.low) - y(m.zone.high))}" fill="rgba(${zc},.18)" stroke="rgba(${zc},.8)"/>
    <text x="${x0 - 3}" y="${slot("left", (y(m.zone.low) + y(m.zone.high)) / 2 + 3)}" fill="rgb(${zc})" font-size="8.5" text-anchor="end">${sell ? "Sell-side" : "Buy-side"} zone</text>
    ${line(m.invalidation, "#c9a227", "Invalidation", "4 3")}
    ${line(m.price, cssVar("--accent"), "Price then", "1 0")}
    ${m.targets.map((t, i) => line(t.price, cssVar("--muted"), i ? `Next target · ${t.r}R` : `Liquidity target · ${t.r}R`, "1 3")).join("")}
  </svg>`;
}
function openMap(id) {
  const m = mapState.items.find((x) => x.id === id);
  if (!m?.targets) return;
  const f = (p) => fmt(p, m.digits ?? decimals(p));
  const sell = m.zone.side === "sell", z = `${f(m.zone.low)}–${f(m.zone.high)}`;
  const above = m.price > m.zone.high, below = m.price < m.zone.low;
  const sideNote = sell
    ? (above ? `Price ${f(m.price)} was already above the zone, so a sell only makes sense if price comes back down into it and stalls there.` : `Price ${f(m.price)} was under the zone, so this waits for a rally up into it first. Selling before then is guessing.`)
    : (below ? `Price ${f(m.price)} was already below the zone, so a buy only makes sense if price climbs back into it and holds.` : `Price ${f(m.price)} was above the zone, so this waits for a dip into it first. Buying before then is guessing.`);
  const o = m.outcome?.status;
  const result = o === "held" ? "It worked: price reached the zone, turned, and hit the first target before the invalidation."
    : o === "broke" ? "It failed: price reached the zone and then went through the invalidation level."
    : o === "not reached" ? "Price never came back to the zone within a day, so there was no trade."
    : o === "reached" ? "Price reached the zone but hit neither the target nor the invalidation within a day."
    : "Still open. Price hasn't settled it yet.";
  $("map-list").innerHTML = `<div class="map-detail">
    <button class="ghost small" id="map-back">‹ All maps</button>
    <h3 class="map-title">${m.text}</h3>
    ${mapChart(m)}
    <p class="muted" style="font-size:11px">${new Date(m.time).toLocaleString()} · ${m.strategy} leaned ${sell ? "down" : "up"} (score ${m.score >= 0 ? "+" : ""}${m.score})</p>
    <h4>Where price stood</h4>
    <p>${sideNote}</p>
    <h4>A good entry</h4>
    <p>Let price come to <b>${z}</b> and show that ${sell ? "sellers" : "buyers"} still defend it: a candle that pokes into the zone and closes back ${sell ? "below" : "above"} it. That's a <b>retest that holds</b>. Chasing a candle that has already left the zone isn't. If you miss it, wait for the next return to the zone.</p>
    <h4>When the idea is wrong</h4>
    <p>It's over if price holds ${sell ? "above" : "below"} <b>${f(m.invalidation)}</b>. That means ${sell ? "buyers" : "sellers"} took the zone, so step aside and wait for a new map.</p>
    <h4>How it turned out</h4>
    <p>${result}</p>
    <div class="table map-levels">
      <div class="row"><span>Timeframes</span><b>${m.timeframes}</b></div>
      <div class="row"><span>Zone</span><b>${z}</b></div>
      <div class="row"><span>Invalidation</span><b class="neg">${f(m.invalidation)}</b></div>
      ${m.targets.map((t, i) => `<div class="row"><span>${i ? "Then" : "Target"}</span><b class="pos">${f(t.price)} <small class="muted">${t.r}R</small></b></div>`).join("")}
    </div>
  </div>`;
  $("map-back").addEventListener("click", () => { mapState.open = null; loadMaps(); });
  mapState.open = id;
}
$("map-list").addEventListener("click", (e) => {
  const card = e.target.closest("[data-map]");
  if (card) openMap(card.dataset.map);
});
$("map-now").addEventListener("click", async () => {
  try { await api("/api/maps/now", { symbol: state.symbol }); toast("New map ready"); loadMaps(); } catch (e) { toast(e.message); }
});

(async function init() {
  // While APEX restarts these can fail for minutes: keep asking, or the page stays dead until it's reloaded.
  const untilItAnswers = async (path) => {
    for (let wait = 5; ; wait = Math.min(wait * 2, 30)) {
      try { return await api(path); } catch { $("mode").textContent = "Waiting for APEX…"; await new Promise((r) => setTimeout(r, wait * 1000)); }
    }
  };
  const symbolsSoon = untilItAnswers("/api/symbols"); // both at once, not one after the other
  state.config = await untilItAnswers("/api/config");
  document.body.classList.toggle("guest", !!state.config.guest); // someone other than the owner: their own space
  BASE_MIN = Math.round(parseTf(state.config.timeframes[0]));
  if (BASE_MIN < 15 && !document.querySelector(`#tf button[data-tf="${BASE_MIN}"]`)) {
    $("tf").insertAdjacentHTML("afterbegin", `<button data-tf="${BASE_MIN}">${BASE_MIN}m</button>`);
    const b = $("tf").firstElementChild;
    b.addEventListener("click", () => {
      document.querySelectorAll("#tf button").forEach((x) => x.classList.toggle("on", x === b));
      state.displayMin = BASE_MIN;
      renderChart(true);
    });
  }
  const { symbols } = await symbolsSoon;
  for (const s of symbols) { if (s.watch_only) watchOnly.add(s.symbol); if (s.practice) practiceOnly.add(s.symbol); }
  const groups = {};
  for (const s of symbols) (groups[s.category] ??= []).push(s);
  $("symbol").innerHTML = Object.entries(groups).map(([cat, list]) =>
    `<optgroup label="${cat}">${list.map((s) => `<option value="${s.symbol}" title="${s.name}">${s.symbol.replace("DEMO:", "")} · ${s.name}</option>`).join("")}</optgroup>`).join("");
  account.load();
  renderAccount();
  // A tapped notification opens APEX at its market (/?sym=CRASH1000): that comes before the last one viewed.
  const linked = new URLSearchParams(location.search).get("sym");
  if (linked && symbols.some((s) => s.symbol === linked)) localStorage.setItem("apex-symbol", linked);
  const saved = localStorage.getItem("apex-symbol");
  const first = symbols.find((s) => s.symbol === saved)?.symbol ?? "XAUUSD";
  $("symbol").value = first;
  const savedTf = +localStorage.getItem("apex-tf");
  if (savedTf && savedTf !== state.displayMin && document.querySelector(`#tf button[data-tf="${savedTf}"]`)) {
    state.displayMin = savedTf;
    document.querySelectorAll("#tf button").forEach((x) => x.classList.toggle("on", +x.dataset.tf === savedTf));
    syncChartBar();
  }
  // The bot's real state comes from the laptop straight away, not after the first market's signal is
  // worked out (which can take a while), so the Bot button never shows OFF while the bot is on.
  serverBot.symbols = symbols;
  loadBot();
  setInterval(() => { if (!document.hidden) loadBot(); }, 20_000); // nothing to show while APEX is out of sight
  panes.start(first, state.displayMin);
  await loadSymbol(first);
  if (location.search) { openLink(location.href); history.replaceState(null, "", "/"); }
  watchOtherMarkets();
  setInterval(watchOtherMarkets, 30_000);
  loadHomeWatch(); // so Home opens with its boxes already there
  setInterval(() => { if (!document.hidden) loadMaps(); }, 60_000);
  loadActive();
  setInterval(() => { if (!document.hidden) loadActive(); }, 30_000);
})();

// ---------------------------------------------------------------- which laptop is active (apex/active.py)
async function loadActive() {
  try { renderActive(await api("/api/active")); } catch { /* an older server has no such endpoint */ }
}
function renderActive(s) {
  const standby = s && !s.active;
  const warn = s?.sync_warning;
  $("standby").classList.toggle("hidden", !standby && !warn);
  $("standby-take").classList.toggle("hidden", !standby);
  // When each other laptop was last the active one: tells at a glance how fresh its data is.
  const others = Object.entries(s?.seen || {}).filter(([m]) => m !== s.machine)
    .map(([m, at]) => `${m} was last active ${new Date(at * 1000).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}.`);
  if (standby) {
    const ago = s.seconds_since_beat == null ? "" : ` (seen ${Math.round(s.seconds_since_beat / 60)} min ago)`;
    $("standby-text").textContent = `Standby: ${s.holder} is the active laptop${ago}. This one (${s.machine}) is not trading, posting to Telegram or copying trades. It takes over by itself ${Math.round(s.stale_after / 60)} min after ${s.holder} stops.${warn ? ` ${warn}` : ""}`;
  } else if (warn) {
    $("standby-text").textContent = `⚠ ${warn} ${others.join(" ")}`.trim();
  }
  $("standby").title = others.join("\n");
}
$("standby-take").addEventListener("click", async () => {
  if (!confirm("Make this laptop the active one? Close APEX on the other laptop first, or both will trade.")) return;
  try { renderActive(await api("/api/active", {}, 1)); toast("This laptop is now the active one"); }
  catch (e) { toast(e.message); }
});


// ------------------------------------------------------------------ broker account (owner only)

const live = { s: null };
async function loadLive(quiet = false) {
  try { live.s = await api("/api/live"); } catch { if (!quiet) $("live-section").classList.add("hidden"); return; }
  const at = document.activeElement;
  if (quiet && at?.type === "number" && $("live-status").contains(at)) return; // a number is being typed: don't wipe it
  renderLive();
}
async function postLive(body, done) {
  try { live.s = await api("/api/live", body, 1); renderLive(); if (done) toast(done); }
  catch (e) { toast(e.message); loadLive(); }
}
function renderLive() {
  const s = live.s;
  if (!s) return;
  $("live-section").classList.remove("hidden");
  const time = (t) => new Date(t * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  $("live-status").innerHTML = (s.accounts || []).map((a) => {
    const kind = a.kind === "real" ? '<span class="real">REAL MONEY</span>' : (a.kind || "");
    const on = a.copy && (a.kind !== "real" || a.allow_real);
    const money = a.balance != null ? `Balance <b>${fmt(a.balance, 2)}</b> ${a.currency || ""}${a.connected ? ` · Equity <b>${fmt(a.equity, 2)}</b>` : ` <small class="muted">(at ${time(a.seen_at)})</small>`}` : "";
    return `<div class="live-card" data-login="${a.login}"><b>${a.company || a.broker || ""}</b> · ${a.login} · ${a.server} · ${kind}${a.home ? ' <small class="muted">· chart prices</small>' : ""}<br>${money}
      <label class="switch-row"><input type="checkbox" data-k="copy" ${a.copy ? "checked" : ""}><span>Let the bot trade this account</span></label>
      ${a.kind === "real" ? `<label class="switch-row"><input type="checkbox" data-k="allow_real" ${a.allow_real ? "checked" : ""}><span>This is real money: I accept the bot can lose it</span></label>` : ""}
      <label class="switch-row"><input type="checkbox" data-k="top_only" ${a.top_only ? "checked" : ""}><span>Top-tier trades only (gold and NAS100, 60%+ confidence)</span></label>
      ${a.top_only ? `<label class="switch-row"><input type="checkbox" data-k="crypto_copy" ${a.crypto_copy ? "checked" : ""}><span>Also copy crypto, from <input type="number" data-k="crypto_min" min="40" max="95" step="5" value="${a.crypto_min ?? 60}" style="width:64px"> % confidence</span></label>` : ""}
      <label class="switch-row"><input type="checkbox" data-k="smart" ${a.smart ? "checked" : ""}><span>Smart risk (more on strong signals and gold/NAS100, less on weak ones and after losses)</span></label>
      <label class="switch-row"><span>${a.smart ? "Normal risk" : "Risk per trade"} <input type="number" data-k="risk_pct" min="0.1" max="5" step="0.1" value="${a.risk_pct}" style="width:64px"> %</span></label>
      <label class="switch-row"><span>Never risk more than <input type="number" data-k="max_risk_pct" min="0.5" max="10" step="0.5" value="${a.max_risk_pct}" style="width:64px"> % on one trade</span></label>
      <label class="switch-row"><span>Stop for the day after losing <input type="number" data-k="daily_loss_pct" min="0" max="20" step="0.5" value="${a.daily_loss_pct ?? 3}" style="width:64px"> % <small class="muted">(0 = off${a.today_loss_pct != null ? `; today: ${a.today_loss_pct > 0 ? "down " + fmt(a.today_loss_pct, 1) + "%" : "not down"}` : ""})</small></span></label>
      ${a.connected && a.copy ? `<button class="small" data-k="copy_open">Copy the bot's open trades now</button>` : ""}
      ${a.has_password ? "" : '<small class="bad">No password saved: add it (same details + password) before adding a second account.</small><br>'}
      <small class="muted">${on ? `The bot is trading this account${a.copying ? ` (${a.copying} open)` : ""}.` : "The bot is not trading this account."}</small>
      <button class="ghost small" data-k="forget">Remove</button></div>`;
  }).join("");
  $("live-log").innerHTML = (s.log || []).map((l) => `<div><small class="muted">${time(l.at)}</small> ${escapeHtml(l.msg)}</div>`).join("");
}
// Before the bot's open trades are copied: every trade with its confidence, and a clear warning for the ones
// below the account's rule (gold and NAS100 at 60%+, crypto at the account's own percentage).
const COPY_MIN = 60, COPY_MARKETS = ["XAUUSD", "NAS100"];
function copyRule(a, t) {
  if (t.score == null) return { pct: null, ok: false, why: "confidence not recorded" };
  const pct = Math.abs(t.score) * 100;
  const crypto = serverBot.symbols.some((m) => m.symbol === t.symbol && m.category === "Crypto");
  const min = crypto ? a.crypto_min ?? COPY_MIN : COPY_MIN;
  if (a.kind === "real" && t.paused_until) return { pct, ok: false, why: "this strategy is paused after losing here" };
  if (crypto ? !a.crypto_copy : !COPY_MARKETS.includes(t.symbol)) return { pct, ok: false, why: "not one of your top-tier markets" };
  return { pct, ok: pct >= min, why: pct >= min ? "" : `below your ${min}% rule` };
}
const copyBox = document.createElement("dialog");
copyBox.className = "copy-box";
document.body.appendChild(copyBox);
async function askCopyOpen(login) {
  // Fresh from the server: the settings and the trades may have changed since the page drew them.
  try { [live.s, serverBot.state] = await Promise.all([api("/api/live"), api("/api/bot")]); }
  catch (e) { toast(e.message); return; }
  renderLive();
  const a = live.s.accounts.find((x) => String(x.login) === String(login));
  if (!a) return;
  const rows = serverBot.state.open.map((t) => ({ t, ...copyRule(a, t) }));
  const go = rows.filter((r) => r.ok || !a.top_only), weak = go.filter((r) => !r.ok);
  const real = a.kind === "real";
  copyBox.innerHTML = `<h2>Copy the bot's open trades?</h2>
    <p class="muted">To ${escapeHtml(a.company || a.broker || "account")} ${escapeHtml(String(a.login))}${real ? ', <b class="real">REAL MONEY</b>' : ""}, at today's prices. Trades already on this account are not copied twice.</p>
    ${rows.map((r) => `<div class="copy-row ${r.ok ? "" : a.top_only ? "skip" : "weak"}"><b>${escapeHtml(r.t.symbol)}</b><span class="${r.t.dir > 0 ? "pos" : "neg"}">${r.t.side}</span><span class="copy-pct">${r.pct == null ? "?" : `${Math.round(r.pct)}%`}</span><small>${r.ok ? "fits your rule" : `${a.top_only ? "skipped: " : "⚠ "}${r.why}`}</small></div>`).join("") || '<p class="muted">The bot has no open trades.</p>'}
    ${weak.length ? `<p class="copy-warn"><b>"Top-tier trades only" is off.</b> ${weak.length === 1 ? "1 trade" : `${weak.length} trades`} above would be copied even though ${weak.length === 1 ? "it doesn't" : "they don't"} fit your rule.</p>
      <label class="switch-row"><input type="checkbox" id="copy-sure"><span>I understand. Copy ${weak.length === 1 ? "it" : "them"} anyway</span></label>` : ""}
    <div class="copy-buttons"><button value="no" autofocus>Cancel</button><button class="copy-go" value="yes" ${!go.length || weak.length ? "disabled" : ""}>${go.length ? `Copy ${go.length} trade${go.length === 1 ? "" : "s"}` : "Nothing to copy"}</button></div>`;
  copyBox.querySelector("#copy-sure")?.addEventListener("change", (e) => { copyBox.querySelector(".copy-go").disabled = !e.target.checked; });
  copyBox.querySelector('[value="no"]').addEventListener("click", () => copyBox.close());
  copyBox.querySelector(".copy-go").addEventListener("click", () => { copyBox.close(); postLive({ copy_open: login }, "Done: see the log below"); });
  if (!copyBox.open) copyBox.showModal();
}
$("live-status").addEventListener("change", (e) => {
  const card = e.target.closest(".live-card"), k = e.target.dataset.k;
  if (!card || !k) return;
  const account = card.dataset.login;
  if (k === "allow_real" && e.target.checked && !confirm("The bot will place REAL-MONEY trades on this account. Its backtests show only a thin edge and it can lose. Continue?")) { e.target.checked = false; return; }
  const v = k === "risk_pct" || k === "max_risk_pct" || k === "daily_loss_pct" || k === "crypto_min" ? +e.target.value : e.target.checked;
  postLive({ account, [k]: v }, k === "copy" ? (v ? "The bot will copy its trades to this account" : "The bot stopped trading this account") : "Saved");
});
$("live-status").addEventListener("click", (e) => {
  if (e.target.dataset?.k === "copy_open") {
    const account = e.target.closest(".live-card").dataset.login;
    askCopyOpen(account);
    return;
  }
  if (e.target.dataset?.k !== "forget") return;
  const account = e.target.closest(".live-card").dataset.login;
  if (confirm(`Remove account ${account} from APEX? Its open trades stay open.`)) postLive({ forget: true, account }, "Account removed");
});
$("live-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const body = { broker: $("live-broker").value, server: $("live-server").value, login: $("live-login").value, password: $("live-password").value };
  $("live-connect").disabled = true;
  toast("Logging in to the broker on the laptop…");
  postLive(body, "Account added").finally(() => {
    $("live-connect").disabled = false;
    for (const id of ["live-broker", "live-server", "live-login", "live-password"]) $(id).value = "";
  });
});
loadLive();
setInterval(() => { if (!document.hidden && live.s?.saved) loadLive(true); }, 60_000);

$("bot-protect").addEventListener("change", (e) => postBot({ protect: e.target.checked }).then((ok) => ok && toast(e.target.checked ? "Profit protection on" : "Profit protection off")));

// ------------------------------------------------------------------ home and watchlist (they only show, never trade)
const tone = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
const inView = (id) => !document.hidden && !$(id).closest(".hidden, .closed") && !$(id).classList.contains("hidden");
const home = { data: null, watch: null, fresh: false, drawn: "" };
// The boxes as this device last saw them: Home draws them at once, dimmed, until the new ones arrive.
try {
  const last = JSON.parse(localStorage.getItem("apex-home-watch"));
  if (last && Date.now() - last.at < 864e5) home.watch = last.markets;
} catch { /* nothing kept */ }

// The last problem the server logged, so a fault is visible. Nothing shows when all is well.
function problemChip(s) {
  const e = s?.last_error;
  if (!e) return "";
  const at = new Date(e.time * 1000).toLocaleString(undefined, { weekday: "short", hour: "2-digit", minute: "2-digit" });
  return `<span class="home-chip wait" title="${escapeHtml(e.where)}: ${escapeHtml(e.text)}">Last problem ${at}: ${escapeHtml(e.text.slice(0, 60))}${e.text.length > 60 ? "…" : ""}</span>`;
}

// Refreshes update Home in place and keep the scroll position: rebuilding it all every 10 seconds sent
// the phone back to the top of the page.
function renderHome() {
  const el = $("home"), at = el.scrollTop, head = `<header class="home-head"><h2>Home</h2>${problemChip(home.data?.system)}</header>`;
  if ($("home-watch") && el.querySelector(".home-head")) el.querySelector(".home-head").outerHTML = head;
  else { el.innerHTML = `${head}<section id="home-watch" class="home-watch" aria-label="Watchlist"></section>`; home.drawn = ""; renderHomeWatch(); }
  el.scrollTop = at;
}
// A box per market, filled green when it's up and red when it's down. Tapping one opens its chart.
const HOME_GROUPS = ["Stocks", "Crypto", "Commodities", "Indices", "Forex"];
// How many boxes side by side fill the screen best: close to a pleasant shape, with few left over in the last row.
function homeColumns(n, width, height) {
  if (isPhone()) return 3;
  let best = 1, least = Infinity;
  for (let c = 1; c <= Math.min(n, Math.floor(width / 125)); c++) {
    const rows = Math.ceil(n / c), shape = width / c / Math.max(90, height / rows), cost = Math.abs(Math.log(shape / 1.35)) + (rows * c - n) / c;
    if (cost < least) [best, least] = [c, cost];
  }
  return best;
}
function renderHomeWatch() {
  const box = $("home-watch");
  if (!box) return;
  if (!home.watch) { box.innerHTML = '<div class="skeleton"></div>'; return; }
  const rows = home.watch.filter((m) => HOME_GROUPS.includes(m.category));
  const saved = localStorage.getItem("apex-home-group"), group = HOME_GROUPS.includes(saved) ? saved : "All";
  const shown = HOME_GROUPS.flatMap((g) => (group === "All" || group === g ? rows.filter((m) => m.category === g) : []));
  const scroller = $("home"), kept = scroller.scrollTop, cols = homeColumns(shown.length, box.clientWidth, scroller.clientHeight - 120); // measured before the boxes are replaced
  const at = document.activeElement?.closest?.("#home-watch button"), focus = at && (at.dataset.mkt ? `[data-mkt="${at.dataset.mkt}"]` : `[data-group="${at.dataset.group}"]`);
  const up = rows.filter((m) => m.change_pct > 0).length, down = rows.filter((m) => m.change_pct < 0).length;
  box.classList.toggle("old", !home.fresh);
  const counts = `<span class="pos">${up} up</span> · <span class="neg">${down} down</span>`;
  const tiles = shown.map((m) => {
    const c = m.change_pct, way = c == null || Math.abs(c) < 0.005 ? "" : c > 0 ? "up" : "down";
    return { way, symbol: m.symbol, name: m.name, html: `
        <span class="mkt-top"><b class="with-mi">${marketIcon(m.symbol)}${escapeHtml(m.symbol)}</b>${m.open ? "" : "<small>Closed</small>"}</span><small class="mkt-name">${escapeHtml(m.name)}</small>
        <span class="mkt-move">${c == null ? (m.error ? "No price" : "…") : `${way === "up" ? "▲ +" : way === "down" ? "▼ −" : ""}${Math.abs(c).toFixed(2)}%`}</span>
        ${mktArea(m.spark)}<small class="mkt-price">${m.price == null ? "" : fmt(m.price, decimals(m.price))}</small>` };
  });
  // The same boxes as before: only what changed is drawn, and a box whose change moved blinks for a moment.
  const shape = [group, cols, ...shown.map((m) => m.symbol)].join("|"), grid = box.querySelector(".mkt-grid");
  if (grid && home.drawn === shape) {
    box.querySelector(".mkt-head h3 small").innerHTML = counts;
    tiles.forEach((t, i) => {
      if (t.html === home.tiles[i]?.html) return;
      const el = grid.children[i], move = el.querySelector(".mkt-move").textContent;
      el.className = `mkt ${t.way}`; el.innerHTML = t.html;
      if (home.fresh && el.querySelector(".mkt-move").textContent !== move) flash(el);
    });
    home.tiles = tiles;
    return;
  }
  home.drawn = shape; home.tiles = tiles;
  box.innerHTML = `<div class="mkt-head"><h3>Watchlist <small>${counts}</small></h3>
    <div class="mkt-groups" role="group" aria-label="Which markets to show">${["All", ...HOME_GROUPS].map((g) => `<button data-group="${g}" class="${g === group ? "on" : ""}" aria-pressed="${g === group}">${g}</button>`).join("")}</div></div>
    <div class="mkt-grid" style="--cols:${cols}">${tiles.map((t, i) => `<button class="mkt ${t.way}" style="--i:${i}" data-mkt="${escapeHtml(t.symbol)}" title="${escapeHtml(t.name)}: open its chart">${t.html}</button>`).join("")}</div><p class="muted mkt-note">Change over the last 24 hours; stocks since the previous day's close.</p>`;
  scroller.scrollTop = kept;
  if (focus) box.querySelector(focus)?.focus({ preventScroll: true });
}
async function loadHomeWatch() {
  let now;
  try { now = (await api("/api/watchlist", null, 1)).markets; } catch { return; } // the next look is seconds away
  // Just after APEX starts a market can still be without its price: keep the last known one until then.
  const before = new Map((home.watch || []).map((m) => [m.symbol, m]));
  const waiting = now.some((m) => m.price == null && !m.error && before.get(m.symbol)?.price != null);
  home.watch = now.map((m) => (m.price == null && !m.error && before.has(m.symbol) ? { ...before.get(m.symbol), open: m.open } : m));
  home.fresh = !waiting;
  if (home.fresh) try { localStorage.setItem("apex-home-watch", JSON.stringify({ at: Date.now(), markets: home.watch })); } catch { /* storage full */ }
  renderHomeWatch();
}
setInterval(() => { if (inView("home")) loadHomeWatch(); }, 5000);
window.addEventListener("resize", () => { if (inView("home")) renderHomeWatch(); });
$("home").addEventListener("click", (e) => {
  const b = e.target.closest("#home-watch button");
  if (!b) return;
  if (b.dataset.group) { localStorage.setItem("apex-home-group", b.dataset.group); $("home").scrollTop = 0; renderHomeWatch(); return; }
  closePanel();
  $("symbol").value = b.dataset.mkt;
  $("symbol").dispatchEvent(new Event("change"));
});
async function loadHome() {
  renderHome(); // the boxes don't wait for this answer: it only fills the "last problem" note
  try { home.data = await api("/api/dashboard?accounts=0", null, 1); } catch { return; }
  renderHome();
}
setInterval(() => { if (inView("home")) loadHome(); }, 10_000);

// The day's prices as a shaded shape along the bottom of a Home box.
function mktArea(points) {
  if (!points || points.length < 2) return "";
  const lo = Math.min(...points), span = Math.max(...points) - lo || 1;
  const line = points.map((v, i) => `${((i / (points.length - 1)) * 100).toFixed(1)} ${(36 - ((v - lo) / span) * 32).toFixed(1)}`).join("L");
  return `<svg class="mkt-area" viewBox="0 0 100 40" preserveAspectRatio="none" aria-hidden="true"><path d="M0 40L${line}L100 40Z"/></svg>`;
}
function spark(points, up) {
  if (points.length < 2) return "<span></span>";
  const lo = Math.min(...points), span = Math.max(...points) - lo || 1;
  return `<svg class="spark ${up ? "pos" : "neg"}" viewBox="0 0 64 22" aria-hidden="true"><path d="${points.map((v, i) => `${i ? "L" : "M"}${((i / (points.length - 1)) * 62 + 1).toFixed(1)} ${(20 - ((v - lo) / span) * 18).toFixed(1)}`).join("")}"/></svg>`;
}
// The watchlist: tabs and a search on top; strongest BUY/SELL first (or the fixed order); a dot on the bot's markets.
const watchView = { tab: localStorage.getItem("apex-watch-tab") || "All", q: "", sort: localStorage.getItem("apex-watch-sort") !== "fixed", last: null };
const WATCH_TABS = [["All", null], ["Forex", ["Forex"]], ["Metals & oil", ["Commodities"]], ["Indices", ["Indices"]], ["Crypto", ["Crypto"]], ["Stocks", ["Stocks"]]];
const watchBox = $("watch-list");
watchBox.insertAdjacentHTML("beforebegin", `<div class="watch-tools"><input id="watch-q" type="search" placeholder="Search markets" autocomplete="off" aria-label="Search markets" />
  <div class="watch-tabs" role="tablist">${WATCH_TABS.map(([t]) => `<button type="button" data-wtab="${t}">${t}</button>`).join("")}</div>
  <label class="watch-sort"><input type="checkbox" id="watch-sort" /> Strongest signals first</label></div>`);
$("watch-q").addEventListener("input", (e) => { watchView.q = e.target.value.trim().toLowerCase(); renderWatch(); });
$("watch-sort").checked = watchView.sort;
$("watch-sort").addEventListener("change", (e) => { watchView.sort = e.target.checked; localStorage.setItem("apex-watch-sort", watchView.sort ? "strong" : "fixed"); renderWatch(); });
document.querySelector(".watch-tabs").addEventListener("click", (e) => {
  const t = e.target.closest("[data-wtab]")?.dataset.wtab; if (!t) return;
  watchView.tab = t; localStorage.setItem("apex-watch-tab", t); renderWatch();
});
async function loadWatch() {
  try { watchView.last = (await api("/api/watchlist", null, 1)).markets; } catch { return; } // the next look is seconds away
  renderWatch();
}
function renderWatch() {
  const all = watchView.last; if (!all) return;
  document.querySelectorAll("[data-wtab]").forEach((b) => b.classList.toggle("on", b.dataset.wtab === watchView.tab));
  const cats = WATCH_TABS.find(([t]) => t === watchView.tab)?.[1];
  const botSet = new Set(serverBot.state?.symbols || []);
  const strength = (m) => (m.open && (m.signal === "BUY" || m.signal === "SELL") ? Math.abs(m.score ?? 0) : -1);
  let list = all.filter((m) => (!cats || cats.includes(m.category)) && (!watchView.q || `${m.symbol} ${m.name}`.toLowerCase().includes(watchView.q)));
  const groups = {};
  if (watchView.sort) groups[watchView.tab === "All" ? "Strongest first" : watchView.tab] = [...list].sort((a, b) => strength(b) - strength(a));
  else for (const m of list) (groups[m.category] ??= []).push(m);
  const focus = document.activeElement?.dataset?.watch;
  watchBox.innerHTML = list.length ? Object.entries(groups).map(([name, rows]) => `<h3>${escapeHtml(name)}</h3>${rows.map((m) => {
    const c = m.change_pct, pct = m.score == null ? null : Math.round(Math.abs(m.score) * 100);
    const sig = !m.open ? '<span class="sig">Closed</span>' : m.category === "Stocks" && !m.signal ? "<span></span>"
      : m.signal === "BUY" || m.signal === "SELL" ? `<span class="sig s-${m.signal.toLowerCase()}" title="${pct}% strength">${m.signal} ${pct}%</span>`
      : m.signal ? '<span class="sig s-hold" title="No clear direction">HOLD</span>' : '<span class="sig">…</span>';
    const dot = botSet.has(m.symbol) ? '<i class="bot-dot" title="The bot trades this market"></i>' : "";
    return `<button class="watch-row ${m.open ? "" : "shut"} ${m.symbol === state.symbol ? "now" : ""}" data-watch="${escapeHtml(m.symbol)}" title="${escapeHtml(m.name)}"><b class="with-mi">${marketIcon(m.symbol)}${escapeHtml(m.symbol)}${dot}</b>${spark(m.spark, c >= 0)}
      <span class="watch-price"><b>${m.price == null ? (m.error ? "no price" : "…") : fmt(m.price, decimals(m.price))}</b><small class="${tone(c)}">${c == null ? "" : `${c >= 0 ? "+" : "−"}${Math.abs(c).toFixed(2)}%`}</small></span>${sig}</button>`;
  }).join("")}`).join("") : '<p class="muted">No market matches.</p>';
  if (focus) document.querySelector(`[data-watch="${focus}"]`)?.focus({ preventScroll: true });
}
setInterval(() => { if (inView("watch-list")) loadWatch(); }, 5000);
$("watch-list").addEventListener("click", (e) => {
  const s = e.target.closest("[data-watch]")?.dataset.watch;
  if (!s) return;
  $("symbol").value = s;
  $("symbol").dispatchEvent(new Event("change"));
  if (isPhone()) closePanel(); else renderWatch();
});

// How long until the candle on the chart closes, and the clock in the chosen time zone. On a small screen the
// clock sits in the empty corner where the price and time axes meet.
const tzButton = document.createElement("button");
tzButton.id = "tz-btn"; tzButton.type = "button"; tzButton.title = "Time zone of the chart";
tzButton.setAttribute("aria-haspopup", "listbox"); tzButton.setAttribute("aria-expanded", "false");
tzButton.innerHTML = "<b></b><span></span>";
const tzTick = initZone(tzButton, () => { if (state.replay) toast("End the replay first, then change the time zone"); return !state.replay; });
const tzSmall = matchMedia("(max-width: 1100px)");
const placeTz = () => (tzSmall.matches ? chartEl.parentElement.append(tzButton) : $("candle-clock").after(tzButton));
tzSmall.addEventListener("change", placeTz);
placeTz(); tzTick();
setInterval(() => {
  if (document.hidden) return;
  const left = state.displayMin * 60 - (Math.floor(Date.now() / 1000) % (state.displayMin * 60)), two = (x) => String(x).padStart(2, "0");
  const h = Math.floor(left / 3600), clock = `${h ? `${h}:` : ""}${two(Math.floor((left % 3600) / 60))}:${two(left % 60)}`;
  const shut = home.watch?.find((m) => m.symbol === state.symbol)?.open === false;
  $("candle-clock").innerHTML = `${state.replay ? "" : shut ? "<span>Market closed</span>" : `<span>Candle closes in <b>${clock}</b></span>`}`;
  tzTick();
}, 1000);

// ------------------------------------------------------------------ buttons on the right
// Icons only, with the name shown on hover; the arrow at the bottom keeps the names open.
const rail = document.querySelector(".rail"), railTip = document.createElement("div");
railTip.className = "rail-tip hidden";
document.body.appendChild(railTip);
function setRail(open) {
  document.body.classList.toggle("rail-open", open);
  $("rail-toggle").setAttribute("aria-expanded", open);
  $("rail-toggle").setAttribute("aria-label", open ? "Hide names" : "Show names");
  localStorage.setItem("apex-rail", open ? "open" : "");
}
// Names show from the start where there is room; the arrow remembers the person's own choice.
const railChoice = localStorage.getItem("apex-rail-names");
setRail(railChoice ? railChoice === "open" : innerWidth >= 1200);
$("rail-toggle").addEventListener("click", () => { railTip.classList.add("hidden"); setRail(!document.body.classList.contains("rail-open")); localStorage.setItem("apex-rail-names", document.body.classList.contains("rail-open") ? "open" : "closed"); });
const showRailTip = (e) => {
  const b = e.target.closest("button");
  if (!b || innerWidth <= 700 || document.body.classList.contains("rail-open")) return;
  const r = b.getBoundingClientRect();
  railTip.textContent = b.dataset.open === "bot" ? `Bot is ${$("bot-state").textContent.toLowerCase()}` : b.getAttribute("aria-label");
  railTip.style.top = `${r.top + r.height / 2}px`;
  railTip.style.right = `${innerWidth - rail.getBoundingClientRect().left + 6}px`;
  railTip.classList.remove("hidden");
};
rail.addEventListener("mouseover", showRailTip);
rail.addEventListener("focusin", (e) => { if (e.target.matches(":focus-visible")) showRailTip(e); });
for (const ev of ["mouseleave", "focusout"]) rail.addEventListener(ev, () => railTip.classList.add("hidden"));

// ---------------------------------------------------------------- for apex/web/mine.js (your own trading)
// Replay one of your trades: open its market and start the replay about 40 candles before it opened.
async function replayTrade(symbol, openTime) {
  if (state.symbol !== symbol && [...$("symbol").options].some((o) => o.value === symbol)) {
    $("symbol").value = symbol;
    await loadSymbol(symbol);
  }
  exitReplay(false);
  const i = state.allCandles.findIndex((c) => c.time >= openTime);
  if (i < 0) return toast("APEX doesn't have the candles of that trade any more.");
  startReplayAt(Math.max(50, i - 40));
  closePanel();
}
import("/static/btclean.js?v=20270101c").then((m) => m.initClean({ box: $("bt-clean"), history: $("bt-history"), api, fmt, decimals, escapeHtml, stamp, toast, changed: renderBtHistory }))
  .catch((e) => console.error("btclean.js", e));
import("/static/coach.js?v=20270102a").then((m) => {
  coach = m.initCoach({ state, account, api, fmt, decimals, lots, escapeHtml, toast, note, pause: pauseReplay, stats: renderBtStats, renderAccount,
    save: () => { saveBacktest(); renderBtHistory(); } });
}).catch((e) => console.error("coach.js", e));
// APEX's own right-click menu: what it holds depends on what is under the pointer. Trades are left out on
// purpose: buying and selling stays on the BUY and SELL buttons, where the price and the risk are in view.
initContextMenu((e) => {
  const el = e.target, on = (id) => () => $(id).click(), bar = (k) => () => chartBar.querySelector(`[data-cb="${k}"]`).click();
  const copy = (text) => () => navigator.clipboard?.writeText(text).then(() => toast("Copied"), () => toast("This browser didn't allow copying"));
  if (el.closest("dialog")) return null; // a window is open: the page behind it waits
  const full = document.fullscreenElement;
  const page = [!full && ["ind", "Indicators", on("ind-btn")], !full && ["look", "Colours and look", on("theme")], ["full", full ? "Leave full screen" : "Full screen", bar("full")]];
  const row = el.closest("[data-watch], [data-mkt]"), go = (s) => () => { $("symbol").value = s; $("symbol").dispatchEvent(new Event("change")); if (isPhone() || row.dataset.mkt) closePanel(); };
  if (row) {
    const s = row.dataset.watch || row.dataset.mkt, m = (watchView.last || home.watch)?.find((x) => x.symbol === s);
    return { title: marketName(s), items: [["chart", "Open chart", go(s)], !isPhone() && s !== state.symbol && ["split", "Open beside this chart", () => { if (row.dataset.mkt) closePanel(); panes.beside(s); }], m?.price != null && ["copy", "Copy price", copy(String(m.price)), fmt(m.price, decimals(m.price))]] };
  }
  const small = el.closest(".pane-light");
  if (small) { const i = +small.dataset.cell; return { title: marketName(panes.symbolOf(i)), items: [["chart", "Work on this chart", () => panes.activate(i)], ["full", "Make it big", () => { panes.activate(i); panes.big(); }]] }; }
  const id = el.closest("[data-alert]")?.dataset.alert;
  if (id) return { title: "Alert", items: [["pen", "Edit alert", () => chartAlerts.edit(id)], ["bin", "Delete alert", () => { removeAlert(id); toast("Alert removed"); }]] };
  const drawn = drawing.menuAt(el);
  if (drawn) return drawn;
  if (!chartEl.contains(el) || !state.symbol) return { title: "APEX", items: [["search", "Find a market", on("market-btn")], "-", ...page] };
  const r = chartEl.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, pane = chart.panes()[0]?.getHeight() ?? r.height;
  const p = y < pane ? candleSeries.coordinateToPrice(y) : null, t = chart.timeScale().coordinateToTime(x), text = p > 0 ? fmt(p, decimals(p)) : "", n = drawing.count(), live = !state.replay;
  return { title: `${marketName(state.symbol)} · ${tfLabel(state.displayMin)}`, items: [
    ...(p > 0 ? [live && ["bell", "Add alert", () => addAlert(state.symbol, +p.toFixed(decimals(p))), text], ["line", "Draw a line", () => drawing.level(p), text], ["long", "Long position here", () => drawing.place("long", t, p)], ["short", "Short position here", () => drawing.place("short", t, p)], ["copy", "Copy price", copy(text.replace(/,/g, "")), text]] : []), "-",
    live && typeof t === "number" && window.apex.rememberSetup && ["star", "Remember this setup", () => window.apex.rememberSetup(t)],
    live && typeof t === "number" && ["replay", "Replay from this candle", () => replayFrom(t), stamp(t)], "-",
    ["fit", "Back to the latest candles", bar("fit")], panes.split() && ["split", panes.maxed() ? "Show all charts" : "Make it big", () => panes.big()], ...page, ["shot", "Save a picture", bar("shot")], "-",
    n > 0 && ["bin", `Delete all drawings (${n})`, () => drawing.clear()]] };
});
initPalette({ select: $("symbol"), marketIcon, escapeHtml });
// The page APEX shows when the PC is off or restarting, instead of a browser error (sw.js). It keeps no copy of the app.
if ("serviceWorker" in navigator) setTimeout(() => navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => { /* private window, old browser */ }), 4000);
window.apex = { openPanel, closePanel, chart, candleSeries, state, api, toast, note, fmt, escapeHtml, replayTrade };
watchElsewhere();
// The challenge account and the news calendar, watched from here so a warning plays its sound.
function watchElsewhere() {
  let prop = null;
  const openChallenge = { label: "Open challenge", run: () => { openPanel("me"); document.querySelector('.mine-tabs [data-tab="challenge"]')?.click(); } };
  const checkProp = async () => {
    if (state.config?.guest) return;
    let s;
    try { s = await api("/api/prop"); } catch { return; }
    if (!s?.connected) { prop = null; return; }
    if (prop) {
      if (s.algo && !prop.algo) note("warn", "Algo Trading is off", typeof s.algo === "string" ? s.algo : "In the challenge MetaTrader: APEX can't close trades or copy.", { action: openChallenge, tag: "prop-algo" });
      if (s.result && s.result !== prop.result) note(s.result === "passed" ? "tp" : "warn", `Challenge ${s.result}`, s.why || "", { action: openChallenge, tag: "prop-result" });
      for (const [k, label] of [["daily", "daily loss limit"], ["max", "maximum loss limit"]]) {
        const p = s[k]?.pct ?? 0, q = prop[k]?.pct ?? 0;
        for (const lvl of [80, 50]) if (p >= lvl && q < lvl) { note("warn", "Challenge warning", `${p.toFixed(0)}% of the ${label} used, ${fmt(s[k].room, 2)} left.`, { action: openChallenge, urgent: lvl >= 80, tag: `prop-${k}` }); break; }
      }
    }
    prop = { algo: s.algo, result: s.result, daily: s.daily, max: s.max };
  };
  const told = new Set(JSON.parse(sessionStorage.getItem("apex-news-told") || "[]"));
  const checkNews = async () => {
    let d;
    try { d = await api("/api/news/week"); } catch { return; }
    const now = Date.now();
    for (const e of d.events || []) {
      if (e.impact !== "High") continue;
      const mins = (Date.parse(e.time) - now) / 60_000, key = `${e.time}|${e.currency}|${e.title}`;
      if (mins > 0 && mins <= 15 && !told.has(key)) {
        told.add(key); sessionStorage.setItem("apex-news-told", JSON.stringify([...told].slice(-50)));
        note("info", `News in ${Math.ceil(mins)} min: ${e.currency}`, `${e.title}${e.forecast ? ` (forecast ${e.forecast})` : ""}`, { tag: `news-${key}` });
      }
    }
  };
  setTimeout(() => { checkProp(); checkNews(); }, 8000);
  setInterval(checkProp, 30_000);
  setInterval(checkNews, 60_000);
}
import("/static/mine.js?v=20270103x").catch((e) => console.error("mine.js", e));

