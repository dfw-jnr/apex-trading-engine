// Several markets side by side.
//
// There is one full chart (drawing tools, indicators, and in APEX the trades). It sits in the panel that
// was clicked last, the active one, which the top bar works on. The other panels are light charts that
// only show candles and the price. Clicking one moves the full chart there with that panel's market and
// candle size, and leaves a light chart behind. On a phone there is always just the one chart.

const LAYOUTS = {
  1: { n: 1, name: "One chart" },
  "2h": { n: 2, name: "2 side by side" },
  "2v": { n: 2, name: "2 stacked" },
  3: { n: 3, name: "1 big, 2 small" },
  4: { n: 4, name: "4 in a square" },
  "4c": { n: 4, name: "4 side by side" },
};
const LADDER = { 2: [240, 15], 3: [240, 60, 15], 4: [240, 60, 15, 5] }; // "one market, every candle size"
const FILL = ["BTCUSD", "NAS100", "XAUUSD", "EURUSD"];
const KEY = "apex-panes";

export function initPanes({ LW, chart, series, root, main, button, base, api, aggregate, decimals, fmt, tfLabel, current, show, setMin }) {
  const phone = matchMedia("(max-width: 700px)");
  let opt = { layout: "1", active: 0, max: false, cross: true, tf: false, list: [] };
  try { Object.assign(opt, JSON.parse(localStorage.getItem(KEY)) || {}); } catch { /* keep the defaults */ }
  if (!LAYOUTS[opt.layout]) opt.layout = "1";
  if (!Array.isArray(opt.list)) opt.list = [];
  const save = () => localStorage.setItem(KEY, JSON.stringify(opt));
  const count = () => (phone.matches ? 1 : LAYOUTS[opt.layout].n);
  const lights = new Map(); // cell number -> light chart
  let started = false;

  const head = document.createElement("div");
  head.className = "pane-head";
  main.appendChild(head);
  const headHtml = (symbol, min, bars) => {
    const last = bars?.at(-1);
    const then = last && bars.findLast((b) => b.time <= last.time - 86400);
    const move = then ? (last.close / then.close - 1) * 100 : null;
    return `<b></b><em>${tfLabel(min)}</em>${last ? `<span>${fmt(last.close, decimals(last.close))}</span>` : ""}${move == null ? "" : `<i class="${move >= 0 ? "pos" : "neg"}">${move >= 0 ? "+" : "−"}${Math.abs(move).toFixed(2)}%</i>`}`;
  };
  const setHead = (el, symbol, min, bars) => { el.innerHTML = headHtml(symbol, min, bars); el.firstElementChild.textContent = symbol.replace("DEMO:", ""); };

  // ---------------------------------------------------------------- the crosshair moves on every chart

  let leader = null;
  const charts = () => [{ chart, series, bars: current().bars, min: current().min }, ...[...lights.values()].map((l) => ({ chart: l.chart, series: l.series, bars: l.bars, min: l.min }))];
  function follow(c) {
    c.subscribeCrosshairMove((p) => {
      if (!opt.cross || count() === 1 || opt.max) return;
      if (p.sourceEvent && p.time != null) leader = c;
      else if (p.time != null || leader !== c) return; // moved by us, not by the mouse
      for (const o of charts()) {
        if (o.chart === c) continue;
        const b = p.time == null ? null : o.bars?.findLast((x) => x.time <= p.time);
        const at = b && p.time < b.time + o.min * 60 ? b : null; // nothing while that market was closed
        if (at) o.chart.setCrosshairPosition(at.close, at.time, o.series);
        else o.chart.clearCrosshairPosition();
      }
      if (p.time == null) leader = null;
    });
  }
  follow(chart);

  // ---------------------------------------------------------------- light charts

  const pick = (o, keys) => Object.fromEntries(keys.map((k) => [k, o[k]]));
  const chartLook = () => {
    const o = chart.options();
    return {
      layout: { ...pick(o.layout, ["background", "textColor", "fontSize"]), attributionLogo: false },
      grid: { vertLines: { color: o.grid.vertLines.color }, horzLines: { color: o.grid.horzLines.color } },
      rightPriceScale: { borderColor: o.rightPriceScale.borderColor }, timeScale: { borderColor: o.timeScale.borderColor },
    };
  };
  const candleLook = () => pick(series.options(), ["upColor", "downColor", "borderVisible", "borderUpColor", "borderDownColor", "wickUpColor", "wickDownColor"]);

  class Light {
    constructor(cell, symbol, min, rows) {
      Object.assign(this, { cell, symbol, min, rows: rows || [], bars: [], source: null, busy: false, gone: false, next: 0 });
      this.el = document.createElement("section");
      this.el.className = "pane-light";
      this.el.dataset.cell = cell;
      this.el.style.order = cell;
      this.el.innerHTML = `<div class="pane-head"></div><div class="pane-chart"></div><p class="pane-note"></p>`;
      root.appendChild(this.el);
      const look = chartLook();
      this.chart = LW.createChart(this.el.children[1], {
        autoSize: true, ...look, timeScale: { ...look.timeScale, timeVisible: true, secondsVisible: false, rightOffset: 6 },
        crosshair: { mode: LW.CrosshairMode.Normal },
      });
      this.series = this.chart.addSeries(LW.CandlestickSeries, candleLook());
      follow(this.chart);
      if (this.rows.length) this.draw(); else this.load();
      this.title();
    }
    title() { setHead(this.el.firstElementChild, this.symbol, this.min, this.rows); }
    note(text) { this.el.children[2].textContent = text; }
    ask(limit) { return api(`/api/candles?symbol=${encodeURIComponent(this.symbol)}&timeframe=${this.min === 5 && base() !== 5 ? "5min" : `${base()}min`}&limit=${limit}`, undefined, 1); }
    build(rows) { return this.min === 5 || this.min === base() ? rows : aggregate(rows, this.min); }
    async load() {
      const { symbol, min } = this;
      this.busy = true;
      if (!this.rows.length) this.note("Loading…");
      try {
        const { candles, meta } = await this.ask(Math.min(6000, Math.max(1000, (min / base()) * 400)));
        if (this.gone || this.symbol !== symbol || this.min !== min) return;
        this.rows = candles; this.source = meta?.source; this.note("");
        this.draw();
      } catch (e) {
        if (!this.gone && !this.rows.length) this.note("No prices right now, trying again");
        this.next = Date.now() + 15_000;
      } finally { this.busy = false; }
    }
    draw() {
      this.bars = this.build(this.rows);
      const d = decimals(this.bars.at(-1)?.close ?? 1);
      this.series.applyOptions({ priceFormat: { type: "price", precision: d, minMove: 1 / 10 ** d } });
      this.series.setData(this.bars.map(({ time, open, high, low, close }) => ({ time, open, high, low, close })));
      this.chart.priceScale("right").applyOptions({ autoScale: true });
      this.chart.timeScale().scrollToRealTime();
      this.title();
    }
    async poll() {
      if (this.busy || Date.now() < this.next || !this.el.offsetParent) return;
      if (!this.rows.length) { this.load(); return; }
      this.busy = true;
      const { symbol, min } = this;
      try {
        const { candles, meta } = await this.ask(3);
        if (this.gone || this.symbol !== symbol || this.min !== min) return;
        this.source = meta?.source;
        if (this.source !== "mt5") this.next = Date.now() + 30_000; // web prices are kept for 30 s on the server
        if (candles.length && candles[0].time > this.rows.at(-1).time) { this.busy = false; this.load(); return; } // the page was asleep: fetch what was missed
        for (const c of candles) {
          const last = this.rows.at(-1);
          if (c.time === last.time) this.rows[this.rows.length - 1] = c;
          else if (c.time > last.time) this.rows.push(c);
        }
        const bar = this.build(this.rows.slice(-Math.ceil(min / base()) - 1)).at(-1);
        if (bar.time === this.bars.at(-1)?.time) this.bars[this.bars.length - 1] = bar;
        else if (this.bars !== this.rows) this.bars.push(bar);
        this.series.update({ time: bar.time, open: bar.open, high: bar.high, low: bar.low, close: bar.close });
        this.title();
      } catch { /* next time */ } finally { this.busy = false; }
    }
    to(symbol, min) {
      if (symbol !== this.symbol || (min === 5) !== (this.min === 5)) this.rows = [];
      Object.assign(this, { symbol, min, next: 0 });
      this.title();
      if (this.rows.length) this.draw(); else this.series.setData([]);
      this.load();
    }
    remove() { this.gone = true; this.chart.remove(); this.el.remove(); }
  }

  // ---------------------------------------------------------------- which chart is where

  function market(i) { // what panel i shows, with something different in each panel nobody has set yet
    if (!opt.list[i]?.symbol) {
      const used = new Set(opt.list.filter(Boolean).map((x) => x.symbol));
      opt.list[i] = { symbol: FILL.find((s) => !used.has(s)) || FILL[i % 4], min: current().min };
    }
    return opt.list[i];
  }

  function arrange() {
    const n = count();
    if (opt.active >= n && !phone.matches) { // the active market stays when its panel goes
      [opt.list[0], opt.list[opt.active]] = [opt.list[opt.active], opt.list[0]];
      opt.active = 0;
    }
    const cell = phone.matches ? 0 : opt.active, max = n > 1 && opt.max;
    root.dataset.layout = phone.matches ? "1" : opt.layout;
    root.classList.toggle("multi", n > 1 && !max);
    root.classList.toggle("maxed", max);
    main.dataset.cell = cell;
    main.style.order = cell;
    const room = n > 1 && !max ? 6 : 30; // empty candles on the right: a small chart can't spare many
    if (chart.options().timeScale.rightOffset !== room) { chart.applyOptions({ timeScale: { rightOffset: room } }); setTimeout(() => chart.timeScale().scrollToPosition(room, false), 150); } // once it has its new size
    for (const [i, l] of lights) if (i >= n || i === cell) { l.remove(); lights.delete(i); }
    for (let i = 0; i < n; i++) {
      if (i === cell) continue;
      const m = market(i), l = lights.get(i);
      if (!l) lights.set(i, new Light(i, m.symbol, m.min));
      else if (l.symbol !== m.symbol || l.min !== m.min) l.to(m.symbol, m.min);
    }
    button.classList.toggle("on", n > 1);
    save();
    renderMenu();
    tick();
  }

  function activate(i) {
    const was = opt.active, now = current(), there = lights.get(i), to = market(i);
    if (i === was || !there) return;
    const bars = there.bars;
    opt.list[was] = { symbol: now.symbol, min: now.min };
    opt.active = i;
    there.remove(); lights.delete(i);
    main.dataset.cell = i; main.style.order = i;
    lights.set(was, new Light(was, now.symbol, now.min, now.min === 5 ? null : now.rows.slice()));
    show(to.symbol, to.min);
    if (bars.length) { // the candles the small chart had, until the full ones are here
      const d = decimals(bars.at(-1).close);
      series.applyOptions({ priceFormat: { type: "price", precision: d, minMove: 1 / 10 ** d } });
      series.setData(bars.map(({ time, open, high, low, close }) => ({ time, open, high, low, close })));
      chart.priceScale("right").applyOptions({ autoScale: true });
      chart.timeScale().scrollToRealTime();
    }
    setHead(head, to.symbol, to.min, bars);
    save();
  }

  let press = null, lastClick = { at: 0, cell: null };
  root.addEventListener("pointerdown", (e) => { press = { x: e.clientX, y: e.clientY }; }, true);
  root.addEventListener("click", (e) => {
    const el = e.target.closest("[data-cell]");
    if (!el || count() === 1 || e.target.closest("button, .draw-capture, .draw-layer, .chart-bar, input, select")) return;
    if (press && Math.hypot(e.clientX - press.x, e.clientY - press.y) > 5) return; // a drag, not a click
    const i = +el.dataset.cell, c = el === main ? chart : lights.get(i)?.chart, r = el.getBoundingClientRect();
    const twice = lastClick.cell === i && e.timeStamp - lastClick.at < 400;
    lastClick = { at: twice ? 0 : e.timeStamp, cell: i };
    // Double-clicking the price or time scale resets it, as on one chart.
    const onScale = c && (e.clientX > r.right - c.priceScale("right").width() || e.clientY > r.bottom - c.timeScale().height());
    if (twice && !onScale) { opt.max = !opt.max; setTimeout(arrange); }
    else if (i !== opt.active) setTimeout(() => activate(i)); // after the small chart has dealt with the click itself
  });

  // ---------------------------------------------------------------- the menu

  const menu = document.createElement("div");
  menu.className = "look-menu pane-menu hidden";
  document.body.appendChild(menu);
  function renderMenu() {
    const boxes = (k) => `<i class="pm-i" data-layout="${k}">${"<s></s>".repeat(LAYOUTS[k].n)}</i>`;
    menu.innerHTML = `<div class="lm-row"><b>Layout</b><button class="lm-x" data-act="close" aria-label="Close">✕</button></div>
      <div class="pm-grid">${Object.entries(LAYOUTS).map(([k, l]) => `<button data-pick="${k}" class="${k === opt.layout ? "on" : ""}">${boxes(k)}<span>${l.name}</span></button>`).join("")}</div>
      <button class="ghost pm-ladder" data-act="ladder">One market, different candle sizes</button>
      <label class="ind-row"><input type="checkbox" data-opt="cross" ${opt.cross ? "checked" : ""}>Move the crosshair on all charts</label>
      <label class="ind-row"><input type="checkbox" data-opt="tf" ${opt.tf ? "checked" : ""}>Same candle size on all charts</label>
      <p class="muted">Click a chart to work on it. Double-click to make it big, and again to go back.</p>`;
    button.innerHTML = boxes(opt.layout);
  }
  menu.addEventListener("click", (e) => {
    e.stopPropagation();
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.act === "close") menu.classList.add("hidden");
    else if (b.dataset.act === "ladder") {
      if (LAYOUTS[opt.layout].n === 1) opt.layout = "4c";
      const { symbol } = current();
      LADDER[LAYOUTS[opt.layout].n].forEach((min, i) => { opt.list[i] = { symbol, min }; });
      Object.assign(opt, { max: false, tf: false });
      arrange();
      const mine = opt.list[opt.active];
      if (mine.min !== current().min) setMin(mine.min);
    } else if (b.dataset.pick) { opt.layout = b.dataset.pick; opt.max = false; arrange(); }
  });
  menu.addEventListener("change", (e) => {
    const k = e.target.dataset.opt; if (!k) return;
    opt[k] = e.target.checked;
    if (k === "cross") charts().forEach((c) => c.chart.clearCrosshairPosition());
    changed();
  });
  button.addEventListener("click", (e) => {
    e.stopPropagation();
    document.querySelectorAll(".look-menu").forEach((m) => { if (m !== menu) m.classList.add("hidden"); });
    const r = button.getBoundingClientRect();
    menu.style.top = `${document.querySelector(".topbar").getBoundingClientRect().bottom + 6}px`;
    menu.classList.toggle("hidden");
    menu.style.right = "auto";
    menu.style.left = `${Math.max(8, Math.min(r.left, innerWidth - menu.offsetWidth - 8))}px`;
  });
  document.addEventListener("click", (e) => { if (!menu.contains(e.target)) menu.classList.add("hidden"); });

  // ---------------------------------------------------------------- what the page tells us

  function tick() { // the active chart's name and price
    const c = current();
    if (c.symbol && count() > 1) setHead(head, c.symbol, c.min, c.rows);
  }
  function changed() { // another market or candle size on the active chart
    const c = current();
    if (!started || !c.symbol) return;
    opt.list[opt.active] = { symbol: c.symbol, min: c.min };
    if (opt.tf) opt.list.forEach((x) => { if (x) x.min = c.min; });
    arrange();
  }
  function start(symbol, min) { // the page knows its first market
    started = true;
    if (!phone.matches && opt.active >= LAYOUTS[opt.layout].n) opt.active = 0;
    opt.list[opt.active] = { symbol, min };
    arrange();
  }
  function look() { for (const l of lights.values()) { l.chart.applyOptions(chartLook()); l.series.applyOptions(candleLook()); } }

  renderMenu();
  phone.addEventListener("change", () => { if (started) changed(); });
  setInterval(() => { if (!document.hidden) for (const l of lights.values()) l.poll(); }, 3000);
  return { start, changed, tick, look };
}
