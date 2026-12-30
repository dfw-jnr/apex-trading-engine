// This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
// If a copy of the MPL was not distributed with this file, You can obtain one at https://mozilla.org/MPL/2.0/.
//
// "ICT Killzones & Pivots [TFO]" is © tradeforopp (TradingView). This file is a translation of that Pine Script
// indicator to JavaScript for the APEX chart, and stays under the same licence. The rest of APEX is MIT.
//
// Changes from the original: it returns shapes for APEX to draw instead of drawing them; trading days start at
// 17:00 New York (00:00 UTC for markets that never close) because APEX has no exchange calendar; set times are
// also found when they fall inside a candle; "automatic" colours follow the page's black or white text.

import { offset } from "/static/tz.js?v=20261230w";

const LINES = ["Solid", "Dotted", "Dashed"], SIZES = ["Tiny", "Small", "Normal", "Large", "Huge"], HISTORY = ["Most Recent", "Session Limit", "Unlimited"];
const PLACES = ["Bottom Center", "Bottom Left", "Bottom Right", "Middle Center", "Middle Left", "Middle Right", "Top Center", "Top Left", "Top Right"];
const ZONES = ["America/New_York", ...Array.from({ length: 27 }, (_, i) => `GMT${i - 12 < 0 ? "" : "+"}${i - 12}`)];
const KZ = [1, 2, 3, 4, 5, 6];
const b = (k, name, tip) => ({ k, name, type: "bool", tip }), pick = (k, options) => ({ k, type: "pick", options }), num = (k, min = 1, max = 500) => ({ k, type: "num", min, max }), color = (k) => ({ k, type: "color" });
const styled = (k) => [pick(`${k}_style`, LINES), num(`${k}_width`, 1, 4)];

/** The settings window: groups of rows, each row a label with its controls. */
export const KZP_FORM = [
  ["Killzones",
    [b("show_kz", "Show boxes", "Killzone times follow the time zone under Global")],
    ["Session limit", num("max_days", 1, 60), "How many of each drawing stay on the chart"],
    ...KZ.map((i) => [b(`use_kz${i}`, ""), color(`kz${i}_color`), { k: `kz${i}_txt`, type: "text", short: true }, { k: `kz${i}_session`, type: "times" }])],
  ["Pivots",
    [b("show_pivots", "Show pivots"), ...styled("kzp")], [b("show_midpoints", "Midpoints"), ...styled("kzm")],
    [b("show_labels", "Pivot labels"), pick("label_side", ["Left", "Right"])],
    [b("use_alerts", "Alert broken pivots", "A message on this page when price breaks a high or low of the newest sessions")],
    ["Extend pivots", pick("ext_pivots", ["Until Mitigated", "Past Mitigation"])],
    ["From which sessions", pick("ext_which", ["Most Recent", "All"]), "With Most Recent, a high or low is followed until that session starts again"]],
  ["Range data and levels",
    [b("show_data", "Show data table"), pick("data_loc", PLACES), pick("data_size", SIZES)],
    [b("show_pivot_stats", "Pivot stats"), b("show_level_stats", "Level stats"), b("show_dwm_stats", "D/W/M stats")],
    ["Data lookback", num("data_lookback", 1, 200)], ["Range measurement", pick("range_measure", ["Average", "Median", "Standard Deviation"])],
    [b("show_levels", "Show range levels", "Levels above and below each session's opening price")],
    ["Multiplier, colour (one per line)", { k: "levels_input", type: "area" }], ["Style", ...styled("lv")]],
  ["Day, week, month",
    ["History", pick("dwm_history", HISTORY)], [b("alert_HL", "Alert high/low break")],
    ...[["d", "D"], ["w", "W"], ["m", "M"]].map(([k, n]) => [b(`show_${k}_open`, `${n} open`), b(`${k}hl`, "High/low"), b(`${k}mid`, "Middle"), b(`${k}s`, "Divider"), color(`${k}_color`)]),
    ["Style", ...styled("htf")],
    [b("dow_labels", "Day of week labels"), pick("dow_yloc", ["Top", "Bottom"]), pick("dow_xloc", ["Midnight", "Midday"])], [b("dow_hide_wknd", "Hide weekend labels")]],
  ["Opening prices",
    [b("show_opens", "Show opening prices")], ["History", pick("open_history", HISTORY)],
    ["Time, colour, label (one per line)", { k: "opens_input", type: "area" }], ["Style", ...styled("hz"), color("def_hz_color")]],
  ["Timestamps",
    [b("show_timestamps", "Show timestamps")], ["History", pick("v_history", HISTORY)],
    ["Time, colour (one per line)", { k: "timestamps_input", type: "area" }], ["Style", ...styled("vl"), color("def_vl_color")]],
  ["Global",
    [b("use_cutoff", "Drawing cutoff time", "Lines stop growing at this time"), { k: "cutoff", type: "times" }],
    ["Time zone", pick("gmt_tz", ZONES), "GMT zones don't follow summer time"], ["Label size", pick("lbl_size", SIZES)],
    ["Timeframe limit", { k: "tf_limit", type: "pick", options: [5, 15, 30, 60, 240], names: ["5 minutes", "15 minutes", "30 minutes", "1 hour", "4 hours"] }]],
];

/** The original's own defaults. */
export const KZP_ORIGINAL = {
  show_kz: true, max_days: 3,
  use_kz1: true, kz1_color: "#2962ff", kz1_txt: "ASIA", kz1_session: "2000-0000", use_kz2: true, kz2_color: "#f23645", kz2_txt: "LNDN", kz2_session: "0200-0500",
  use_kz3: true, kz3_color: "#089981", kz3_txt: "NYAM", kz3_session: "0930-1100", use_kz4: false, kz4_color: "#ff9800", kz4_txt: "NYL", kz4_session: "1200-1300",
  use_kz5: true, kz5_color: "#e040fb", kz5_txt: "NYPM", kz5_session: "1330-1600", use_kz6: false, kz6_color: "", kz6_txt: "RTH", kz6_session: "0930-1600",
  show_pivots: true, kzp_style: "Solid", kzp_width: 1, show_midpoints: false, kzm_style: "Dotted", kzm_width: 1, show_labels: true, label_side: "Right",
  use_alerts: true, ext_pivots: "Until Mitigated", ext_which: "Most Recent",
  show_data: true, data_loc: "Top Right", data_size: "Small", show_pivot_stats: true, show_level_stats: true, show_dwm_stats: true, data_lookback: 20, range_measure: "Average",
  show_levels: false, levels_input: "0.25\n0.5\n1.0\n// 1.5\n// 2.0", lv_style: "Dotted", lv_width: 1,
  dwm_history: "Session Limit", alert_HL: false, show_d_open: false, dhl: true, dmid: true, ds: false, d_color: "#2962ff", show_w_open: false, whl: true, wmid: true, ws: false, w_color: "#089981",
  show_m_open: false, mhl: true, mmid: true, ms: false, m_color: "#f23645", htf_style: "Dotted", htf_width: 1, dow_labels: false, dow_yloc: "Bottom", dow_xloc: "Midnight", dow_hide_wknd: true,
  show_opens: true, open_history: "Most Recent", opens_input: "0930, blue, NY Open\n1200, orange, Midday\n1600, #ff0000, Close\n// 0000, yellow, Midnight", hz_style: "Dashed", hz_width: 1, def_hz_color: "#787b86",
  show_timestamps: true, v_history: "Most Recent", timestamps_input: "0930, green\n1200, orange\n1600, red\n// 0000, yellow", vl_style: "Dotted", vl_width: 1, def_vl_color: "#787b86",
  use_cutoff: false, cutoff: "1800-1801", gmt_tz: "America/New_York", lbl_size: "Tiny", tf_limit: 30,
};
/** What APEX starts with: only the session highs and lows, in black or white. */
export const KZP_START = {
  ...KZP_ORIGINAL, show_kz: false, kz1_color: "", kz2_color: "", kz3_color: "", kz5_color: "", use_alerts: false, show_data: false, show_pivot_stats: false, show_level_stats: false, show_dwm_stats: false,
  dhl: false, dmid: false, whl: false, wmid: false, mhl: false, mmid: false, show_opens: false, show_timestamps: false,
};

const NAMED = { black: "#363a45", white: "#ffffff", red: "#f23645", lime: "#00e676", green: "#4caf50", blue: "#2962ff", aqua: "#00bcd4", teal: "#089981", navy: "#311b92", purple: "#9c27b0", fuchsia: "#e040fb", maroon: "#880e4f", olive: "#808000", orange: "#ff9800", yellow: "#fdd835", silver: "#b2b5be", gray: "#787b86", grey: "#787b86" };
const toColor = (raw, base) => { const s = (raw || "").replace(/ /g, "").toLowerCase(); return /^#([0-9a-f]{6}|[0-9a-f]{8})$/.test(s) ? s.slice(0, 7) : NAMED[s] || base; };
const minuteOf = (raw) => { const s = raw.replace(/[ :]/g, "").padStart(4, "0"); const m = /^(\d\d)(\d\d)$/.exec(s); return m && +m[1] < 24 && +m[2] < 60 ? +m[1] * 60 + +m[2] : null; };
const rowsOf = (text) => text.split("\n").map((x) => x.trim()).filter((x) => x && !x.startsWith("//")).map((x) => x.split(",").map((y) => y.trim()));
const within = (min, [from, to]) => (from < to ? min >= from && min < to : min >= from || min < to);
const span = (s) => { const [from, to] = s.split("-").map((x) => +x.slice(0, 2) * 60 + +x.slice(2)); return [from, to || 1440]; };
const pct = (a) => `${Math.round((100 * a.success) / a.total)}%`;
const mean = (v) => v.reduce((s, x) => s + x, 0) / v.length;
const median = (v) => { const s = [...v].sort((x, y) => x - y), n = s.length; return n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2; };
const stdev = (v) => { const m = mean(v); return Math.sqrt(mean(v.map((x) => (x - m) ** 2))); };
const tracker = () => ({ history: [], success: 0, total: 0, hit: false });
const begin = (t, price) => { t.hit = false; t.total++; t.history.unshift(false); t.price = price; };
const score = (t, i = 0) => { t.success++; t.hit = true; t.history[i] = true; };

/** Problems in the typed lists, to show in the settings window. */
export function kzpProblems(o) {
  const bad = (text, ok) => rowsOf(text).filter((r) => !ok(r)).map((r) => r.join(", "));
  return [...bad(o.opens_input, (r) => minuteOf(r[0]) != null), ...bad(o.timestamps_input, (r) => minuteOf(r[0]) != null), ...bad(o.levels_input, (r) => +r[0] > 0)];
}

/** Everything the indicator draws for these candles. `always`: the market never closes, so its day starts at 00:00 UTC. */
export function kzp(bars, o, minutes, { always = false, fmt = String } = {}) {
  const out = { boxes: [], lines: [], vlines: [], labels: [], days: [], table: null, alerts: [] };
  if (!bars.length || minutes > o.tf_limit) return out;
  const gmt = /^GMT([+-]\d+)$/.exec(o.gmt_tz), local = (t) => t + (gmt ? +gmt[1] * 3600 : offset(t, "America/New_York"));
  const dateOf = (t) => new Date(local(t) * 1000).toLocaleDateString("en-GB", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" });
  const now = bars.at(-1).time, limit = o.max_days, right = o.label_side === "Right", past = o.ext_pivots === "Past Mitigation", newestOnly = o.ext_which === "Most Recent";
  const keep = (list, history, n = limit) => { if (history !== "Unlimited") while (list.length > (history === "Most Recent" ? 1 : n)) list.pop(); };
  const cut = span(o.cutoff), last = o.data_lookback;
  const suffix = { Average: " avg", Median: " med" }[o.range_measure] || "σ";
  const zones = KZ.filter((i) => o[`use_kz${i}`]).map((i) => ({
    name: o[`kz${i}_txt`], color: o[`kz${i}_color`], span: span(o[`kz${i}_session`]), list: [], ranges: [], range: null, pool: [], moves: [], open: null, sd: null, was: false, hi: tracker(), lo: tracker(), first: null,
    levels: o.show_levels ? rowsOf(o.levels_input).filter((r) => +r[0] > 0).map((r) => ({ mult: +r[0], color: toColor(r[1], o[`kz${i}_color`]), hi: tracker(), lo: tracker(), list: [], on: false })) : [],
  }));
  const measure = (z) => (o.range_measure === "Standard Deviation" ? z.sd : z.ranges.length ? (o.range_measure === "Average" ? mean : median)(z.ranges) : null);
  // Trading days, weeks and months.
  const dayOf = (t) => Math.floor((always ? t : t + offset(t, "America/New_York") + 7 * 3600) / 86400);
  const month = (d) => { const x = new Date(d * 86400000); return x.getUTCFullYear() * 12 + x.getUTCMonth(); };
  const periods = [["D", "Day", "d", (d) => d], ["W", "Week", "w", (d) => Math.floor((d + 3) / 7)], ["M", "Month", "m", month]].map(([tf, name, k, id]) => ({
    tf, name, id, color: o[`${k}_color`], useOpen: o[`show_${k}_open`], useHl: o[`${k}hl`], useMid: o[`${k}mid`], useSep: o[`${k}s`], cur: null, opens: [], levels: [], seps: [], hi: tracker(), lo: tracker(), key: null,
  }));
  const stamps = o.show_timestamps ? rowsOf(o.timestamps_input).map((r) => ({ at: minuteOf(r[0]), color: toColor(r[1], o.def_vl_color), list: [] })).filter((x) => x.at != null) : [];
  const opens = o.show_opens ? rowsOf(o.opens_input).map((r) => ({ at: minuteOf(r[0]), color: toColor(r[1], o.def_hz_color), text: r[2] || "", raw: r[0], list: [] })).filter((x) => x.at != null) : [];
  let weekday = null;

  bars.forEach((c, n) => {
    const { time, open, high, low, close } = c, newest = n === bars.length - 1;
    const at = local(time), min = Math.floor((((at % 86400) + 86400) % 86400) / 60), cutoff = o.use_cutoff && within(min, cut);
    const starts = (m) => (m - min + 1440) % 1440 < minutes; // that time falls in this candle

    for (const z of zones) {
      const t = within(min, z.span);
      if (t && !z.was) {
        if (z.moves.length) { z.pool.push(z.moves); z.moves = []; while (z.pool.length > last) z.pool.shift(); }
        const all = z.pool.flat();
        z.open = open; z.sd = all.length > 1 ? stdev(all) : null; z.first ??= time;
        z.list.unshift({ t0: time, t1: time, hi: high, lo: low, hiT: time, loT: time, hiEnd: time, loEnd: time, mdEnd: time, hiOn: true, loOn: true, stop: false });
        while (z.list.length > limit) z.list.pop();
        begin(z.hi); begin(z.lo);
        const m = measure(z);
        for (const l of z.levels) {
          l.on = m > 0;
          if (!l.on) continue;
          begin(l.hi, open + l.mult * m); begin(l.lo, open - l.mult * m);
          l.list.unshift({ t0: time, t1: time, hi: l.hi.price, lo: l.lo.price, hiOn: true, loOn: true });
          while (l.list.length > limit) l.list.pop();
        }
      }
      const s = z.list[0];
      if (t && s) {
        s.t1 = time;
        if (high > s.hi) { s.hi = high; s.hiT = time; }
        if (low < s.lo) { s.lo = low; s.loT = time; }
        s.hiEnd = s.loEnd = s.mdEnd = time;
        z.range = s.hi - s.lo;
      }
      if (!t && z.was && s) { z.ranges.unshift(z.range); if (z.ranges.length > last) z.ranges.pop(); }
      z.list.forEach((q, i) => {
        if (newestOnly && i) return;
        if ((past || q.hiOn) && !q.stop) q.hiEnd = time;
        if (high > q.hi && q.hiOn) { q.hiOn = false; q.hiHit = true; score(z.hi, i); if (newest && !i && o.show_pivots && o.use_alerts) out.alerts.push(`${z.name} high`); }
        if ((past || q.loOn) && !q.stop) q.loEnd = time;
        if (low < q.lo && q.loOn) { q.loOn = false; q.loHit = true; score(z.lo, i); if (newest && !i && o.show_pivots && o.use_alerts) out.alerts.push(`${z.name} low`); }
        if (!t && !q.stop) q.mdEnd = time;
        if (cutoff) { q.hiOn = q.loOn = false; q.stop = true; }
      });
      if (t) {
        z.moves.push(close - z.open);
        for (const l of z.levels) {
          if (!l.on) continue;
          const q = l.list[0]; q.t1 = time;
          if (q.hiOn && high >= q.hi) { q.hiOn = false; score(l.hi); }
          if (q.loOn && low <= q.lo) { q.loOn = false; score(l.lo); }
          if (cutoff) l.on = false;
        }
      }
      z.was = t;
    }

    const day = dayOf(time);
    for (const p of periods) {
      const key = p.id(day), fresh = p.key != null && key !== p.key;
      if (p.cur && p.opens[0]) p.opens[0].t1 = time;
      if (p.levels[0]) p.levels[0].t1 = time;
      if (fresh) {
        const prev = p.cur;
        p.cur = { o: open, h: high, l: low, t: time, prev };
        if (p.useSep) { p.seps.unshift(time); keep(p.seps, o.dwm_history); }
        if (p.useOpen) { p.opens.unshift({ t0: time, t1: time, price: open }); keep(p.opens, o.dwm_history); }
        // the first, half-seen period has no true high and low, so it is skipped
        if (p.useHl && prev.whole) { p.levels.unshift({ t0: time, t1: time, hi: prev.h, lo: prev.l, from: prev.t }); keep(p.levels, o.dwm_history); begin(p.hi); begin(p.lo); }
        p.cur.whole = true;
      } else if (!p.cur) p.cur = { o: open, h: high, l: low, t: time, whole: false };
      else { p.cur.h = Math.max(p.cur.h, high); p.cur.l = Math.min(p.cur.l, low); }
      p.key = key;
      const q = p.levels[0];
      if (q && !q.hiHit && high > q.hi) { q.hiHit = true; score(p.hi); if (newest && o.alert_HL) out.alerts.push(`P${p.tf}H`); }
      if (q && !q.loHit && low < q.lo) { q.loHit = true; score(p.lo); if (newest && o.alert_HL) out.alerts.push(`P${p.tf}L`); }
    }

    if (o.dow_labels && minutes < 1440) {
      const wd = new Date((at - (o.dow_xloc === "Midday" ? 43200 : 0)) * 1000).getUTCDay();
      if (weekday != null && wd !== weekday && !(o.dow_hide_wknd && (wd === 0 || wd === 6))) out.days.push({ t: time, text: ["SUNDAY", "MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY"][wd], top: o.dow_yloc === "Top" });
      weekday = wd;
    }
    for (const s of stamps) if (starts(s.at)) { s.list.unshift(time); keep(s.list, o.v_history); }
    for (const h of opens) {
      if (starts(h.at)) { h.list.unshift({ t0: time, t1: time, price: open, on: true }); keep(h.list, o.open_history); }
      else if (h.list[0]?.on) { h.list[0].t1 = time; if (cutoff) h.list[0].on = false; }
    }
  });

  // ---- shapes
  const size = o.lbl_size, line = (t0, t1, price, col, k) => out.lines.push({ t0, t1, price, color: col, style: o[`${k}_style`], width: o[`${k}_width`] });
  const label = (t, price, text, col, side = "right", tip = "") => out.labels.push({ t, price, text, color: col, side, size, tip });
  for (const z of zones) {
    const rate = (a) => (a.total ? `\n${pct(a)} hit over ${a.total} sessions, back to ${dateOf(z.first)}` : "");
    for (const q of z.list) {
      if (o.show_kz) out.boxes.push({ t0: q.t0, t1: q.t1, top: q.hi, bot: q.lo, color: z.color, alpha: 40, tip: z.name });
      if (o.show_pivots) {
        line(q.hiT, q.hiEnd, q.hi, z.color, "kzp"); line(q.loT, q.loEnd, q.lo, z.color, "kzp");
        if (o.show_midpoints) line(q.t0, q.mdEnd, (q.hi + q.lo) / 2, z.color, "kzm");
        if (o.show_labels) {
          label(right ? q.hiEnd : q.hiT, q.hi, `${z.name} High`, z.color, right && !q.hiHit ? "right" : "up", `${z.name} High: ${fmt(q.hi)}\n${dateOf(q.t0)}${rate(z.hi)}`);
          label(right ? q.loEnd : q.loT, q.lo, `${z.name} Low`, z.color, right && !q.loHit ? "right" : "down", `${z.name} Low: ${fmt(q.lo)}\n${dateOf(q.t0)}${rate(z.lo)}`);
        }
      }
    }
    for (const l of z.levels) for (const q of l.list) for (const [sign, price, a] of [["+", q.hi, l.hi], ["-", q.lo, l.lo]]) {
      line(q.t0, q.t1, price, l.color, "lv"); label(q.t1, price, `${sign}${l.mult}${suffix}`, l.color, "right", `${z.name} ${sign}${l.mult}${suffix}: ${fmt(price)}${rate(a)}`);
    }
  }
  const merged = []; // names at exactly the same price share one label
  for (const p of periods) {
    for (const t of p.seps) out.vlines.push({ t, color: p.color, style: o.htf_style, width: o.htf_width });
    const name = (q, price, text, i) => { const same = !i && merged.find((m) => m.price === price); if (same) same.text += ` / ${text}`; else { label(q.t1, price, text, p.color, "right", `${text}: ${fmt(price)}`); if (!i) merged.push(out.labels.at(-1)); } };
    p.opens.forEach((q, i) => { line(q.t0, q.t1, q.price, p.color, "htf"); name(q, q.price, `${p.tf} OPEN`, i); });
    p.levels.forEach((q, i) => {
      line(q.t0, q.t1, q.hi, p.color, "htf"); line(q.t0, q.t1, q.lo, p.color, "htf"); name(q, q.hi, `P${p.tf}H`, i); name(q, q.lo, `P${p.tf}L`, i);
      if (p.useMid) { line(q.t0, q.t1, (q.hi + q.lo) / 2, p.color, "htf"); name(q, (q.hi + q.lo) / 2, `P${p.tf}M`, i); }
    });
  }
  for (const s of stamps) for (const t of s.list) out.vlines.push({ t, color: s.color, style: o.vl_style, width: o.vl_width });
  for (const h of opens) for (const q of h.list) { line(q.t0, q.t1, q.price, h.color, "hz"); if (h.text) label(q.t1, q.price, h.text, h.color, "right", `${h.text}: ${fmt(q.price)}`); }

  // ---- data table
  if (o.show_data) {
    const pv = o.show_pivot_stats && o.show_pivots, dw = o.show_dwm_stats && periods.some((p) => p.useHl), lv = o.show_level_stats && o.show_levels && zones[0]?.levels.length;
    const recent = (a) => { const h = a.history.slice(0, last).reverse().map((x) => (x ? "🟩" : "🟥")); return h.map((x, i) => (i && i % 10 === 0 ? `\n${x}` : x)).join(""); };
    const stat = (a, col) => (a.total ? { t: pct(a), bg: a.hit ? col : null, tip: `${pct(a)} hit over ${a.total}, oldest to newest:\n${recent(a)}` } : { t: "-" });
    const rows = [[{ t: "" }, { t: "Range" }, ...(pv || dw ? [{ t: "High" }, { t: "Low" }] : []), ...(lv ? zones[0].levels.map((l) => ({ t: `±${l.mult}${suffix}` })) : [])]];
    for (const z of zones) if (z.list.length) {
      const m = measure(z);
      rows.push([{ t: z.name, bg: z.color, head: true }, { t: fmt(z.range), bg: m && z.range >= m ? z.color : null, tip: m ? `${Math.round((100 * z.range) / m)}% of the ${o.range_measure.toLowerCase()} (${fmt(m)}) of the last ${z.ranges.length} sessions` : "Not enough sessions yet" },
        ...(pv ? [stat(z.hi, z.color), stat(z.lo, z.color)] : dw ? [{ t: "" }, { t: "" }] : []),
        ...(lv ? z.levels.map((l) => (l.hi.total ? { t: `${pct(l.hi)} / ${pct(l.lo)}`, bg: l.hi.hit || l.lo.hit ? z.color : null } : { t: "-" })) : [])]);
    }
    if (dw) for (const p of periods) if (p.useHl && p.hi.total) {
      const r = p.cur.h - p.cur.l, before = p.cur.prev.h - p.cur.prev.l;
      rows.push([{ t: `P${p.tf}`, bg: p.color, head: true }, { t: fmt(r), bg: r >= before ? p.color : null, tip: `${Math.round((100 * r) / before)}% of the previous ${p.name.toLowerCase()}'s range` }, stat(p.hi, p.color), stat(p.lo, p.color)]);
    }
    out.table = { at: o.data_loc, size: o.data_size, rows };
  }
  return out;
}
