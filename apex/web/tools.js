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

// Free drawing like the brush, but wide and see-through.
export const FREE = new Set(["brush", "highlighter"]);
export const FREE_TOOLS = {
  highlighter: { name: "Highlighter", how: "draw freely over what matters", icon: '<path d="M4 16l3-3 6-9 3 2-6 9-3 3z"/><path d="M3 18h6" stroke-width="3" opacity=".5"/>' },
};
