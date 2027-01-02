// The phone version: five tabs along the bottom, everything else behind "More", drawing tools behind a
// pencil, and panels that close with a swipe down. It only presses the page's own buttons, never trades,
// and on a computer all of it stays hidden (mobile.css).

const $ = (id) => document.getElementById(id);
const rail = document.querySelector(".rail"), panel = $("panel"), root = $("panes");
const phone = matchMedia("(max-width: 700px)");
const MAIN = ["home", "signals", "bot"]; // with Chart and More: the five tabs

// ------------------------------------------------------------------ tabs
const tab = (id, name, path) => {
  const b = document.createElement("button");
  b.id = id; b.className = "phone-tab"; b.setAttribute("aria-label", name);
  b.innerHTML = `<i><svg viewBox="0 0 20 20" aria-hidden="true"><path d="${path}"/></svg></i><span class="rl">${name}</span>`;
  rail.appendChild(b);
  return b;
};
const chartTab = tab("tab-chart", "Chart", "M6 3v3M6 13v3M4 6h4v7H4zM14 4v4M14 14v3M12 8h4v6h-4z");
const moreTab = tab("tab-more", "More", "M4 10h.01M10 10h.01M16 10h.01");
moreTab.setAttribute("aria-expanded", "false");

const sheet = document.createElement("section");
sheet.className = "more-sheet hidden";
sheet.setAttribute("aria-label", "More pages");
const shade = document.createElement("div");
shade.className = "more-shade hidden";
document.body.append(shade, sheet);

const extras = () => [...rail.querySelectorAll("button[data-open]")].filter((b) => !MAIN.includes(b.dataset.open));
function closeMore() {
  sheet.classList.add("hidden"); shade.classList.add("hidden");
  moreTab.setAttribute("aria-expanded", "false");
}
function openMore() {
  // Built from the buttons themselves each time, so a page added later is here too.
  sheet.replaceChildren(...extras().map((b) => {
    const c = document.createElement("button");
    c.className = b.classList.contains("on") ? "on" : "";
    const name = document.createElement("span");
    name.textContent = b.getAttribute("aria-label") || b.querySelector(".rl")?.textContent || b.dataset.open;
    const icon = b.querySelector("svg");
    if (icon) c.append(icon.cloneNode(true));
    c.append(name);
    c.addEventListener("click", () => { closeMore(); if (!b.classList.contains("on")) b.click(); });
    return c;
  }));
  sheet.classList.remove("hidden"); shade.classList.remove("hidden");
  moreTab.setAttribute("aria-expanded", "true");
}
moreTab.addEventListener("click", () => (sheet.classList.contains("hidden") ? openMore() : closeMore()));
shade.addEventListener("click", closeMore);
chartTab.addEventListener("click", () => $("panel-close").click());
rail.addEventListener("click", (e) => { if (!e.target.closest("#tab-more")) closeMore(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeMore(); });
phone.addEventListener("change", closeMore);

// Which tab is lit: Chart when no page is open, More when the open page lives behind it.
function light() {
  const open = rail.querySelector("button[data-open].on")?.dataset.open;
  chartTab.classList.toggle("lit", !open);
  moreTab.classList.toggle("lit", !!open && !MAIN.includes(open));
}
new MutationObserver(light).observe(rail, { subtree: true, attributes: true, attributeFilter: ["class"], childList: true });
for (const b of rail.querySelectorAll("button[data-open]")) b.classList.toggle("tab-main", MAIN.includes(b.dataset.open));
light();

// The signal at the top opens its page.
$("signal-pill").addEventListener("click", () => {
  if (phone.matches && !rail.querySelector('[data-open="signals"].on')) rail.querySelector('[data-open="signals"]').click();
});

// ------------------------------------------------------------------ drawing tools behind a pencil
function addPencil() {
  const chartBar = root.querySelector(".chart-bar");
  if (!chartBar || chartBar.querySelector(".phone-only")) return !!chartBar;
  const pen = document.createElement("button");
  pen.className = "phone-only"; pen.title = "Drawing tools"; pen.setAttribute("aria-label", "Drawing tools"); pen.setAttribute("aria-pressed", "false");
  pen.innerHTML = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 16l1-4 8.500-8.500 3 3L8 15zM12 5l3 3"/></svg>';
  pen.addEventListener("click", (e) => {
    e.stopPropagation();
    pen.setAttribute("aria-pressed", String(root.classList.toggle("drawing")));
  });
  chartBar.prepend(pen);
  return true;
}
// An iPhone can run this file before the chart has its tools: wait for them, or the drawing tools stay out of reach.
if (!addPencil()) new MutationObserver((_, o) => { if (addPencil()) o.disconnect(); }).observe(root, { subtree: true, childList: true });

// ------------------------------------------------------------------ swipe a page down to close it
let from = null, moved = 0;
panel.addEventListener("touchstart", (e) => {
  from = phone.matches && e.touches.length === 1 && panel.scrollTop <= 0 && !e.target.closest("input, select, textarea, canvas, .mini-chart")
    ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null;
  moved = 0;
}, { passive: true });
panel.addEventListener("touchmove", (e) => {
  if (!from) return;
  const dy = e.touches[0].clientY - from.y, dx = Math.abs(e.touches[0].clientX - from.x);
  if (!moved && (dy < 0 || dx > Math.abs(dy))) { from = null; return; } // scrolling, or a sideways swipe
  moved = Math.max(0, dy);
  panel.classList.toggle("dragging", moved > 6);
  panel.style.transform = moved > 6 ? `translateY(${moved}px)` : "";
}, { passive: true });
const drop = (close) => { panel.classList.remove("dragging"); panel.style.transform = ""; if (close) $("panel-close").click(); from = null; moved = 0; };
panel.addEventListener("touchend", () => { if (from) drop(moved > 90); });
panel.addEventListener("touchcancel", () => drop(false));
