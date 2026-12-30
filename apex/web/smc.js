// Smart-money drawings: BOS / CHoCH, liquidity (equal highs/lows, previous day and Asia high/low, sweeps),
// fair value gaps and inverse FVGs, order blocks. Worked out in the page from the candles on show, using
// closed candles only: a swing is known 3 candles after it, so nothing drawn changes afterwards.
// Drawing only: nothing here is a signal and nothing trades on it.

const K = 3; // candles each side of a swing high/low
const KEEP = { fvg: 4, ifvg: 2, ob: 2, eq: 2, sweep: 2, bos: 4 };

function atrOf(b, n = 14) {
  const out = new Array(b.length).fill(null);
  let a = 0;
  for (let i = 0; i < b.length; i++) {
    const tr = i ? Math.max(b[i].high - b[i].low, Math.abs(b[i].high - b[i - 1].close), Math.abs(b[i].low - b[i - 1].close)) : b[i].high - b[i].low;
    a = i < n ? a + tr / n : (a * (n - 1) + tr) / n;
    if (i >= n - 1) out[i] = a;
  }
  return out;
}

/** bars: [{time, open, high, low, close}] oldest first. Returns shapes in price/time terms. */
export function smartMoney(bars, last = 400) {
  const b = bars.slice(-last);
  const n = b.length;
  const out = { lines: [], boxes: [], marks: [] };
  if (n < 30) return out;
  const atr = atrOf(b);
  const A = (i) => atr[i] ?? atr.find((x) => x != null) ?? b[i].high - b[i].low;
  const t = (i) => b[i].time;

  // --- swings, each confirmed K candles later
  const highs = [], lows = []; // {i, price, taken}
  let sh = null, sl = null; // newest confirmed, not yet broken by a close
  let trend = 0;
  const bos = [], obs = [], sweeps = [];
  for (let i = 2 * K; i < n; i++) {
    const j = i - K;
    let isH = true, isL = true;
    for (let k = j - K; k <= j + K; k++) { if (b[k].high > b[j].high) isH = false; if (b[k].low < b[j].low) isL = false; }
    if (isH) { const s = { i: j, price: b[j].high, taken: null }; highs.push(s); sh = s; }
    if (isL) { const s = { i: j, price: b[j].low, taken: null }; lows.push(s); sl = s; }
    const c = b[i];
    // liquidity sweep: a wick through an earlier swing that closes back inside
    for (const s of highs) if (!s.taken && s.i < j && c.high > s.price) { s.taken = i; if (c.close < s.price) sweeps.push({ i, price: s.price, dir: -1, from: s.i }); }
    for (const s of lows) if (!s.taken && s.i < j && c.low < s.price) { s.taken = i; if (c.close > s.price) sweeps.push({ i, price: s.price, dir: 1, from: s.i }); }
    // break of structure: a close beyond the last swing
    for (const [s, d] of [[sh, 1], [sl, -1]]) {
      if (!s || s.broken || (d > 0 ? c.close <= s.price : c.close >= s.price)) continue;
      s.broken = true;
      const kind = trend === -d ? "CHoCH" : "BOS";
      trend = d;
      bos.push({ i0: s.i, i, price: s.price, dir: d, kind });
      // order block: the last opposite candle before the move that broke structure
      let ext = s.i;
      for (let k = s.i; k <= i; k++) if (d > 0 ? b[k].low < b[ext].low : b[k].high > b[ext].high) ext = k;
      for (let k = ext; k >= Math.max(0, ext - 10); k--) {
        if (d > 0 ? b[k].close < b[k].open : b[k].close > b[k].open) { obs.push({ i: k, top: b[k].high, bot: b[k].low, dir: d, end: null, touched: false }); break; }
      }
    }
    // order blocks: touched (faded) when price comes back, finished when a close goes through
    for (const o of obs) {
      if (o.end != null || o.i >= i - 1) continue;
      if (o.dir > 0 ? c.low <= o.top : c.high >= o.bot) o.touched = true;
      if (o.dir > 0 ? c.close < o.bot : c.close > o.top) o.end = i;
    }
  }

  // --- fair value gaps and inverse FVGs
  const gaps = [];
  for (let i = 2; i < n; i++) {
    const min = 0.15 * A(i);
    if (b[i].low > b[i - 2].high && b[i].low - b[i - 2].high >= min) gaps.push({ i: i - 2, top: b[i].low, bot: b[i - 2].high, dir: 1, state: "open", end: null, flip: null });
    if (b[i].high < b[i - 2].low && b[i - 2].low - b[i].high >= min) gaps.push({ i: i - 2, top: b[i - 2].low, bot: b[i].high, dir: -1, state: "open", end: null, flip: null });
    const c = b[i];
    for (const g of gaps) {
      if (g.end != null || g.i + 2 >= i) continue;
      if (g.state !== "inverse") {
        if (g.dir > 0 ? c.low < g.top : c.high > g.bot) g.state = "touched";
        if (g.dir > 0 ? c.close < g.bot : c.close > g.top) { g.state = "inverse"; g.flip = i; } // closed through: it flips sides
      } else if (g.dir > 0 ? c.close > g.top : c.close < g.bot) g.end = i; // the inverse zone failed too
    }
  }
  const live = gaps.filter((g) => g.end == null);
  for (const g of live.filter((g) => g.state !== "inverse").slice(-KEEP.fvg)) {
    out.boxes.push({ t0: t(g.i), t1: null, top: g.top, bot: g.bot, cls: `fvg ${g.dir > 0 ? "bull" : "bear"}${g.state === "touched" ? " touched" : ""}`, label: `${g.dir > 0 ? "Bull" : "Bear"} FVG` });
  }
  for (const g of live.filter((g) => g.state === "inverse").slice(-KEEP.ifvg)) {
    // a bullish gap closed through becomes resistance, a bearish one support
    out.boxes.push({ t0: t(g.flip), t1: null, top: g.top, bot: g.bot, cls: `ifvg ${g.dir > 0 ? "bear" : "bull"}`, label: "IFVG" });
  }

  // --- order blocks still standing
  for (const o of obs.filter((o) => o.end == null).slice(-KEEP.ob)) {
    out.boxes.push({ t0: t(o.i), t1: null, top: o.top, bot: o.bot, cls: `ob ${o.dir > 0 ? "bull" : "bear"}${o.touched ? " touched" : ""}`, label: `${o.dir > 0 ? "Bull" : "Bear"} OB` });
  }

  // --- BOS / CHoCH
  for (const e of bos.slice(-KEEP.bos)) out.lines.push({ t0: t(e.i0), t1: t(e.i), price: e.price, cls: `bos ${e.dir > 0 ? "bull" : "bear"}`, label: e.kind });

  // --- equal highs / lows: two swings within a tenth of an ATR, not yet taken
  const eq = [];
  for (const [list, name, dir] of [[highs, "EQH", 1], [lows, "EQL", -1]]) {
    for (let a = list.length - 1; a > 0 && eq.filter((e) => e.label.startsWith(name)).length < KEEP.eq; a--) {
      const s = list[a], p = list[a - 1];
      if (Math.abs(s.price - p.price) <= 0.1 * A(s.i)) {
        const price = dir > 0 ? Math.max(s.price, p.price) : Math.min(s.price, p.price);
        let taken = null;
        for (let i = s.i + 1; i < n; i++) if (dir > 0 ? b[i].high > price : b[i].low < price) { taken = i; break; }
        if (taken == null) eq.push({ t0: t(p.i), t1: null, price, cls: "liq", label: name }); // once taken it's no longer liquidity
      }
    }
  }
  out.lines.push(...eq);

  // --- previous day high / low and today's Asia high / low (00:00-07:00 GMT)
  const day = (x) => Math.floor(x / 86400);
  const today = day(b[n - 1].time);
  const days = new Map();
  for (const x of b) { const d = day(x.time); const r = days.get(d) || { h: -Infinity, l: Infinity, ah: -Infinity, al: Infinity, first: x.time }; r.h = Math.max(r.h, x.high); r.l = Math.min(r.l, x.low); if (x.time % 86400 < 7 * 3600) { r.ah = Math.max(r.ah, x.high); r.al = Math.min(r.al, x.low); } days.set(d, r); }
  const prevKey = [...days.keys()].filter((d) => d < today).pop();
  const level = (price, from, label, dir) => {
    if (!Number.isFinite(price)) return;
    let swept = null;
    for (let i = 0; i < n; i++) {
      if (b[i].time < from) continue;
      if (dir > 0 ? b[i].high > price && b[i].close < price : b[i].low < price && b[i].close > price) { swept = i; break; }
    }
    out.lines.push({ t0: from, t1: null, price, cls: `level${swept == null ? "" : " swept"}`, label: swept == null ? label : `${label} swept` });
    if (swept != null) out.marks.push({ t: t(swept), price, dir: -dir, label: "✕" });
  };
  const td = days.get(today);
  if (prevKey != null && td) { const p = days.get(prevKey); level(p.h, td.first, "PDH", 1); level(p.l, td.first, "PDL", -1); }
  if (td && b[n - 1].time % 86400 >= 7 * 3600 && Number.isFinite(td.ah)) { level(td.ah, td.first + 7 * 3600, "Asia high", 1); level(td.al, td.first + 7 * 3600, "Asia low", -1); }

  // --- recent sweeps of swing highs / lows
  for (const s of sweeps.filter((s, k, all) => !all.slice(k + 1).some((o) => o.i - s.i < 3)).slice(-KEEP.sweep)) out.marks.push({ t: t(s.i), price: s.price, dir: s.dir, label: "sweep" });
  return out;
}

// Session highs and lows: Asia 20:00-00:00, London 02:00-05:00, New York morning 09:30-12:00 and afternoon
// 13:30-16:00, all New York time, plus the previous day's (its day starts at 18:00). Each line runs from the candle
// that made it to the candle that first trades through it after the session, or on to the right if none has yet.
const SESSIONS = [["Asia", 1200, 1440], ["LDN", 120, 300], ["NY AM", 570, 720], ["NY PM", 810, 960]];
const nyHour = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hour: "numeric", hourCycle: "h23" });
const nyShift = new Map(); // New York's hours behind GMT, once per day
function nyTime(t) {
  const d = Math.floor(t / 86400);
  if (!nyShift.has(d)) nyShift.set(d, 12 - +nyHour.format(new Date((d * 24 + 12) * 3600000)));
  return t - nyShift.get(d) * 3600;
}

export function sessionLevels(bars, last = 600) {
  const b = bars.slice(-last), n = b.length, runs = new Map(), out = [];
  const add = (key, name, i) => {
    const r = runs.get(key) || { name, hi: i, lo: i };
    if (b[i].high > b[r.hi].high) r.hi = i;
    if (b[i].low < b[r.lo].low) r.lo = i;
    r.end = i; runs.set(key, r);
  };
  for (let i = 0; i < n; i++) {
    const t = nyTime(b[i].time), day = Math.floor(t / 86400), min = Math.floor((t % 86400) / 60);
    for (const [name, from, to] of SESSIONS) if (min >= from && min < to) add(`${name}|${day}`, name, i);
    add(`PD|${Math.floor((t + 6 * 3600) / 86400)}`, "PD", i);
  }
  const all = [...runs.values()];
  for (const name of ["PD", ...SESSIONS.map((s) => s[0])]) {
    // the day in progress is not a "previous day" yet, and a running session can still make a new high
    const done = all.filter((r) => r.name === name && r.end < n - 1).slice(name === "PD" ? -1 : -2);
    for (const r of done) for (const [i, high] of [[r.hi, true], [r.lo, false]]) {
      const price = high ? b[i].high : b[i].low;
      let hit = null;
      for (let k = r.end + 1; k < n; k++) if (high ? b[k].high > price : b[k].low < price) { hit = k; break; }
      const same = out.find((l) => l.t0 === b[i].time && l.price === price); // one candle can make two of them
      if (same) { same.label = same.label.replace(/ (high|low)$/, ` + ${name} $1`); continue; }
      out.push({ t0: b[i].time, t1: hit == null ? null : b[hit].time, price, cls: `ses ${high ? "high" : "low"}`, label: `${name} ${high ? "high" : "low"}` });
    }
  }
  return out;
}
