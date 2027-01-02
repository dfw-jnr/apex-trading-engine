// How APEX moves: the highlight that slides between tabs, prices that roll, the theme that spreads from the
// button, panels that leave instead of vanishing (the last one is all in motion.css). It only draws: nothing
// here reads or changes a trade. Everything stays still for people who ask their device for less motion.

const quiet = matchMedia("(prefers-reduced-motion: reduce)");
export const calm = () => quiet.matches || document.hidden || !Element.prototype.animate;
const EASE = "cubic-bezier(.2, .8, .2, 1)";

// ---------------------------------------------------------------- the highlight slides to the tab you press
const GROUPS = ".rail, .tf, .seg, .mine-tabs, .mkt-groups, .watch-tabs, .pk-tabs";
const ON = ":scope > :is(.on, .lit)";
// The part that carries the colour: the button itself, or its icon (the phone's tabs, the rail without names).
function painted(button) {
  if (!button) return null;
  for (const el of [button, button.querySelector("i")]) {
    if (!el) continue;
    const s = getComputedStyle(el), clear = /transparent|, 0\)$/;
    if (!clear.test(s.backgroundColor)) return { el, color: s.backgroundColor, radius: s.borderRadius, line: false };
    if (parseFloat(s.borderBottomWidth) >= 2 && !clear.test(s.borderBottomColor)) return { el, color: s.borderBottomColor, radius: "2px", line: true };
  }
  return null;
}
const boxOf = (p) => { const r = p.el.getBoundingClientRect(); return p.line ? { x: r.left, y: r.bottom - 2.5, w: r.width, h: 2.5 } : { x: r.left, y: r.top, w: r.width, h: r.height }; };
function slide(group, from) {
  const to = painted(group.querySelector(ON));
  if (!to || !from || from.line !== to.line) return;
  const a = from.box, b = boxOf(to);
  if (!b.w || !a.w || (Math.abs(a.x - b.x) < 2 && Math.abs(a.y - b.y) < 2)) return;
  const g = document.createElement("span"), at = group.getBoundingClientRect(), zoom = at.width / group.offsetWidth || 1;
  g.className = "glider";
  Object.assign(g.style, { left: `${(b.x - at.left) / zoom + group.scrollLeft - group.clientLeft}px`, top: `${(b.y - at.top) / zoom + group.scrollTop - group.clientTop}px`, width: `${b.w / zoom}px`, height: `${b.h / zoom}px`, background: to.color, borderRadius: to.radius });
  group.querySelectorAll(":scope > .glider").forEach((old) => old.remove());
  group.append(g);
  to.el.classList.add("glide-to");
  const end = () => { g.remove(); to.el.classList.remove("glide-to"); };
  g.animate([{ transform: `translate(${(a.x - b.x) / zoom}px, ${(a.y - b.y) / zoom}px) scale(${a.w / b.w}, ${a.h / b.h})` }, { transform: "none" }], { duration: 260, easing: EASE }).finished.then(end, end);
}
addEventListener("click", (e) => {
  if (calm()) return;
  const group = e.target.closest?.(GROUPS), from = group && painted(group.querySelector(ON));
  if (!from || !e.target.closest("button")) return;
  from.box = boxOf(from);
  // After the page has handled the press. A group that was drawn again meanwhile is found by its place.
  const home = group.parentElement, cls = `.${group.classList[0]}`;
  requestAnimationFrame(() => slide(group.isConnected ? group : document.querySelector(home?.isConnected && home.id ? `#${home.id} ${cls}` : cls) || group, from));
}, true);

// ---------------------------------------------------------------- a price rolls: only the digits that changed move
export function roll(el, text, way) {
  const old = [...el.children].map((c) => c.textContent);
  if (old.length !== text.length || old.length !== el.childNodes.length) {
    el.replaceChildren(...[...text].map((ch) => Object.assign(document.createElement("span"), { textContent: ch })));
    return;
  }
  for (let i = 0; i < text.length; i++) {
    if (old[i] === text[i]) continue;
    const c = el.children[i];
    c.textContent = text[i];
    if (!calm()) c.animate([{ transform: `translateY(${way > 0 ? 55 : -55}%)`, opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 260, easing: EASE });
  }
}

// A short blink on something that just changed. Opacity only: dozens of boxes can do it at once at no cost.
export function flash(el) {
  if (!calm()) el.animate([{ opacity: .72 }, { opacity: 1 }], { duration: 420, easing: "ease-out" });
}
export function pulse(el) {
  if (calm() || !el) return;
  const c = getComputedStyle(el).backgroundColor;
  el.animate([{ boxShadow: `0 0 0 0 ${c}`, transform: "scale(.97)" }, { transform: "scale(1.015)", offset: .35 }, { boxShadow: "0 0 0 14px transparent", transform: "none" }], { duration: 520, easing: "ease-out" });
}

// ---------------------------------------------------------------- a new look spreads from the button that picked it
export function reveal(change, from) {
  if (calm() || !document.startViewTransition) return change();
  const r = from.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
  const far = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
  document.documentElement.classList.add("revealing");
  const t = document.startViewTransition(change);
  t.ready.then(() => document.documentElement.animate(
    { clipPath: [`circle(0 at ${x}px ${y}px)`, `circle(${far}px at ${x}px ${y}px)`] },
    { duration: 480, easing: "cubic-bezier(.4, 0, .2, 1)", pseudoElement: "::view-transition-new(root)" })).catch(() => {});
  t.finished.finally(() => document.documentElement.classList.remove("revealing"));
}

// ---------------------------------------------------------------- Me and News: charts draw themselves when a tab opens
// Only then: a page that refreshes itself must not play again every few seconds.
let arriving = 0;
function arrive(body) {
  if (!body || calm()) return;
  clearTimeout(arriving);
  body.classList.add("arrive");
  arriving = setTimeout(() => body.classList.remove("arrive"), 2500);
}
addEventListener("click", (e) => {
  const b = e.target.closest?.('.mine-tabs button, .mine-filter button, .rail [data-open="me"], .rail [data-open="news"], .more-sheet button');
  if (b?.closest(".mine-tabs")) b.scrollIntoView({ behavior: calm() ? "auto" : "smooth", block: "nearest", inline: "center" }); // on a phone the row is wider than the screen
  if (b) for (const p of document.querySelectorAll(".panel-body.mine")) arrive(p);
}, true);
