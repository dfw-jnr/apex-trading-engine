// Drawing tools for the chart, grouped the way chart platforms do it: lines, Fibonacci, shapes,
// notes, trade planning, alerts, plus magnet, lock, hide, undo and delete.
// Drawings are kept per market in this browser and follow the chart as it moves and zooms.

import { stamp } from "/static/tz.js?v=20261230w";

const SVGNS = "http://www.w3.org/2000/svg";
const I = {
  cursor: '<path d="M5 3l12 7-5 1.5L9.5 17z"/>',
  trend: '<path d="M4 16L16 4"/><circle cx="4" cy="16" r="1.6"/><circle cx="16" cy="4" r="1.6"/>',
  ray: '<path d="M4 16L19 1"/><circle cx="4" cy="16" r="1.6"/><circle cx="11" cy="9" r="1.6"/>',
  extended: '<path d="M1 19L19 1"/><circle cx="7" cy="13" r="1.6"/><circle cx="13" cy="7" r="1.6"/>',
  arrow: '<path d="M4 16L16 4M9 4h7v7"/>',
  hline: '<path d="M2 10h16"/><circle cx="10" cy="10" r="1.6"/>',
  hray: '<path d="M6 10h13"/><circle cx="6" cy="10" r="1.6"/>',
  vline: '<path d="M10 2v16"/><circle cx="10" cy="10" r="1.6"/>',
  channel: '<path d="M2 13L13 2M7 18L18 7"/><path d="M4.5 15.5L15.5 4.5" stroke-dasharray="2 2"/>',
  fib: '<path d="M2 4h16M2 8h16M2 12h16M2 16h16" stroke-width="1.2"/><path d="M4 17L16 3" stroke-dasharray="2 2"/>',
  rect: '<rect x="3.5" y="5.5" width="13" height="9" rx="1"/>',
  ellipse: '<ellipse cx="10" cy="10" rx="7.5" ry="5"/>',
  brush: '<path d="M3 15c3-1 3-6 6-6s2 5 5 4 3-6 3-6"/>',
  text: '<path d="M4 5h12M10 5v11"/>',
  arrowup: '<path d="M10 3v14M5 8l5-5 5 5"/>',
  arrowdown: '<path d="M10 17V3M5 12l5 5 5-5"/>',
  long: '<path d="M3 4h14M3 12h14M3 16h14"/><path d="M3 12L14 5" stroke-dasharray="2 2"/><circle cx="3.5" cy="12" r="1.5"/>',
  short: '<path d="M3 4h14M3 8h14M3 16h14"/><path d="M3 8l11 7" stroke-dasharray="2 2"/><circle cx="3.5" cy="8" r="1.5"/>',
  prange: '<path d="M4 3h12M4 17h12M10 5v10M7.5 7.5L10 5l2.5 2.5M7.5 12.5L10 15l2.5-2.5"/>',
  drange: '<path d="M3 4v12M17 4v12M5 10h10M7.5 7.5L5 10l2.5 2.5M12.5 7.5L15 10l-2.5 2.5"/>',
  vwap: '<path d="M3 14c3-7 5 1 8-4s4-4 6-5"/><circle cx="3.5" cy="14" r="1.6"/>',
  range: '<path d="M3 14L14 3l3 3L6 17z"/><path d="M6 11l1.5 1.5M8.5 8.5l1.5 1.5M11 6l1.5 1.5"/>',
  alert: '<path d="M10 3a4 4 0 0 0-4 4v4l-2 3h12l-2-3V7a4 4 0 0 0-4-4zM8 16a2 2 0 0 0 4 0"/>',
  magnet: '<path d="M5 3v7a5 5 0 0 0 10 0V3"/><path d="M5 6h3M12 6h3"/>',
  lock: '<rect x="4" y="9" width="12" height="8" rx="1.5"/><path d="M7 9V6a3 3 0 0 1 6 0v3"/>',
  eye: '<path d="M2 10s3-5.5 8-5.5S18 10 18 10s-3 5.5-8 5.5S2 10 2 10z"/><circle cx="10" cy="10" r="2.3"/>',
  copy: '<rect x="7" y="7" width="10" height="10" rx="2"/><path d="M13 4.5V4a1.5 1.5 0 0 0-1.5-1.5H4.5A1.5 1.5 0 0 0 3 4v7a1.5 1.5 0 0 0 1.5 1.5H5"/>',
  undo: '<path d="M7 5L3 9l4 4"/><path d="M3 9h9a5 5 0 0 1 0 10h-2"/>',
  trash: '<path d="M4 6h12M8 6V4h4v2M6 6l1 11h6l1-11"/>',
};
const NAMES = {
  cursor: "Pointer", trend: "Trend line", arrow: "Arrow", ray: "Ray", extended: "Extended line", hline: "Horizontal line",
  hray: "Horizontal ray", vline: "Vertical line", channel: "Parallel channel", fib: "Fib retracement",
  rect: "Rectangle", ellipse: "Ellipse", brush: "Brush", text: "Text", arrowup: "Arrow up", arrowdown: "Arrow down",
  long: "Long position", short: "Short position", range: "Price and time", prange: "Price range", drange: "Time range", vwap: "Anchored VWAP", alert: "Price alert",
};
const HOW = {
  trend: "drag between two points; hold Shift to keep it level", arrow: "drag; it points where you let go", ray: "drag; it carries on to the right", extended: "drag; it runs both ways",
  hline: "tap a price", hray: "tap a price; it runs to the right", vline: "tap a time", channel: "drag the first line, then move and tap to set the width",
  fib: "drag from a swing low to high (or high to low)", rect: "drag across a zone", ellipse: "drag across an area",
  brush: "draw freely", text: "tap where the note goes", arrowup: "tap a candle", arrowdown: "tap a candle",
  long: "tap the entry, or drag to the stop or the target", short: "tap the entry, or drag to the stop or the target",
  range: "drag to measure price, % and time", prange: "drag to measure price", drange: "drag to count candles and time",
  vwap: "tap the candle to start from", alert: "tap a price to be told when it is reached",
};
const TITLES = ["", "Lines", "Fibonacci", "Shapes", "Notes", "Trade and measure", ""];
const GROUPS = [
  ["cursor"],
  ["trend", "arrow", "ray", "extended", "hline", "hray", "vline", "channel"],
  ["fib"],
  ["rect", "ellipse", "brush"],
  ["text", "arrowup", "arrowdown"],
  ["long", "short", "range", "prange", "drange", "vwap"],
  ["alert"],
];
const FIB = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1, 1.272, 1.618];
const INK = "var(--text)"; // black on a light chart, white on a dark one
const COLORS = ["#2962ff", INK, "#089981", "#f23645", "#ff9800", "#9c27b0", "#787b86"];
const isPos = (d) => d.type === "long" || d.type === "short";
const ONE_POINT = new Set(["hline", "hray", "vline", "text", "arrowup", "arrowdown", "alert", "vwap"]);

export function initDrawing({ chart, series, wrap, chartEl, bars, symbol, minutes, toast, decimals, onAlert, onSize }) {
  const ts = chart.timeScale();
  let tool = "cursor";
  let drawings = [];
  let selected = null;
  let draft = null; // drawing being made
  let drag = null;
  let history = []; // undo stack (JSON snapshots)
  const opts = JSON.parse(localStorage.getItem("apex-draw-opts") || "{}");
  const saveOpts = () => localStorage.setItem("apex-draw-opts", JSON.stringify(opts));
  const groupPick = opts.groupPick || {};
  const key = () => `apex-drawings:${symbol()}`;
  const load = () => { try { drawings = JSON.parse(localStorage.getItem(key())) || []; } catch { drawings = []; } selected = null; history = []; render(); };
  const save = () => localStorage.setItem(key(), JSON.stringify(drawings));
  const remember = () => { history.push(JSON.stringify(drawings)); if (history.length > 50) history.shift(); };
  const fmtP = (p) => p.toLocaleString(undefined, { minimumFractionDigits: decimals(p), maximumFractionDigits: decimals(p) });

  // ---------------------------------------------------------------- toolbar with fly-out groups
  const bar = document.createElement("div");
  bar.className = "draw-bar";
  const flyout = document.createElement("div");
  flyout.className = "draw-flyout hidden";
  wrap.appendChild(bar);
  wrap.appendChild(flyout);
  const btn = (id, extra = "") => `<button data-tool="${id}" title="${NAMES[id] || id}${HOW[id] ? `: ${HOW[id]}` : ""}" aria-label="${NAMES[id] || id}" ${extra}><svg viewBox="0 0 20 20">${I[id]}</svg></button>`;
  function renderBar() {
    bar.innerHTML = GROUPS.map((g, i) => {
      const id = g.includes(groupPick[i]) ? groupPick[i] : g[0];
      return `<div class="dgrp">${btn(id, `data-group="${i}"`)}${g.length > 1 ? `<span class="more" data-more="${i}" title="More tools">›</span>` : ""}</div>`;
    }).join("") + `<div class="dsep"></div>` +
      `<button data-act="magnet" title="Magnet: snap to the candle's open, high, low or close" class="${opts.magnet ? "on" : ""}"><svg viewBox="0 0 20 20">${I.magnet}</svg></button>` +
      `<button data-act="lock" title="Lock all drawings so they can't be moved" class="${opts.lock ? "on" : ""}"><svg viewBox="0 0 20 20">${I.lock}</svg></button>` +
      `<button data-act="hide" title="Hide all drawings" class="${opts.hide ? "on" : ""}"><svg viewBox="0 0 20 20">${I.eye}</svg></button>` +
      `<button data-act="undo" title="Undo (Ctrl+Z)"><svg viewBox="0 0 20 20">${I.undo}</svg></button>` +
      `<button data-act="trash" title="Delete the selected drawing, or all drawings on this market"><svg viewBox="0 0 20 20">${I.trash}</svg></button>`;
    bar.querySelectorAll("[data-tool]").forEach((b) => b.classList.toggle("on", b.dataset.tool === tool));
  }
  function openFlyout(i, anchor) {
    const r = anchor.getBoundingClientRect(), w = wrap.getBoundingClientRect();
    flyout.innerHTML = `<small>${TITLES[i]}</small>` + GROUPS[i].map((id) => `<button data-pick="${id}" data-group="${i}" class="${id === tool ? "on" : ""}"><svg viewBox="0 0 20 20">${I[id]}</svg><span>${NAMES[id]}</span></button>`).join("");
    flyout.style.left = `${r.right - w.left + 6}px`;
    flyout.style.top = `${r.top - w.top}px`;
    flyout.classList.remove("hidden");
  }
  bar.addEventListener("click", (e) => {
    const more = e.target.closest("[data-more]");
    if (more) { e.stopPropagation(); openFlyout(+more.dataset.more, more.parentElement); return; }
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.act) return act(b.dataset.act);
    setTool(b.dataset.tool);
  });
  // A long press on a group also opens its fly-out (phones have no hover).
  let pressTimer;
  bar.addEventListener("pointerdown", (e) => {
    const g = e.target.closest("[data-group]");
    if (!g || GROUPS[+g.dataset.group].length < 2) return;
    pressTimer = setTimeout(() => openFlyout(+g.dataset.group, g.parentElement), 450);
  });
  bar.addEventListener("pointerup", () => clearTimeout(pressTimer));
  flyout.addEventListener("click", (e) => {
    const b = e.target.closest("[data-pick]");
    if (!b) return;
    groupPick[+b.dataset.group] = b.dataset.pick;
    opts.groupPick = groupPick; saveOpts();
    flyout.classList.add("hidden");
    setTool(b.dataset.pick);
  });
  document.addEventListener("click", (e) => { if (!flyout.contains(e.target)) flyout.classList.add("hidden"); });

  function act(a) {
    if (a === "magnet" || a === "lock" || a === "hide") {
      opts[a] = !opts[a]; saveOpts(); renderBar(); render();
      toast({ magnet: opts.magnet ? "Magnet on: points snap to candle prices" : "Magnet off", lock: opts.lock ? "Drawings locked" : "Drawings unlocked", hide: opts.hide ? "Drawings hidden" : "Drawings shown" }[a]);
    } else if (a === "undo") undo();
    else if (a === "trash") {
      if (selected) { remember(); drawings = drawings.filter((d) => d !== selected); selected = null; save(); render(); }
      else if (drawings.length && confirm("Delete all your drawings on this market?")) { remember(); drawings = []; save(); render(); }
    }
  }
  function undo() {
    if (!history.length) { toast("Nothing to undo"); return; }
    drawings = JSON.parse(history.pop()); selected = null; save(); render();
  }
  function setTool(id) {
    tool = id;
    draft = null;
    flyout.classList.add("hidden");
    renderBar();
    capture.style.pointerEvents = tool === "cursor" ? "none" : "auto";
    capture.style.cursor = tool === "cursor" ? "" : "crosshair";
    if (tool !== "cursor" && HOW[tool]) toast(`${NAMES[tool]}: ${HOW[tool]}`);
    render();
  }

  // ---------------------------------------------------------------- style bar for the selected drawing
  const styleBar = document.createElement("div");
  styleBar.className = "draw-style hidden";
  wrap.appendChild(styleBar);
  function renderStyleBar() {
    if (!selected || opts.hide) { styleBar.classList.add("hidden"); return; }
    const d = selected, txt = (k, name, title, on = false) => `<button data-do="${k}" class="txt${on ? " on" : ""}" title="${title}">${name}</button>`;
    const rr = isPos(d) ? Math.abs(d.tp - d.a.p) / Math.abs(d.a.p - d.b.p) : 0;
    const lined = !["text", "arrowup", "arrowdown", "range", "prange", "drange"].includes(d.type);
    const html = (isPos(d)
      ? `<span class="seg">${[1, 2, 3, 4].map((n) => txt(`rr${n}`, `${n}R`, `Put the target at ${n} times the risk`, Math.abs(rr - n) < 0.01)).join("")}</span>`
        + txt("flip", "Flip", "Turn the long into a short, or back") + txt("pin", "Labels", "Always show the figures", d.pin)
      : (/range$/.test(d.type) ? "" : COLORS.map((c) => `<button data-color="${c}" style="background:${c}" class="${(d.color || COLORS[0]) === c ? "on" : ""}" aria-label="Color"></button>`).join(""))
        + (lined ? `<span class="seg">${[1, 2, 3].map((n) => `<button data-do="w${n}" class="ln${(d.w || 1.5) === [1, 1.5, 3][n - 1] ? " on" : ""}" title="${["Thin", "Normal", "Thick"][n - 1]} line"><i style="height:${n}px"></i></button>`).join("")}<button data-do="dash" class="ln${d.dash ? " on" : ""}" title="Dashed line"><i class="dash"></i></button></span>` : "")
        + (d.type === "text" ? txt("edit", "Edit", "Change the note") : ""))
      + `<span class="seg">${[["copy", "Copy", I.copy], ["del", "Delete", I.trash]].map(([k, name, icon]) => `<button data-do="${k}" class="ln" title="${name}" aria-label="${name}"><svg viewBox="0 0 20 20">${icon}</svg></button>`).join("")}</span>`;
    if (html !== styleBar.shown) { styleBar.innerHTML = html; styleBar.shown = html; } // not under a finger four times a second
    styleBar.classList.remove("hidden");
  }
  styleBar.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b || !selected) return;
    remember();
    const d = selected, k = b.dataset.do;
    if (b.dataset.color) { d.color = b.dataset.color; opts.color = d.color; saveOpts(); } // the next drawing starts in the same colour
    else if (k === "del") { drawings = drawings.filter((x) => x !== d); selected = null; }
    else if (k === "edit") { history.pop(); editNote(d); return; }
    else if (k === "pin") d.pin = !d.pin;
    else if (k === "dash") d.dash = !d.dash;
    else if (/^w\d/.test(k)) d.w = [1, 1.5, 3][+k[1] - 1];
    else if (/^rr/.test(k)) d.tp = d.a.p + (d.a.p - d.b.p) * +k[2];
    else if (k === "flip") { d.type = d.type === "long" ? "short" : "long"; d.b.p = 2 * d.a.p - d.b.p; d.tp = 2 * d.a.p - d.tp; }
    else if (k === "copy") {
      const n = JSON.parse(JSON.stringify(d)), dt = 6 * step();
      n.id = Math.random().toString(36).slice(2, 8);
      for (const q of [n.a, n.b, ...(n.points || [])]) if (q) q.t += dt;
      drawings.push(n); selected = n;
    }
    save(); render();
  });

  // ---------------------------------------------------------------- layers
  // The colour fills lie on their own sheet, blended with the chart so the candles stay sharp through them.
  const back = document.createElementNS(SVGNS, "svg");
  back.classList.add("draw-layer", "draw-back");
  chartEl.appendChild(back);
  const svg = document.createElementNS(SVGNS, "svg");
  svg.classList.add("draw-layer");
  chartEl.appendChild(svg);
  const capture = document.createElement("div");
  capture.className = "draw-capture";
  chartEl.appendChild(capture);

  // ---------------------------------------------------------------- time <-> x (works past the last candle too)
  const step = () => minutes() * 60;
  function timeToX(t) {
    const b = bars();
    if (!b.length) return null;
    const last = b.length - 1;
    let idx;
    if (t >= b[last].time) idx = last + (t - b[last].time) / step();
    else if (t <= b[0].time) idx = (t - b[0].time) / step();
    else {
      let lo = 0, hi = last;
      while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (b[mid].time <= t) lo = mid; else hi = mid; }
      idx = lo + (t - b[lo].time) / Math.max(1, b[hi].time - b[lo].time);
    }
    return ts.logicalToCoordinate(idx);
  }
  function xToTime(x) {
    const b = bars();
    const l = ts.coordinateToLogical(x);
    if (l == null || !b.length) return null;
    const last = b.length - 1;
    if (l >= last) return b[last].time + Math.round(l - last) * step();
    if (l <= 0) return b[0].time + Math.round(l) * step();
    return b[Math.round(l)].time;
  }
  const yOf = (p) => series.priceToCoordinate(p);
  const pointAt = (e, snap = opts.magnet) => {
    const r = chartEl.getBoundingClientRect();
    const x = e.clientX - r.left, y = e.clientY - r.top;
    const t = xToTime(x);
    let p = series.coordinateToPrice(y);
    if (t == null || p == null) return null;
    if (snap) {
      // Magnet: the nearest of the candle's open, high, low and close, if it is within 30 pixels.
      const b = bars();
      const l = Math.round(ts.coordinateToLogical(x) ?? -1);
      const c = b[Math.max(0, Math.min(b.length - 1, l))];
      if (c && l >= 0 && l < b.length) {
        const best = [c.open, c.high, c.low, c.close].map((v) => [v, Math.abs((yOf(v) ?? 1e9) - y)]).sort((m, n) => m[1] - n[1])[0];
        if (best[1] < 30) return { t: c.time, p: best[0], x: timeToX(c.time), y: yOf(best[0]) };
      }
    }
    return { t, p, x, y };
  };

  // ---------------------------------------------------------------- drawing
  const el = (name, attrs, parent = svg) => {
    const n = document.createElementNS(SVGNS, name);
    for (const [k, v] of Object.entries(attrs)) if (v != null) n.setAttribute(k, v);
    parent.appendChild(n);
    return n;
  };
  const label = (x, y, text, cls = "", anchor = "start", parent = svg, color = null) => {
    const t = el("text", { x, y, class: `dl ${cls}`, "text-anchor": anchor, style: color ? `fill:${color}` : null }, parent);
    t.textContent = text;
    return t;
  };
  const fmtSize = (v, p) => { const n = decimals(p); return Math.abs(v).toLocaleString(undefined, { minimumFractionDigits: n, maximumFractionDigits: n }); };
  // A small tag with one or two lines of text, kept inside the chart.
  const pen = document.createElement("canvas").getContext("2d");
  const pill = (x, y, lines, cls, parent, W, H, color) => {
    pen.font = `600 11px ${getComputedStyle(chartEl).fontFamily}`;
    const w = Math.max(...lines.map((t) => pen.measureText(t).width)) + 16, h = 6 + 14 * lines.length;
    x = Math.max(w / 2 + 4, Math.min(W - w / 2 - 4, x)); y = Math.max(h / 2 + 2, Math.min(H - h / 2 - 2, y));
    const p = el("g", { class: `pill ${cls}` }, parent);
    el("rect", { x: x - w / 2, y: y - h / 2, width: w, height: h, rx: 5, style: color && color !== INK ? `fill:${color}` : null }, p);
    if (color && color !== INK) p.classList.add("tinted");
    lines.forEach((t, i) => { el("text", { x, y: y - h / 2 + 14 + i * 14, "text-anchor": "middle" }, p).textContent = t; });
  };
  const arrow = (x1, y1, x2, y2, cls, parent, s = 6) => {
    const a = Math.atan2(y2 - y1, x2 - x1), at = (o) => `${x2 - s * Math.cos(a + o)},${y2 - s * Math.sin(a + o)}`;
    el("line", { x1, y1, x2, y2, class: cls }, parent);
    el("path", { d: `M${at(0.5)}L${x2},${y2}L${at(-0.5)}`, class: cls }, parent);
  };
  const atr = () => { const b = bars().slice(-15); return b.length > 1 ? b.slice(1).reduce((s, c, i) => s + Math.max(c.high, b[i].close) - Math.min(c.low, b[i].close), 0) / (b.length - 1) : 0; };
  const firstBar = (t) => { const b = bars(); let lo = 0, hi = b.length; while (lo < hi) { const m = (lo + hi) >> 1; if (b[m].time < t) lo = m + 1; else hi = m; } return lo; };
  // What a planned trade did: filled when price reaches the entry, then followed to its target, its stop, the
  // end of the box or the newest candle. The stop counts first when both are inside one candle.
  function played(d) {
    const b = bars(), dir = d.type === "long" ? 1 : -1, risk = Math.abs(d.a.p - d.b.p);
    if (!risk) return null;
    const r = (p) => ((p - d.a.p) * dir) / risk;
    let t0 = null, last = null;
    for (let i = firstBar(d.a.t); i < b.length && b[i].time <= d.b.t; i++) {
      const c = b[i];
      const fresh = t0 == null;
      if (fresh) { if (c.low > d.a.p || c.high < d.a.p) continue; t0 = c.time; }
      // in the candle it was filled in, the high and low may have come first: only the close counts
      const worst = fresh ? c.close : dir > 0 ? c.low : c.high, best = fresh ? c.close : dir > 0 ? c.high : c.low;
      if ((worst - d.b.p) * dir <= 0) return { t0, t1: c.time, price: d.b.p, r: -1, state: "stop" };
      if ((best - d.tp) * dir >= 0) return { t0, t1: c.time, price: d.tp, r: r(d.tp), state: "target" };
      last = c;
    }
    return last && { t0, t1: last.time, price: last.close, r: r(last.close), state: b.at(-1) === last ? "open" : "end" };
  }
  // Lots and money for the risk % in the trade bar, asked once per box and price.
  const sizes = new Map();
  function sizeOf(d, ask) {
    const k = onSize?.key(d.a.p, d.b.p);
    if (!k) return null;
    if (!sizes.has(k) && ask && !drag) {
      if (sizes.size > 100) sizes.clear();
      sizes.set(k, null);
      onSize.ask(d.a.p, d.b.p).then((z) => { sizes.set(k, z); render(); }, () => {});
    }
    return sizes.get(k) || null;
  }
  const vwaps = new WeakMap();
  function vwap(d) {
    const b = bars(), n = b.at(-1), k = `${symbol()}|${d.a.t}|${b.length}|${n?.time}|${n?.close}`;
    if (vwaps.get(d)?.k === k) return vwaps.get(d).line;
    let pv = 0, v = 0;
    const line = b.slice(firstBar(d.a.t)).map((c) => { const q = c.volume || 1; pv += ((c.high + c.low + c.close) / 3) * q; v += q; return [c.time, pv / v]; });
    vwaps.set(d, { k, line });
    return line;
  }
  // A line through (x1,y1)-(x2,y2) stretched to the edge of the chart: forward only (ray) or both ways.
  const stretch = (x1, y1, x2, y2, both, W, H) => {
    const dx = x2 - x1, dy = y2 - y1;
    if (!dx && !dy) return [x1, y1, x2, y2];
    const far = (W + H) * 4 / Math.hypot(dx, dy);
    return [both ? x1 - dx * far : x1, both ? y1 - dy * far : y1, x2 + dx * far, y2 + dy * far];
  };
  function renderOne(d, isSel) {
    const g = el("g", { class: `dg ${isSel ? "sel" : ""}`, style: `--c:${d.color || COLORS[0]};--w:${d.w || 1.5}px;${d.dash ? "--dash:6 4" : ""}` });
    const fill = (name, attrs) => el(name, { ...attrs, style: `--c:${d.color || COLORS[0]}` }, back);
    g.dataset.idx = drawings.indexOf(d);
    const W = ts.width(), H = +svg.getAttribute("height");
    const P = (pt) => [timeToX(pt.t), yOf(pt.p)];
    const handles = [];
    const line = (x1, y1, x2, y2, cls = "stroke") => { el("line", { x1, y1, x2, y2, class: "hit" }, g); el("line", { x1, y1, x2, y2, class: cls }, g); };
    const two = () => { const [x1, y1] = P(d.a), [x2, y2] = P(d.b); return [x1, y1, x2, y2].some((v) => v == null) ? null : [x1, y1, x2, y2]; };
    const c = d.color || COLORS[0];
    if (d.type === "trend" || d.type === "arrow" || d.type === "ray" || d.type === "extended") {
      const p = two(); if (!p) return;
      const [x1, y1, x2, y2] = p;
      if (d.type === "arrow") { el("line", { x1, y1, x2, y2, class: "hit" }, g); 
        const q = Math.atan2(y2 - y1, x2 - x1), s = 9 + 2 * (d.w || 1.5), at = (o, k = s) => `${x2 - k * Math.cos(q + o)},${y2 - k * Math.sin(q + o)}`;
        const [ex, ey] = at(0, s * 0.8).split(",");
        el("line", { x1, y1, x2: ex, y2: ey, class: "stroke" }, g);
        el("path", { d: `M${x2},${y2}L${at(0.42)}L${at(0, s * 0.78)}L${at(-0.42)}Z`, class: "arrowfill hit-fill" }, g);
      }
      else line(...(d.type === "trend" ? p : stretch(x1, y1, x2, y2, d.type === "extended", W, H)));
      handles.push(["a", x1, y1], ["b", x2, y2]);
      if (isSel && d.type === "trend") {
        const diff = d.b.p - d.a.p;
        pill((x1 + x2) / 2, Math.min(y1, y2) - 18, [`${diff >= 0 ? "+" : "−"}${fmtSize(diff, d.a.p)} (${((Math.abs(diff) / d.a.p) * 100).toFixed(2)}%) · ${Math.abs(Math.round((d.b.t - d.a.t) / step()))} candles`], "", g, W, H, c);
      }
    } else if (d.type === "hline" || d.type === "hray") {
      const y = yOf(d.a.p); if (y == null) return;
      const x0 = d.type === "hray" ? timeToX(d.a.t) : 0; if (x0 == null) return;
      line(x0, y, W, y);
      pill(W, y, [fmtP(d.a.p)], "", g, W, H, c);
      handles.push(["a", d.type === "hray" ? x0 : W / 2, y]);
    } else if (d.type === "vline") {
      const x = timeToX(d.a.t); if (x == null) return;
      line(x, 0, x, H);
      pill(x, H - 14, [stamp(d.a.t)], "", g, W, H, c);
      handles.push(["a", x, H / 2]);
    } else if (d.type === "channel") {
      const p = two(); if (!p) return;
      const [x1, y1, x2, y2] = p;
      const off = d.c != null ? (yOf(d.a.p + d.c) ?? y1) - y1 : 0;
      const points = `${x1},${y1} ${x2},${y2} ${x2},${y2 + off} ${x1},${y1 + off}`;
      fill("polygon", { points, class: "fillc" });
      el("polygon", { points, class: "invisible hit-fill" }, g);
      line(x1, y1, x2, y2); line(x1, y1 + off, x2, y2 + off);
      el("line", { x1, y1: y1 + off / 2, x2, y2: y2 + off / 2, class: "stroke mid" }, g);
      handles.push(["a", x1, y1], ["b", x2, y2], ["c", (x1 + x2) / 2, (y1 + y2) / 2 + off]);
    } else if (d.type === "fib") {
      const p = two(); if (!p) return;
      const [x1, y1, x2, y2] = p;
      const L = Math.min(x1, x2), R = Math.max(x1, x2, L + 40);
      const roomy = L > 110; // no space on the left: the figures go inside
      const levels = FIB.map((f) => [f, d.b.p - (d.b.p - d.a.p) * f]);
      for (let i = 0; i < levels.length - 1; i++) {
        const ya = yOf(levels[i][1]), yb = yOf(levels[i + 1][1]);
        if (ya != null && yb != null) fill("rect", { x: L, y: Math.min(ya, yb), width: R - L, height: Math.abs(yb - ya), class: `fibband ${FIB[i] === 0.5 ? "key" : FIB[i] >= 1 ? "beyond" : ""}` });
      }
      for (const [f, price] of levels) {
        const y = yOf(price); if (y == null) continue;
        el("line", { x1: L, y1: y, x2: R, y2: y, class: `stroke fibline${f === 0.5 || f === 0.618 ? " key" : f > 1 ? " beyond" : ""}` }, g);
        label(roomy ? L - 6 : L + 4, roomy ? y + 4 : y - 4, `${f} · ${fmtP(price)}`, `fib${f === 0.5 || f === 0.618 ? " key" : ""}`, roomy ? "end" : "start", g, c);
      }
      el("line", { x1, y1, x2, y2, class: "stroke mid" }, g);
      el("rect", { x: L, y: Math.min(y1, y2), width: R - L, height: Math.abs(y2 - y1), class: "hit-fill invisible" }, g);
      handles.push(["a", x1, y1], ["b", x2, y2]);
    } else if (d.type === "rect" || d.type === "ellipse") {
      const p = two(); if (!p) return;
      const [x1, y1, x2, y2] = p;
      const [name, at] = d.type === "rect" ? ["rect", { x: Math.min(x1, x2), y: Math.min(y1, y2), width: Math.abs(x2 - x1), height: Math.abs(y2 - y1) }]
        : ["ellipse", { cx: (x1 + x2) / 2, cy: (y1 + y2) / 2, rx: Math.abs(x2 - x1) / 2, ry: Math.abs(y2 - y1) / 2 }];
      fill(name, { ...at, class: "fillc" });
      el(name, { ...at, class: "stroke invisible hit-fill" }, g);
      if (isSel) pill((x1 + x2) / 2, Math.min(y1, y2) - 14, [`${fmtP(Math.min(d.a.p, d.b.p))} to ${fmtP(Math.max(d.a.p, d.b.p))} · ${((Math.abs(d.b.p - d.a.p) / d.a.p) * 100).toFixed(2)}%`], "", g, W, H, c);
      handles.push(["a", x1, y1], ["b", x2, y2]);
    } else if (d.type === "brush") {
      const pts = (d.points || []).map((q) => P(q)).filter(([x, y]) => x != null && y != null);
      if (pts.length < 2) return;
      const dpath = `M${pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join("L")}`;
      el("path", { d: dpath, class: "hit" }, g);
      el("path", { d: dpath, class: "stroke brush" }, g);
    } else if (isPos(d)) {
      const [x1, ye] = P(d.a), x2 = timeToX(d.b.t), ys = yOf(d.b.p), yt = yOf(d.tp);
      if ([x1, ye, x2, ys, yt].some((v) => v == null)) return;
      const L = Math.min(x1, x2), w = Math.max(4, Math.abs(x2 - x1)), R = L + w;
      const box = (ya, yb, cls, xa = L, xb = R) => fill("rect", { x: xa, y: Math.min(ya, yb), width: Math.max(1, xb - xa), height: Math.abs(yb - ya), class: cls });
      box(ye, ys, "pos-risk"); box(ye, yt, "pos-reward");
      // The part of the trade that has played out is darker, with a dashed line from the fill to where it stands.
      const done = played(d);
      if (done) {
        const xa = Math.max(L, timeToX(done.t0)), xb = Math.min(R, Math.max(timeToX(done.t1), xa + 2)), yn = yOf(done.price);
        if (yn != null) {
          box(ye, yn, done.r >= 0 ? "pos-reward" : "pos-risk", xa, xb);
          el("line", { x1: xa, y1: ye, x2: xb, y2: yn, class: "pos-path" }, g);
        }
      }
      el("rect", { x: L, y: Math.min(ys, yt), width: w, height: Math.abs(yt - ys), class: "invisible hit-fill" }, g);
      for (const [y, cls] of [[ys, "edge risk"], [yt, "edge reward"], [ye, "edge"]]) el("line", { x1: L, y1: y, x2: R, y2: y, class: `pos-${cls}` }, g);
      const risk = Math.abs(d.a.p - d.b.p), r = risk ? Math.abs(d.tp - d.a.p) / risk : 0;
      const pct = (v) => `${((Math.abs(v - d.a.p) / d.a.p) * 100).toFixed(2)}%`;
      const z = sizeOf(d, isSel), cash = (v) => (z ? ` · ${v < 0 ? "−" : "+"}$${Math.abs(v).toLocaleString(undefined, { maximumFractionDigits: 0 })}` : "");
      const state = !done ? "waiting for the entry" : `${{ open: "now", target: "target hit", stop: "stopped", end: "at the end" }[done.state]} ${done.r < 0 ? "−" : "+"}${Math.abs(done.r).toFixed(2)}R`;
      // The figures show on hover, when picked, or always with Labels on; otherwise the chart stays clean.
      const st = el("g", { class: `stats${d.pin || d === draft ? " pin" : ""}` }, g), mid = (L + R) / 2;
      const out = (y, away) => y + (y < away ? -14 : 14); // outside the box, on the side away from the entry
      pill(mid, out(yt, ye), [`Target ${fmtP(d.tp)} · ${pct(d.tp)}${cash(z?.cash * r)}`], "reward", st, W, H);
      pill(mid, out(ys, ye), [`Stop ${fmtP(d.b.p)} · ${pct(d.b.p)}${cash(-z?.cash)}`], "risk", st, W, H);
      // a narrow box keeps the middle free for its handles and candles
      pill(mid, w > 270 ? ye : out(ys, ye) + (ys < ye ? -30 : 30), [`${d.type === "long" ? "Long" : "Short"} ${fmtP(d.a.p)} · ${r.toFixed(2)}R${z ? ` · ${z.lots} lots` : ""}`, state], "entry", st, W, H);
      handles.push(["a", L, ye], ["w", R, ye], ["tp", L, yt, "sq"], ["sl", L, ys, "sq"]);
    } else if (d.type === "range" || d.type === "prange" || d.type === "drange") {
      const p = two(); if (!p) return;
      const [x1, y1, x2, y2] = p;
      const up = d.b.p >= d.a.p, L = Math.min(x1, x2), R = Math.max(x1, x2), mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
      fill("rect", { x: L, y: Math.min(y1, y2), width: R - L, height: Math.abs(y2 - y1), class: `ruler ${up ? "up" : "down"}` });
      el("rect", { x: L, y: Math.min(y1, y2), width: R - L, height: Math.abs(y2 - y1), class: "invisible hit-fill" }, g);
      const tone = `ruler-line ${up ? "up" : "down"}`;
      if (d.type !== "drange") { for (const y of [y1, y2]) el("line", { x1: L, y1: y, x2: R, y2: y, class: tone }, g); arrow(mx, y1, mx, y2, tone, g); }
      if (d.type !== "prange") { if (d.type === "drange") for (const x of [x1, x2]) el("line", { x1: x, y1, x2: x, y2, class: tone }, g); arrow(x1, my, x2, my, tone, g); }
      const diff = d.b.p - d.a.p, dd = decimals(d.a.p), sign = diff >= 0 ? "+" : "−";
      const nBars = Math.round((d.b.t - d.a.t) / step());
      const mins = Math.abs(d.b.t - d.a.t) / 60;
      const span = mins >= 1440 ? `${(mins / 1440).toFixed(1)}d` : mins >= 60 ? `${Math.floor(mins / 60)}h ${Math.round(mins % 60)}m` : `${Math.round(mins)}m`;
      const lines = [];
      if (d.type !== "drange") lines.push(`${sign}${Math.abs(diff).toLocaleString(undefined, { minimumFractionDigits: dd, maximumFractionDigits: dd })} (${sign}${Math.abs((diff / d.a.p) * 100).toFixed(2)}%)`);
      if (d.type !== "prange") lines.push(`${Math.abs(nBars)} candles · ${span}`);
      pill(mx, up ? Math.min(y1, y2) - 10 - 8 * lines.length : Math.max(y1, y2) + 10 + 8 * lines.length, lines, up ? "reward" : "risk", g, W, H);
      handles.push(["a", x1, y1], ["b", x2, y2]);
    } else if (d.type === "vwap") {
      const pts = vwap(d).map(([t, p]) => [timeToX(t), yOf(p)]).filter(([x, y]) => x != null && y != null && x > -20 && x < W + 20);
      if (pts.length < 2) return;
      const dpath = `M${pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join("L")}`;
      el("path", { d: dpath, class: "hit" }, g); el("path", { d: dpath, class: "stroke" }, g);
      pill(pts.at(-1)[0] + 48, pts.at(-1)[1], [`VWAP ${fmtP(vwap(d).at(-1)[1])}`], "", g, W, H, c);
      const x = timeToX(d.a.t), y = yOf(vwap(d)[0][1]);
      if (x != null && y != null) handles.push(["a", x, y]);
    } else if (d.type === "text") {
      const [x, y] = P(d.a);
      if (x == null || y == null) return;
      const t = label(x, y, d.text, "note hit-fill", "start", g, c);
      t.dataset.dbl = "1";
      handles.push(["a", x, y]);
    } else if (d.type === "arrowup" || d.type === "arrowdown") {
      const [x, y] = P(d.a);
      if (x == null || y == null) return;
      const s = d.type === "arrowup" ? 1 : -1;
      el("path", { d: `M${x},${y} l-8,${12 * s} h5 v${10 * s} h6 v${-10 * s} h5 z`, class: "arrowfill hit-fill" }, g);
      handles.push(["a", x, y]);
    }
    if (isSel && !opts.lock) for (const [k, x, y, sq] of handles) {
      const h = d.type === "arrow" && k === "b" ? el("circle", { cx: x, cy: y, r: 11, class: "handle ring" }, g) : sq ? el("rect", { x: x - 5, y: y - 5, width: 10, height: 10, rx: 2.5, class: "handle" }, g) : el("circle", { cx: x, cy: y, r: 5.5, class: "handle" }, g);
      const grab = el("circle", { cx: x, cy: y, r: 14, class: "grab" }, g); // room for a finger
      h.dataset.key = grab.dataset.key = k;
    }
  }
  // The picked box's prices on the price scale.
  let tags = [];
  function axisTags() {
    const d = selected && isPos(selected) && !opts.hide ? selected : draft && isPos(draft) ? draft : null;
    const css = getComputedStyle(chartEl), want = d ? [[d.tp, css.getPropertyValue("--reward-ink")], [d.a.p, css.getPropertyValue("--muted")], [d.b.p, css.getPropertyValue("--risk-ink")]] : [];
    if (tags.length !== want.length) { tags.forEach((l) => series.removePriceLine(l)); tags = want.map(([price]) => series.createPriceLine({ price, lineVisible: false, axisLabelVisible: true, title: "" })); }
    const k = JSON.stringify(want);
    if (k !== axisTags.k) want.forEach(([price, color], i) => tags[i].applyOptions({ price, axisLabelColor: solid(color), color: solid(color) }));
    axisTags.k = k;
  }
  const solid = (c) => { const x = c.trim(); if (/^#/.test(x)) return x; pen.fillStyle = "#787b86"; pen.fillStyle = getComputedStyle(Object.assign(probe, { style: `color:${x}` })).color; return pen.fillStyle; };
  const probe = wrap.appendChild(Object.assign(document.createElement("i"), { hidden: true }));
  function render() {
    axisTags();
    svg.replaceChildren(); back.replaceChildren();
    const pane = chart.panes()[0];
    for (const x of [svg, back]) { x.setAttribute("width", ts.width()); x.setAttribute("height", pane?.getHeight() ?? chartEl.clientHeight); }
    if (!opts.hide) for (const d of drawings) renderOne(d, d === selected);
    if (draft) renderOne(draft, false);
    renderStyleBar();
  }

  // ---------------------------------------------------------------- making drawings
  const newDrawing = (pt) => {
    const base = { id: Math.random().toString(36).slice(2, 8), type: tool, color: opts.color };
    if (tool === "long" || tool === "short") return { ...base, a: { t: pt.t, p: pt.p }, b: { t: pt.t + 20 * step(), p: pt.p }, tp: pt.p };
    if (tool === "brush") return { ...base, points: [{ t: pt.t, p: pt.p }] };
    return { ...base, a: { t: pt.t, p: pt.p }, b: { t: pt.t, p: pt.p } };
  };
  const updateDraft = (d, pt) => {
    if (isPos(d)) {
      // Dragged against the trade it sets the stop, with it the target; the other side follows at 2R.
      const dir = d.type === "long" ? 1 : -1, off = pt.p - d.a.p, stop = off * dir > 0 ? d.a.p - off / 2 : pt.p;
      d.b = { t: Math.max(pt.t, d.a.t + 5 * step()), p: stop };
      d.tp = d.a.p + 2 * (d.a.p - stop);
    } else if (d.type === "brush") d.points.push({ t: pt.t, p: pt.p });
    else if (d.type === "channel" && d.stage === 2) {
      // the second line goes through the pointer, parallel to the first
      const frac = (pt.t - d.a.t) / ((d.b.t - d.a.t) || 1);
      d.c = pt.p - (d.a.p + (d.b.p - d.a.p) * frac);
    } else d.b = { t: pt.t, p: pt.p };
  };
  const finish = (d) => {
    if (isPos(d) && Math.abs(d.a.p - d.b.p) < d.a.p * 1e-6) { // a plain tap: a box of a usual size to drag into shape
      const dir = d.type === "long" ? 1 : -1, gap = 2 * atr() || d.a.p * 0.002;
      d.b = { t: d.a.t + 24 * step(), p: d.a.p - dir * gap }; d.tp = d.a.p + dir * 2 * gap;
    }
    if (d.type === "channel" && d.stage !== 2) { d.stage = 2; d.c = 0; render(); return; } // now set the width
    delete d.start; delete d.stage;
    remember();
    drawings.push(d);
    selected = d;
    draft = null;
    save();
    setTool("cursor");
  };

  // Notes are typed right on the chart: Enter or a tap elsewhere keeps them, Escape drops them.
  function writeNote(x, y, text, color, done) {
    const box = Object.assign(document.createElement("input"), { className: "draw-note", value: text, maxLength: 120, placeholder: "Type a note", enterKeyHint: "done" });
    box.style.cssText = `left:${Math.max(4, Math.min(x, chartEl.clientWidth - 236))}px;top:${Math.max(4, y - 20)}px;color:${color || COLORS[0]}`;
    chartEl.appendChild(box);
    let open = true;
    const close = (keep) => { if (!open) return; open = false; const t = box.value.trim(); box.remove(); if (keep && t) done(t); };
    box.addEventListener("blur", () => close(true));
    box.addEventListener("keydown", (e) => { e.stopPropagation(); if (e.key === "Enter") close(true); else if (e.key === "Escape") close(false); });
    for (const k of ["pointerdown", "mousedown", "touchstart", "click"]) box.addEventListener(k, (e) => e.stopPropagation());
    box.focus(); box.select();
  }
  const editNote = (d) => writeNote(timeToX(d.a.t), yOf(d.a.p), d.text, d.color, (t) => { if (t !== d.text) { remember(); d.text = t; save(); render(); } });
  // Shift keeps a line level.
  const LEVEL = new Set(["trend", "arrow", "ray", "extended"]);
  const level = (e, d, pt, from) => (e.shiftKey && LEVEL.has(d.type) ? { ...pt, p: from.p } : pt);
  capture.addEventListener("pointerdown", (e) => {
    const pt = pointAt(e);
    if (!pt) return;
    capture.setPointerCapture(e.pointerId);
    if (tool === "alert") { onAlert?.(pt.p); setTool("cursor"); return; }
    if (ONE_POINT.has(tool)) {
      const base = newDrawing(pt);
      if (tool === "text") {
        e.preventDefault(); // keep the focus for the typing box
        setTool("cursor");
        writeNote(pt.x, pt.y, "", base.color, (text) => finish({ ...base, text }));
        return;
      }
      finish(base);
      return;
    }
    if (draft) { updateDraft(draft, level(e, draft, pt, draft.a)); finish(draft); return; } // second tap of a tap-tap drawing
    draft = newDrawing(pt);
    draft.start = pt;
    render();
  });
  capture.addEventListener("pointermove", (e) => {
    if (!draft) return;
    const pt = pointAt(e, opts.magnet && draft.type !== "brush");
    if (!pt) return;
    if (draft.type === "brush" && !e.buttons) return;
    updateDraft(draft, level(e, draft, pt, draft.a));
    render();
  });
  capture.addEventListener("pointerup", (e) => {
    const pt = pointAt(e);
    if (!draft || !pt) return;
    if (draft.type === "brush") { finish(draft); return; }
    if (draft.stage === 2) return; // the channel's width is set with the next tap
    const moved = Math.hypot(pt.x - draft.start.x, pt.y - draft.start.y) > 6;
    if (moved) updateDraft(draft, level(e, draft, pt, draft.a));
    if (moved || isPos(draft)) finish(draft); // a drag; otherwise wait for a second tap
  });

  // Selecting and moving drawings with the pointer.
  svg.addEventListener("pointerdown", (e) => {
    const g = e.target.closest(".dg");
    if (!g || tool !== "cursor") return;
    e.stopPropagation();
    e.preventDefault();
    const d = drawings[+g.dataset.idx];
    if (!d) return;
    selected = d;
    if (!opts.lock) { remember(); drag = { d, key: e.target.dataset.key || "all", last: pointAt(e, false), moved: false }; }
    render();
  });
  svg.addEventListener("dblclick", (e) => {
    const g = e.target.closest(".dg");
    const d = g && drawings[+g.dataset.idx];
    if (d?.type === "text") editNote(d);
  });
  document.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const pt = pointAt(e, opts.magnet && drag.key !== "all");
    if (!pt) return;
    drag.moved = true;
    const d = drag.d;
    const dir = d.type === "long" ? 1 : -1, eps = isPos(d) ? d.a.p * 2e-5 : 0; // stop, entry and target stay in order
    const beyond = (p, from, side) => (side > 0 ? Math.max(p, from + eps) : Math.min(p, from - eps));
    if (drag.key === "tp") d.tp = beyond(pt.p, d.a.p, dir);
    else if (drag.key === "sl") d.b = { t: d.b.t, p: beyond(pt.p, d.a.p, -dir) };
    else if (drag.key === "w") d.b = { t: Math.max(pt.t, d.a.t + 2 * step()), p: d.b.p };
    else if (drag.key === "c") updateDraft({ ...d, stage: 2, get c() { return d.c; }, set c(v) { d.c = v; } }, pt);
    else if (drag.key === "a" && isPos(d)) {
      d.a = { t: Math.min(pt.t, d.b.t - 2 * step()), p: beyond(beyond(pt.p, d.b.p, dir), d.tp, -dir) };
    } else if (drag.key === "a" || drag.key === "b") d[drag.key] = { t: pt.t, p: level(e, d, pt, d[drag.key === "a" ? "b" : "a"] || pt).p };
    else if (drag.last) {
      const dp = pt.p - drag.last.p, dt = pt.t - drag.last.t;
      for (const k of ["a", "b"]) if (d[k]) d[k] = { t: d[k].t + dt, p: d[k].p + dp };
      if (d.points) d.points = d.points.map((q) => ({ t: q.t + dt, p: q.p + dp }));
      if (d.tp != null) d.tp += dp;
      drag.last = pt;
    }
    render();
  });
  document.addEventListener("pointerup", () => {
    if (!drag) return;
    if (!drag.moved) history.pop(); // a plain tap to select changes nothing
    drag = null;
    save();
  });
  chart.subscribeClick(() => { if (tool === "cursor" && selected && !drag) { selected = null; render(); } });
  document.addEventListener("keydown", (e) => {
    if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); undo(); return; }
    if ((e.key === "Delete" || e.key === "Backspace") && selected) { remember(); drawings = drawings.filter((d) => d !== selected); selected = null; save(); render(); }
    if (e.key === "Escape") { draft = null; selected = null; setTool("cursor"); }
  });

  ts.subscribeVisibleLogicalRangeChange(() => requestAnimationFrame(render));
  new ResizeObserver(() => requestAnimationFrame(render)).observe(chartEl);
  setInterval(() => { if (!document.hidden && !drag && !(draft && draft.type === "brush")) render(); }, 250);
  renderBar();
  setTool("cursor");
  return { load, render, undo };
}
