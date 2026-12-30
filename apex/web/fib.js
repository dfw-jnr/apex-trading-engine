// The Fibonacci retracement's settings: 24 levels with their own colours, lines, labels, background and text.
// A drawing keeps only what was chosen (d.fs, d.w, d.dash, d.one, d.ftext, d.tfs); the rest comes from START.

const BLUE = "#2962ff", RED = "#f23645", PINK = "#e91e63", ORANGE = "#ff9800", TEAL = "#00bcd4", PURPLE = "#9c27b0", GREEN = "#089981", GREY = "#787b86", VIOLET = "#673ab7";
// [shown, level, colour]; no colour is black on a light chart and white on a dark one
const LEVELS = [
  [true, 0, ""], [true, 1, ""], [true, 0.618, BLUE], [true, -0.27, BLUE], [true, 0.786, VIOLET], [false, 0.7, TEAL],
  [true, 0.5, GREY], [false, 1.618, BLUE], [false, 2.618, RED], [false, 3.618, PURPLE], [false, 4.236, PINK], [false, 1.272, ORANGE],
  [false, 1.414, RED], [false, 2.272, ORANGE], [false, 2.414, "#4caf50"], [false, 2, GREEN], [false, 3, TEAL], [false, 3.272, GREY],
  [false, 3.414, BLUE], [false, 4, RED], [false, 4.272, PURPLE], [false, 4.414, PINK], [false, 4.618, ORANGE], [false, 4.764, GREEN],
];
const START = { trend: true, trendC: VIOLET, trendDash: "dash", trendW: 2, ext: "none", bg: false, bgo: 15, rev: false, price: true, lev: true, as: "values", lh: "left", lvv: "middle", text: true, th: "center", tv: "middle", size: 12, log: false };

/** The levels of a drawing, each [shown, level, colour]. */
function table(d) {
  if (d.fs?.lv) return d.fs.lv;
  const lv = LEVELS.map((l) => [...l]);
  if (!d.lv) return lv;
  // drawn before the levels had their own settings: only its picked levels are remembered
  for (const l of lv) l[0] = d.lv.includes(l[1]);
  for (const v of d.lv.filter((v) => !lv.some((l) => l[1] === v))) { const free = lv.findLast((l) => !l[0]); if (free) { free[0] = true; free[1] = v; } }
  return lv;
}
export const fibLook = (d) => ({ ...START, ...d.fs, lv: table(d) });
/** The shown levels: { f, price, color }, from the lowest level to the highest. */
export function fibLevels(d, s = fibLook(d)) {
  const [from, to] = s.rev ? [d.a.p, d.b.p] : [d.b.p, d.a.p], log = s.log && from > 0 && to > 0;
  return s.lv.filter(([on]) => on).sort((m, n) => m[1] - n[1])
    .map(([, f, c]) => ({ f, price: log ? from * (to / from) ** f : from + (to - from) * f, color: d.one || c || "var(--text)" }));
}

// ---------------------------------------------------------------- the settings window
const line = (dash, w) => [{ k: dash, type: "pick", options: ["", "dash", "dot"], names: ["Solid", "Dashed", "Dotted"] }, { k: w, type: "pick", options: [1, 2, 3, 4], names: ["1 px", "2 px", "3 px", "4 px"] }];
const side = { type: "pick", options: ["left", "center", "right"], names: ["Left", "Center", "Right"] }, height = { type: "pick", options: ["top", "middle", "bottom"], names: ["Top", "Middle", "Bottom"] };
const level = (i) => [{ k: `on${i}`, type: "bool", label: `Show level ${i + 1}` }, { k: `v${i}`, type: "num", float: true, min: -50, max: 50, label: `Level ${i + 1}` }, { k: `c${i}`, type: "color", auto: "Black / white" }];
const pairs = Array.from({ length: LEVELS.length / 2 }, (_, i) => Object.assign([...level(2 * i), ...level(2 * i + 1)], { cls: "pair" }));
const STYLE = [["",
  [{ k: "trend", type: "bool", name: "Trendline" }, { k: "trendC", type: "color", auto: "Black / white" }, ...line("trendDash", "trendW")],
  ["Levels line", ...line("dash", "w")],
  ["Extend", { k: "ext", type: "pick", options: ["none", "left", "right", "both"], names: ["Don't extend", "Extend left", "Extend right", "Extend both ways"] }],
  ...pairs,
  ["Use one colour", { k: "one", type: "color", auto: "Each its own", many: true }],
  [{ k: "bg", type: "bool", name: "Background" }, { k: "bgo", type: "range", min: 5, max: 80, step: 5, label: "Background strength" }],
  [{ k: "rev", type: "bool", name: "Reverse" }],
  [{ k: "price", type: "bool", name: "Prices" }],
  [{ k: "lev", type: "bool", name: "Levels" }, { k: "as", type: "pick", options: ["values", "percents"], names: ["Values", "Percents"] }],
  ["Labels", { k: "lh", ...side }, { k: "lvv", ...height }],
  [{ k: "text", type: "bool", name: "Text" }, { k: "th", ...side }, { k: "tv", ...height }],
  ["", { k: "ftext", type: "text", max: 80, hint: "Add text", long: true }],
  ["Font size", { k: "size", type: "pick", options: [10, 11, 12, 14, 16, 20, 24, 28, 32, 40] }],
  [{ k: "log", type: "bool", name: "Fib levels based on log scale" }],
]];
const COORDS = [["", ...[["a", "Point 1"], ["b", "Point 2"]].map(([k, name]) => [name, { k: `${k}p`, type: "num", float: true, min: 1e-9, max: 1e9, price: true, label: `${name} price` }]).flatMap((r, i) => [r, ["", { k: `${"ab"[i]}t`, type: "when", label: `${r[0]} time` }]])]];
export const FIB_TABS = [["style", "Style", STYLE], ["coords", "Coordinates", COORDS], ["visibility", "Visibility"]];

const flat = (d) => {
  const { lv, ...s } = fibLook(d), v = { ...s, w: d.w || 2, dash: d.dash === true ? "dash" : d.dash || "", one: d.one || "" };
  lv.forEach(([on, f, c], i) => Object.assign(v, { [`on${i}`]: on, [`v${i}`]: f, [`c${i}`]: c }));
  return v;
};
/** The window's values for a drawing. */
export const fibSet = (d, dec, all) => ({ v: { ...flat(d), ftext: d.ftext || "", ap: +d.a.p.toFixed(dec), bp: +d.b.p.toFixed(dec), at: d.a.t, bt: d.b.t }, tfs: d.tfs || all, show: {} });
/** Puts the window's values on the drawing. The points move only when they were typed: they may have been dragged since. */
export function fibApply(d, set, was, all) {
  const v = set.v;
  d.fs = { ...Object.fromEntries(Object.keys(START).map((k) => [k, v[k]])), lv: LEVELS.map((_, i) => [v[`on${i}`], v[`v${i}`], v[`c${i}`]]) };
  d.w = v.w;
  delete d.lv;
  for (const [k, x] of [["dash", v.dash], ["one", v.one], ["ftext", v.ftext.trim()], ["tfs", set.tfs.length < all.length && set.tfs]]) if (x) d[k] = x; else delete d[k];
  for (const q of ["a", "b"]) for (const k of ["p", "t"]) if (v[q + k] !== was.v[q + k]) d[q] = { ...d[q], [k]: v[q + k] };
}
const CLASSIC = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
export const FIB_PRESETS = [["Normal look", flat({})], ["Classic levels", flat({ lv: CLASSIC, fs: { bg: true } })]];
export const fibTemplate = ({ name, ...look }) => [name, flat(look)];
