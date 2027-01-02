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

// Free drawing like the brush, but wide and see-through.
export const FREE = new Set(["brush", "highlighter"]);
export const FREE_TOOLS = {
  highlighter: { name: "Highlighter", how: "draw freely over what matters", icon: '<path d="M4 16l3-3 6-9 3 2-6 9-3 3z"/><path d="M3 18h6" stroke-width="3" opacity=".5"/>' },
};
