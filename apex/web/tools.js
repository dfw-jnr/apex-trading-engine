// More drawing tools for the chart (apex/web/draw.js): each is a few points placed by dragging and tapping,
// and a function that draws it from those points. draw.js does the rest: placing, picking, moving a point,
// the floating style bar, remembered looks and the sync to the other devices.
//
// A tool: { name, how, icon, n (points; 0 = as many as you tap, finished with a double tap or Enter),
//           fill (it has a fill colour), draw(k) }
// draw(k) gets the points on screen (k.pts) and in prices and times (k.at), and small helpers to draw with.

const deg = (r) => (r * 180) / Math.PI;

/** The ends of a quadratic curve through p0 and p1 that bends toward c. */
const quad = ([x0, y0], [x1, y1], [cx, cy]) => `M${x0},${y0}Q${2 * cx - (x0 + x1) / 2},${2 * cy - (y0 + y1) / 2} ${x1},${y1}`;

export const TOOLS = {
  // ------------------------------------------------------------------ lines
  info: {
    name: "Info line", how: "drag between two points; it shows the change, the candles and the angle", n: 2,
    icon: '<path d="M3 15L15 5"/><circle cx="3" cy="15" r="1.6"/><circle cx="15" cy="5" r="1.6"/><rect x="11" y="12" width="7" height="5" rx="1"/>',
    draw(k) {
      const [[x0, y0], [x1, y1]] = k.pts, [a, b] = k.at;
      k.line(x0, y0, x1, y1);
      const diff = b.p - a.p, bars = Math.round((b.t - a.t) / k.step), ang = deg(Math.atan2(y0 - y1, x1 - x0));
      k.pill((x0 + x1) / 2, Math.max(y0, y1) + 30, [
        `${diff >= 0 ? "+" : "−"}${k.size(diff, a.p)} (${((Math.abs(diff) / a.p) * 100).toFixed(2)}%)`,
        `${Math.abs(bars)} candles, ${k.span(b.t - a.t)} · ${ang.toFixed(1)}°`,
      ]);
    },
  },
  angle: {
    name: "Trend angle", how: "drag from the start of the move; it shows the angle", n: 2,
    icon: '<path d="M3 16L16 5M3 16h14"/><path d="M9 16a6 6 0 0 0-1.2-3.6"/>',
    draw(k) {
      const [[x0, y0], [x1, y1]] = k.pts;
      k.line(x0, y0, x1, y1);
      const r = Math.min(60, Math.max(24, Math.hypot(x1 - x0, y1 - y0) / 3)), q = Math.atan2(y1 - y0, x1 - x0), right = x1 >= x0 ? 1 : -1;
      k.el("line", { x1: x0, y1: y0, x2: x0 + right * r * 1.4, y2: y0, class: "stroke mid" });
      const start = right > 0 ? 0 : Math.PI, ex = x0 + r * Math.cos(q), ey = y0 + r * Math.sin(q);
      const sweep = (q - start + 3 * Math.PI) % (2 * Math.PI) - Math.PI > 0 ? 1 : 0;
      k.el("path", { d: `M${x0 + right * r},${y0}A${r},${r} 0 0 ${sweep} ${ex},${ey}`, class: "stroke mid" });
      const ang = deg(Math.atan2(y0 - y1, Math.abs(x1 - x0)));
      k.label(x0 + right * (r + 8), y0 + (y1 < y0 ? -6 : 14), `${ang.toFixed(1)}°`, right > 0 ? "start" : "end");
    },
  },
  cross: {
    name: "Cross line", how: "tap a candle and a price", n: 1,
    icon: '<path d="M10 2v16M2 10h16"/><circle cx="10" cy="10" r="1.6"/>',
    draw(k) {
      const [[x, y]] = k.pts;
      k.line(0, y, k.W, y); k.line(x, 0, x, k.H);
      k.pill(k.W, y, [k.price(k.at[0].p)]);
      k.pill(x, k.H - 14, [k.stamp(k.at[0].t)]);
    },
  },

  // ------------------------------------------------------------------ channels
  regression: {
    name: "Regression trend", how: "drag across the candles to fit; the bands are two standard deviations", n: 2, fill: true,
    icon: '<path d="M2 12L18 4M2 17L18 9" stroke-dasharray="2 2"/><path d="M2 14.5L18 6.5"/>',
    draw(k) {
      const [a, b] = k.at, lo = Math.min(a.t, b.t), hi = Math.max(a.t, b.t);
      const c = k.bars.filter((x) => x.time >= lo && x.time <= hi);
      if (c.length < 3) return k.guide();
      const n = c.length, mx = (n - 1) / 2, my = c.reduce((s, x) => s + x.close, 0) / n;
      let sxy = 0, sxx = 0;
      c.forEach((x, i) => { sxy += (i - mx) * (x.close - my); sxx += (i - mx) ** 2; });
      const slope = sxx ? sxy / sxx : 0, at = (i) => my + slope * (i - mx);
      const sd = Math.sqrt(c.reduce((s, x, i) => s + (x.close - at(i)) ** 2, 0) / n);
      const xa = k.x(c[0].time), xb = k.x(c[n - 1].time);
      const y = (p) => k.y(p);
      const top = [y(at(0) + 2 * sd), y(at(n - 1) + 2 * sd)], mid = [y(at(0)), y(at(n - 1))], low = [y(at(0) - 2 * sd), y(at(n - 1) - 2 * sd)];
      if ([xa, xb, ...top, ...mid, ...low].some((v) => v == null)) return;
      k.fill("polygon", { points: `${xa},${top[0]} ${xb},${top[1]} ${xb},${low[1]} ${xa},${low[0]}`, class: "fillc" });
      k.hitFill("polygon", { points: `${xa},${top[0]} ${xb},${top[1]} ${xb},${low[1]} ${xa},${low[0]}` });
      k.line(xa, top[0], xb, top[1]); k.line(xa, low[0], xb, low[1]);
      k.el("line", { x1: xa, y1: mid[0], x2: xb, y2: mid[1], class: "stroke mid" });
    },
  },
  flat: {
    name: "Flat top/bottom", how: "drag the sloped side, then tap the flat side's price", n: 3, fill: true,
    icon: '<path d="M2 5h16M2 16L18 9"/>',
    draw(k) {
      const [[x0, y0], [x1, y1], [, y2]] = k.pts;
      const pts = `${x0},${y0} ${x1},${y1} ${x1},${y2} ${x0},${y2}`;
      k.fill("polygon", { points: pts, class: "fillc" }); k.hitFill("polygon", { points: pts });
      k.line(x0, y0, x1, y1); k.line(x0, y2, x1, y2);
    },
  },
  disjoint: {
    name: "Disjoint channel", how: "drag the first side, then tap where the second side starts", n: 3, fill: true,
    icon: '<path d="M2 4L18 9M2 16L18 11"/>',
    draw(k) {
      const [[x0, y0], [x1, y1], [, y2]] = k.pts, y3 = y2 - (y1 - y0);
      const pts = `${x0},${y0} ${x1},${y1} ${x1},${y3} ${x0},${y2}`;
      k.fill("polygon", { points: pts, class: "fillc" }); k.hitFill("polygon", { points: pts });
      k.line(x0, y0, x1, y1); k.line(x0, y2, x1, y3);
    },
  },

  // ------------------------------------------------------------------ shapes
  rotrect: {
    name: "Rotated rectangle", how: "drag one side, then tap to set the width", n: 3, fill: true,
    icon: '<path d="M3 12L11 3l6 5-8 9z"/>',
    draw(k) {
      const [[x0, y0], [x1, y1], [x2, y2]] = k.pts, len = Math.hypot(x1 - x0, y1 - y0) || 1;
      const nx = -(y1 - y0) / len, ny = (x1 - x0) / len, w = (x2 - x0) * nx + (y2 - y0) * ny;
      const pts = `${x0},${y0} ${x1},${y1} ${x1 + nx * w},${y1 + ny * w} ${x0 + nx * w},${y0 + ny * w}`;
      k.fill("polygon", { points: pts, class: "fillc" }); k.hitFill("polygon", { points: pts });
      k.el("polygon", { points: pts, class: "stroke" });
    },
  },
  circle: {
    name: "Circle", how: "drag from the centre out", n: 2, fill: true,
    icon: '<circle cx="10" cy="10" r="7"/>',
    draw(k) {
      const [[x0, y0], [x1, y1]] = k.pts, r = Math.hypot(x1 - x0, y1 - y0);
      k.fill("circle", { cx: x0, cy: y0, r, class: "fillc" }); k.hitFill("circle", { cx: x0, cy: y0, r });
      k.el("circle", { cx: x0, cy: y0, r, class: "stroke" });
    },
  },
  triangle: {
    name: "Triangle", how: "tap its three corners", n: 3, fill: true,
    icon: '<path d="M10 3l7.5 13h-15z"/>',
    draw(k) {
      const pts = k.pts.map(([x, y]) => `${x},${y}`).join(" ");
      k.fill("polygon", { points: pts, class: "fillc" }); k.hitFill("polygon", { points: pts });
      k.el("polygon", { points: pts, class: "stroke" });
    },
  },
  arc: {
    name: "Arc", how: "drag from end to end, then tap how far it bends", n: 3, fill: true,
    icon: '<path d="M3 15Q10 1 17 15z"/>',
    draw(k) {
      const [p0, p1, c] = k.pts, path = `${quad(p0, p1, c)}Z`;
      k.fill("path", { d: path, class: "fillc" }); k.hitFill("path", { d: path });
      k.el("path", { d: path, class: "stroke" });
    },
  },
  curve: {
    name: "Curve", how: "drag from end to end, then tap how far it bends", n: 3,
    icon: '<path d="M3 15Q10 1 17 15"/>',
    draw(k) { k.path(quad(...k.pts)); },
  },
  polyline: {
    name: "Polyline", how: "tap each corner; double tap (or Enter) to finish", n: 0,
    icon: '<path d="M2 15l5-9 4 6 7-9"/>',
    draw(k) { k.path(`M${k.pts.map(([x, y]) => `${x},${y}`).join("L")}`); },
  },
  path: {
    name: "Path", how: "tap each turn; double tap (or Enter) to finish; it ends in an arrow", n: 0,
    icon: '<path d="M2 16l6-6 4 3 6-7M14 6h4v4"/>',
    draw(k) {
      k.path(`M${k.pts.map(([x, y]) => `${x},${y}`).join("L")}`);
      const [x1, y1] = k.pts.at(-2), [x2, y2] = k.pts.at(-1);
      k.head(x1, y1, x2, y2);
    },
  },

  // ------------------------------------------------------------------ arrows
  marker: {
    name: "Arrow marker", how: "drag; a wide arrow points where you let go", n: 2, fill: true,
    icon: '<path d="M3 13l8-8V2l7 7-7 7v-3z" transform="rotate(-10 10 10)"/>',
    draw(k) {
      const [[x0, y0], [x1, y1]] = k.pts, L = Math.hypot(x1 - x0, y1 - y0) || 1, ux = (x1 - x0) / L, uy = (y1 - y0) / L;
      const head = Math.min(L * 0.45, 26), half = 5, wing = 13, bx = x1 - ux * head, by = y1 - uy * head, nx = -uy, ny = ux;
      const p = [[x0 + nx * half, y0 + ny * half], [bx + nx * half, by + ny * half], [bx + nx * wing, by + ny * wing], [x1, y1],
        [bx - nx * wing, by - ny * wing], [bx - nx * half, by - ny * half], [x0 - nx * half, y0 - ny * half]].map(([x, y]) => `${x},${y}`).join(" ");
      k.fill("polygon", { points: p, class: "fillc solid" }); k.hitFill("polygon", { points: p });
      k.el("polygon", { points: p, class: "stroke" });
    },
  },
};

// ------------------------------------------------------------------ Fibonacci, Gann and pitchforks
const LEVEL_INK = ["#787b86", "#f23645", "#ff9800", "#4caf50", "#089981", "#00bcd4", "#2962ff", "#9c27b0", "#e91e63", "#795548"];
const ink = (k, i) => (k.d.color ? k.c : LEVEL_INK[i % LEVEL_INK.length]); // one colour once you pick one
const RET = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
const EXT = [0, 0.382, 0.618, 1, 1.272, 1.618, 2, 2.618];
const FIBN = [0, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89];
const FAN = [0.236, 0.382, 0.5, 0.618, 0.786, 1];
const RATIO = [0, 0.25, 0.382, 0.5, 0.618, 0.75, 1];
const pct = (f) => `${+(f * 100).toFixed(1)}%`;

/** Lines fanning out of (x0,y0) through each point, carried on to the chart's edge. */
const rays = (k, x0, y0, through, names) => through.forEach(([x, y], i) => {
  const [, , x2, y2] = k.stretch(x0, y0, x, y, false);
  k.lvl(x0, y0, x2, y2, ink(k, i + 1));
  if (names?.[i]) k.label(x + 4, y - 4, names[i], "start", ink(k, i + 1));
});

/** A pitchfork from its three points, the handle starting at `o` (which the variants move). */
function fork(k, o) {
  const [, [bx, by], [cx, cy]] = k.pts, mx = (bx + cx) / 2, my = (by + cy) / 2, dx = mx - o[0], dy = my - o[1];
  if (!dx && !dy) return k.guide();
  const far = (k.W + k.H) * 4 / Math.hypot(dx, dy), go = (x, y) => [x + dx * far, y + dy * far];
  const [tbx, tby] = go(bx, by), [tcx, tcy] = go(cx, cy), [tmx, tmy] = go(mx, my);
  const area = `${bx},${by} ${tbx},${tby} ${tcx},${tcy} ${cx},${cy}`;
  k.fill("polygon", { points: area, class: "fillc" }); k.hitFill("polygon", { points: area });
  k.line(o[0], o[1], tmx, tmy); k.line(bx, by, tbx, tby); k.line(cx, cy, tcx, tcy);
  k.el("line", { x1: bx, y1: by, x2: cx, y2: cy, class: "stroke mid" });
  if (o !== k.pts[0]) k.el("line", { x1: k.pts[0][0], y1: k.pts[0][1], x2: o[0], y2: o[1], class: "stroke mid" });
}

Object.assign(TOOLS, {
  fibext: {
    name: "Trend-based Fib extension", how: "tap the start of the move, its end, then where the pullback ended", n: 3,
    icon: '<path d="M2 4h16M2 8h16M2 12h16" stroke-width="1.2"/><path d="M3 16l5-10 4 6" stroke-dasharray="2 2"/>',
    draw(k) {
      const [[x0, y0], [x1, y1], [x2, y2]] = k.pts, [a, b, c] = k.at;
      k.el("path", { d: `M${x0},${y0}L${x1},${y1}L${x2},${y2}`, class: "stroke mid" });
      const R = x2 + Math.max(80, Math.abs(x1 - x0));
      EXT.forEach((f, i) => {
        const p = c.p + (b.p - a.p) * f, y = k.y(p); if (y == null) return;
        k.lvl(x2, y, R, y, ink(k, i));
        k.label(R + 4, y + 4, `${f} (${k.price(p)})`, "start", ink(k, i));
      });
    },
  },
  fibchannel: {
    name: "Fib channel", how: "drag the first line, then tap to set the width", n: 3,
    icon: '<path d="M2 12L12 2M5 15L15 5M8 18L18 8" stroke-width="1.2"/>',
    draw(k) {
      const [[x0, y0], [x1, y1], [x2, y2]] = k.pts, frac = (x2 - x0) / ((x1 - x0) || 1), off = y2 - (y0 + (y1 - y0) * frac);
      [...RET, 1.618].forEach((f, i) => {
        const [sx, sy, ex, ey] = k.stretch(x0, y0 + off * f, x1, y1 + off * f, false);
        k.lvl(sx, sy, ex, ey, ink(k, i));
        k.label(x0 - 4, y0 + off * f + 4, `${f}`, "end", ink(k, i));
      });
    },
  },
  fibtime: {
    name: "Fib time zone", how: "drag across one unit of time; the lines follow 1, 2, 3, 5, 8, 13…", n: 2,
    icon: '<path d="M3 3v14M5 3v14M8 3v14M13 3v14" stroke-width="1.2"/>',
    draw(k) {
      const [a, b] = k.at, dt = b.t - a.t;
      if (!dt) return k.guide();
      FIBN.forEach((f, i) => {
        const x = k.x(a.t + dt * f); if (x == null || x < -20 || x > k.W + 20) return;
        k.lvl(x, 0, x, k.H, ink(k, i));
        k.label(x + 3, k.H - 24, `${f}`, "start", ink(k, i));
      });
    },
  },
  fibfan: {
    name: "Fib speed resistance fan", how: "drag from the start of the move to its end", n: 2,
    icon: '<path d="M3 17L17 3M3 17L17 8M3 17L17 13M3 17h14" stroke-width="1.2"/>',
    draw(k) {
      const [[x0, y0], [x1, y1]] = k.pts;
      k.el("rect", { x: Math.min(x0, x1), y: Math.min(y0, y1), width: Math.abs(x1 - x0), height: Math.abs(y1 - y0), class: "stroke mid", fill: "none" });
      rays(k, x0, y0, FAN.map((f) => [x1, y1 + (y0 - y1) * (1 - f)]), FAN.map(pct));
      rays(k, x0, y0, FAN.slice(0, -1).map((f) => [x0 + (x1 - x0) * f, y1]));
    },
  },
  fibtrendtime: {
    name: "Trend-based Fib time", how: "tap the start of the move, its end, then where to count from", n: 3,
    icon: '<path d="M8 3v14M12 3v14M17 3v14" stroke-width="1.2"/><path d="M2 15l3-8 3 5" stroke-dasharray="2 2"/>',
    draw(k) {
      const [a, b, c] = k.at, dt = b.t - a.t;
      k.el("path", { d: `M${k.pts.map(([x, y]) => `${x},${y}`).join("L")}`, class: "stroke mid" });
      if (!dt) return;
      [0, 0.382, 0.5, 0.618, 1, 1.382, 1.618, 2, 2.618].forEach((f, i) => {
        const x = k.x(c.t + dt * f); if (x == null || x < -20 || x > k.W + 20) return;
        k.lvl(x, 0, x, k.H, ink(k, i));
        k.label(x + 3, 14, `${f}`, "start", ink(k, i));
      });
    },
  },
  fibcircles: {
    name: "Fib circles", how: "drag from the centre out", n: 2,
    icon: '<circle cx="10" cy="10" r="3"/><circle cx="10" cy="10" r="5.5"/><circle cx="10" cy="10" r="8"/>',
    draw(k) {
      const [[x0, y0], [x1, y1]] = k.pts, r = Math.hypot(x1 - x0, y1 - y0);
      k.el("line", { x1: x0, y1: y0, x2: x1, y2: y1, class: "stroke mid" });
      [0.382, 0.5, 0.618, 1, 1.618, 2.618].forEach((f, i) => {
        k.el("circle", { cx: x0, cy: y0, r: r * f, class: "hit", fill: "none" });
        k.el("circle", { cx: x0, cy: y0, r: r * f, class: "stroke", style: `stroke:${ink(k, i + 1)}`, fill: "none" });
      });
    },
  },
  fibspiral: {
    name: "Fib spiral", how: "drag from the centre out; it grows by the golden ratio", n: 2,
    icon: '<path d="M10 10a1.5 1.5 0 0 1 1.5 1.5 3 3 0 0 1-3 3 4.5 4.5 0 0 1-4.5-4.5A6 6 0 0 1 10 4a7.5 7.5 0 0 1 7.5 7.5"/>',
    draw(k) {
      const [[x0, y0], [x1, y1]] = k.pts, R = Math.hypot(x1 - x0, y1 - y0), q0 = Math.atan2(y1 - y0, x1 - x0), phi = (1 + Math.sqrt(5)) / 2;
      const out = [];
      for (let q = -4 * Math.PI; q <= 2.5 * Math.PI; q += 0.08) {
        const r = R * phi ** (q / (Math.PI / 2));
        if (r > (k.W + k.H) * 2) break;
        out.push(`${x0 + r * Math.cos(q0 + q)},${y0 + r * Math.sin(q0 + q)}`);
      }
      k.path(`M${out.join("L")}`);
      k.el("line", { x1: x0, y1: y0, x2: x1, y2: y1, class: "stroke mid" });
    },
  },
  fibarcs: {
    name: "Fib speed resistance arcs", how: "drag from the start of the move to its end", n: 2,
    icon: '<path d="M3 17a14 14 0 0 1 14-14M7 17a10 10 0 0 1 10-10M11 17a6 6 0 0 1 6-6" stroke-width="1.2"/>',
    draw(k) {
      const [[x0, y0], [x1, y1]] = k.pts, r = Math.hypot(x1 - x0, y1 - y0), side = y0 > y1 ? 1 : 0;
      k.el("line", { x1: x0, y1: y0, x2: x1, y2: y1, class: "stroke mid" });
      [0.236, 0.382, 0.5, 0.618, 0.786, 1].forEach((f, i) => {
        const s = r * f, dp = `M${x1 - s},${y1}A${s},${s} 0 0 ${side} ${x1 + s},${y1}`;
        k.el("path", { d: dp, class: "hit" });
        k.el("path", { d: dp, class: "stroke", style: `stroke:${ink(k, i + 1)}` });
        k.label(x1 + 3, y1 + (side ? s : -s) + (side ? 12 : -4), pct(f), "start", ink(k, i + 1));
      });
    },
  },
  fibwedge: {
    name: "Fib wedge", how: "tap the point, then the end of each side", n: 3,
    icon: '<path d="M3 17L17 4M3 17L17 14M11 9.5a9 9 0 0 1 1.5 6M14 7a12 12 0 0 1 2 8" stroke-width="1.2"/>',
    draw(k) {
      const [[x0, y0], [x1, y1], [x2, y2]] = k.pts, r = Math.hypot(x1 - x0, y1 - y0), a1 = Math.atan2(y1 - y0, x1 - x0), a2 = Math.atan2(y2 - y0, x2 - x0);
      let sweep = a2 - a1; while (sweep > Math.PI) sweep -= 2 * Math.PI; while (sweep < -Math.PI) sweep += 2 * Math.PI;
      k.line(x0, y0, x1, y1); k.line(x0, y0, x0 + r * Math.cos(a2), y0 + r * Math.sin(a2));
      RET.slice(1).forEach((f, i) => {
        const s = r * f, e = [x0 + s * Math.cos(a1 + sweep), y0 + s * Math.sin(a1 + sweep)];
        const dp = `M${x0 + s * Math.cos(a1)},${y0 + s * Math.sin(a1)}A${s},${s} 0 0 ${sweep > 0 ? 1 : 0} ${e[0]},${e[1]}`;
        k.el("path", { d: dp, class: "hit" });
        k.el("path", { d: dp, class: "stroke", style: `stroke:${ink(k, i + 1)}` });
      });
    },
  },
  pitchfan: {
    name: "Pitchfan", how: "tap the start, then the two ends the fan spreads between", n: 3,
    icon: '<path d="M3 10L17 3M3 10l14 3.5M3 10h14M3 10l14 7" stroke-width="1.2"/>',
    draw(k) {
      const [[x0, y0], [x1, y1], [x2, y2]] = k.pts;
      k.el("line", { x1, y1, x2, y2, class: "stroke mid" });
      rays(k, x0, y0, RATIO.map((f) => [x1 + (x2 - x1) * f, y1 + (y2 - y1) * f]), RATIO.map(pct));
    },
  },

  gannbox: {
    name: "Gann box", how: "drag across the move; the grid splits price and time", n: 2, box: true,
    icon: '<rect x="3" y="3" width="14" height="14"/><path d="M3 10h14M10 3v14M3 17L17 3" stroke-width="1"/>',
    draw(k) {
      const [[x0, y0], [x1, y1]] = k.pts, [a, b] = k.at;
      const box = { x: Math.min(x0, x1), y: Math.min(y0, y1), width: Math.abs(x1 - x0), height: Math.abs(y1 - y0) };
      k.fill("rect", { ...box, class: "fillc" }); k.hitFill("rect", box);
      RATIO.forEach((f, i) => {
        const x = x0 + (x1 - x0) * f, y = y0 + (y1 - y0) * f;
        k.lvl(x, y0, x, y1, ink(k, i)); k.lvl(x0, y, x1, y, ink(k, i));
        k.label(x, Math.max(y0, y1) + 14, `${f}`, "middle", ink(k, i));
        k.label(Math.max(x0, x1) + 4, y + 4, `${f} (${k.price(a.p + (b.p - a.p) * f)})`, "start", ink(k, i));
      });
      k.el("line", { x1: x0, y1: y0, x2: x1, y2: y1, class: "stroke mid" });
      k.el("line", { x1: x0, y1, x2: x1, y2: y0, class: "stroke mid" });
    },
  },
  gannsqfixed: {
    name: "Gann square fixed", how: "drag its width; it stays a square on screen", n: 2,
    icon: '<rect x="3" y="3" width="14" height="14"/><path d="M3 17L17 3M3 17L17 10M3 17l7-14" stroke-width="1"/>',
    draw(k) {
      const [[x0, y0], [x1, y1]] = k.pts, s = Math.abs(x1 - x0), dx = Math.sign(x1 - x0) || 1, dy = y1 <= y0 ? -1 : 1;
      const X = x0 + dx * s, Y = y0 + dy * s;
      k.fill("rect", { x: Math.min(x0, X), y: Math.min(y0, Y), width: s, height: s, class: "fillc" });
      k.hitFill("rect", { x: Math.min(x0, X), y: Math.min(y0, Y), width: s, height: s });
      [0, 0.25, 0.5, 0.75, 1].forEach((f, i) => { k.lvl(x0 + dx * s * f, y0, x0 + dx * s * f, Y, ink(k, i)); k.lvl(x0, y0 + dy * s * f, X, y0 + dy * s * f, ink(k, i)); });
      [1 / 8, 1 / 4, 1 / 3, 1 / 2, 1, 2, 3, 4, 8].forEach((r, i) => {
        const [ex, ey] = r <= 1 ? [X, y0 + dy * s * r] : [x0 + dx * s / r, Y];
        k.el("line", { x1: x0, y1: y0, x2: ex, y2: ey, class: "stroke mid", style: `stroke:${ink(k, i + 1)}` });
      });
    },
  },
  gannsquare: {
    name: "Gann square", how: "drag across the move; the angles fan from its corner", n: 2,
    icon: '<rect x="3" y="3" width="14" height="14"/><path d="M3 17L17 3M3 17L17 10M3 17l7-14M3 17a14 14 0 0 1 14-14" stroke-width="1"/>',
    draw(k) {
      const [[x0, y0], [x1, y1]] = k.pts;
      const box = { x: Math.min(x0, x1), y: Math.min(y0, y1), width: Math.abs(x1 - x0), height: Math.abs(y1 - y0) };
      k.fill("rect", { ...box, class: "fillc" }); k.hitFill("rect", box);
      k.el("rect", { ...box, class: "stroke", fill: "none" });
      [1 / 8, 1 / 4, 1 / 3, 1 / 2, 1, 2, 3, 4, 8].forEach((r, i) => {
        const [ex, ey] = r <= 1 ? [x1, y0 + (y1 - y0) * r] : [x0 + (x1 - x0) / r, y1];
        k.lvl(x0, y0, ex, ey, ink(k, i + 1));
      });
      [0.5, 1].forEach((f) => {
        const rx = Math.abs(x1 - x0) * f, ry = Math.abs(y1 - y0) * f;
        k.el("path", { d: `M${x0 + Math.sign(x1 - x0) * rx},${y0}A${rx},${ry} 0 0 ${(x1 > x0) === (y1 > y0) ? 1 : 0} ${x0},${y0 + Math.sign(y1 - y0) * ry}`, class: "stroke mid" });
      });
    },
  },

  pitchfork: {
    name: "Pitchfork", how: "tap the start of the move, then the high and the low after it", n: 3, fill: true,
    icon: '<path d="M2 10h6M8 4v12M8 4h10M8 16h10M8 10h10"/>',
    draw(k) { fork(k, k.pts[0]); },
  },
  schiff: {
    name: "Schiff pitchfork", how: "like the pitchfork; its handle starts halfway up the first swing", n: 3, fill: true,
    icon: '<path d="M2 13l6-3M8 4v12M8 4h10M8 16h10M8 10h10"/>',
    draw(k) { const [[x0, y0], [, y1]] = k.pts; fork(k, [x0, (y0 + y1) / 2]); },
  },
  modschiff: {
    name: "Modified Schiff pitchfork", how: "like the pitchfork; its handle starts halfway along the first swing", n: 3, fill: true,
    icon: '<path d="M3 14l5-4M8 4v12M8 4h10M8 16h10M8 10h10"/>',
    draw(k) { const [[x0, y0], [x1, y1]] = k.pts; fork(k, [(x0 + x1) / 2, (y0 + y1) / 2]); },
  },
  insidefork: {
    name: "Inside pitchfork", how: "like the pitchfork; its handle starts halfway to the middle of the other two", n: 3, fill: true,
    icon: '<path d="M5 10h3M8 6v8M8 6h10M8 14h10M8 10h10"/>',
    draw(k) { const [[x0, y0], [x1, y1], [x2, y2]] = k.pts; fork(k, [(x0 + (x1 + x2) / 2) / 2, (y0 + (y1 + y2) / 2) / 2]); },
  },
});

// ------------------------------------------------------------------ patterns, Elliott waves, cycles, forecasting, volume
/** Lines through every point, each named beside it (above a peak, below a trough); some corners filled. */
function pattern(k, names, fills = [], wave = false) {
  const P = k.pts;
  fills.forEach((t) => { const pts = t.map((i) => P[i].join(",")).join(" "); k.fill("polygon", { points: pts, class: "fillc" }); k.hitFill("polygon", { points: pts }); });
  k.path(`M${P.map(([x, y]) => `${x},${y}`).join("L")}`);
  P.forEach(([x, y], i) => {
    if (!names[i]) return;
    const prev = P[i - 1]?.[1] ?? P[i + 1]?.[1] ?? y, next = P[i + 1]?.[1] ?? prev, top = y <= prev && y <= next;
    k.label(x, top ? y - 8 : y + 16, wave ? `(${names[i]})` : names[i], "middle");
  });
}
/** A dashed line between two points with the ratio of two moves written on it. */
function ratio(k, i, j, r) {
  const [[x1, y1], [x2, y2]] = [k.pts[i], k.pts[j]];
  k.el("line", { x1, y1, x2, y2, class: "stroke mid" });
  if (Number.isFinite(r)) k.label((x1 + x2) / 2, (y1 + y2) / 2 - 4, r.toFixed(3), "middle");
}
const move = (k, i, j) => Math.abs(k.at[j].p - k.at[i].p);
const harmonic = (names) => (k) => {
  pattern(k, names, [[0, 1, 2], [2, 3, 4]]);
  ratio(k, 0, 2, move(k, 1, 2) / move(k, 0, 1)); ratio(k, 1, 3, move(k, 2, 3) / move(k, 1, 2));
  ratio(k, 2, 4, move(k, 3, 4) / move(k, 2, 3)); ratio(k, 0, 4, move(k, 1, 4) / move(k, 0, 1));
};
const elliott = (names) => ({ n: names.length, draw: (k) => pattern(k, names, [], true) });

/** One made-up candle, drawn see-through so it reads as a projection and not as real prices. */
const ghost = (k, x, w, o, h, l, c) => {
  const [yo, yh, yl, yc] = [o, h, l, c].map((p) => k.y(p));
  if ([yo, yh, yl, yc].some((v) => v == null)) return;
  const up = c >= o, cls = `ghost ${up ? "up" : "down"}`;
  k.el("line", { x1: x, y1: yh, x2: x, y2: yl, class: cls });
  k.el("rect", { x: x - w / 2, y: Math.min(yo, yc), width: w, height: Math.max(1, Math.abs(yc - yo)), class: cls });
};
/** How wide a candle is on screen around time t. */
const barWidth = (k, t) => {
  const a = k.x(t), b = k.x(t + k.step);
  return a != null && b != null ? Math.min(24, Math.max(1, Math.abs(b - a) * 0.7)) : 5;
};
/** The candles as the chart shows them: grouped into the timeframe on screen. */
const shown = (k, list) => {
  const out = [];
  for (const b of list) {
    const t = Math.floor(b.time / k.step) * k.step, last = out.at(-1);
    if (last && last.time === t) { last.high = Math.max(last.high, b.high); last.low = Math.min(last.low, b.low); last.close = b.close; last.volume = (last.volume || 0) + (b.volume || 0); }
    else out.push({ ...b, time: t });
  }
  return out;
};

/** Volume at each price between two times, as bars sideways from x0. */
// A volume profile as the big chart platforms draw it: a faint box over the range, rows of up (teal) and down
// (pink) volume from its left edge, the value area strong and the rest light, and the most traded price (POC).
// Counted once per change of range, candles or settings, not on every redraw.
const vpKept = new Map();
function vpCount(k, t0, t1, N, vaPct) {
  const last = k.bars.at(-1), key = `${t0}|${t1}|${N}|${vaPct}|${k.step}|${k.bars.length}|${last?.time}|${last?.close}|${last?.volume}`;
  const kept = vpKept.get(k.d.id);
  if (kept?.key === key) return kept.v;
  const c = shown(k, k.bars.filter((b) => b.time >= Math.min(t0, t1) && b.time <= Math.max(t0, t1)));
  let v = null;
  if (c.length >= 2) {
    let lo = Infinity, hi = -Infinity;
    for (const b of c) { if (b.low < lo) lo = b.low; if (b.high > hi) hi = b.high; }
    const step = (hi - lo) / N || 1, up = new Array(N).fill(0), dn = new Array(N).fill(0);
    for (const b of c) {
      // the candle's volume spread over its high-low, row by row; up when it closed at or above its open
      const vol = b.volume || 1, span = b.high - b.low, rows = b.close >= b.open ? up : dn;
      const i0 = Math.max(0, Math.min(N - 1, Math.floor((b.low - lo) / step))), i1 = Math.max(0, Math.min(N - 1, Math.floor((b.high - lo) / step)));
      for (let i = i0; i <= i1; i++) {
        const part = span > 0 ? (Math.min(b.high, lo + (i + 1) * step) - Math.max(b.low, lo + i * step)) / span : 1 / (i1 - i0 + 1);
        rows[i] += vol * Math.max(0, part);
      }
    }
    const tot = up.map((u, i) => u + dn[i]), all = tot.reduce((x, y) => x + y, 0), poc = tot.indexOf(Math.max(...tot));
    // the value area: out from the POC, the busier neighbour first, until it holds vaPct of the volume
    let a = poc, z = poc, inside = tot[poc];
    while (inside < (all * vaPct) / 100 && (a > 0 || z < N - 1)) {
      const below = a > 0 ? tot[a - 1] : -1, above = z < N - 1 ? tot[z + 1] : -1;
      if (above >= below) inside += tot[++z]; else inside += tot[--a];
    }
    v = { lo, hi, step, up, dn, tot, most: tot[poc] || 1, poc, va: [a, z] };
  }
  vpKept.set(k.d.id, { key, v });
  return v;
}
function profile(k, t0, t1, x0, x1) {
  const d = k.d, N = d.rows || 24, v = vpCount(k, t0, t1, N, d.va || 70);
  if (!v) return k.guide();
  const yHi = k.y(v.hi), yLo = k.y(v.lo); if (yHi == null || yLo == null) return;
  const L = Math.min(x0, x1), R = Math.max(x0, x1), width = Math.max(30, (R - L) * 0.3);
  const upC = d.upc || "#22a8c4", dnC = d.dnc || "#ec5b93";
  // the faint box over the whole range, which is also what you pick it by
  k.fill("rect", { x: L, y: yHi, width: R - L, height: yLo - yHi, class: "fillc vpbox" }, `;fill:color-mix(in srgb, ${upC} 7%, transparent)`);
  k.hitFill("rect", { x: L, y: yHi, width: R - L, height: yLo - yHi });
  for (let i = 0; i < N; i++) {
    const ya = k.y(v.lo + i * v.step), yb = k.y(v.lo + (i + 1) * v.step); if (ya == null || yb == null) continue;
    const y = Math.min(ya, yb) + 0.5, h = Math.max(1, Math.abs(yb - ya) - 1), inVa = i >= v.va[0] && i <= v.va[1];
    const wu = width * (v.up[i] / v.most), wd = width * (v.dn[i] / v.most), op = inVa ? 75 : 32;
    if (wu > 0.3) k.fill("rect", { x: L, y, width: wu, height: h, class: "fillc vp" }, `;fill:color-mix(in srgb, ${upC} ${op}%, transparent)`);
    if (wd > 0.3) k.fill("rect", { x: L + wu, y, width: wd, height: h, class: "fillc vp" }, `;fill:color-mix(in srgb, ${dnC} ${op}%, transparent)`);
  }
  if (!d.nopoc) {
    const price = v.lo + (v.poc + 0.5) * v.step, yp = k.y(price);
    if (yp != null) { k.lvl(L, yp, R, yp, d.pocc || "#f23645"); k.tag(yp, k.price(price), d.pocc || "#f23645"); }
  }
  // the two anchors sit on the box's corners
  k.handleAt(0, x0 <= x1 ? L : R, yHi); k.handleAt(1, x0 <= x1 ? R : L, yLo);
}

Object.assign(TOOLS, {
  xabcd: { name: "XABCD pattern", how: "tap X, A, B, C and D", n: 5, fill: true, icon: '<path d="M2 15l4-11 4 7 3-5 5 9z" stroke-width="1.2"/>', draw: harmonic(["X", "A", "B", "C", "D"]) },
  cypher: { name: "Cypher pattern", how: "tap X, A, B, C and D", n: 5, fill: true, icon: '<path d="M2 16l4-12 3 6 4-8 5 13z" stroke-width="1.2"/>', draw: harmonic(["X", "A", "B", "C", "D"]) },
  abcd: {
    name: "ABCD pattern", how: "tap A, B, C and D", n: 4, icon: '<path d="M2 16l5-12 5 7 6-8" stroke-width="1.2"/>',
    draw(k) { pattern(k, ["A", "B", "C", "D"]); ratio(k, 0, 2, move(k, 1, 2) / move(k, 0, 1)); ratio(k, 1, 3, move(k, 2, 3) / move(k, 1, 2)); },
  },
  hs: {
    name: "Head and shoulders", how: "tap the seven turns: start, left shoulder, dip, head, dip, right shoulder, end", n: 7, fill: true,
    icon: '<path d="M1 16l3-7 3 4 3-10 3 10 3-4 3 7" stroke-width="1.2"/>',
    draw(k) {
      pattern(k, ["", "Left shoulder", "", "Head", "", "Right shoulder", ""], [[1, 2, 3, 4, 5].map((i) => i)].map(() => [2, 3, 4]));
      const [[x2, y2], [x4, y4]] = [k.pts[2], k.pts[4]], [sx, sy, ex, ey] = k.stretch(x2, y2, x4, y4, true);
      k.el("line", { x1: sx, y1: sy, x2: ex, y2: ey, class: "stroke mid" });
      k.label(k.pts[6][0] + 4, k.pts[6][1], "Neckline", "start");
    },
  },
  tripattern: {
    name: "Triangle pattern", how: "tap A, B, C and D where price turns", n: 4, fill: true, icon: '<path d="M2 4l16 6L2 16M2 4l4 11 4-8 4 5" stroke-width="1.2"/>',
    draw(k) {
      const [[ax, ay], [bx, by], [cx, cy], [dx, dy]] = k.pts;
      const [, , e1x, e1y] = k.stretch(ax, ay, cx, cy, false), [, , e2x, e2y] = k.stretch(bx, by, dx, dy, false);
      const pts = `${ax},${ay} ${cx},${cy} ${dx},${dy} ${bx},${by}`;
      k.fill("polygon", { points: pts, class: "fillc" });
      pattern(k, ["A", "B", "C", "D"]);
      k.el("line", { x1: cx, y1: cy, x2: e1x, y2: e1y, class: "stroke mid" }); k.el("line", { x1: dx, y1: dy, x2: e2x, y2: e2y, class: "stroke mid" });
      k.line(ax, ay, cx, cy); k.line(bx, by, dx, dy);
    },
  },
  threedrives: {
    name: "Three drives pattern", how: "tap the start, then each drive and pullback", n: 7, icon: '<path d="M1 17l3-5 2 2 4-7 2 2 4-7 2 2" stroke-width="1.2"/>',
    draw(k) { pattern(k, ["", "Drive 1", "", "Drive 2", "", "Drive 3", ""]); ratio(k, 1, 3, move(k, 2, 3) / move(k, 0, 1)); ratio(k, 3, 5, move(k, 4, 5) / move(k, 2, 3)); },
  },

  eimpulse: { name: "Elliott impulse wave (12345)", how: "tap where the move starts, then waves 1 to 5", icon: '<path d="M1 16l3-6 3 3 5-10 3 5 4-5" stroke-width="1.2"/>', ...elliott(["", "1", "2", "3", "4", "5"]) },
  ecorrection: { name: "Elliott correction wave (ABC)", how: "tap where it starts, then A, B and C", icon: '<path d="M2 4l6 10 4-5 6 8" stroke-width="1.2"/>', ...elliott(["", "A", "B", "C"]) },
  etriangle: { name: "Elliott triangle wave (ABCDE)", how: "tap where it starts, then A to E", icon: '<path d="M1 10l4-7 3 12 3-9 3 6 3-4 2 2" stroke-width="1.2"/>', ...elliott(["", "A", "B", "C", "D", "E"]) },
  edouble: { name: "Elliott double combo wave (WXY)", how: "tap where it starts, then W, X and Y", icon: '<path d="M2 4l5 9 4-5 6 9" stroke-width="1.2"/>', ...elliott(["", "W", "X", "Y"]) },
  etriple: { name: "Elliott triple combo wave (WXYXZ)", how: "tap where it starts, then W, X, Y, X and Z", icon: '<path d="M1 3l4 7 3-4 3 7 3-4 4 8" stroke-width="1.2"/>', ...elliott(["", "W", "X", "Y", "X", "Z"]) },

  cyclic: {
    name: "Cyclic lines", how: "drag across one cycle; the lines repeat it", n: 2, icon: '<path d="M3 3v14M8 3v14M13 3v14M18 3v14" stroke-width="1.2"/>',
    draw(k) {
      const [a, b] = k.at, dt = Math.abs(b.t - a.t);
      if (!dt) return k.guide();
      for (let i = 0, x; i < 400 && (x = k.x(Math.min(a.t, b.t) + i * dt)) != null && x < k.W + 10; i++) if (x > -10) k.line(x, 0, x, k.H);
    },
  },
  timecycles: {
    name: "Time cycles", how: "drag across one cycle; arcs repeat it", n: 2, icon: '<path d="M1 15a4 4 0 0 1 8 0 4 4 0 0 1 8 0" stroke-width="1.2"/>',
    draw(k) {
      const [[x0, y0], [x1, y1]] = k.pts, w = Math.abs(x1 - x0), h = Math.max(12, Math.abs(y1 - y0)) , up = y1 <= y0 ? 0 : 1;
      if (w < 3) return k.guide();
      let dp = ""; for (let x = Math.min(x0, x1), i = 0; x < k.W + w && i < 300; x += w, i++) dp += `M${x},${y0}A${w / 2},${h} 0 0 ${up ? 0 : 1} ${x + w},${y0}`;
      k.path(dp);
    },
  },
  sine: {
    name: "Sine line", how: "drag from a trough to the next crest", n: 2, icon: '<path d="M1 10c2.5-8 5.5-8 8 0s5.5 8 8 0" stroke-width="1.2"/>',
    draw(k) {
      const [[x0, y0], [x1, y1]] = k.pts, half = x1 - x0 || 1, mid = (y0 + y1) / 2, amp = (y0 - y1) / 2, out = [];
      for (let x = 0; x <= k.W; x += 3) out.push(`${x},${mid + amp * Math.cos(((x - x0) / half) * Math.PI)}`);
      k.path(`M${out.join("L")}`);
    },
  },

  forecast: {
    name: "Position forecast", how: "drag from where price is to where you think it goes", n: 2, icon: '<path d="M3 15l12-9" stroke-dasharray="2 2"/><path d="M11 5h5v5"/>',
    draw(k) {
      const [[x0, y0], [x1, y1]] = k.pts, [a, b] = k.at, d = b.p - a.p;
      k.el("line", { x1: x0, y1: y0, x2: x1, y2: y1, class: "hit" });
      k.el("line", { x1: x0, y1: y0, x2: x1, y2: y1, class: "stroke", style: "stroke-dasharray:6 4" });
      k.head(x0, y0, x1, y1);
      k.pill(x1, y1 + (d >= 0 ? -22 : 22), [`${d >= 0 ? "+" : "−"}${k.size(d, a.p)} (${((Math.abs(d) / a.p) * 100).toFixed(2)}%)`, `by ${k.stamp(b.t)}`], d >= 0 ? "reward" : "risk");
    },
  },
  barspattern: {
    name: "Bars pattern", how: "drag across candles; a see-through copy carries on after them", n: 2, icon: '<path d="M4 6v8M7 4v6M10 8v8" /><path d="M13 6v8M16 4v6" opacity=".45"/>',
    draw(k) {
      const [a, b] = k.at, lo = Math.min(a.t, b.t), hi = Math.max(a.t, b.t), c = shown(k, k.bars.filter((x) => x.time >= lo && x.time <= hi));
      if (c.length < 2) return k.guide();
      const shift = c.at(-1).close - c[0].open, span = hi - lo + k.step, w = barWidth(k, c[0].time);
      const xa = k.x(lo), xb = k.x(hi), ya = k.y(Math.max(...c.map((x) => x.high))), yb = k.y(Math.min(...c.map((x) => x.low)));
      if ([xa, xb, ya, yb].every((v) => v != null)) { k.el("rect", { x: xa, y: ya, width: xb - xa, height: yb - ya, class: "stroke mid", fill: "none" }); k.hitFill("rect", { x: xa, y: ya, width: xb - xa, height: yb - ya }); }
      for (const x of c) { const X = k.x(x.time + span); if (X != null) ghost(k, X, w, x.open + shift, x.high + shift, x.low + shift, x.close + shift); }
    },
  },
  ghostfeed: {
    name: "Ghost feed", how: "tap the path you expect; see-through candles follow it; double tap to finish", n: 0,
    icon: '<path d="M4 12v5M8 8v6M12 5v6M16 7v5" opacity=".5"/><path d="M2 15l6-6 4-3 6 2" stroke-dasharray="2 2"/>',
    draw(k) {
      const w = barWidth(k, k.at[0].t);
      for (let s = 1; s < k.at.length; s++) {
        const a = k.at[s - 1], b = k.at[s], n = Math.max(1, Math.round(Math.abs(b.t - a.t) / k.step));
        for (let i = 0; i < n; i++) {
          const o = a.p + ((b.p - a.p) * i) / n, c = a.p + ((b.p - a.p) * (i + 1)) / n, wick = Math.abs(c - o) * 0.6 + Math.abs(b.p - a.p) * 0.02;
          const X = k.x(a.t + ((b.t - a.t) * (i + 0.5)) / n); if (X != null) ghost(k, X, w, o, Math.max(o, c) + wick, Math.min(o, c) - wick, c);
        }
      }
      k.el("path", { d: `M${k.pts.map(([x, y]) => `${x},${y}`).join("L")}`, class: "hit" });
    },
  },
  sector: {
    name: "Sector", how: "tap the centre, then the two edges", n: 3, fill: true, icon: '<path d="M4 16L16 6M4 16h13M16 6a12 12 0 0 1 1 10"/>',
    draw(k) {
      const [[x0, y0], [x1, y1], [x2, y2]] = k.pts, r = Math.hypot(x1 - x0, y1 - y0), a2 = Math.atan2(y2 - y0, x2 - x0), a1 = Math.atan2(y1 - y0, x1 - x0);
      let sw = a2 - a1; while (sw > Math.PI) sw -= 2 * Math.PI; while (sw < -Math.PI) sw += 2 * Math.PI;
      const ex = x0 + r * Math.cos(a2), ey = y0 + r * Math.sin(a2), dp = `M${x0},${y0}L${x1},${y1}A${r},${r} 0 0 ${sw > 0 ? 1 : 0} ${ex},${ey}Z`;
      k.fill("path", { d: dp, class: "fillc" }); k.hitFill("path", { d: dp }); k.el("path", { d: dp, class: "stroke" });
    },
  },

  fixedvp: {
    name: "Fixed range volume profile", how: "drag across the candles to count", n: 2, icon: '<path d="M3 4h6M3 7h10M3 10h14M3 13h8M3 16h4" stroke-width="1.8"/>',
    draw(k) { const [[x0], [x1]] = k.pts; profile(k, k.at[0].t, k.at[1].t, x0, x1); },
  },
  anchoredvp: {
    name: "Anchored volume profile", how: "tap the candle to count from", n: 1, icon: '<path d="M3 3v14M5 5h5M5 8h9M5 11h12M5 14h6" stroke-width="1.6"/>',
    draw(k) { const [[x0]] = k.pts, t1 = k.bars.at(-1)?.time ?? k.at[0].t; profile(k, k.at[0].t, t1, x0, Math.max(x0 + 60, k.x(t1) ?? k.W)); },
  },
});

// Icons to stamp on the chart.
["🚀", "🔥", "⭐", "✅", "❌", "⚠️", "💰", "📌", "🎯", "👀"].forEach((e, i) => {
  TOOLS[`em${i + 1}`] = {
    name: `Icon ${e}`, how: "tap where it goes", n: 1,
    icon: `<text x="10" y="15" text-anchor="middle" font-size="13" stroke="none" fill="currentColor">${e}</text>`,
    draw(k) { const [[x, y]] = k.pts; const t = k.label(x, y + 9, e, "middle"); t.style.fontSize = `${(k.d.size || 14) * 1.6}px`; t.classList.add("hit-fill", "emoji"); },
  };
});

// Any emoji from the picker, stamped on the chart: drag it to move it, its corner handle to size it.
TOOLS.emoji = {
  name: "Emoji", how: "pick an emoji, then tap where it goes", n: 1, resize: true,
  icon: '<circle cx="10" cy="10" r="7"/><path d="M7 12.2c1.6 1.6 4.4 1.6 6 0"/><circle cx="7.6" cy="8.2" r=".6" fill="currentColor"/><circle cx="12.4" cy="8.2" r=".6" fill="currentColor"/>',
  draw(k) {
    const [[x, y]] = k.pts, f = (k.d.size || 24) * 1.25;
    const t = k.label(x, y + f * 0.36, k.d.e || "🙂", "middle"); t.style.fontSize = `${f}px`; t.classList.add("emoji");
    k.el("rect", { x: x - f / 2, y: y - f / 2, width: f, height: f, class: "hit-fill invisible" });
    k.resize = [x + f / 2, y + f / 2];
  },
};

// Free drawing like the brush, but wide and see-through.
export const FREE = new Set(["brush", "highlighter"]);
export const FREE_TOOLS = {
  highlighter: { name: "Highlighter", how: "draw freely over what matters", icon: '<path d="M4 16l3-3 6-9 3 2-6 9-3 3z"/><path d="M3 18h6" stroke-width="3" opacity=".5"/>' },
};
