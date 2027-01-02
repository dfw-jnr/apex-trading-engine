// Drawing tools for the chart, grouped the way chart platforms do it: lines, Fibonacci, shapes,
// notes, trade planning, alerts, plus magnet, lock, hide, undo and delete.
// Drawings are kept per market in this browser and follow the chart as it moves and zooms.

import { FIB_PRESETS, FIB_TABS, fibApply, fibLevels, fibLook, fibSet, fibTemplate } from "/static/fib.js?v=20261231q";
import { PALETTE, closeSettings, openSettings } from "/static/indset.js?v=20261231q";
import { FREE, FREE_TOOLS, TOOLS } from "/static/tools.js?v=20270103y";
import { stamp } from "/static/tz.js?v=20261230w";

const SVGNS = "http://www.w3.org/2000/svg";
const I = {
  cursor: '<path d="M10 2v6M10 12v6M2 10h6M12 10h6"/>',
  dot: '<circle cx="10" cy="10" r="2.2" fill="currentColor"/>',
  arrowptr: '<path d="M5 3l12 7-5 1.5L9.5 17z"/>',
  eraser: '<path d="M8 17h9M3.5 12.5l7-7.5a1.6 1.6 0 0 1 2.3 0l3 3a1.6 1.6 0 0 1 0 2.3L10 17H7.5z"/><path d="M7 9l5 5"/>',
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
  grip: '<g fill="currentColor" stroke="none"><circle cx="7.5" cy="4.5" r="1.2"/><circle cx="12.5" cy="4.5" r="1.2"/><circle cx="7.5" cy="10" r="1.2"/><circle cx="12.5" cy="10" r="1.2"/><circle cx="7.5" cy="15.5" r="1.2"/><circle cx="12.5" cy="15.5" r="1.2"/></g>',
  pen: '<path d="M4 13.5L13 4.5l2.5 2.5-9 9H4z"/>',
  bookmark: '<path d="M5 3h10v14l-5-4-5 4z"/>',
  bucket: '<path d="M9 3l6.5 6.5-5.5 5a1.5 1.5 0 0 1-2 0L4 10.5a1.5 1.5 0 0 1 0-2z"/><path d="M4 9.8h11"/><path d="M17 12.5c1 1.3 1 2.5 0 2.5s-1-1.2 0-2.5z"/>',
  gear: '<path d="M6.2 3.5h7.6L17.5 10l-3.7 6.5H6.2L2.5 10z"/><circle cx="10" cy="10" r="2.6"/>',
  bell: '<circle cx="9.5" cy="10.5" r="6"/><path d="M9.5 7v3.7l2.3 1.3M3 5l2.5-2M13.5 3L16 5M15.5 14v5M13 16.5h5"/>',
  unlock: '<rect x="4" y="9" width="12" height="8" rx="1.5"/><path d="M7 9V6a3 3 0 0 1 5.8-1"/>',
  more: '<g fill="currentColor" stroke="none"><circle cx="4.5" cy="10" r="1.5"/><circle cx="10" cy="10" r="1.5"/><circle cx="15.5" cy="10" r="1.5"/></g>',
  undo: '<path d="M7 5L3 9l4 4"/><path d="M3 9h9a5 5 0 0 1 0 10h-2"/>',
  zoom: '<circle cx="8.5" cy="8.5" r="5.5"/><path d="M12.5 12.5L17 17M6 8.5h5M8.5 6v5"/>',
  trash: '<path d="M4 6h12M8 6V4h4v2M6 6l1 11h6l1-11"/>',
};
const NAMES = {
  cursor: "Cross", dot: "Dot", arrowptr: "Arrow", eraser: "Eraser", trend: "Trend line", arrow: "Arrow", ray: "Ray", extended: "Extended line", hline: "Horizontal line",
  hray: "Horizontal ray", vline: "Vertical line", channel: "Parallel channel", fib: "Fib retracement",
  rect: "Rectangle", ellipse: "Ellipse", brush: "Brush", text: "Text", arrowup: "Arrow up", arrowdown: "Arrow down",
  long: "Long position", short: "Short position", range: "Price and time", prange: "Price range", drange: "Time range", vwap: "Anchored VWAP", alert: "Price alert",
};
const HOW = {
  eraser: "tap a drawing to delete it",
  trend: "drag between two points; hold Shift to keep it level", arrow: "drag; it points where you let go", ray: "drag; it carries on to the right", extended: "drag; it runs both ways",
  hline: "tap a price", hray: "tap a price; it runs to the right", vline: "tap a time", channel: "drag the first line, then move and tap to set the width",
  fib: "drag from a swing low to high (or high to low)", rect: "drag across a zone", ellipse: "drag across an area",
  brush: "draw freely", text: "tap where the note goes", arrowup: "tap a candle", arrowdown: "tap a candle",
  long: "tap the entry, or drag to the stop or the target", short: "tap the entry, or drag to the stop or the target",
  range: "drag to measure price, % and time", prange: "drag to measure price", drange: "drag to count candles and time",
  vwap: "tap the candle to start from", alert: "tap a price to be told when it is reached",
};
// The left bar, laid out like the big chart platforms: one button per family, its menu split by "#headings".
const GROUPS = [
  ["#Pointer", "cursor", "dot", "arrowptr", "eraser"],
  ["#Lines", "trend", "ray", "info", "extended", "angle", "hline", "hray", "vline", "cross",
    "#Channels", "channel", "regression", "flat", "disjoint", "#Pitchforks", "pitchfork", "schiff", "modschiff", "insidefork"],
  ["#Fibonacci", "fib", "fibext", "fibchannel", "fibtime", "fibfan", "fibtrendtime", "fibcircles", "fibspiral", "fibarcs", "fibwedge", "pitchfan",
    "#Gann", "gannbox", "gannsqfixed", "gannsquare"],
  ["#Patterns", "xabcd", "cypher", "hs", "abcd", "tripattern", "threedrives",
    "#Elliott waves", "eimpulse", "ecorrection", "etriangle", "edouble", "etriple", "#Cycles", "cyclic", "timecycles", "sine"],
  ["#Forecasting", "long", "short", "forecast", "barspattern", "ghostfeed", "sector",
    "#Volume", "vwap", "fixedvp", "anchoredvp", "#Measurers", "range", "prange", "drange"],
  ["#Brushes", "brush", "highlighter", "#Arrows", "marker", "arrow", "arrowup", "arrowdown",
    "#Shapes", "rect", "rotrect", "path", "circle", "ellipse", "polyline", "triangle", "arc", "curve"],
  ["#Text and notes", "text"],
  ["#Icons", "emoji"],
];
const tools = (g) => g.filter((id) => !id.startsWith("#"));
const INK = "var(--text)"; // black on a light chart, white on a dark one
const COLORS = ["#2962ff"]; // what a drawing starts in
const isPos = (d) => d.type === "long" || d.type === "short";
const escapeText = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
// The chart's pointer: a cross, a dot or an arrow, or the eraser (a tap on a drawing deletes it).
const POINTERS = ["cursor", "dot", "arrowptr", "eraser"];
const SELECTING = new Set(["cursor", "eraser"]); // tools that pick drawings instead of drawing one
const TOUCH = matchMedia("(pointer: coarse)").matches; // fingers get bigger handles
// How strong a fill is until the slider is used: a picked colour has to be seen, or every dark one looks the same grey.
const strength = (d, at, op) => d[op] ?? (isPos(d) ? 30 : d[at] ? 45 : 10);
const ONE_POINT = new Set(["hline", "hray", "vline", "text", "arrowup", "arrowdown", "alert", "vwap", "cross", "anchoredvp"]);
for (const [id, t] of Object.entries({ ...TOOLS, ...FREE_TOOLS })) { I[id] = t.icon; NAMES[id] = t.name; HOW[id] = t.how; }

export function initDrawing({ chart, series, wrap, chartEl, bars, symbol, minutes, toast, decimals, onAlert, onSize, timeframes }) {
  const ts = chart.timeScale();
  let tool = "cursor";
  let drawings = [];
  let selected = null;
  let draft = null; // drawing being made
  let drag = null;
  let history = []; // undo stack (JSON snapshots)
  const opts = JSON.parse(localStorage.getItem("apex-draw-opts") || "{}");
  const saveOpts = () => localStorage.setItem("apex-draw-opts", JSON.stringify(opts));
  const groupPick = (opts.groupPick ||= {});
  // What another device or tab saved since (the chart sync, apex/web/sync.js), so a look picked on the phone
  // is how the next one starts here too, and this page's older copy never writes over it.
  const reloadOpts = () => {
    let now; try { now = JSON.parse(localStorage.getItem("apex-draw-opts") || "{}"); } catch { return; }
    for (const k of Object.keys(opts)) delete opts[k];
    Object.assign(opts, now);
    for (const k of Object.keys(groupPick)) delete groupPick[k];
    Object.assign(groupPick, now.groupPick || {});
    opts.groupPick = groupPick;
  };
  addEventListener("storage", (e) => { if (e.key === "apex-draw-opts") reloadOpts(); });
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
      const id = i === 0 ? (tool === "eraser" ? "eraser" : pointerNow()) : tools(g).includes(groupPick[i]) ? groupPick[i] : tools(g)[0];
      const b = id === "emoji" ? btn(id, `data-group="${i}"`).replace(/<svg[^]*<\/svg>/, `<svg viewBox="0 0 20 20"><text x="10" y="15.5" text-anchor="middle" font-size="14" stroke="none" fill="currentColor" class="emoji">${escapeText(opts.emoji || "🙂")}</text></svg>`) : btn(id, `data-group="${i}"`);
      return `<div class="dgrp">${b}${tools(g).length > 1 || id === "emoji" ? `<span class="more" data-more="${i}" title="More tools">›</span>` : ""}</div>`;
    }).join("") + `<div class="dsep"></div>` +
      (opts.favs || []).filter((id) => I[id]).map((id) => `<div class="dgrp fav">${btn(id)}</div>`).join("") +
      btn("range", 'data-ruler="1"') +
      `<button data-act="zoom" title="Zoom in (scroll or pinch to zoom out)" aria-label="Zoom in"><svg viewBox="0 0 20 20">${I.zoom}</svg></button>` +
      btn("alert") +
      `<button data-act="undo" title="Undo (Ctrl+Z)"><svg viewBox="0 0 20 20">${I.undo}</svg></button>` +
      `<div class="dsep"></div>` +
      `<button data-act="magnet" title="Magnet: snap to the candle's open, high, low or close" class="${opts.magnet ? "on" : ""}"><svg viewBox="0 0 20 20">${I.magnet}</svg></button>` +
      `<button data-act="lock" title="Lock all drawings so they can't be moved" class="${opts.lock ? "on" : ""}"><svg viewBox="0 0 20 20">${I.lock}</svg></button>` +
      `<button data-act="hide" title="Hide all drawings" class="${opts.hide ? "on" : ""}"><svg viewBox="0 0 20 20">${I.eye}</svg></button>` +
      `<button data-act="trash" title="Delete the selected drawing, or all drawings on this market"><svg viewBox="0 0 20 20">${I.trash}</svg></button>`;
    const lit = (id) => (POINTERS.includes(id) ? (tool === "eraser" ? id === "eraser" : tool === "cursor" && id === pointerNow()) : id === tool);
    bar.querySelectorAll("[data-tool]").forEach((b) => b.classList.toggle("on", lit(b.dataset.tool)));
  }
  function openFlyout(i, anchor) {
    const r = anchor.getBoundingClientRect(), w = wrap.getBoundingClientRect();
    flyout.classList.toggle("emojis", GROUPS[i].includes("emoji"));
    if (GROUPS[i].includes("emoji")) { openEmojis(i); flyout.style.left = `${r.right - w.left + 6}px`; flyout.style.top = `${Math.max(4, Math.min(r.top - w.top, w.height - 580))}px`; flyout.classList.remove("hidden"); flyout.dataset.g = i; return; }
    flyout.innerHTML = GROUPS[i].map((id) => id.startsWith("#") ? `<small>${id.slice(1)}</small>` : `<button data-pick="${id}" data-group="${i}" class="${id === tool ? "on" : ""}"><svg viewBox="0 0 20 20">${I[id]}</svg><span>${NAMES[id]}</span>${id === "cursor" || id === "alert" ? "" : `<i class="star${(opts.favs || []).includes(id) ? " on" : ""}" data-star="${id}" title="Show on the bar" aria-label="Favourite">★</i>`}</button>`).join("");
    flyout.style.left = `${r.right - w.left + 6}px`;
    flyout.style.top = `${r.top - w.top}px`;
    flyout.classList.remove("hidden");
    flyout.dataset.g = i;
  }
  const flyoutOpen = (i) => !flyout.classList.contains("hidden") && +flyout.dataset.g === i;
  // Tapping the tool that's already on turns it off: back to the normal cursor, like the big chart platforms.
  const toggleTool = (id) => setTool(id === tool ? "cursor" : id);
  bar.addEventListener("click", (e) => {
    const more = e.target.closest("[data-more]");
    if (more) {
      e.stopPropagation();
      if (flyoutOpen(+more.dataset.more)) flyout.classList.add("hidden"); // its button again closes the menu
      else openFlyout(+more.dataset.more, more.parentElement);
      return;
    }
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.act) return act(b.dataset.act);
    if (pressed) { pressed = false; return; } // a long press opened the menu: that's not a tap on the tool
    if (POINTERS.includes(b.dataset.tool)) return pickPointer(b.dataset.tool === "eraser" && tool === "eraser" ? pointerNow() : b.dataset.tool);
    if (b.dataset.tool === "emoji" && tool !== "emoji" && !opts.emoji) { e.stopPropagation(); return openFlyout(+b.dataset.group, b.parentElement); }
    toggleTool(b.dataset.tool);
  });

  // ---------------------------------------------------------------- the emoji picker: every emoji, by kind, with a search
  // the tabs: line icons like the big chart platforms' picker, in the order of the list
  const EMO_TABS = [
    ["recent", '<circle cx="10" cy="10" r="7"/><path d="M10 6v4l2.5 2"/>', "Recently used"],
    ["people", '<circle cx="10" cy="10" r="7"/><path d="M7 12c1.6 1.7 4.4 1.7 6 0"/><circle cx="7.6" cy="8" r=".7" fill="currentColor"/><circle cx="12.4" cy="8" r=".7" fill="currentColor"/>', "Smiles & people"],
    ["nature", '<path d="M6 17c0-3 1-5 3-6l-3-3 2-4 2 3 3-3 1 4c2 1 3 3 2 6-1 2-3 3-5 3H6z"/><circle cx="12" cy="10" r=".6" fill="currentColor"/>', "Animals & nature"],
    ["food", '<path d="M3 11h14M4 11a6 6 0 0 1 12 0M4 14h12l-1 3H5zM13 3l-1 4"/>', "Food & drink"],
    ["activity", '<circle cx="10" cy="10" r="7"/><path d="M3 10h14M10 3c-3 3-3 11 0 14M10 3c3 3 3 11 0 14"/>', "Activities"],
    ["travel", '<path d="M11 14l-3 3-1-4-4-1 3-3c1-3 5-6 10-6 0 5-3 9-6 10zM13 7.5a.5.5 0 1 1-1 0 .5.5 0 0 1 1 0"/>', "Travel & places"],
    ["objects", '<path d="M7.5 14h5M8 17h4M10 3a5 5 0 0 0-3 9v2h6v-2a5 5 0 0 0-3-9z"/>', "Objects"],
    ["symbols", '<path d="M10 17S3 12.5 3 7.5A3.5 3.5 0 0 1 10 6a3.5 3.5 0 0 1 7 1.5C17 12.5 10 17 10 17z"/>', "Symbols"],
    ["flags", '<path d="M5 18V3M5 4h10l-2 3.5L15 11H5"/>', "Flags"],
  ];
  let emojiList = null; // loaded the first time the picker opens: [[kind, [[emoji, name], …]], …]
  async function openEmojis(i) {
    flyout.innerHTML = `<div class="emo-tabs">${EMO_TABS.map(([k, svg, name], n) => `<button data-emo-tab="${k}" title="${name}" aria-label="${name}" class="${n ? "" : "on"}"><svg viewBox="0 0 20 20">${svg}</svg></button>`).join("")}</div><div class="emo-head"><input type="search" placeholder="Search" aria-label="Search emoji" data-emo-find></div><div class="emo-grid" data-emo-grid><p class="emo-wait">Loading…</p></div>`;
    flyout.dataset.g = i;
    if (!emojiList) { try { emojiList = await (await fetch("/static/emoji.json?v=20270103w")).json(); } catch { flyout.querySelector("[data-emo-grid]").innerHTML = `<p class="emo-wait">Couldn't load the emoji. Try again.</p>`; return; } }
    paintEmojis("");
    // the tab of the section at the top stays lit as the grid scrolls
    const grid = flyout.querySelector("[data-emo-grid]");
    grid?.addEventListener("scroll", () => {
      let at = null;
      for (const sec of grid.querySelectorAll("[data-emo-sec]")) { if (sec.offsetTop - grid.offsetTop <= grid.scrollTop + 8) at = sec.dataset.emoSec; else break; }
      flyout.querySelectorAll("[data-emo-tab]").forEach((b) => b.classList.toggle("on", b.dataset.emoTab === (at || "recent")));
    }, { passive: true });
    if (matchMedia("(pointer: fine)").matches) flyout.querySelector("[data-emo-find]")?.focus();
  }
  function paintEmojis(q) {
    const grid = flyout.querySelector("[data-emo-grid]"); if (!grid || !emojiList) return;
    reloadOpts();
    const cell = ([e, name]) => `<button data-emo="${escapeText(e)}" title="${escapeText(name)}" class="emoji">${e}</button>`;
    const names = new Map(emojiList.flatMap(([, l]) => l));
    if (q) {
      const words = q.toLowerCase().split(/\s+/).filter(Boolean), hits = emojiList.flatMap(([, l]) => l).filter(([, n]) => words.every((w) => n.includes(w))).slice(0, 240);
      grid.innerHTML = hits.length ? `<small>Results</small><div class="emo-cells">${hits.map(cell).join("")}</div>` : `<p class="emo-wait">No emoji for “${escapeText(q)}”</p>`;
      return;
    }
    const recent = (opts.recentEmoji || []).map((e) => [e, names.get(e) || ""]);
    grid.innerHTML = [["recent", recent], ...emojiList].filter(([, l]) => l.length).map(([k, l]) => `<small data-emo-sec="${k}">${(EMO_TABS.find((t) => t[0] === k)?.[2] || k).toUpperCase()}</small><div class="emo-cells">${l.map(cell).join("")}</div>`).join("");
  }
  flyout.addEventListener("input", (e) => { if (e.target.matches("[data-emo-find]")) paintEmojis(e.target.value.trim()); });
  flyout.addEventListener("click", (e) => {
    const tab = e.target.closest("[data-emo-tab]");
    if (tab) {
      e.stopPropagation();
      const find = flyout.querySelector("[data-emo-find]"); if (find?.value) { find.value = ""; paintEmojis(""); }
      const sec = flyout.querySelector(`[data-emo-sec="${tab.dataset.emoTab}"]`), grid = flyout.querySelector("[data-emo-grid]");
      if (sec && grid) grid.scrollTo({ top: sec.offsetTop - grid.offsetTop, behavior: "smooth" });
      return;
    }
    const em = e.target.closest("[data-emo]");
    if (!em) return;
    e.stopPropagation();
    reloadOpts();
    opts.emoji = em.dataset.emo;
    opts.recentEmoji = [em.dataset.emo, ...(opts.recentEmoji || []).filter((x) => x !== em.dataset.emo)].slice(0, 32);
    saveOpts();
    flyout.classList.add("hidden");
    renderBar();
    setTool("emoji");
  }, true);
  // A long press on a group also opens its fly-out (phones have no hover).
  let pressTimer, pressed = false;
  bar.addEventListener("pointerdown", (e) => {
    pressed = false;
    const g = e.target.closest("[data-group]");
    if (!g || tools(GROUPS[+g.dataset.group]).length < 2) return;
    pressTimer = setTimeout(() => { pressed = true; openFlyout(+g.dataset.group, g.parentElement); }, 450);
  });
  bar.addEventListener("pointerup", () => clearTimeout(pressTimer));
  flyout.addEventListener("click", (e) => {
    const star = e.target.closest("[data-star]");
    if (star) { // a favourite: shown on the bar itself
      e.stopPropagation();
      reloadOpts();
      const f = new Set(opts.favs || []), id = star.dataset.star;
      if (f.has(id)) f.delete(id); else f.add(id);
      opts.favs = [...f]; saveOpts(); renderBar();
      star.classList.toggle("on", f.has(id));
      return;
    }
    const b = e.target.closest("[data-pick]");
    if (!b) return;
    flyout.classList.add("hidden");
    if (POINTERS.includes(b.dataset.pick)) return pickPointer(b.dataset.pick);
    groupPick[+b.dataset.group] = b.dataset.pick;
    opts.groupPick = groupPick; saveOpts();
    toggleTool(b.dataset.pick);
  });
  document.addEventListener("click", (e) => { if (!flyout.contains(e.target)) flyout.classList.add("hidden"); });

  function act(a) {
    if (a === "magnet" || a === "lock" || a === "hide") {
      opts[a] = !opts[a]; saveOpts(); renderBar(); render();
      toast({ magnet: opts.magnet ? "Magnet on: points snap to candle prices" : "Magnet off", lock: opts.lock ? "Drawings locked" : "Drawings unlocked", hide: opts.hide ? "Drawings hidden" : "Drawings shown" }[a]);
    } else if (a === "undo") undo();
    else if (a === "zoom") {
      const v = ts.getVisibleLogicalRange();
      if (v) ts.setVisibleLogicalRange({ from: v.from + (v.to - v.from) * 0.35, to: v.to });
    }
    else if (a === "trash") {
      if (selected) { remember(); drawings = drawings.filter((d) => d !== selected); selected = null; save(); render(); }
      else if (drawings.length && confirm("Delete all your drawings on this market?")) { remember(); drawings = []; save(); render(); }
    }
  }
  function undo() {
    if (!history.length) { toast("Nothing to undo"); return; }
    drawings = JSON.parse(history.pop()); selected = null; save(); render();
  }
  const pointerNow = () => (POINTERS.includes(opts.pointer) && opts.pointer !== "eraser" ? opts.pointer : "cursor");
  function pickPointer(id) {
    if (id !== "eraser") { reloadOpts(); opts.pointer = id; saveOpts(); }
    setTool(id === "eraser" ? "eraser" : "cursor");
  }
  // The cross, the dot or the arrow over the chart: the crosshair lines show only with the cross.
  function applyPointer() {
    const p = tool === "eraser" ? "eraser" : pointerNow();
    wrap.dataset.pointer = p;
    const show = p === "cursor";
    chart.applyOptions({ crosshair: { vertLine: { visible: show }, horzLine: { visible: show } } });
  }
  function setTool(id) {
    tool = id;
    draft = null;
    flyout.classList.add("hidden");
    renderBar();
    capture.style.pointerEvents = SELECTING.has(tool) ? "none" : "auto";
    capture.style.cursor = SELECTING.has(tool) ? "" : "crosshair";
    applyPointer();
    if (tool !== "cursor" && HOW[tool]) toast(`${NAMES[tool]}: ${HOW[tool]}`);
    render();
  }

  // ---------------------------------------------------------------- floating bar for the selected drawing
  // Laid out like the bars on the big chart platforms: grip, saved looks, colours, line, settings, alert,
  // lock, delete and more. The grip moves it; a double tap on the grip puts it back.
  const styleBar = document.createElement("div");
  styleBar.className = "draw-style hidden";
  const pop = document.createElement("div");
  pop.className = "draw-pop hidden";
  wrap.append(styleBar, pop);
  const isRange = (d) => /range$/.test(d.type);
  const filled = (d) => ["rect", "ellipse", "channel"].includes(d.type) || !!TOOLS[d.type]?.fill;
  const lined = (d) => !isPos(d) && !isRange(d) && !["text", "arrowup", "arrowdown"].includes(d.type);
  const canLabel = (d) => (lined(d) && !FREE.has(d.type) && !["fib", "vwap"].includes(d.type));
  // The colours a drawing can have: what it is called, where it is kept, and what it is before you pick one.
  const PAINT = {
    text: ["Text colour", "tc", null, () => "var(--text)"],
    win: ["Target colour", "win", "wo", () => "var(--reward-ink)"],
    loss: ["Stop colour", "loss", "lo", () => "var(--risk-ink)"],
    line: ["Colour", "color", null, () => COLORS[0]],
    fib: ["One colour for every level", "one", null, () => "linear-gradient(90deg, #f23645, #ff9800, #089981, #2962ff)"],
    fill: ["Fill colour", "fill", "fo", (d) => d.color || COLORS[0]],
  };
  const paints = (d) => (isPos(d) ? ["text", "win", "loss"] : isRange(d) ? [] : d.type === "fib" ? ["fib"] : filled(d) ? ["line", "fill"] : ["line"]);
  const icon = (id) => `<svg viewBox="0 0 20 20">${I[id]}</svg>`;
  function renderStyleBar() {
    if (pop.d && pop.d !== selected) closePop();
    if (!selected || opts.hide) { styleBar.classList.add("hidden"); return; }
    const d = selected, b = (k, id, title, on = false) => `<button data-do="${k}" class="${on ? "on" : ""}" title="${title}" aria-label="${title}">${icon(id)}</button>`;
    const html = `<span class="grip" title="Drag to move this bar; double-click to put it back">${icon("grip")}</span>`
      + b("looks", "bookmark", "Saved looks") + "<hr>"
      + paints(d).map((k) => {
        const [title, at, , base] = PAINT[k];
        return `<button data-do="paint" data-paint="${k}" class="paint" title="${title}" aria-label="${title}">${icon(k === "text" || d.type === "text" ? "text" : k === "line" || k === "fib" ? "pen" : "bucket")}<i class="${k === "fill" ? "thin" : ""}" style="--s:${d[at] || base(d)}"></i></button>`;
      }).join("")
      + (canLabel(d) ? b("label", "text", "Text on the drawing") : "")
      + (lined(d) ? `<button data-do="wide" class="pick" title="Thickness" aria-label="Thickness"><i style="border-top-width:${d.w || 2}px"></i><span>${d.w || 2}px</span></button><button data-do="line" class="pick" title="Line style" aria-label="Line style"><i style="border-top-style:${{ dot: "dotted", dash: "dashed", true: "dashed" }[d.dash] || "solid"}"></i></button>` : "")
      + "<hr>"
      + b("set", "gear", "Settings") + b("bell", "bell", "Add an alert") + b("lock", d.lock ? "lock" : "unlock", d.lock ? "Unlock" : "Lock in place", d.lock) + b("del", "trash", "Delete") + b("more", "more", "More");
    if (html !== styleBar.shown) { styleBar.innerHTML = html; styleBar.shown = html; } // not under a finger four times a second
    styleBar.classList.remove("hidden");
    placeBar();
  }
  function placeBar() {
    const at = opts.barAt;
    const x = at && Math.max(4, Math.min(at[0], wrap.clientWidth - styleBar.offsetWidth - 4)), y = at && Math.max(4, Math.min(at[1], wrap.clientHeight - styleBar.offsetHeight - 4));
    Object.assign(styleBar.style, at ? { left: `${x}px`, top: `${y}px`, transform: "none" } : { left: "", top: "", transform: "" });
  }
  let grip = null, grip0 = 0;
  styleBar.addEventListener("pointerdown", (e) => {
    if (!e.target.closest(".grip")) return;
    e.preventDefault(); closePop();
    if (e.timeStamp - (grip0 || -1e4) < 350) { grip0 = 0; setTimeout(() => { delete opts.barAt; saveOpts(); placeBar(); }, 250); return; } // a double tap, moved once the finger is up
    grip0 = e.timeStamp;
    const r = styleBar.getBoundingClientRect(), w = wrap.getBoundingClientRect();
    grip = { x: e.clientX - r.left + w.left, y: e.clientY - r.top + w.top };
    styleBar.setPointerCapture(e.pointerId);
  });
  styleBar.addEventListener("pointermove", (e) => { if (grip) { opts.barAt = [e.clientX - grip.x, e.clientY - grip.y]; placeBar(); } });
  for (const k of ["pointerup", "pointercancel"]) styleBar.addEventListener(k, () => { if (grip) { grip = null; saveOpts(); } });

  // The Fibonacci tool has a full settings window. Everything done in it is one step for undo.
  let fibOpen = null;
  function openFib(d) {
    closePop(); closeSettings();
    const all = timeframes().map(([m]) => m), first = JSON.stringify(d), looks = ((opts.looks ||= {}).fib ||= []);
    let was = fibSet(d, decimals(d.a.p), all);
    remember();
    openSettings({
      title: NAMES.fib, tabs: FIB_TABS, set: was, timeframes: timeframes(), presets: [...FIB_PRESETS, ...looks.map(fibTemplate)],
      change: (set) => { fibApply(d, set, was, all); was = JSON.parse(JSON.stringify(set)); save(); render(); },
      keep: (name) => { looks.push({ name, ...lookOf(d) }); if (looks.length > 8) looks.shift(); saveOpts(); toast("Template saved"); return fibTemplate(looks.at(-1)); },
      done: (kept) => {
        fibOpen = null;
        if (!drawings.includes(d)) return;
        if (kept && JSON.stringify(d) !== first) { (opts.def ||= {}).fib = lookOf(d); saveOpts(); return; } // the next one starts like this
        for (const k of Object.keys(d)) delete d[k];
        Object.assign(d, JSON.parse(first)); history.pop(); save(); render();
      },
    });
    fibOpen = d;
  }

  // One change to a drawing: can be undone, and is saved.
  const change = (fn) => { remember(); fn(); save(); render(); };
  const clone = (d, dt = 6 * step()) => {
    const n = JSON.parse(JSON.stringify(d));
    n.id = Math.random().toString(36).slice(2, 8); delete n.lock;
    for (const q of [n.a, n.b, ...(n.points || []), ...(n.pts || [])]) if (q) q.t += dt;
    return n;
  };
  const drop = (d) => change(() => { drawings = drawings.filter((x) => x !== d); selected = null; });

  // What makes up a drawing's look, for saved looks and for "use for new ones".
  const LOOK = ["color", "w", "dash", "fill", "fo", "win", "wo", "loss", "lo", "tc", "size", "pin", "lv", "fs", "one"];
  const lookOf = (d) => Object.fromEntries(LOOK.filter((k) => d[k] != null).map((k) => [k, d[k]]));
  const wear = (d, look) => { for (const k of LOOK) delete d[k]; Object.assign(d, JSON.parse(JSON.stringify(look))); };
  const kind = (d) => (isPos(d) ? "position" : d.type);
  // Like TradingView: the next drawing of a kind starts with the look last picked for that kind (thickness,
  // line style, colours, strength, text size). Kept in apex-draw-opts, which follows the account to the phone.
  const keepLook = (d) => { reloadOpts(); (opts.def ||= {})[kind(d)] = lookOf(d); saveOpts(); };
  const row = (k, name, on, extra = "") => `<button class="row${on ? " on" : ""}" data-pop="${k}" ${extra}><span>${name}</span></button>`;
  const chips = (list) => `<div class="chips">${list.map(([k, name, on]) => `<button data-pop="${k}" class="${on ? "on" : ""}">${name}</button>`).join("")}</div>`;
  const field = (k, name, v) => `<label class="fld"><span>${name}</span><input data-price="${k}" type="text" inputmode="decimal" value="${(+v).toFixed(decimals(v))}"></label>`;
  // The prices of a drawing that can have an alert.
  const spots = (d) => {
    if (isPos(d)) return [["Entry", d.a.p], ["Target", d.tp], ["Stop", d.b.p]];
    if (d.type === "vwap") return [["VWAP now", vwap(d).at(-1)?.[1]]].filter(([, p]) => p);
    if (d.type === "fib") return fibLevels(d).filter((l) => l.price > 0).map((l) => [`${l.f}`, l.price]);
    if (FREE.has(d.type) || d.type === "drange" || d.type === "vline") return [];
    if (TOOLS[d.type]?.n === 1) return [["This price", d.pts[0].p]];
    if (!d.b || ["hline", "hray", "text", "arrowup", "arrowdown"].includes(d.type)) return [["This price", d.a.p]];
    if (["trend", "ray", "extended", "channel"].includes(d.type) && d.b.t !== d.a.t) {
      const now = bars().at(-1)?.time, slope = (d.b.p - d.a.p) / (d.b.t - d.a.t), lo = Math.min(d.a.t, d.b.t), hi = Math.max(d.a.t, d.b.t);
      const reaches = d.type === "extended" || (d.type === "ray" ? (now - d.a.t) * (d.b.t - d.a.t) >= 0 : now >= lo && now <= hi);
      if (now && reaches) return [["Where the line is now", d.a.p + slope * (now - d.a.t)]];
    }
    return [["Top", Math.max(d.a.p, d.b.p)], ["Bottom", Math.min(d.a.p, d.b.p)]];
  };
  const PANELS = {
    paint(d, k) {
      const [title, at, op] = PAINT[k], now = d[at];
      return `<small>${title}</small><div class="autos"><button data-hue="" class="auto${now ? "" : " on"}">${k === "fib" ? "Each its own" : "Automatic"}</button>${k === "line" || k === "fib" ? `<button data-hue="${INK}" class="auto${now === INK ? " on" : ""}">Black / white</button>` : ""}</div><div class="pal">${PALETTE.map((c) => `<button data-hue="${c}" style="background:${c}" class="${now === c ? "on" : ""}" aria-label="${c}"></button>`).join("")}</div>`
        + (op ? `<label class="slide"><span>Strength</span><input type="range" min="0" max="100" step="5" value="${strength(d, at, op)}" data-op="${op}"><b>${strength(d, at, op)}%</b></label>` : "");
    },
    wide: (d) => `<small>Thickness</small>${[1, 2, 3, 4].map((n) => row(`w:${n}`, `<i class="ln" style="border-top-width:${n}px"></i>${n}px`, (d.w || 2) === n)).join("")}`,
    line: (d) => `<small>Line style</small>${[["", "Solid", "solid"], ["dash", "Dashed", "dashed"], ["dot", "Dotted", "dotted"]].map(([k, name, css]) => row(`dash:${k}`, `<i class="ln" style="border-top-style:${css}"></i>${name}`, (d.dash === true ? "dash" : d.dash || "") === k)).join("")}`,
    looks(d) {
      const mine = opts.looks?.[kind(d)] || [];
      return `<small>Saved looks</small>${mine.map((l, i) => `<div class="look">${row(`wear:${i}`, `<i style="background:${l.win || l.color || COLORS[0]}"></i>${escapeText(l.name)}`)}<button data-pop="forget:${i}" title="Remove this look" aria-label="Remove this look">×</button></div>`).join("") || `<p>Style a drawing, then save it here to use it again.</p>`}
        <hr>${row("keep", "Save this look")}${row("default", "Use for every new one")}${row("plain", "Back to the normal look")}`;
    },
    set(d) {
      let out = "";
      if (isPos(d)) {
        const rr = Math.abs(d.tp - d.a.p) / Math.abs(d.a.p - d.b.p);
        out = `<small>${d.type === "long" ? "Long" : "Short"} position</small>${field("tp", "Target", d.tp)}${field("a", "Entry", d.a.p)}${field("sl", "Stop", d.b.p)}
          ${chips([1, 2, 3, 4].map((n) => [`rr:${n}`, `${n}R`, Math.abs(rr - n) < 0.01]))}${row("pin", "Always show the figures", d.pin, 'role="switch"')}${row("flip", d.type === "long" ? "Turn into a short" : "Turn into a long")}`;
      } else if (d.type === "text") {
        out = `<small>Note</small><label class="fld"><input data-note type="text" maxlength="120" value="${escapeText(d.text)}"></label>${chips([[12, "Small"], [14, "Medium"], [19, "Large"]].map(([n, name]) => [`size:${n}`, name, (d.size || 14) === n]))}`;
      } else if (d.type === "fixedvp" || d.type === "anchoredvp") {
        const sw = (key, list, now) => `<div class="chips">${list.map(([c, name]) => `<button data-pop="${key}:${c}" class="${now === c ? "on" : ""}" title="${name}"><i class="swatch" style="background:${c}"></i></button>`).join("")}</div>`;
        out = `<small>Rows</small>${chips([12, 24, 48, 96].map((n) => [`vpn:${n}`, `${n}`, (d.rows || 24) === n]))}
          <small>Value area</small>${chips([60, 70, 80, 90].map((n) => [`va:${n}`, `${n}%`, (d.va || 70) === n]))}
          <small>Up volume</small>${sw("upc", [["#22a8c4", "Teal"], ["#089981", "Green"], ["#2962ff", "Blue"], ["#9598a1", "Grey"]], d.upc || "#22a8c4")}
          <small>Down volume</small>${sw("dnc", [["#ec5b93", "Pink"], ["#f23645", "Red"], ["#ff9800", "Orange"], ["#5d606b", "Dark grey"]], d.dnc || "#ec5b93")}
          ${row("nopoc", "Show the most traded price (POC)", !d.nopoc, 'role="switch"')}`;
      } else if (TOOLS[d.type]) {
        out = `<small>${NAMES[d.type]}</small>${d.pts.slice(0, 6).map((q, i) => field(`p${i}`, d.pts.length > 1 ? `Point ${i + 1} price` : "Price", q.p)).join("")}`;
      } else if (!FREE.has(d.type) && d.type !== "vline" && d.type !== "drange" && d.type !== "vwap") {
        out = `<small>${NAMES[d.type]}</small>${field("a", d.b && !ONE_POINT.has(d.type) ? "First price" : "Price", d.a.p)}${d.b && !ONE_POINT.has(d.type) ? field("b", "Second price", d.b.p) : ""}`;
      } else out = `<small>${NAMES[d.type]}</small>`;
      return `${out}<hr>${row("tf", "Only show on this timeframe", d.tf, 'role="switch"')}`;
    },
    bell(d) {
      const list = spots(d);
      return `<small>Alert me when price reaches</small>${list.map(([name, p]) => row(`ring:${p}`, `${name}<em>${fmtP(p)}</em>`)).join("") || "<p>This drawing has no price to watch.</p>"}`;
    },
    more(d) {
      const same = drawings.filter((x) => x.type === d.type).length;
      return `${row("copy", `Copy${matchMedia("(pointer: fine)").matches ? "<em>Ctrl + drag</em>" : ""}`)}${row("front", "Bring to front")}${row("back", "Send to back")}<hr>${row("same", `Delete every ${NAMES[d.type].toLowerCase()} (${same})`)}`;
    },
  };
  function closePop() { pop.classList.add("hidden"); pop.d = null; styleBar.querySelectorAll(".open").forEach((x) => x.classList.remove("open")); }
  function fillPop() { pop.innerHTML = PANELS[pop.k](pop.d, pop.arg); }
  function openPop(k, btnEl, arg) {
    const same = pop.d && pop.k === k && pop.arg === arg;
    closePop();
    if (same) return; // a second tap closes it
    Object.assign(pop, { k, arg, d: selected });
    fillPop();
    pop.classList.remove("hidden");
    btnEl.classList.add("open");
    const w = wrap.getBoundingClientRect(), r = btnEl.getBoundingClientRect(), s = styleBar.getBoundingClientRect();
    const below = s.bottom - w.top + 6, h = pop.offsetHeight;
    pop.style.left = `${Math.max(6, Math.min(r.left - w.left - 6, w.width - pop.offsetWidth - 6))}px`;
    pop.style.top = `${Math.max(6, below + h < w.height - 6 ? below : s.top - w.top - h - 6)}px`;
  }
  styleBar.addEventListener("click", (e) => {
    const b = e.target.closest("button"), d = selected;
    if (!b || !d) return;
    const k = b.dataset.do;
    if (k === "set" && d.type === "fib") openFib(d);
    else if (k === "del") drop(d);
    else if (k === "lock") { closePop(); change(() => { if (d.lock) delete d.lock; else d.lock = true; }); toast(d.lock ? "Locked in place" : "Unlocked"); }
    else if (k === "label") {
      closePop();
      const r = svg.querySelector(".dg.sel .hit, .dg.sel .hit-fill")?.getBoundingClientRect(), o = chartEl.getBoundingClientRect();
      const x = r ? Math.max(0, r.left - o.left) / 2 + Math.min(o.width, r.right - o.left) / 2 : 80, y = r ? Math.max(o.top, r.top) / 2 + Math.min(o.bottom, r.bottom) / 2 - o.top : 80;
      writeNote(x - 60, y, d.label || "", d.color, (t) => change(() => { if (t) d.label = t; else delete d.label; }), true);
    } else openPop(k, b, b.dataset.paint);
  });
  pop.addEventListener("click", (e) => {
    const b = e.target.closest("button"), d = pop.d;
    if (!b || !d) return;
    if (b.dataset.hue != null) {
      const at = PAINT[pop.arg][1];
      change(() => { if (b.dataset.hue) d[at] = b.dataset.hue; else { delete d[at]; delete d[PAINT[pop.arg][2]]; } });
      keepLook(d);
      return fillPop();
    }
    const [k, v] = (b.dataset.pop || "").split(":");
    if (!k) return;
    const looks = ((opts.looks ||= {})[kind(d)] ||= []);
    if (k === "w") change(() => { d.w = +v; });
    else if (k === "dash") change(() => { if (v) d.dash = v; else delete d.dash; });
    else if (k === "size") change(() => { d.size = +v; });
    else if (k === "vpn") change(() => { d.rows = +v; });
    else if (k === "va") change(() => { d.va = +v; });
    else if (k === "upc") change(() => { d.upc = v; });
    else if (k === "dnc") change(() => { d.dnc = v; });
    else if (k === "nopoc") change(() => { if (d.nopoc) delete d.nopoc; else d.nopoc = true; });
    else if (k === "rr") change(() => { d.tp = d.a.p + (d.a.p - d.b.p) * +v; });
    else if (k === "pin") change(() => { d.pin = !d.pin; });
    else if (k === "tf") change(() => { if (d.tf) delete d.tf; else d.tf = minutes(); });
    else if (k === "flip") change(() => { d.type = d.type === "long" ? "short" : "long"; d.b.p = 2 * d.a.p - d.b.p; d.tp = 2 * d.a.p - d.tp; });
    else if (k === "keep") { looks.push({ name: `Look ${looks.length + 1}`, ...lookOf(d) }); if (looks.length > 8) looks.shift(); saveOpts(); toast("Look saved"); }
    else if (k === "forget") { looks.splice(+v, 1); saveOpts(); }
    else if (k === "wear") change(() => { const { name, ...look } = looks[+v]; wear(d, look); });
    if (["w", "dash", "size", "pin", "wear"].includes(k)) keepLook(d);
    else if (k === "default") { (opts.def ||= {})[kind(d)] = lookOf(d); saveOpts(); toast("New ones will look like this"); }
    else if (k === "plain") { if (opts.def) delete opts.def[kind(d)]; delete opts.color; saveOpts(); change(() => wear(d, {})); }
    else if (k === "ring") { onAlert?.(+v); return closePop(); }
    else if (k === "copy") { closePop(); return change(() => { selected = clone(d); drawings.push(selected); }); }
    else if (k === "front" || k === "back") { closePop(); return change(() => { drawings = drawings.filter((x) => x !== d); if (k === "front") drawings.push(d); else drawings.unshift(d); }); }
    else if (k === "same") { closePop(); return change(() => { drawings = drawings.filter((x) => x.type !== d.type); selected = null; }); }
    fillPop();
  });
  // Typed prices and notes, and the strength slider.
  pop.addEventListener("change", (e) => {
    const t = e.target, d = pop.d;
    if (!d) return;
    if (t.dataset.op) { save(); keepLook(d); return; }
    if ("note" in t.dataset) { const s = t.value.trim(); if (s) change(() => { d.text = s; }); return; }
    const k = t.dataset.price, p = parseFloat(t.value.replace(/[^\d.-]/g, ""));
    if (!k) return;
    if (!(p > 0)) return fillPop();
    if (isPos(d)) {
      const dir = d.type === "long" ? 1 : -1, at = { tp: d.tp, a: d.a.p, sl: d.b.p, [k]: p };
      if (!((at.tp - at.a) * dir > 0 && (at.a - at.sl) * dir > 0)) { toast(dir > 0 ? "A long needs its target above the entry and its stop below" : "A short needs its target below the entry and its stop above"); return fillPop(); }
      change(() => { d.tp = at.tp; d.a.p = at.a; d.b.p = at.sl; });
    } else if (/^p\d+$/.test(k) && d.pts) change(() => { d.pts[+k.slice(1)].p = p; });
    else change(() => { d[k].p = p; });
    fillPop();
  });
  pop.addEventListener("keydown", (e) => { if (e.key === "Enter") e.target.blur(); });
  pop.addEventListener("pointerdown", (e) => { if (e.target.dataset.op) remember(); });
  pop.addEventListener("input", (e) => {
    if (!e.target.dataset.op) return;
    pop.d[e.target.dataset.op] = +e.target.value; e.target.nextElementSibling.textContent = `${e.target.value}%`;
    render();
  });
  document.addEventListener("pointerdown", (e) => { if (pop.d && !pop.contains(e.target) && !styleBar.contains(e.target)) closePop(); });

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
  let pillFont = null; // read once per drawing pass: getComputedStyle on every tag made each pass slow
  // The chart's font, read once: reading styles in the middle of drawing makes the browser redo its styles.
  let fam = null;
  const family = () => (fam ??= getComputedStyle(chartEl).fontFamily);
  const pill = (x, y, lines, cls, parent, W, H, color, ink) => {
    pen.font = pillFont ??= `600 11px ${family()}`;
    const w = Math.max(...lines.map((t) => pen.measureText(t).width)) + 16, h = 6 + 14 * lines.length;
    x = Math.max(w / 2 + 4, Math.min(W - w / 2 - 4, x)); y = Math.max(h / 2 + 2, Math.min(H - h / 2 - 2, y));
    const p = el("g", { class: `pill ${cls}` }, parent);
    el("rect", { x: x - w / 2, y: y - h / 2, width: w, height: h, rx: 5, style: color && color !== INK ? `fill:${color}` : null }, p);
    if (color && color !== INK) p.classList.add("tinted");
    lines.forEach((t, i) => { el("text", { x, y: y - h / 2 + 14 + i * 14, "text-anchor": "middle", style: ink ? `fill:${ink}` : null }, p).textContent = t; });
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
  // A box's eight handles, as on the big chart platforms: round corners that resize both ways, and square
  // handles halfway along each side that move only that side.
  const boxHandles = (handles, x1, y1, x2, y2) => handles.push(["a", x1, y1], ["b", x2, y2], ["ca", x1, y2], ["cb", x2, y1],
    ["ta", x1, (y1 + y2) / 2, "sq"], ["tb", x2, (y1 + y2) / 2, "sq"], ["pa", (x1 + x2) / 2, y1, "sq"], ["pb", (x1 + x2) / 2, y2, "sq"]);
  const BOX_KEYS = new Set(["ca", "cb", "ta", "tb", "pa", "pb"]);
  // The tools of apex/web/tools.js: their points, and the helpers they draw with.
  function renderTool(d, g, W, H, c, handles, fill, line, P) {
    const spec = TOOLS[d.type];
    d.a = { ...d.pts[0] }; d.b = { ...d.pts.at(-1) }; // for what every drawing has: alerts, prices, labels
    const pts = d.pts.map(P);
    if (pts.some(([x, y]) => x == null || y == null)) return;
    if (spec.box) boxHandles(handles, ...pts[0], ...pts[1]); else pts.forEach(([x, y], i) => handles.push([`p${i}`, x, y]));
    const k = {
      d, g, W, H, c, pts, at: d.pts, bars: bars(), step: step(), x: timeToX, y: yOf, stamp, price: fmtP, size: fmtSize,
      span: (sec) => { const m = Math.abs(sec) / 60; return m >= 1440 ? `${(m / 1440).toFixed(1)}d` : m >= 60 ? `${Math.floor(m / 60)}h ${Math.round(m % 60)}m` : `${Math.round(m)}m`; },
      el: (name, attrs) => el(name, attrs, g),
      line, fill,
      lvl: (x1, y1, x2, y2, color) => { el("line", { x1, y1, x2, y2, class: "hit" }, g); el("line", { x1, y1, x2, y2, class: "stroke", style: `stroke:${color}` }, g); },
      hitFill: (name, attrs) => el(name, { ...attrs, class: "invisible hit-fill" }, g),
      path: (dp) => { el("path", { d: dp, class: "hit" }, g); el("path", { d: dp, class: "stroke" }, g); },
      head: (x1, y1, x2, y2) => {
        const q = Math.atan2(y2 - y1, x2 - x1), s = 9 + 2 * (d.w || 2), at = (o, n = s) => `${x2 - n * Math.cos(q + o)},${y2 - n * Math.sin(q + o)}`;
        el("path", { d: `M${x2},${y2}L${at(0.42)}L${at(0, s * 0.78)}L${at(-0.42)}Z`, class: "arrowfill hit-fill" }, g);
      },
      label: (x, y, text, anchor = "start", color = c) => label(x, y, text, "note", anchor, g, color),
      stretch: (x1, y1, x2, y2, both) => stretch(x1, y1, x2, y2, both, W, H),
      pill: (x, y, lines, cls = "") => pill(x, y, lines, cls, g, W, H, c),
      guide: () => { const dp = `M${pts.map(([x, y]) => `${x},${y}`).join("L")}`; el("path", { d: dp, class: "hit" }, g); el("path", { d: dp, class: "stroke mid" }, g); },
      // a point's handle somewhere other than where the point is (a volume profile's corners)
      handleAt: (i, x, y) => { const h = handles.find((q) => q[0] === `p${i}`); if (h) { h[1] = x; h[2] = y; } },
      // a small price tag on the price scale's edge
      tag: (y, text, color) => pill(W, y, [text], "", g, W, H, color),
    };
    if (pts.length < (spec.n || 2)) return k.guide(); // still being placed
    spec.draw(k);
    if (k.resize) handles.push(["sz", ...k.resize, "sq"]);
  }
  function renderOne(d, isSel) {
    const g = el("g", { class: `dg ${isSel ? "sel" : ""}`, style: `--c:${d.color || COLORS[0]};--w:${d.w || 2}px;${d.dash ? `--dash:${d.dash === "dot" ? "1 5" : "6 4"}` : ""}` });
    // fills take their own colour and strength once picked
    const tint = (color, op, base) => (color || op != null ? `;fill:color-mix(in srgb, ${color || base} ${op ?? 30}%, transparent)` : "");
    const fill = (name, attrs, paint = (d.fill || d.fo != null ? tint(d.fill, strength(d, "fill", "fo"), d.color || COLORS[0]) : "")) => el(name, { ...attrs, style: `--c:${d.color || COLORS[0]}${paint}` }, back);
    g.dataset.idx = drawings.indexOf(d);
    const W = ts.width(), H = +svg.getAttribute("height");
    const P = (pt) => [timeToX(pt.t), yOf(pt.p)];
    const handles = [];
    const line = (x1, y1, x2, y2, cls = "stroke") => { el("line", { x1, y1, x2, y2, class: "hit" }, g); el("line", { x1, y1, x2, y2, class: cls }, g); };
    const two = () => { const [x1, y1] = P(d.a), [x2, y2] = P(d.b); return [x1, y1, x2, y2].some((v) => v == null) ? null : [x1, y1, x2, y2]; };
    const c = d.color || COLORS[0];
    if (TOOLS[d.type]) renderTool(d, g, W, H, c, handles, fill, line, P);
    else if (d.type === "trend" || d.type === "arrow" || d.type === "ray" || d.type === "extended") {
      const p = two(); if (!p) return;
      const [x1, y1, x2, y2] = p;
      if (d.type === "arrow") { el("line", { x1, y1, x2, y2, class: "hit" }, g); 
        const q = Math.atan2(y2 - y1, x2 - x1), s = 9 + 2 * (d.w || 2), at = (o, k = s) => `${x2 - k * Math.cos(q + o)},${y2 - k * Math.sin(q + o)}`;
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
      const L = Math.min(x1, x2), R = Math.max(x1, x2, L + 40), s = fibLook(d);
      const left = s.ext === "left" || s.ext === "both", right = s.ext === "right" || s.ext === "both";
      const X1 = left ? Math.min(0, L) : L, X2 = right ? Math.max(W, R) : R;
      const levels = fibLevels(d, s).map((l) => ({ ...l, y: yOf(l.price) })).filter((l) => l.y != null);
      if (s.bg) levels.slice(1).forEach((l, i) => {
        const y = levels[i].y;
        fill("rect", { x: X1, y: Math.min(y, l.y), width: X2 - X1, height: Math.abs(y - l.y), class: "fibband" }, `;fill:color-mix(in srgb, ${l.color} ${s.bgo}%, transparent)`);
      });
      if (s.bg || draft === d) el("rect", { x: L, y: Math.min(y1, y2), width: R - L, height: Math.abs(y2 - y1), class: "hit-fill invisible" }, g);
      const size = `;font-size:${s.size}px`, look = (dash, w) => `stroke-width:${w}px;stroke-dasharray:${{ dash: "8 6", dot: "1 5" }[dash] || "none"}`;
      if (s.trend) {
        el("line", { x1, y1, x2, y2, class: "hit" }, g);
        el("line", { x1, y1, x2, y2, class: "stroke fibline", style: `stroke:${d.one || s.trendC || INK};${look(s.trendDash, s.trendW)}` }, g);
      }
      pen.font = `500 ${s.size}px ${family()}`;
      for (const { f, price, color, y } of levels) {
        el("line", { x1: X1, y1: y, x2: X2, y2: y, class: "hit" }, g);
        el("line", { x1: X1, y1: y, x2: X2, y2: y, class: "stroke fibline", style: `stroke:${color};${look(d.dash === true ? "dash" : d.dash, d.w || 2)}` }, g);
        const name = s.lev ? (s.as === "percents" ? `${+(f * 100).toFixed(2)}%` : `${f}`) : "", words = name && s.price ? `${name} (${fmtP(price)})` : name || (s.price ? fmtP(price) : "");
        if (!words) continue;
        // beside the line when there is room for it, otherwise on top of it
        const wide = pen.measureText(words).width + 12, end = s.lh === "right", out = s.lvv === "middle" && s.lh !== "center" && (end ? !right && R + wide < W : !left && L > wide);
        const x = s.lh === "center" ? (L + R) / 2 : out ? (end ? R + 8 : L - 8) : end ? Math.min(R, W) - 4 : Math.max(L, 0) + 4;
        label(x, out ? y + s.size * 0.35 : s.lvv === "bottom" ? y + s.size + 3 : y - 5, words, "fib", s.lh === "center" ? "middle" : out === end ? "start" : "end", g, color + size);
      }
      if (s.text && d.ftext) {
        const top = Math.min(y1, y2), low = Math.max(y1, y2);
        label({ left: L + 6, center: (L + R) / 2, right: R - 6 }[s.th], { top: top - 6, middle: (top + low) / 2 + s.size * 0.35, bottom: low + s.size + 4 }[s.tv], d.ftext, "fib hit-fill", { left: "start", center: "middle", right: "end" }[s.th], g, (d.one || INK) + size);
      }
      handles.push(["a", x1, y1], ["b", x2, y2]);
    } else if (d.type === "rect" || d.type === "ellipse") {
      const p = two(); if (!p) return;
      const [x1, y1, x2, y2] = p;
      const [name, at] = d.type === "rect" ? ["rect", { x: Math.min(x1, x2), y: Math.min(y1, y2), width: Math.abs(x2 - x1), height: Math.abs(y2 - y1) }]
        : ["ellipse", { cx: (x1 + x2) / 2, cy: (y1 + y2) / 2, rx: Math.abs(x2 - x1) / 2, ry: Math.abs(y2 - y1) / 2 }];
      // A plain rectangle is light grey with a thin dark edge until you pick colours for it.
      const plain = d.type === "rect" && !d.color;
      fill(name, { ...at, class: "fillc" }, plain && !d.fill && d.fo == null ? ";fill:color-mix(in srgb, #9598a1 40%, transparent)" : undefined);
      el(name, { ...at, class: "stroke invisible hit-fill", style: plain ? `stroke:var(--rect-edge, #50535e);stroke-width:${d.w || 1}px` : null }, g);
      if (d.type === "rect") boxHandles(handles, x1, y1, x2, y2); else handles.push(["a", x1, y1], ["b", x2, y2]);
    } else if (FREE.has(d.type)) {
      const pts = (d.points || []).map((q) => P(q)).filter(([x, y]) => x != null && y != null);
      if (pts.length < 2) return;
      const dpath = `M${pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join("L")}`;
      el("path", { d: dpath, class: "hit" }, g);
      el("path", { d: dpath, class: `stroke brush${d.type === "highlighter" ? " hl" : ""}` }, g);
    } else if (isPos(d)) {
      const [x1, ye] = P(d.a), x2 = timeToX(d.b.t), ys = yOf(d.b.p), yt = yOf(d.tp);
      if ([x1, ye, x2, ys, yt].some((v) => v == null)) return;
      const L = Math.min(x1, x2), w = Math.max(4, Math.abs(x2 - x1)), R = L + w;
      const box = (ya, yb, cls, xa = L, xb = R) => fill("rect", { x: xa, y: Math.min(ya, yb), width: Math.max(1, xb - xa), height: Math.abs(yb - ya), class: cls }, cls.startsWith("pos-reward") ? tint(d.win, d.wo, "var(--reward-ink)") : tint(d.loss, d.lo, "var(--risk-ink)"));
      box(ye, ys, "pos-risk"); box(ye, yt, "pos-reward");
      // The part of the trade that has played out is darker, with a dashed line from the fill to where it stands.
      const done = played(d);
      if (done) {
        const xa = Math.max(L, timeToX(done.t0)), xb = Math.min(R, Math.max(timeToX(done.t1), xa + 2)), yn = yOf(done.price);
        if (yn != null) {
          box(ye, yn, done.r >= 0 ? "pos-reward done" : "pos-risk done", xa, xb);
          el("line", { x1: xa, y1: ye, x2: xb, y2: yn, class: "pos-path" }, g);
        }
      }
      el("rect", { x: L, y: Math.min(ys, yt), width: w, height: Math.abs(yt - ys), class: "invisible hit-fill" }, g);
      for (const [y, cls] of [[ys, "edge risk"], [yt, "edge reward"], [ye, "edge"]]) el("line", { x1: L, y1: y, x2: R, y2: y, class: `pos-${cls}` }, g);
      const risk = Math.abs(d.a.p - d.b.p), r = risk ? Math.abs(d.tp - d.a.p) / risk : 0;
      const dd = decimals(d.a.p), away = (v) => `${Math.abs(v - d.a.p).toLocaleString(undefined, { minimumFractionDigits: dd, maximumFractionDigits: dd })} (${((Math.abs(v - d.a.p) / d.a.p) * 100).toFixed(2)}%)`;
      const z = sizeOf(d, isSel), cash = (v) => (z ? `, ${v < 0 ? "−" : "+"}$${Math.abs(v).toLocaleString(undefined, { maximumFractionDigits: 0 })}` : "");
      const state = !done ? "Waiting for the entry" : `${done.state === "open" ? "Open" : "Closed"} P/L: ${z ? cash(z.cash * done.r).slice(2) : `${done.r < 0 ? "−" : "+"}${Math.abs(done.r).toFixed(2)}R`}`;
      // The figures show on hover, when picked, or always with Labels on; otherwise the chart stays clean.
      const st = el("g", { class: `stats${d.pin || d === draft ? " pin" : ""}` }, g), mid = (L + R) / 2;
      const out = (y, from) => y + (y < from ? -14 : 14); // outside the box, on the side away from the entry
      pill(mid, out(yt, ye), [`Target: ${away(d.tp)}${cash(z?.cash * r)}`], "reward", st, W, H, d.win, d.tc);
      pill(mid, out(ys, ye), [`Stop: ${away(d.b.p)}${cash(-z?.cash)}`], "risk", st, W, H, d.loss, d.tc);
      // just inside the target side, so the entry line and its handles stay free
      pill(mid, ye + (yt < ye ? -28 : 28), [`${state}${z ? `, Lots: ${z.lots}` : ""}`, `Risk/reward ratio: ${r.toFixed(2)}`], !done || done.r >= 0 ? "reward" : "risk", st, W, H, !done || done.r >= 0 ? d.win : d.loss, d.tc);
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
      boxHandles(handles, x1, y1, x2, y2);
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
      if (d.size) t.style.fontSize = `${d.size}px`;
      t.dataset.dbl = "1";
      handles.push(["a", x, y]);
    } else if (d.type === "arrowup" || d.type === "arrowdown") {
      const [x, y] = P(d.a);
      if (x == null || y == null) return;
      const s = d.type === "arrowup" ? 1 : -1;
      el("path", { d: `M${x},${y} l-8,${12 * s} h5 v${10 * s} h6 v${-10 * s} h5 z`, class: "arrowfill hit-fill" }, g);
      handles.push(["a", x, y]);
    }
    if (d.label && handles.length) { // words on a line follow its slope
      const [, ax, ay] = handles[0], [, bx, by] = handles.length > 1 ? handles[1] : handles[0];
      const flat = d.type === "rect" || d.type === "ellipse" || handles.length < 2;
      let x = (ax + bx) / 2, y = (ay + by) / 2, turn = flat ? 0 : (Math.atan2(by - ay, bx - ax) * 180) / Math.PI;
      if (turn > 90) turn -= 180; else if (turn < -90) turn += 180;
      if (d.type === "hray") x = Math.min(W - 80, ax + 60);
      if (d.type === "vline") { x += 8; turn = 0; }
      const t = label(x, flat && handles.length > 1 ? y + 5 : y - 7, d.label, "note", d.type === "vline" ? "start" : "middle", g, c);
      if (turn) t.setAttribute("transform", `rotate(${turn.toFixed(1)} ${x} ${y})`);
    }
    if (isSel && !opts.lock && !d.lock) for (const [k, x, y, sq] of handles) {
      const z = TOUCH ? 1.35 : 1;
      const h = d.type === "arrow" && k === "b" ? el("circle", { cx: x, cy: y, r: 11, class: "handle ring" }, g) : sq ? el("rect", { x: x - 5 * z, y: y - 5 * z, width: 10 * z, height: 10 * z, rx: 2.5 * z, class: "handle sq" }, g) : el("circle", { cx: x, cy: y, r: 5.5 * z, class: "handle" }, g);
      const grab = el("circle", { cx: x, cy: y, r: 14, class: "grab" }, g); // room for a finger
      h.dataset.key = grab.dataset.key = k;
    }
  }
  // The picked box's prices on the price scale.
  let tags = [];
  function axisTags() {
    const d = selected && isPos(selected) && !opts.hide ? selected : draft && isPos(draft) ? draft : null;
    const css = getComputedStyle(chartEl), want = d ? [[d.tp, d.win || css.getPropertyValue("--reward-ink")], [d.a.p, css.getPropertyValue("--muted")], [d.b.p, d.loss || css.getPropertyValue("--risk-ink")]] : [];
    if (tags.length !== want.length) { tags.forEach((l) => series.removePriceLine(l)); tags = want.map(([price]) => series.createPriceLine({ price, lineVisible: false, axisLabelVisible: true, title: "" })); }
    const k = JSON.stringify(want);
    if (k !== axisTags.k) want.forEach(([price, color], i) => tags[i].applyOptions({ price, axisLabelColor: solid(color), color: solid(color) }));
    axisTags.k = k;
  }
  const solid = (c) => { const x = c.trim(); if (/^#/.test(x)) return x; pen.fillStyle = "#787b86"; pen.fillStyle = getComputedStyle(Object.assign(probe, { style: `color:${x}` })).color; return pen.fillStyle; };
  const probe = wrap.appendChild(Object.assign(document.createElement("i"), { hidden: true }));
  const here = (d) => (!d.tf || d.tf === minutes()) && (!d.tfs || d.tfs.includes(minutes()));
  // What the drawings depend on: the visible range, the price scale, the newest candle and the drawings
  // themselves. The 4-times-a-second check redraws only when one of them changed.
  let drawnKey = "";
  const viewKey = () => {
    const r = ts.getVisibleLogicalRange(), b = bars(), n = b[b.length - 1] || {}, p = n.close || 1;
    return [r?.from, r?.to, ts.width(), chart.panes()[0]?.getHeight(), yOf(p), yOf(p * 1.01), b.length, n.time, n.close, n.high, n.low,
      drawings.length, selected?.id, !!draft, opts.hide, minutes(), symbol(), document.documentElement.dataset.theme, fibOpen?.id].join("|");
  };
  function render() {
    drawnKey = viewKey(); pillFont = null;
    if (selected && !here(selected)) selected = null;
    if (fibOpen && !drawings.includes(fibOpen)) closeSettings(true); // deleted, undone or another market
    axisTags();
    svg.replaceChildren(); back.replaceChildren();
    const pane = chart.panes()[0];
    for (const x of [svg, back]) { x.setAttribute("width", ts.width()); x.setAttribute("height", pane?.getHeight() ?? chartEl.clientHeight); }
    if (!opts.hide) for (const d of drawings) if (here(d)) renderOne(d, d === selected);
    if (draft) renderOne(draft, false);
    renderStyleBar();
  }

  // ---------------------------------------------------------------- making drawings
  const newDrawing = (pt) => {
    const base = { id: Math.random().toString(36).slice(2, 8), type: tool, color: opts.color, ...JSON.parse(JSON.stringify(opts.def?.[tool === "long" || tool === "short" ? "position" : tool] || {})) };
    if (tool === "long" || tool === "short") return { ...base, a: { t: pt.t, p: pt.p }, b: { t: pt.t + 20 * step(), p: pt.p }, tp: pt.p };
    if (FREE.has(tool)) return { ...base, points: [{ t: pt.t, p: pt.p }] };
    if (tool === "emoji") return { ...base, e: opts.emoji || "🙂", size: base.size || 24, pts: [{ t: pt.t, p: pt.p }] };
    if (TOOLS[tool]) return { ...base, pts: TOOLS[tool].n === 1 ? [{ t: pt.t, p: pt.p }] : [{ t: pt.t, p: pt.p }, { t: pt.t, p: pt.p }] };
    return { ...base, a: { t: pt.t, p: pt.p }, b: { t: pt.t, p: pt.p } };
  };
  const updateDraft = (d, pt) => {
    if (isPos(d)) {
      // Dragged against the trade it sets the stop, with it the target; the other side follows at 2R.
      const dir = d.type === "long" ? 1 : -1, off = pt.p - d.a.p, stop = off * dir > 0 ? d.a.p - off / 2 : pt.p;
      d.b = { t: Math.max(pt.t, d.a.t + 5 * step()), p: stop };
      d.tp = d.a.p + 2 * (d.a.p - stop);
    } else if (FREE.has(d.type)) d.points.push({ t: pt.t, p: pt.p });
    else if (TOOLS[d.type]) d.pts[d.pts.length - 1] = { t: pt.t, p: pt.p }; // the point that follows the pointer
    else if (d.type === "channel" && d.stage === 2) {
      // the second line goes through the pointer, parallel to the first
      const frac = (pt.t - d.a.t) / ((d.b.t - d.a.t) || 1);
      d.c = pt.p - (d.a.p + (d.b.p - d.a.p) * frac);
    } else d.b = { t: pt.t, p: pt.p };
  };
  // The next tap on a tool made of several points: it fixes the point that followed the pointer.
  const placeNext = (d, pt) => {
    const spec = TOOLS[d.type];
    d.pts[d.pts.length - 1] = { t: pt.t, p: pt.p };
    if (!spec.n) { // as many as you like: a double tap on the last one ends it
      const prev = d.pts.at(-2), px = timeToX(prev.t), py = yOf(prev.p);
      if (px != null && py != null && Math.hypot(px - pt.x, py - pt.y) < 10) return endMany(d);
    } else if (d.pts.length >= spec.n) return finish(d);
    d.pts.push({ t: pt.t, p: pt.p });
    render();
  };
  const endMany = (d) => { d.pts.pop(); if (d.pts.length >= 2) finish(d); else { draft = null; render(); } };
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
  function writeNote(x, y, text, color, done, empty = false) {
    const box = Object.assign(document.createElement("input"), { className: "draw-note", value: text, maxLength: 120, placeholder: "Type a note", enterKeyHint: "done" });
    box.style.cssText = `left:${Math.max(4, Math.min(x, chartEl.clientWidth - 236))}px;top:${Math.max(4, y - 20)}px;color:${color || COLORS[0]}`;
    chartEl.appendChild(box);
    let open = true;
    const close = (keep) => { if (!open) return; open = false; const t = box.value.trim(); box.remove(); if (keep && (t || empty)) done(t); };
    box.addEventListener("blur", () => close(true));
    box.addEventListener("keydown", (e) => { e.stopPropagation(); if (e.key === "Enter") close(true); else if (e.key === "Escape") close(false); });
    for (const k of ["pointerdown", "mousedown", "touchstart", "click"]) box.addEventListener(k, (e) => e.stopPropagation());
    box.focus(); box.select();
  }
  const editNote = (d) => writeNote(timeToX(d.a.t), yOf(d.a.p), d.text, d.color, (t) => { if (t !== d.text) { remember(); d.text = t; save(); render(); } });
  // Shift keeps a line level.
  const LEVEL = new Set(["trend", "arrow", "ray", "extended"]);
  const flat = (e, d, pt, from) => (e.shiftKey && LEVEL.has(d.type) ? { ...pt, p: from.p } : pt);
  capture.addEventListener("pointerdown", (e) => {
    const pt = pointAt(e);
    if (!pt) return;
    capture.setPointerCapture(e.pointerId);
    // The alert tool sets an alert on a tap only: a drag (moving the chart, a slip near the price scale) sets none.
    if (tool === "alert") {
      const x0 = e.clientX, y0 = e.clientY;
      const up = (u) => { capture.removeEventListener("pointerup", up); if (Math.hypot(u.clientX - x0, u.clientY - y0) < 6) { onAlert?.(pt.p); setTool("cursor"); } };
      capture.addEventListener("pointerup", up);
      return;
    }
    if (ONE_POINT.has(tool) || TOOLS[tool]?.n === 1) {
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
    if (draft && TOOLS[draft.type]) { placeNext(draft, pt); return; }
    if (draft) { updateDraft(draft, flat(e, draft, pt, draft.a)); finish(draft); return; } // second tap of a tap-tap drawing
    draft = newDrawing(pt);
    draft.start = pt;
    render();
  });
  capture.addEventListener("pointermove", (e) => {
    if (!draft) return;
    const pt = pointAt(e, opts.magnet && !FREE.has(draft.type));
    if (!pt) return;
    if (FREE.has(draft.type) && !e.buttons) return;
    updateDraft(draft, flat(e, draft, pt, draft.a));
    render();
  });
  capture.addEventListener("pointerup", (e) => {
    const pt = pointAt(e);
    if (!draft || !pt) return;
    if (FREE.has(draft.type)) { finish(draft); return; }
    if (TOOLS[draft.type]) {
      // A drag places the second point; the rest (if any) are taps.
      if (draft.pts.length === 2 && Math.hypot(pt.x - draft.start.x, pt.y - draft.start.y) > 6) {
        updateDraft(draft, pt);
        if (TOOLS[draft.type].n === 2) finish(draft); else { draft.pts.push({ t: pt.t, p: pt.p }); render(); }
      }
      return;
    }
    if (draft.stage === 2) return; // the channel's width is set with the next tap
    const moved = Math.hypot(pt.x - draft.start.x, pt.y - draft.start.y) > 6;
    if (moved) updateDraft(draft, flat(e, draft, pt, draft.a));
    if (moved || isPos(draft)) finish(draft); // a drag; otherwise wait for a second tap
  });

  // Selecting and moving drawings with the pointer.
  svg.addEventListener("pointerdown", (e) => {
    const g = e.target.closest(".dg");
    if (!g || !SELECTING.has(tool)) return;
    if (tool === "eraser") { e.stopPropagation(); e.preventDefault(); const d = drawings[+g.dataset.idx]; if (d) drop(d); return; }
    e.stopPropagation();
    e.preventDefault();
    const d = drawings[+g.dataset.idx];
    if (!d) return;
    if (e.button) return;
    selected = d;
    if ((e.ctrlKey || e.metaKey) && !opts.lock) { remember(); selected = clone(d, 0); drawings.push(selected); drag = { d: selected, key: "all", last: pointAt(e, false), moved: true }; }
    else if (!opts.lock && !d.lock) { remember(); drag = { d, key: e.target.dataset.key || "all", last: pointAt(e, false), moved: false }; }
    if (drag) document.documentElement.classList.add("drawing-drag"); // the hand stays while dragging
    render();
  });
  svg.addEventListener("dblclick", (e) => {
    const g = e.target.closest(".dg");
    const d = g && drawings[+g.dataset.idx];
    if (d?.type === "text") editNote(d);
    else if (d?.type === "fib") openFib(d);
    else if (d) { closePop(); selected = d; render(); openPop("set", styleBar.querySelector('[data-do="set"]')); }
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
    } else if (/^p\d+$/.test(drag.key) && d.pts) d.pts[+drag.key.slice(1)] = { t: pt.t, p: pt.p };
    else if (drag.key === "sz" && d.pts) { // the corner handle of an emoji: its size
      const x0 = timeToX(d.pts[0].t), y0 = yOf(d.pts[0].p), x = timeToX(pt.t), y = yOf(pt.p);
      if (x0 != null && y0 != null && x != null && y != null) d.size = Math.round(Math.max(10, Math.min(200, 2 * Math.max(Math.abs(x - x0), Math.abs(y - y0)) / 1.25)));
    }
    else if (BOX_KEYS.has(drag.key) || (d.pts && TOOLS[d.type]?.box && (drag.key === "a" || drag.key === "b"))) {
      const A = d.pts ? d.pts[0] : d.a, B = d.pts ? d.pts[1] : d.b, k = drag.key;
      if (k === "a" || k === "ca" || k === "ta") A.t = pt.t;
      if (k === "b" || k === "cb" || k === "tb") B.t = pt.t;
      if (k === "a" || k === "cb" || k === "pa") A.p = pt.p;
      if (k === "b" || k === "ca" || k === "pb") B.p = pt.p;
    }
    else if (drag.key === "a" || drag.key === "b") d[drag.key] = { t: pt.t, p: flat(e, d, pt, d[drag.key === "a" ? "b" : "a"] || pt).p };
    else if (drag.last) {
      const dp = pt.p - drag.last.p, dt = pt.t - drag.last.t;
      for (const k of ["a", "b"]) if (d[k]) d[k] = { t: d[k].t + dt, p: d[k].p + dp };
      if (d.points) d.points = d.points.map((q) => ({ t: q.t + dt, p: q.p + dp }));
      if (d.pts) d.pts = d.pts.map((q) => ({ t: q.t + dt, p: q.p + dp }));
      if (d.tp != null) d.tp += dp;
      drag.last = pt;
    }
    render();
  });
  document.addEventListener("pointerup", () => {
    if (!drag) return;
    if (!drag.moved) history.pop(); // a plain tap to select changes nothing
    drag = null;
    document.documentElement.classList.remove("drawing-drag");
    save();
  });
  chart.subscribeClick(() => { if (tool === "cursor" && selected && !drag) { selected = null; render(); } });
  let clip = null;
  document.addEventListener("keydown", (e) => {
    if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); undo(); return; }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "c" && selected && !String(getSelection())) { clip = clone(selected, 0); toast("Copied: Ctrl+V to paste"); return; }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "v" && clip) { clip = clone(clip); change(() => { selected = clone(clip, 0); drawings.push(selected); }); return; }
    if ((e.key === "Delete" || e.key === "Backspace") && selected) { remember(); drawings = drawings.filter((d) => d !== selected); selected = null; save(); render(); }
    if ((e.key === "Enter" || e.key === "Escape") && draft && TOOLS[draft.type] && !TOOLS[draft.type].n && draft.pts.length > 2) { endMany(draft); return; }
    if (e.key === "Escape") { draft = null; selected = null; setTool("cursor"); }
  });

  ts.subscribeVisibleLogicalRangeChange(() => requestAnimationFrame(render));
  new ResizeObserver(() => requestAnimationFrame(render)).observe(chartEl);
  const check = () => { if (!document.hidden && !drag && !(draft && FREE.has(draft.type)) && viewKey() !== drawnKey) render(); };
  setInterval(check, 250);
  // Dragging or wheeling the price scale moves no event: while a button is held on the chart, redraw on every frame that moved.
  let held = false;
  chartEl.addEventListener("pointerdown", () => { held = true; }, true);
  let queued = false;
  document.addEventListener("mousemove", () => { if (held && !queued) { queued = true; requestAnimationFrame(() => { queued = false; check(); }); } });
  for (const k of ["pointerup", "pointercancel"]) document.addEventListener(k, () => { held = false; requestAnimationFrame(check); });
  chartEl.addEventListener("wheel", () => requestAnimationFrame(check), { passive: true, capture: true });
  chartEl.addEventListener("dblclick", () => requestAnimationFrame(check), true);
  // A filled drawing lies over the chart and takes the pointer: carry the crosshair across it.
  svg.addEventListener("pointermove", (e) => {
    if (e.pointerType === "touch") return;
    const o = svg.getBoundingClientRect(), t = ts.coordinateToTime(e.clientX - o.left) ?? bars().at(-1)?.time, p = series.coordinateToPrice(e.clientY - o.top);
    if (t != null && p != null) chart.setCrosshairPosition(p, t, series);
  });
  svg.addEventListener("pointerleave", (e) => { if (!e.relatedTarget || !chartEl.contains(e.relatedTarget)) chart.clearCrosshairPosition(); });
  renderBar();
  setTool("cursor");
  // A horizontal line at a price, from the "+" on the price scale.
  const level = (p) => { const t = bars().at(-1)?.time, was = tool; if (!t) return; tool = "hline"; const d = newDrawing({ t, p }); tool = was; change(() => { drawings.push(d); selected = d; }); };
  // A long or short box of the usual size, entered at a price and time.
  const place = (type, t, p) => { const last = bars().at(-1)?.time; if (!last) return; const was = tool; tool = type; const d = newDrawing({ t: Math.min(t ?? last, last), p }); tool = was; finish(d); };
  const clear = () => { change(() => { drawings = []; selected = null; }); toast("Drawings deleted. Undo brings them back"); };
  // The right-click list of the drawing under the pointer.
  function menuAt(el) {
    const d = drawings[+el.closest?.(".dg")?.dataset.idx];
    if (!d || tool !== "cursor") return null;
    closePop(); selected = d; render();
    const list = spots(d), press = (k) => () => styleBar.querySelector(`[data-do="${k}"]`)?.click();
    const front = (on) => () => change(() => { drawings = drawings.filter((x) => x !== d); if (on) drawings.push(d); else drawings.unshift(d); });
    return { title: NAMES[d.type], items: [
      ["gear", "Settings", press("set")],
      list.length === 1 ? ["bell", "Add alert", () => onAlert?.(list[0][1]), fmtP(list[0][1])] : list.length && ["bell", "Add alert", press("bell")],
      ["copy", "Duplicate", () => change(() => { selected = clone(d); drawings.push(selected); })],
      ["lock", d.lock ? "Unlock" : "Lock in place", press("lock")], "-",
      drawings.length > 1 && ["up", "Bring to front", front(true)], drawings.length > 1 && ["down", "Send to back", front(false)], "-",
      ["bin", "Delete", () => drop(d), "Del"]] };
  }
  return { load, render, undo, level, place, clear, menuAt, reloadOpts, count: () => drawings.length };
}
