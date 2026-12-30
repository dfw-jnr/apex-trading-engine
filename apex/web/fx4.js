// FX4: the previous day's range, the range the market builds from the day's open to 02:00 New York, the Asian range
// and the midnight open. Written for APEX from the public description of "FX4Model° [fx4_living x toodegrees]" on
// TradingView; that script's code is not public, so the finer details here are APEX's own reading of it:
//  - a background is green when that day or range closed above its open and grey when it closed below;
//  - the range is orange while it is still forming and takes its colour at 02:00;
//  - the deviations are measured from the range's edges, in heights of the range;
//  - the table's cycle splits the day in three: 8 hours each of accumulation, manipulation and distribution.

import { offset } from "/static/tz.js?v=20261230w";

const LINES = ["Solid", "Dotted", "Dashed"], SIZES = ["Tiny", "Small", "Normal", "Large"];
const b = (k, name, tip) => ({ k, name, type: "bool", tip }), pick = (k, options) => ({ k, type: "pick", options }), color = (k) => ({ k, type: "color" });
const styled = (k) => [pick(`${k}_style`, LINES), { k: `${k}_width`, type: "num", min: 1, max: 4 }, b(`${k}_hide`, "Hide")];

export const FX4_FORM = [
  ["", [b("extend", "Extend lines right")], ["Days to show", { k: "days", type: "num", min: 1, max: 20 }]],
  ["Order flow",
    ["Previous day type", pick("day_type", ["Daily Candle", "New York Midnight"]), "Daily Candle: the day starts when the market opens in the evening. New York Midnight: 00:00 to 00:00"],
    [b("pd_bg", "Previous day background", "Green after an up day, grey after a down day"), color("pd_up"), color("pd_down")],
    [b("acc_bg", "Accumulation background", "From the day's open to 02:00 New York"), color("acc_up"), color("acc_down")],
    [b("dev", "Order flow development", "The colour while the range is still forming"), color("dev_color")]],
  ["Framework features",
    ["New day line", ...styled("nd")], ["Previous day style", ...styled("pd")], ["Accumulation range style", ...styled("acc")], ["Asian range style", ...styled("asia")], ["Midnight open style", ...styled("mid")],
    ["Text size", pick("text_size", SIZES), b("text_hide", "Hide")]],
  ["Range standard deviations", [color("sd_color"), b("sd05", "0.5"), b("sd1", "1"), b("sd15", "1.5"), b("sd2", "2")]],
  ["Time-to-close table",
    ["Table size", pick("table_size", SIZES), b("table_hide", "Hide table")], ["Location", pick("table_v", ["Top", "Middle", "Bottom"]), pick("table_h", ["Left", "Center", "Right"])],
    ["Bullish", color("c_bull"), { type: "note", name: "Accumulation" }, color("c_acc")], ["Bearish", color("c_bear"), { type: "note", name: "Manipulation" }, color("c_man")], ["Doji", color("c_doji"), { type: "note", name: "Distribution" }, color("c_dis")]],
];
export const FX4_START = {
  extend: false, days: 3, day_type: "Daily Candle", pd_bg: true, pd_up: "#4caf50", pd_down: "#434651", acc_bg: true, acc_up: "#4caf50", acc_down: "#434651", dev: true, dev_color: "#ff9800",
  nd_style: "Solid", nd_width: 1, nd_hide: true, pd_style: "Solid", pd_width: 1, pd_hide: false, acc_style: "Dotted", acc_width: 1, acc_hide: true, asia_style: "Dashed", asia_width: 1, asia_hide: true, mid_style: "Solid", mid_width: 1, mid_hide: true,
  text_size: "Small", text_hide: false, sd_color: "#f23645", sd05: false, sd1: false, sd15: false, sd2: false,
  table_size: "Small", table_hide: true, table_v: "Bottom", table_h: "Right", c_bull: "#4caf50", c_acc: "#2962ff", c_bear: "#f23645", c_man: "#f23645", c_doji: "#787b86", c_dis: "#4caf50",
};

/** `opens`: the New York hour the market's day starts (17 for currencies, 18 for the rest). */
export function fx4(bars, o, minutes, { opens = 18, fmt = String, now = Date.now() / 1000 } = {}) {
  const out = { boxes: [], lines: [], vlines: [], labels: [], days: [], table: null, alerts: [] };
  if (!bars.length) return out;
  const ny = (t) => t + offset(t, "America/New_York"), end = bars.at(-1).time;
  const startHour = o.day_type === "New York Midnight" ? 24 : opens; // the previous day's range
  const group = (hour) => { const m = new Map(); for (const c of bars) { const d = Math.floor((ny(c.time) + (24 - hour) * 3600) / 86400); let g = m.get(d); if (!g) m.set(d, (g = [])); g.push(c); } return [...m.values()]; };
  const range = (list) => (list.length ? { t0: list[0].time, t1: list.at(-1).time, hi: Math.max(...list.map((c) => c.high)), lo: Math.min(...list.map((c) => c.low)), open: list[0].open, close: list.at(-1).close } : null);
  const line = (t0, t1, price, k, col = "") => out.lines.push({ t0, t1: o.extend ? null : t1, price, color: col, style: o[`${k}_style`], width: o[`${k}_width`] });
  const label = (t, price, text, col = "") => { if (!o.text_hide) out.labels.push({ t: o.extend ? null : t, price, text, color: col, side: "right", size: o.text_size, tip: `${text}: ${fmt(price)}` }); };

  if (minutes <= 240) {
    const days = group(startHour);
    days.forEach((day, i) => {
      if (i < days.length - o.days) return;
      const t0 = day[0].time, t1 = day.at(-1).time, newest = i === days.length - 1;
      if (!o.nd_hide) out.vlines.push({ t: t0, color: "", style: o.nd_style, width: o.nd_width });
      if (i < 1 || (i === 1 && ny(days[0][0].time + (24 - startHour) * 3600) % 86400 >= 3 * 3600)) return; // the first day may be cut off
      const p = range(days[i - 1]);
      if (o.pd_bg) out.boxes.push({ t0, t1, top: p.hi, bot: p.lo, color: p.close >= p.open ? o.pd_up : o.pd_down, alpha: 9 });
      if (!o.pd_hide) for (const [price, name] of [[p.hi, "PD-H"], [p.lo, "PD-L"], [(p.hi + p.lo) / 2, "PD-50%"]]) { line(t0, t1, price, "pd"); if (newest) label(t1, price, name); }
    });
  }
  if (minutes <= 60) {
    const days = group(opens);
    days.slice(-o.days).forEach((day, i, all) => {
      const minute = (c) => (Math.floor(ny(c.time) / 60) % 1440 + 1440 - opens * 60) % 1440, newest = i === all.length - 1, t1 = day.at(-1).time;
      if (minute(day[0]) > 180) return; // the start of this day isn't loaded, or the market opened late
      const until = (h) => (h * 60 + 1440 - opens * 60) % 1440, a = range(day.filter((c) => minute(c) < until(2))), forming = newest && minute(day.at(-1)) + minutes < until(2);
      if (a) {
        const tone = forming && o.dev ? o.dev_color : a.close >= a.open ? o.acc_up : o.acc_down;
        if (o.acc_bg || (forming && o.dev)) out.boxes.push({ t0: a.t0, t1: a.t1, top: a.hi, bot: a.lo, color: tone, alpha: 22, tip: forming ? "Still forming" : "Accumulation range" });
        if (!o.acc_hide) for (const [price, name] of [[a.hi, "ACC High"], [a.lo, "ACC Low"], [(a.hi + a.lo) / 2, "ACC 50%"]]) { line(a.t0, t1, price, "acc", forming && o.dev ? o.dev_color : ""); if (newest) label(t1, price, name); }
        if (!forming) for (const [k, n] of [["sd05", 0.5], ["sd1", 1], ["sd15", 1.5], ["sd2", 2]]) if (o[k]) for (const [price, name] of [[a.hi + n * (a.hi - a.lo), `+${n} SD`], [a.lo - n * (a.hi - a.lo), `-${n} SD`]]) { line(a.t1, t1, price, "acc", o.sd_color); if (newest) label(t1, price, name, o.sd_color); }
      }
      const asia = range(day.filter((c) => minute(c) >= until(20) && minute(c) < until(0)));
      if (asia && !o.asia_hide) for (const [price, name] of [[asia.hi, "Asia High"], [asia.lo, "Asia Low"]]) { line(asia.t0, t1, price, "asia"); if (newest) label(t1, price, name); }
      const mid = day.find((c) => minute(c) >= until(0) && minute(c) < until(0) + 60);
      if (mid && !o.mid_hide) { line(mid.time, t1, mid.open, "mid"); if (newest) label(t1, mid.open, "Midnight Open"); }
    });
  }
  if (!o.table_hide) {
    const rows = [], tone = (c) => (Math.abs(c.close - c.open) <= 0.05 * (c.high - c.low) ? [o.c_doji, "•"] : c.close > c.open ? [o.c_bull, "▲"] : [o.c_bear, "▼"]);
    for (const [m, name] of [[5, "5m"], [15, "15m"], [30, "30m"], [60, "1h"], [240, "4h"], [1440, "1D"]]) {
      if (m < minutes) continue;
      const shift = m === 1440 ? offset(now, "America/New_York") + (24 - opens) * 3600 : 0, slot = Math.floor((now + shift) / (m * 60)), left = Math.max(0, (slot + 1) * m * 60 - now - shift);
      const prev = range(bars.filter((c) => Math.floor((c.time + (m === 1440 ? offset(c.time, "America/New_York") + (24 - opens) * 3600 : 0)) / (m * 60)) === slot - 1));
      const two = (x) => String(Math.floor(x)).padStart(2, "0"), [bg, sign] = prev ? tone({ open: prev.open, close: prev.close, high: prev.hi, low: prev.lo }) : [null, "-"];
      rows.push([{ t: name, head: true }, { t: `${left >= 3600 ? `${two(left / 3600)}:` : ""}${two((left / 60) % 60)}:${two(left % 60)}`, ink: left < 300 ? "#f23645" : null }, { t: sign, bg, tip: "The last closed candle" }]);
    }
    const hour = (((ny(now) / 3600) % 24) + 24 - opens) % 24, [phase, bg] = hour < 8 ? ["Accumulation", o.c_acc] : hour < 16 ? ["Manipulation", o.c_man] : ["Distribution", o.c_dis];
    rows.push([{ t: phase, bg, span: 3 }]);
    out.table = { at: `${o.table_v} ${o.table_h}`, size: o.table_size, rows, live: true };
  }
  return out;
}
