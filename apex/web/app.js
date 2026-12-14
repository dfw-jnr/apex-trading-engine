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

const api = async (path, body) => {
  const res = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
};
const fmt = (v, d) => (v == null || Number.isNaN(v) ? "-" : Number(v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d }));
const decimals = (p) => (p >= 1000 ? 2 : p >= 10 ? 3 : 5);
const toast = (msg) => { $("toast").textContent = msg; clearTimeout(toast.t); toast.t = setTimeout(() => ($("toast").textContent = ""), 4000); };
const parseTf = (tf) => { const m = /^(\d+)\s*(min|h|d)$/i.exec(tf) || [0, 15, "min"]; return +m[1] * ({ min: 1, h: 60, d: 1440 })[m[2].toLowerCase()]; };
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
const chart = LW.createChart(chartEl, {
  autoSize: true,
  layout: { background: { color: "#0b0f14" }, textColor: "#8b98a8", panes: { separatorColor: "#232d3a" } },
  grid: { vertLines: { color: "#141b24" }, horzLines: { color: "#141b24" } },
  rightPriceScale: { borderColor: "#232d3a" },
  timeScale: { borderColor: "#232d3a", timeVisible: true, secondsVisible: false },
  crosshair: { mode: LW.CrosshairMode.Normal },
});
const candleSeries = chart.addSeries(LW.CandlestickSeries, {
  upColor: "#36d399", downColor: "#f2545b", borderVisible: false, wickUpColor: "#36d399", wickDownColor: "#f2545b",
});
const volumeSeries = chart.addSeries(LW.HistogramSeries, { priceFormat: { type: "volume" }, priceScaleId: "vol", lastValueVisible: false, priceLineVisible: false });
chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.85, bottom: 0 } });
const scoreSeries = chart.addSeries(LW.HistogramSeries, { priceLineVisible: false, lastValueVisible: true, title: "APEX score" }, 1);
chart.panes()[1]?.setHeight(110);
const markers = LW.createSeriesMarkers(candleSeries, []);

function renderChart(fit = false) {
  const bars = aggregate(state.candles, state.displayMin);
  const d = decimals(bars.at(-1)?.close ?? 1);
  candleSeries.applyOptions({ priceFormat: { type: "price", precision: d, minMove: 1 / 10 ** d } });
  candleSeries.setData(bars.map(({ time, open, high, low, close }) => ({ time, open, high, low, close })));
  // Spot forex has no real volume (the server sends a constant), so hide the histogram.
  state.noVolume = bars.length > 1 && bars.every((b) => b.volume === bars[0].volume);
  if (state.noVolume) volumeSeries.setData([]);
  else volumeSeries.setData(bars.map((b) => ({ time: b.time, value: b.volume, color: b.close >= b.open ? "rgba(54,211,153,.25)" : "rgba(242,84,91,.25)" })));
  renderSignals();
  if (fit) {
    // A new market (or timeframe): undo any manual zoom or drag of the price axis, which would
    // otherwise keep the old market's price range and leave the chart looking empty.
    chart.priceScale("right").applyOptions({ autoScale: true });
    chart.timeScale().resetTimeScale();
    chart.timeScale().scrollToRealTime();
  }
  updatePrices();
}

function showBar(b) {
  candleSeries.update({ time: b.time, open: b.open, high: b.high, low: b.low, close: b.close });
  if (!state.noVolume) volumeSeries.update({ time: b.time, value: b.volume, color: b.close >= b.open ? "rgba(54,211,153,.25)" : "rgba(242,84,91,.25)" });
}

function knownSignals() {
  if (!state.analysis) return [];
  const last = state.candles.at(-1)?.time ?? 0;
  return state.analysis.series.filter((s) => s.time <= last);
}

function renderSignals() {
  const size = state.displayMin * 60;
  const sigs = knownSignals();
  const scoreByBar = new Map();
  for (const s of sigs) if (s.score != null) scoreByBar.set(Math.floor(s.time / size) * size, s.score);
  scoreSeries.setData([...scoreByBar].map(([time, v]) => ({ time, value: v, color: v >= 0 ? "rgba(54,211,153,.7)" : "rgba(242,84,91,.7)" })));

  // A marker each time the signal flips into BUY or SELL.
  const out = [];
  let prev = "HOLD";
  for (const s of sigs) {
    if (s.signal !== prev && s.signal !== "HOLD") {
      const time = Math.floor(s.time / size) * size;
      if (out.at(-1)?.time !== time) {
        out.push(s.signal === "BUY"
          ? { time, position: "belowBar", color: "#36d399", shape: "arrowUp", text: "BUY" }
          : { time, position: "aboveBar", color: "#f2545b", shape: "arrowDown", text: "SELL" });
      }
    }
    prev = s.signal;
  }
  for (const t of account.closed) {
    if (t.symbol !== state.symbol) continue; // only this market's trades belong on this chart
    out.push({ time: Math.floor(t.exitTime / size) * size, position: "inBar", color: t.pnl >= 0 ? "#36d399" : "#f2545b", shape: "circle", text: `${t.pnl >= 0 ? "+" : ""}${t.pnl.toFixed(0)}` });
  }
  out.sort((a, b) => a.time - b.time);
  markers.setMarkers(out);
}

chart.subscribeCrosshairMove((p) => {
  const bar = p?.seriesData?.get(candleSeries) ?? aggregate(state.candles, state.displayMin).at(-1);
  if (!bar) return;
  const d = decimals(bar.close);
  $("legend").innerHTML = `<b>${state.symbol ?? ""}</b> O ${fmt(bar.open, d)} H ${fmt(bar.high, d)} L ${fmt(bar.low, d)} C ${fmt(bar.close, d)}`;
});

chart.subscribeClick((p) => {
  if (!state.lineTool || !p.point) return;
  const price = candleSeries.coordinateToPrice(p.point.y);
  if (price == null) return;
  state.userLines.push(candleSeries.createPriceLine({ price, color: "#f5b942", lineWidth: 1, lineStyle: LW.LineStyle.Dashed, axisLabelVisible: true }));
  state.lineTool = false;
  $("tool-line").classList.remove("on");
});

// ------------------------------------------------------------------ data loading

function onLiveBar(c, closedPrev) {
  if (state.replay) return;
  const last = state.candles.at(-1);
  if (last && last.time === c.time) state.candles[state.candles.length - 1] = c;
  else if (!last || c.time > last.time) state.candles.push(c);
  else return;
  state.allCandles = state.candles;
  showBar(aggregate(state.candles.slice(-Math.ceil(state.displayMin / BASE_MIN) - 1), state.displayMin).at(-1));
  account.onBar(c);
  updatePrices();
  if (closedPrev) analyze().then(botOnBarClosed); // a bar closed: re-run the engine
}

function stopLive() {
  state.ws?.close();
  state.ws = null;
  clearInterval(state.poll);
  state.poll = null;
}

function startLive(symbol, meta) {
  stopLive();
  if (meta.source === "binance") {
    // Real-time crypto ticks straight from Binance's public stream.
    const ws = new WebSocket(`wss://stream.binance.com:9443/ws/${meta.ticker.toLowerCase()}@kline_${BASE_MIN}m`);
    ws.onmessage = (ev) => {
      const k = JSON.parse(ev.data).k;
      onLiveBar({ time: k.t / 1000, open: +k.o, high: +k.h, low: +k.l, close: +k.c, volume: +k.v }, k.x);
    };
    state.ws = ws;
  } else if (meta.source !== "demo" && meta.source !== "csv") {
    // Other feeds: poll the server (it caches for 30s).
    state.poll = setInterval(async () => {
      if (state.replay || state.symbol !== symbol) return;
      try {
        const { candles } = await api(`/api/candles?symbol=${encodeURIComponent(symbol)}&limit=3`);
        if (state.replay || state.symbol !== symbol) return; // switched market while this poll was in flight
        const before = state.candles.at(-1)?.time;
        candles.forEach((c) => onLiveBar(c, false));
        if (state.candles.at(-1)?.time !== before) analyze().then(botOnBarClosed);
      } catch { /* keep the last data on a failed poll */ }
    }, 30_000);
  }
}

const SOURCE_LABEL = { binance: "Binance", yahoo: "Yahoo Finance", twelvedata: "Twelve Data", mt5: "MetaTrader 5" };

async function loadSymbol(symbol) {
  exitReplay(false);
  clearPlan();
  stopLive();
  state.symbol = symbol;
  state.analysis = null;
  state.candles = []; // never price the new market with the old market's candles
  state.allCandles = [];
  renderAccount(); // drop the old market's position lines right away
  $("mode").className = "badge";
  $("mode").textContent = "Loading...";
  let meta;
  try {
    const res = await api(`/api/candles?symbol=${encodeURIComponent(symbol)}&limit=6000`);
    state.allCandles = res.candles;
    meta = res.meta;
  } catch (e) {
    toast(e.message);
    $("mode").textContent = "No data";
    return;
  }
  if (state.symbol !== symbol) return; // the user switched again while loading
  state.meta = meta;
  state.candles = state.allCandles;
  setModeBadge();
  renderChart(true);
  renderAccount();
  setupReplayDates();
  startLive(symbol, meta);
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

async function analyze() {
  const symbol = state.symbol;
  try {
    const res = await api("/api/analyze", { symbol, candles: state.allCandles.map(toApi) });
    if (state.symbol !== symbol) return; // an older market's answer arriving after a switch
    state.analysis = res;
  } catch (e) {
    toast(`Analysis failed: ${e.message}`);
    return;
  }
  renderSignals();
  renderSignalPanel();
  updatePrices();
  if (!$("panel").querySelector('[data-panel="desk"]').classList.contains("hidden")) runDesk();
}

const toApi = (c) => ({ time: new Date(c.time * 1000).toISOString(), open: c.open, high: c.high, low: c.low, close: c.close, volume: c.volume });

function currentSignal() {
  const known = knownSignals();
  return known.at(-1);
}

function renderSignalPanel() {
  const sig = currentSignal();
  if (!sig) return;
  const pill = $("signal-pill");
  pill.className = `pill p-${sig.signal.toLowerCase()}`;
  pill.innerHTML = `${sig.signal} <span>${(sig.score ?? 0).toFixed(2)}</span>`;
  $("gauge-fill").style.left = `calc(${((sig.score ?? 0) + 1) * 50}% - 2px)`;

  // The detailed breakdown is for the latest bar of the full analysis (live mode).
  const latest = state.replay ? null : state.analysis.latest;
  if (latest) {
    $("tf-scores").innerHTML = Object.entries(latest.timeframe_scores)
      .map(([tf, v]) => `<div><small class="muted">${tf}</small><b class="${v > 0 ? "pos" : v < 0 ? "neg" : ""}">${v == null ? "-" : v.toFixed(2)}</b></div>`).join("");
    const votes = Object.entries(latest.votes);
    const up = votes.filter(([, v]) => v > 0).length, down = votes.filter(([, v]) => v < 0).length;
    $("vote-count").textContent = `${up} up · ${down} down · ${votes.length - up - down} flat`;
    $("votes").innerHTML = votes.map(([name, v]) =>
      `<div class="vote ${v > 0 ? "up" : v < 0 ? "down" : "flat"}"><span>${label(name)}</span><b>${v > 0 ? "▲" : v < 0 ? "▼" : "•"}</b></div>`).join("");
  } else {
    $("tf-scores").innerHTML = "";
    $("vote-count").textContent = "";
    $("votes").innerHTML = `<p class="muted">During replay the panel shows the blended score only. Open the Desk for the full breakdown of the current bar.</p>`;
  }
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

async function runDesk() {
  $("desk-list").innerHTML = `<p class="muted">The analysts are reading the chart...</p>`;
  try {
    const res = await api("/api/desk", { symbol: state.symbol, candles: state.candles.map(toApi), equity: account.equity() });
    const cls = { BUY: "v-buy", SELL: "v-sell", WAIT: "v-wait", "STAND ASIDE": "v-stand" }[res.verdict];
    $("desk-verdict").className = `verdict ${cls}`;
    $("desk-verdict").innerHTML = `<small class="muted">Verdict at ${new Date(res.time).toLocaleString()}</small><b>${res.verdict}</b>${res.summary}`;
    renderPlan(res);
    $("desk-list").innerHTML = res.opinions.map((o) => `
      <article class="opinion">
        <header><span>${o.analyst}</span><span class="stance ${o.stance}">${o.stance}</span></header>
        <p>${o.argument}</p>
        ${o.evidence.length ? `<details><summary>Evidence</summary>${o.evidence.map((e) => `<div>${e}</div>`).join("")}</details>` : ""}
      </article>`).join("");
  } catch (e) {
    $("desk-list").innerHTML = `<p class="neg">${e.message}</p>`;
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
  line(plan.entry, "#e6edf3", `Plan ${plan.side}`);
  line(plan.stop_loss, "#f2545b", "Plan SL", LW.LineStyle.Dashed);
  line(plan.take_profit, "#36d399", "Plan TP", LW.LineStyle.Dashed);
  $("desk-plan").innerHTML = `
    <div class="plan">
      <b class="${plan.side === "BUY" ? "pos" : "neg"}">Proposed ${plan.side}</b>
      <div class="grid">
        <span>Entry</span><b>${fmt(plan.entry, d)}</b>
        <span>Stop loss</span><b class="neg">${fmt(plan.stop_loss, d)}</b>
        <span>Take profit</span><b class="pos">${fmt(plan.take_profit, d)}</b>
        <span>Size</span><b>${fmt(plan.volume, 2)}</b>
        <span>Risk</span><b>${fmt(plan.risk_cash, 2)} (${plan.reward_risk}R target)</b>
      </div>
      <div class="actions"><button class="accept" id="plan-accept">Accept</button><button id="plan-reject">Reject</button></div>
    </div>`;
  $("plan-accept").onclick = () => {
    const price = account.price();
    // Re-anchor the stop and target to the live price, keeping the plan's distances.
    const shift = price - plan.entry;
    account.sync();
    account.open.push({ id: crypto.randomUUID().slice(0, 6), symbol: state.symbol, by: "you", side: plan.side, dir: plan.side === "BUY" ? 1 : -1, entry: price,
      stop: plan.stop_loss + shift, target: plan.take_profit + shift, volume: plan.volume, time: state.candles.at(-1).time });
    account.save();
    toast(`Accepted: ${plan.side} ${fmt(plan.volume, 2)} @ ${fmt(price, d)}`);
    clearPlan();
    renderAccount();
  };
  $("plan-reject").onclick = () => { clearPlan(); toast("Plan rejected"); };
}

// ------------------------------------------------------------------ auto-trader

const bot = { on: false };
function botLog(msg) {
  const el = $("bot-log");
  if (el.querySelector("p")) el.innerHTML = "";
  const when = new Date(state.candles.at(-1).time * 1000).toUTCString().slice(5, 22);
  el.insertAdjacentHTML("afterbegin", `<div><span class="muted">${when}</span> ${msg}</div>`);
  while (el.children.length > 50) el.lastChild.remove();
}

// Signals of bars that have finished. The newest live bar is still forming, so its signal keeps
// changing until it closes; the backtest only ever acts on closed bars, and so does the bot.
function closedSignals() {
  const sigs = knownSignals();
  if (state.replay) return sigs;
  const now = Date.now() / 1000;
  return sigs.filter((s) => s.time + BASE_MIN * 60 <= now);
}

let lastBotSignal = null;
let botBusy = false;
// `joinNow` (when the bot is switched on or the page reopens) acts on the signal already showing,
// instead of waiting for the next change of signal, which can take hours.
async function botOnBarClosed(joinNow = false) {
  if (!bot.on || !state.candles.length || botBusy) return;
  // One decision at a time: two overlapping runs used to open the same trade twice.
  botBusy = true;
  try {
    const sigs = closedSignals();
    const sig = sigs.at(-1), prev = sigs.at(-2);
    if (!sig || sig.signal === "HOLD") {
      if (joinNow) botLog("No BUY or SELL right now. Waiting for the next signal.");
      return;
    }
    // Remembered in localStorage too, so a second open tab doesn't act on the same signal again.
    const key = `${state.symbol}:${sig.time}`;
    const seen = state.replay ? lastBotSignal : localStorage.getItem("apex-bot-last");
    if (!joinNow && (key === seen || sig.signal === prev?.signal)) return;
    lastBotSignal = key;
    if (!state.replay) localStorage.setItem("apex-bot-last", key);
    account.sync();
    const dir = sig.signal === "BUY" ? 1 : -1;
    for (const t of account.open.filter((t) => t.symbol === state.symbol)) {
      if (t.dir === dir) return botLog(`${sig.signal} signal, already in a ${t.side}. Holding.`);
      account.close(t.id, account.price(), "opposite signal");
      botLog(`Closed ${t.side} on opposite signal.`);
    }
    if (await account.trade(sig.signal, "bot")) botLog(`Opened ${sig.signal} (score ${sig.score.toFixed(2)}).`);
  } finally {
    botBusy = false;
  }
}

// ------------------------------------------------------------------ practice account (client side)

const account = {
  start: 10_000,
  balance: 10_000,
  open: [],
  closed: [],
  prices: {}, // last known price of every market, so positions on other markets are valued correctly
  price(symbol = state.symbol) {
    if (symbol === state.symbol && state.candles.length) return state.candles.at(-1).close;
    return this.prices[symbol];
  },
  // Each position is valued at its own market's price. Without a known price (or for old positions
  // saved before markets were recorded) it counts at its entry price, so it adds nothing.
  unrealized(t) { const p = this.price(t.symbol) ?? t.entry; return (p - t.entry) * t.volume * t.dir + 0; },
  equity() { return this.balance + this.open.reduce((s, t) => s + this.unrealized(t), 0); },
  mark() {
    const p = state.candles.at(-1)?.close;
    if (p && state.symbol && !state.replay) this.prices[state.symbol] = p;
  },
  async trade(side, by = "you") {
    const price = this.price();
    const sig = currentSignal();
    if (!price || !sig?.atr) { toast("Waiting for data..."); return false; }
    const dir = side === "BUY" ? 1 : -1;
    const r = state.config.risk;
    const stopDist = sig.atr * r.stop_atr_multiple;
    const stop = price - dir * stopDist;
    const target = price + dir * stopDist * r.reward_risk_ratio;
    const riskPct = Math.min(+$("risk").value || 1, r.max_risk_per_trade * 100);
    this.sync();
    const { volume, risk_cash } = await api("/api/risk/size", { equity: this.equity(), entry: price, stop, risk_pct: riskPct });
    this.sync(); // another tab may have traded while the size was being worked out
    this.open.push({ id: crypto.randomUUID().slice(0, 6), symbol: state.symbol, by, side, dir, entry: price, stop, target, volume, time: state.candles.at(-1).time });
    toast(`${side} ${fmt(volume, 2)} @ ${fmt(price, decimals(price))}, risking ${fmt(risk_cash, 2)}`);
    this.save();
    renderAccount();
    return true;
  },
  close(id, price, reason = "closed by you", time = Math.floor(Date.now() / 1000)) {
    this.sync();
    const i = this.open.findIndex((t) => t.id === id);
    if (i < 0) return;
    const [t] = this.open.splice(i, 1);
    price ??= this.price(t.symbol) ?? t.entry;
    // Never settle a trade at another market's price (e.g. gold closed at a Nasdaq quote).
    if (!plausible(t.entry, price)) price = this.price(t.symbol) ?? t.entry;
    if (t.symbol === state.symbol && state.candles.length) time = state.candles.at(-1).time;
    const pnl = (price - t.entry) * t.volume * t.dir;
    this.balance += pnl;
    this.closed.push({ ...t, exit: price, exitTime: time, pnl, reason });
    this.save();
    renderAccount();
    renderSignals();
  },
  onBar(bar, symbol = state.symbol) {
    // Same rules as the Python PaperBroker: if stop and target are both inside the bar the stop wins,
    // and a bar that opens beyond the stop fills at the open.
    for (const t of this.open.filter((t) => t.symbol === symbol)) {
      if (bar.time < t.time) continue; // a bar from before the trade was opened
      // In the bar the trade was opened in, the high and low may have come before the entry,
      // so only the current price counts there.
      const fresh = bar.time === t.time;
      const high = fresh ? bar.close : bar.high, low = fresh ? bar.close : bar.low;
      const hitStop = t.dir > 0 ? low <= t.stop : high >= t.stop;
      const hitTarget = t.dir > 0 ? high >= t.target : low <= t.target;
      const gapped = !fresh && (bar.open - t.stop) * t.dir < 0;
      if (hitStop) this.close(t.id, gapped ? bar.open : t.stop, "stop loss", bar.time);
      else if (hitTarget) this.close(t.id, t.target, "take profit", bar.time);
    }
    renderAccount();
  },
  reset() { this.balance = this.start; this.open = []; this.closed = []; this.save(); renderAccount(); renderSignals(); },
  // Pick up changes another open tab saved, so two tabs never overwrite each other's trades.
  sync() {
    if (state.replay) return;
    try {
      const s = JSON.parse(localStorage.getItem("apex-account"));
      if (s) Object.assign(this, { balance: s.balance, open: s.open, closed: s.closed, prices: { ...s.prices, ...this.prices } });
    } catch { /* ignore */ }
  },
  save() { if (!state.replay) localStorage.setItem("apex-account", JSON.stringify({ balance: this.balance, open: this.open, closed: this.closed, prices: this.prices })); },
  load() {
    try { Object.assign(this, JSON.parse(localStorage.getItem("apex-account")) || {}); } catch { /* ignore */ }
    if (repairAccount(this)) this.save();
  },
};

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
function drawPositionLines() {
  positionLines.forEach((l) => candleSeries.removePriceLine(l));
  positionLines = [];
  for (const t of account.open.filter((t) => t.symbol === state.symbol)) {
    const add = (price, color, title) => positionLines.push(candleSeries.createPriceLine({ price, color, title, lineWidth: 2, lineStyle: LW.LineStyle.Solid, axisLabelVisible: true }));
    add(t.entry, "#7c9cff", `${t.side} ${fmt(t.volume, 2)}`);
    add(t.stop, "#f2545b", "SL");
    add(t.target, "#36d399", "TP");
  }
}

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
    return `<div class="row"><b class="${t.dir > 0 ? "pos" : "neg"}">${t.side}</b><span><b>${marketName(t.symbol)}</b>${t.by === "bot" ? ` <small class="muted">bot</small>` : ""} ${fmt(t.volume, 2)} @ ${fmt(t.entry, decimals(t.entry))}</span><span class="${u >= 0 ? "pos" : "neg"}">${fmt(u, 2)}</span><button data-close="${t.id}">Close</button></div>`;
  }).join("") : `<p class="muted">No open positions.</p>`;
  $("history").innerHTML = account.closed.slice(-10).reverse().map((t) =>
    `<div class="row"><b class="${t.dir > 0 ? "pos" : "neg"}">${t.side}</b><span><b>${marketName(t.symbol)}</b> ${t.by ? `${t.by === "bot" ? "bot" : "you"} · ` : ""}${t.reason === "manual" ? "closed" : t.reason}</span><span class="${t.pnl >= 0 ? "pos" : "neg"}">${fmt(t.pnl, 2)}</span><span></span></div>`).join("") || `<p class="muted">No trades yet.</p>`;
}

// Positions on markets that aren't on screen still need their stops and targets watched,
// and their profit valued at a fresh price.
async function watchOtherMarkets() {
  if (state.replay) return;
  const symbols = [...new Set(account.open.map((t) => t.symbol).filter((s) => s && s !== state.symbol))];
  for (const symbol of symbols) {
    try {
      const { candles } = await api(`/api/candles?symbol=${encodeURIComponent(symbol)}&limit=3`);
      if (state.replay || symbol === state.symbol || !candles.length) continue;
      account.prices[symbol] = candles.at(-1).close;
      for (const c of candles) account.onBar(c, symbol);
      account.save();
    } catch { /* try again on the next round */ }
  }
  renderAccount();
}

window.addEventListener("storage", (e) => {
  if (e.key !== "apex-account" || state.replay) return;
  account.sync();
  renderAccount();
  renderSignals();
});

function updatePrices() {
  const p = account.price();
  if (!p) return;
  account.mark();
  const d = decimals(p);
  $("bid").textContent = fmt(p, d);
  $("ask").textContent = fmt(p, d);
  const sig = currentSignal();
  if (sig?.atr && state.config) {
    const dist = sig.atr * state.config.risk.stop_atr_multiple;
    $("sltp").textContent = `SL ${fmt(dist, d)} · TP ${fmt(dist * state.config.risk.reward_risk_ratio, d)} away`;
  }
  renderAccount();
}

// ------------------------------------------------------------------ replay

let liveAccount = null;

function setupReplayDates() {
  const input = $("replay-date");
  const days = [...new Set(state.allCandles.map((c) => isoDay(c.time)))];
  // Keep at least ~3 days of history before the replay start so indicators are warmed up.
  input.min = days[Math.min(3, days.length - 1)];
  input.max = days.at(-2) ?? days.at(-1);
  input.value = days.at(-4) ?? input.max;
}

function startReplay() {
  clearPlan();
  const day = $("replay-date").value;
  const startIdx = state.allCandles.findIndex((c) => isoDay(c.time) >= day);
  if (startIdx < 50) return toast("Pick a later date so there is enough history.");
  stopLive();
  liveAccount = { balance: account.balance, open: account.open, closed: account.closed };
  Object.assign(account, { balance: account.start, open: [], closed: [] });
  state.replay = { cursor: startIdx, timer: null };
  state.candles = state.allCandles.slice(0, startIdx);
  $("mode").className = "badge replay";
  $("mode").textContent = "Replay";
  $("replay-bar").classList.remove("hidden");
  $("replay-summary").innerHTML = "";
  renderChart(true);
  renderSignalPanel();
  renderAccount();
  replayTime();
}

function replayStep() {
  const r = state.replay;
  if (!r) return;
  if (r.cursor >= state.allCandles.length) { pauseReplay(); toast("End of data"); return finishReplay(); }
  const bar = state.allCandles[r.cursor++];
  state.candles.push(bar);
  account.onBar(bar);
  const shown = aggregate(state.candles.slice(-Math.ceil(state.displayMin / BASE_MIN) - 1), state.displayMin).at(-1);
  showBar(shown);
  renderSignals();
  renderSignalPanel();
  updatePrices();
  replayTime();
  botOnBarClosed();
}

const replayTime = () => ($("rb-time").textContent = new Date(state.candles.at(-1).time * 1000).toUTCString().slice(5, 22));
function playReplay() { const r = state.replay; if (!r || r.timer) return; r.timer = setInterval(replayStep, +$("rb-speed").value); $("rb-play").textContent = "⏸"; }
function pauseReplay() { const r = state.replay; if (!r?.timer) return; clearInterval(r.timer); r.timer = null; $("rb-play").textContent = "▶"; }

function finishReplay() {
  const n = account.closed.length;
  const pnl = account.closed.reduce((s, t) => s + t.pnl, 0);
  const wins = account.closed.filter((t) => t.pnl > 0).length;
  $("replay-summary").innerHTML = `<div class="metrics"><div><small>Trades</small><b>${n}</b></div><div><small>P&L</small><b class="${pnl >= 0 ? "pos" : "neg"}">${fmt(pnl, 2)}</b></div><div><small>Win rate</small><b>${n ? Math.round((100 * wins) / n) : 0}%</b></div><div><small>Final equity</small><b>${fmt(account.equity(), 2)}</b></div></div>`;
}

function exitReplay(reload = true) {
  if (!state.replay) return;
  pauseReplay();
  finishReplay();
  state.replay = null;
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
      equityChart = LW.createChart($("bt-equity"), { autoSize: true, layout: { background: { color: "#121821" }, textColor: "#8b98a8", attributionLogo: false }, grid: { vertLines: { visible: false }, horzLines: { color: "#1b2430" } }, timeScale: { visible: false, minBarSpacing: 0.01 }, rightPriceScale: { borderVisible: false } });
      equityChart.line = equityChart.addSeries(LW.AreaSeries, { lineColor: "#7c9cff", topColor: "rgba(124,156,255,.35)", bottomColor: "rgba(124,156,255,0)", lineWidth: 2 });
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

function closePanel() {
  $("panel").classList.add("closed");
  document.querySelectorAll(".rail button").forEach((b) => b.classList.remove("on"));
}

function openPanel(name) {
  // On a phone the panel is a sheet over the chart: tapping the open tab again closes it.
  if (isPhone() && !$("panel").classList.contains("closed") && document.querySelector(`.rail button.on[data-open="${name}"]`)) {
    closePanel();
    return;
  }
  document.querySelectorAll(".rail button").forEach((b) => b.classList.toggle("on", b.dataset.open === name));
  document.querySelectorAll(".panel-body").forEach((p) => p.classList.toggle("hidden", p.dataset.panel !== name));
  $("panel").classList.remove("closed");
  if (name === "desk") runDesk();
  if (name === "account") renderAccount();
}

document.querySelectorAll(".rail button").forEach((b) => b.addEventListener("click", () => openPanel(b.dataset.open)));
document.querySelectorAll("#tf button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll("#tf button").forEach((x) => x.classList.toggle("on", x === b));
  state.displayMin = +b.dataset.tf;
  renderChart(true);
}));
$("symbol").addEventListener("change", (e) => { localStorage.setItem("apex-symbol", e.target.value); loadSymbol(e.target.value); });
$("buy").addEventListener("click", () => account.trade("BUY"));
$("sell").addEventListener("click", () => account.trade("SELL"));
$("risk-up").addEventListener("click", () => ($("risk").value = Math.min(2, +$("risk").value + 0.1).toFixed(1)));
$("risk-down").addEventListener("click", () => ($("risk").value = Math.max(0.1, +$("risk").value - 0.1).toFixed(1)));
$("positions").addEventListener("click", (e) => { const id = e.target.dataset.close; if (id) account.close(id); });
$("acct-reset").addEventListener("click", () => account.reset());
$("desk-run").addEventListener("click", runDesk);
function setBot(on, { quiet = false } = {}) {
  bot.on = on;
  localStorage.setItem("apex-bot", on ? "on" : "off"); // stays on after a reload or when the phone wakes up
  document.querySelectorAll("#bot-mode button").forEach((x) => x.classList.toggle("on", (x.dataset.mode === "on") === on));
  $("bot-state").textContent = on ? "ON" : "OFF";
  $("bot-state").className = on ? "bot-state on" : "bot-state";
  if (quiet) return;
  toast(on ? "Auto-trader on (practice account)" : "Auto-trader off");
  botLog(on ? "Auto-trader switched on." : "Auto-trader switched off.");
  if (on) botOnBarClosed(true);
}
document.querySelectorAll("#bot-mode button").forEach((b) => b.addEventListener("click", () => setBot(b.dataset.mode === "on")));
$("bt-run").addEventListener("click", runBacktest);
$("panel-close").addEventListener("click", closePanel);
if (isPhone()) closePanel(); // start with the chart in full view
$("ev-run").addEventListener("click", runEvaluate);
$("replay-start").addEventListener("click", startReplay);
$("rb-play").addEventListener("click", () => (state.replay?.timer ? pauseReplay() : playReplay()));
$("rb-step").addEventListener("click", () => { pauseReplay(); replayStep(); });
$("rb-speed").addEventListener("change", () => { if (state.replay?.timer) { pauseReplay(); playReplay(); } });
$("rb-exit").addEventListener("click", () => exitReplay());
$("tool-line").addEventListener("click", () => { state.lineTool = !state.lineTool; $("tool-line").classList.toggle("on", state.lineTool); });
$("tool-clear").addEventListener("click", () => { state.userLines.forEach((l) => candleSeries.removePriceLine(l)); state.userLines = []; });
document.addEventListener("keydown", (e) => {
  if (!state.replay || e.target.tagName === "INPUT") return;
  if (e.key === "ArrowRight") { pauseReplay(); replayStep(); }
  if (e.key === " ") { e.preventDefault(); state.replay.timer ? pauseReplay() : playReplay(); }
});

(async function init() {
  state.config = await api("/api/config");
  BASE_MIN = Math.round(parseTf(state.config.timeframes[0]));
  if (BASE_MIN < 15) {
    $("tf").insertAdjacentHTML("afterbegin", `<button data-tf="${BASE_MIN}">${BASE_MIN}m</button>`);
    const b = $("tf").firstElementChild;
    b.addEventListener("click", () => {
      document.querySelectorAll("#tf button").forEach((x) => x.classList.toggle("on", x === b));
      state.displayMin = BASE_MIN;
      renderChart(true);
    });
  }
  const { symbols } = await api("/api/symbols");
  const groups = {};
  for (const s of symbols) (groups[s.category] ??= []).push(s);
  $("symbol").innerHTML = Object.entries(groups).map(([cat, list]) =>
    `<optgroup label="${cat}">${list.map((s) => `<option value="${s.symbol}" title="${s.name}">${s.symbol.replace("DEMO:", "")} · ${s.name}</option>`).join("")}</optgroup>`).join("");
  account.load();
  renderAccount();
  const saved = localStorage.getItem("apex-symbol");
  const first = symbols.find((s) => s.symbol === saved)?.symbol ?? "XAUUSD";
  $("symbol").value = first;
  await loadSymbol(first);
  watchOtherMarkets();
  setInterval(watchOtherMarkets, 30_000);
  if (localStorage.getItem("apex-bot") === "on") {
    setBot(true, { quiet: true });
    botLog("Auto-trader resumed.");
    botOnBarClosed(true);
  }
})();
