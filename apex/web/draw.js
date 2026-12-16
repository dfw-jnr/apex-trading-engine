// Drawing tools for the chart, grouped the way chart platforms do it: lines, Fibonacci, shapes,
// notes, trade planning, alerts, plus magnet, lock, hide, undo and delete.
// Drawings are kept per market in this browser and follow the chart as it moves and zooms.

const SVGNS = "http://www.w3.org/2000/svg";
const I = {
  cursor: '<path d="M5 3l12 7-5 1.5L9.5 17z"/>',
  trend: '<path d="M4 16L16 4"/><circle cx="4" cy="16" r="1.6"/><circle cx="16" cy="4" r="1.6"/>',
  ray: '<path d="M4 16L19 1"/><circle cx="4" cy="16" r="1.6"/><circle cx="11" cy="9" r="1.6"/>',
  extended: '<path d="M1 19L19 1"/><circle cx="7" cy="13" r="1.6"/><circle cx="13" cy="7" r="1.6"/>',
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
  long: '<rect x="3.5" y="3" width="13" height="7" rx="1" class="g"/><rect x="3.5" y="10" width="13" height="5" rx="1" class="r"/>',
  short: '<rect x="3.5" y="5" width="13" height="5" rx="1" class="r"/><rect x="3.5" y="10" width="13" height="7" rx="1" class="g"/>',
  range: '<path d="M3 14L14 3l3 3L6 17z"/><path d="M6 11l1.5 1.5M8.5 8.5l1.5 1.5M11 6l1.5 1.5"/>',
  alert: '<path d="M10 3a4 4 0 0 0-4 4v4l-2 3h12l-2-3V7a4 4 0 0 0-4-4zM8 16a2 2 0 0 0 4 0"/>',
  magnet: '<path d="M5 3v7a5 5 0 0 0 10 0V3"/><path d="M5 6h3M12 6h3"/>',
  lock: '<rect x="4" y="9" width="12" height="8" rx="1.5"/><path d="M7 9V6a3 3 0 0 1 6 0v3"/>',
  eye: '<path d="M2 10s3-5.5 8-5.5S18 10 18 10s-3 5.5-8 5.5S2 10 2 10z"/><circle cx="10" cy="10" r="2.3"/>',
  undo: '<path d="M7 5L3 9l4 4"/><path d="M3 9h9a5 5 0 0 1 0 10h-2"/>',
  trash: '<path d="M4 6h12M8 6V4h4v2M6 6l1 11h6l1-11"/>',
};
const NAMES = {
  cursor: "Pointer", trend: "Trend line", ray: "Ray", extended: "Extended line", hline: "Horizontal line",
  hray: "Horizontal ray", vline: "Vertical line", channel: "Parallel channel", fib: "Fib retracement",
  rect: "Rectangle", ellipse: "Ellipse", brush: "Brush", text: "Text", arrowup: "Arrow up", arrowdown: "Arrow down",
  long: "Long position", short: "Short position", range: "Price & date range", alert: "Price alert",
};
const HOW = {
  trend: "drag between two points", ray: "drag; it carries on to the right", extended: "drag; it runs both ways",
  hline: "tap a price", hray: "tap a price; it runs to the right", vline: "tap a time", channel: "drag the first line, then move and tap to set the width",
  fib: "drag from a swing low to high (or high to low)", rect: "drag across a zone", ellipse: "drag across an area",
  brush: "draw freely", text: "tap where the note goes", arrowup: "tap a candle", arrowdown: "tap a candle",
  long: "tap the entry, drag down to the stop", short: "tap the entry, drag up to the stop",
  range: "drag to measure price, % and time", alert: "tap a price to be told when it is reached",
};
const GROUPS = [
  ["cursor"],
  ["trend", "ray", "extended", "hline", "hray", "vline", "channel"],
  ["fib"],
  ["rect", "ellipse", "brush"],
  ["text", "arrowup", "arrowdown"],
  ["long", "short", "range"],
  ["alert"],
];
const FIB = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1, 1.272, 1.618];
const COLORS = ["#2962ff", "#089981", "#f23645", "#ff9800", "#9c27b0", "#787b86"];
const ONE_POINT = new Set(["hline", "hray", "vline", "text", "arrowup", "arrowdown", "alert"]);

export function initDrawing({ chart, series, wrap, chartEl, bars, symbol, minutes, toast, decimals, onAlert }) {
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
    flyout.innerHTML = GROUPS[i].map((id) => `<button data-pick="${id}" data-group="${i}" class="${id === tool ? "on" : ""}"><svg viewBox="0 0 20 20">${I[id]}</svg><span>${NAMES[id]}</span></button>`).join("");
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
    styleBar.innerHTML = COLORS.map((c) => `<button data-color="${c}" style="background:${c}" class="${(selected.color || COLORS[0]) === c ? "on" : ""}" aria-label="Color"></button>`).join("") +
      (selected.type === "text" ? `<button data-edit="1" class="txt">Edit</button>` : "") +
      `<button data-del="1" class="txt">Delete</button>`;
    styleBar.classList.remove("hidden");
  }
  styleBar.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b || !selected) return;
    remember();
    if (b.dataset.color) selected.color = b.dataset.color;
    else if (b.dataset.del) { drawings = drawings.filter((d) => d !== selected); selected = null; }
    else if (b.dataset.edit) { const t = prompt("Note text", selected.text); if (t) selected.text = t.slice(0, 120); }
    save(); render();
  });

  // ---------------------------------------------------------------- layers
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
  // A line through (x1,y1)-(x2,y2) stretched to the edge of the chart: forward only (ray) or both ways.
  const stretch = (x1, y1, x2, y2, both, W, H) => {
    const dx = x2 - x1, dy = y2 - y1;
    if (!dx && !dy) return [x1, y1, x2, y2];
    const far = (W + H) * 4 / Math.hypot(dx, dy);
    return [both ? x1 - dx * far : x1, both ? y1 - dy * far : y1, x2 + dx * far, y2 + dy * far];
  };
  function renderOne(d, isSel) {
    const g = el("g", { class: `dg ${isSel ? "sel" : ""}`, style: `--c:${d.color || COLORS[0]}` });
    g.dataset.idx = drawings.indexOf(d);
    const W = ts.width(), H = +svg.getAttribute("height");
    const P = (pt) => [timeToX(pt.t), yOf(pt.p)];
    const handles = [];
    const line = (x1, y1, x2, y2, cls = "stroke") => { el("line", { x1, y1, x2, y2, class: "hit" }, g); el("line", { x1, y1, x2, y2, class: cls }, g); };
    const two = () => { const [x1, y1] = P(d.a), [x2, y2] = P(d.b); return [x1, y1, x2, y2].some((v) => v == null) ? null : [x1, y1, x2, y2]; };
    const c = d.color || COLORS[0];
    if (d.type === "trend" || d.type === "ray" || d.type === "extended") {
      const p = two(); if (!p) return;
      const [x1, y1, x2, y2] = p;
      line(...(d.type === "trend" ? p : stretch(x1, y1, x2, y2, d.type === "extended", W, H)));
      handles.push(["a", x1, y1], ["b", x2, y2]);
      if (isSel && d.type === "trend") {
        const diff = d.b.p - d.a.p;
        label((x1 + x2) / 2, (y1 + y2) / 2 - 8, `${diff >= 0 ? "+" : ""}${fmtP(diff)} (${((diff / d.a.p) * 100).toFixed(2)}%)`, "", "middle", g, c);
      }
    } else if (d.type === "hline" || d.type === "hray") {
      const y = yOf(d.a.p); if (y == null) return;
      const x0 = d.type === "hray" ? timeToX(d.a.t) : 0; if (x0 == null) return;
      line(x0, y, W, y);
      label(W - 6, y - 4, fmtP(d.a.p), "", "end", g, c);
      handles.push(["a", d.type === "hray" ? x0 : W / 2, y]);
    } else if (d.type === "vline") {
      const x = timeToX(d.a.t); if (x == null) return;
      line(x, 0, x, H);
      label(x + 4, 14, new Date(d.a.t * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }), "", "start", g, c);
      handles.push(["a", x, H / 2]);
    } else if (d.type === "channel") {
      const p = two(); if (!p) return;
      const [x1, y1, x2, y2] = p;
      const off = d.c != null ? (yOf(d.a.p + d.c) ?? y1) - y1 : 0;
      el("polygon", { points: `${x1},${y1} ${x2},${y2} ${x2},${y2 + off} ${x1},${y1 + off}`, class: "fillc hit-fill" }, g);
      line(x1, y1, x2, y2); line(x1, y1 + off, x2, y2 + off);
      el("line", { x1, y1: y1 + off / 2, x2, y2: y2 + off / 2, class: "stroke mid" }, g);
      handles.push(["a", x1, y1], ["b", x2, y2], ["c", (x1 + x2) / 2, (y1 + y2) / 2 + off]);
    } else if (d.type === "fib") {
      const p = two(); if (!p) return;
      const [x1, y1, x2, y2] = p;
      const L = Math.min(x1, x2), R = Math.max(x1, x2, L + 40);
      const levels = FIB.map((f) => [f, d.b.p - (d.b.p - d.a.p) * f]);
      for (let i = 0; i < levels.length - 1; i++) {
        const ya = yOf(levels[i][1]), yb = yOf(levels[i + 1][1]);
        if (ya != null && yb != null) el("rect", { x: L, y: Math.min(ya, yb), width: R - L, height: Math.abs(yb - ya), class: `fibband b${i % 3}` }, g);
      }
      for (const [f, price] of levels) {
        const y = yOf(price); if (y == null) continue;
        el("line", { x1: L, y1: y, x2: R, y2: y, class: `stroke fibline${f === 0.5 || f === 0.618 ? " key" : ""}` }, g);
        label(L - 4, y + 3, `${f} (${fmtP(price)})`, "fib", "end", g, c);
      }
      el("line", { x1, y1, x2, y2, class: "stroke mid" }, g);
      el("rect", { x: L, y: Math.min(y1, y2), width: R - L, height: Math.abs(y2 - y1), class: "hit-fill invisible" }, g);
      handles.push(["a", x1, y1], ["b", x2, y2]);
    } else if (d.type === "rect" || d.type === "ellipse") {
      const p = two(); if (!p) return;
      const [x1, y1, x2, y2] = p;
      if (d.type === "rect") el("rect", { x: Math.min(x1, x2), y: Math.min(y1, y2), width: Math.abs(x2 - x1), height: Math.abs(y2 - y1), class: "rectfill hit-fill" }, g);
      else el("ellipse", { cx: (x1 + x2) / 2, cy: (y1 + y2) / 2, rx: Math.abs(x2 - x1) / 2, ry: Math.abs(y2 - y1) / 2, class: "rectfill hit-fill" }, g);
      handles.push(["a", x1, y1], ["b", x2, y2]);
    } else if (d.type === "brush") {
      const pts = (d.points || []).map((q) => P(q)).filter(([x, y]) => x != null && y != null);
      if (pts.length < 2) return;
      const dpath = `M${pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join("L")}`;
      el("path", { d: dpath, class: "hit" }, g);
      el("path", { d: dpath, class: "stroke brush" }, g);
    } else if (d.type === "long" || d.type === "short") {
      const [x1, ye] = P(d.a), x2 = timeToX(d.b.t), ys = yOf(d.b.p), yt = yOf(d.tp);
      if ([x1, ye, x2, ys, yt].some((v) => v == null)) return;
      const L = Math.min(x1, x2), w = Math.max(4, Math.abs(x2 - x1));
      el("rect", { x: L, y: Math.min(ye, ys), width: w, height: Math.abs(ys - ye), class: "pos-risk hit-fill" }, g);
      el("rect", { x: L, y: Math.min(ye, yt), width: w, height: Math.abs(yt - ye), class: "pos-reward hit-fill" }, g);
      el("line", { x1: L, y1: ye, x2: L + w, y2: ye, class: "pos-entry" }, g);
      const risk = Math.abs(d.a.p - d.b.p), r = risk ? Math.abs(d.tp - d.a.p) / risk : 0;
      const pct = (v) => `${((Math.abs(v - d.a.p) / d.a.p) * 100).toFixed(2)}%`;
      label(L + 4, (yt < ye ? yt + 12 : yt - 5), `Target ${fmtP(d.tp)} · ${pct(d.tp)} · ${r.toFixed(2)}R`, "up", "start", g);
      label(L + 4, (ys < ye ? ys + 12 : ys - 5), `Stop ${fmtP(d.b.p)} · ${pct(d.b.p)}`, "down", "start", g);
      label(L + 4, ye - 4, `${d.type === "long" ? "Long" : "Short"} ${fmtP(d.a.p)}`, "entry", "start", g);
      handles.push(["a", L, ye], ["b", L + w, ys], ["tp", L + w, yt]);
    } else if (d.type === "range") {
      const p = two(); if (!p) return;
      const [x1, y1, x2, y2] = p;
      const up = d.b.p >= d.a.p;
      el("rect", { x: Math.min(x1, x2), y: Math.min(y1, y2), width: Math.abs(x2 - x1), height: Math.abs(y2 - y1), class: `ruler ${up ? "up" : "down"} hit-fill` }, g);
      el("line", { x1: (x1 + x2) / 2, y1, x2: (x1 + x2) / 2, y2, class: "stroke mid" }, g);
      el("line", { x1, y1: (y1 + y2) / 2, x2, y2: (y1 + y2) / 2, class: "stroke mid" }, g);
      const diff = d.b.p - d.a.p;
      const nBars = Math.round((d.b.t - d.a.t) / step());
      const mins = Math.abs(d.b.t - d.a.t) / 60;
      const span = mins >= 1440 ? `${(mins / 1440).toFixed(1)}d` : mins >= 60 ? `${Math.floor(mins / 60)}h ${Math.round(mins % 60)}m` : `${Math.round(mins)}m`;
      const dd = decimals(d.a.p);
      label((x1 + x2) / 2, Math.max(y1, y2) + 14, `${diff >= 0 ? "+" : ""}${diff.toLocaleString(undefined, { minimumFractionDigits: dd, maximumFractionDigits: dd })} (${((diff / d.a.p) * 100).toFixed(2)}%) · ${Math.abs(nBars)} bars, ${span}`, `ruler-label ${up ? "up" : "down"}`, "middle", g);
      handles.push(["a", x1, y1], ["b", x2, y2]);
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
    if (isSel && !opts.lock) for (const [k, x, y] of handles) { const h = el("circle", { cx: x, cy: y, r: 6, class: "handle" }, g); h.dataset.key = k; }
  }
  function render() {
    svg.replaceChildren();
    const pane = chart.panes()[0];
    svg.setAttribute("width", ts.width());
    svg.setAttribute("height", pane?.getHeight() ?? chartEl.clientHeight);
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
    if (d.type === "long" || d.type === "short") {
      // Dragging sets the stop (price) and the box width (time); the target is 2R by default.
      d.b = { t: Math.max(pt.t, d.a.t + 5 * step()), p: pt.p };
      d.tp = d.a.p + 2 * (d.a.p - pt.p);
    } else if (d.type === "brush") d.points.push({ t: pt.t, p: pt.p });
    else if (d.type === "channel" && d.stage === 2) {
      // the second line goes through the pointer, parallel to the first
      const frac = (pt.t - d.a.t) / ((d.b.t - d.a.t) || 1);
      d.c = pt.p - (d.a.p + (d.b.p - d.a.p) * frac);
    } else d.b = { t: pt.t, p: pt.p };
  };
  const finish = (d) => {
    const bad = (d.type === "long" && d.b.p >= d.a.p) || (d.type === "short" && d.b.p <= d.a.p);
    if (bad) { toast(d.type === "long" ? "For a long, drag down to put the stop under the entry" : "For a short, drag up to put the stop above the entry"); draft = null; render(); return; }
    if (d.type === "channel" && d.stage !== 2) { d.stage = 2; d.c = 0; render(); return; } // now set the width
    delete d.start; delete d.stage;
    remember();
    drawings.push(d);
    selected = d;
    draft = null;
    save();
    setTool("cursor");
  };

  capture.addEventListener("pointerdown", (e) => {
    const pt = pointAt(e);
    if (!pt) return;
    capture.setPointerCapture(e.pointerId);
    if (tool === "alert") { onAlert?.(pt.p); setTool("cursor"); return; }
    if (ONE_POINT.has(tool)) {
      const base = newDrawing(pt);
      if (tool === "text") {
        const text = prompt("Note text");
        if (text) finish({ ...base, text: text.slice(0, 120) });
        else setTool("cursor");
        return;
      }
      finish(base);
      return;
    }
    if (draft) { updateDraft(draft, pt); finish(draft); return; } // second tap of a tap-tap drawing
    draft = newDrawing(pt);
    draft.start = pt;
    render();
  });
  capture.addEventListener("pointermove", (e) => {
    if (!draft) return;
    const pt = pointAt(e, opts.magnet && draft.type !== "brush");
    if (!pt) return;
    if (draft.type === "brush" && !e.buttons) return;
    updateDraft(draft, pt);
    render();
  });
  capture.addEventListener("pointerup", (e) => {
    const pt = pointAt(e);
    if (!draft || !pt) return;
    if (draft.type === "brush") { finish(draft); return; }
    if (draft.stage === 2) return; // the channel's width is set with the next tap
    const moved = Math.hypot(pt.x - draft.start.x, pt.y - draft.start.y) > 6;
    if (moved) { updateDraft(draft, pt); finish(draft); } // a drag; otherwise wait for a second tap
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
    if (d?.type === "text") { const t = prompt("Note text", d.text); if (t) { remember(); d.text = t.slice(0, 120); save(); render(); } }
  });
  document.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const pt = pointAt(e, opts.magnet && drag.key !== "all");
    if (!pt) return;
    drag.moved = true;
    const d = drag.d;
    if (drag.key === "tp") d.tp = pt.p;
    else if (drag.key === "c") updateDraft({ ...d, stage: 2, get c() { return d.c; }, set c(v) { d.c = v; } }, pt);
    else if (drag.key === "a" && (d.type === "long" || d.type === "short")) {
      const dp = pt.p - d.a.p, dt = pt.t - d.a.t;
      d.a = { t: pt.t, p: pt.p }; d.b = { t: d.b.t + dt, p: d.b.p + dp }; d.tp += dp;
    } else if (drag.key === "a" || drag.key === "b") d[drag.key] = { t: pt.t, p: pt.p };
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
