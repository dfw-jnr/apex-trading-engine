// APEX's own right-click menu, everywhere on the page. The browser's menu stays where it is needed: in text
// boxes and on web links (copy, paste, open in a new tab), and with Shift held down anywhere.

const I = {
  bell: '<path d="M5 14V9a5 5 0 0 1 10 0v5l1.5 1.5h-13zM8.5 17.5h3"/>', line: '<path d="M2 10h16"/><circle cx="10" cy="10" r="1.6"/>',
  copy: '<path d="M7 7h9v10H7zM4 13V3h9"/>', long: '<path d="M3 3h14v8H3zM3 14.5h14v2.5H3z"/><path d="M10 9V5.5M8.5 7 10 5.5 11.5 7"/>',
  short: '<path d="M3 9h14v8H3zM3 3h14v2.5H3z"/><path d="M10 11v3.5M8.5 13l1.5 1.5 1.5-1.5"/>', star: '<path d="m10 3 2.1 4.5 4.9.6-3.6 3.4.9 4.9L10 14l-4.3 2.4.9-4.9L3 8.1l4.9-.6z"/>',
  replay: '<path d="M4 4v12M8 6l7 4-7 4z"/>', fit: '<path d="M3 10h10M9.5 6 13.5 10l-4 4M17 4v12"/>', ind: '<path d="M3 14l4-6 3 4 3-7 4 6"/>',
  look: '<path d="M10 3a7 7 0 1 0 0 14c1.3 0 1.7-.9 1.2-1.8-.6-1.2.2-2.2 1.4-2.2H15a2 2 0 0 0 2-2C17 6.5 14 3 10 3z"/>', shot: '<path d="M3 6.5h3L7.5 4h5L14 6.5h3v10H3z"/><circle cx="10" cy="11" r="3"/>',
  full: '<path d="M3 7V3h4M13 3h4v4M17 13v4h-4M7 17H3v-4"/>', bin: '<path d="M4 6h12M8 6V4h4v2M6 6l.7 10.5h6.6L14 6"/>', pen: '<path d="M4 16l1-4 8.5-8.5 3 3L8 15z"/>',
  gear: '<circle cx="10" cy="10" r="2.5"/><path d="M10 3v2M10 15v2M3 10h2M15 10h2M5 5l1.5 1.5M13.5 13.5 15 15M15 5l-1.5 1.5M6.5 13.5 5 15"/>', lock: '<rect x="5" y="9" width="10" height="8" rx="1.5"/><path d="M7 9V6.5a3 3 0 0 1 6 0V9"/>',
  up: '<path d="M10 16V4M5.5 8.5 10 4l4.5 4.5"/>', down: '<path d="M10 4v12M5.5 11.5 10 16l4.5-4.5"/>', chart: '<path d="M3 3v14h14M6 13l3-4 3 2 4-6"/>', split: '<path d="M3 4h14v12H3zM10 4v12"/>',
  search: '<circle cx="9" cy="9" r="5"/><path d="m13 13 4 4"/>',
};
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

/** `find(event)` → { title, items: [[icon, name, run, extra?] | "-" | falsy] }, or null for no menu at all. */
export function initContextMenu(find) {
  const menu = document.createElement("div");
  menu.className = "ctx-menu hidden";
  menu.setAttribute("role", "menu");
  let runs = [], before = null;
  const isOpen = () => !menu.classList.contains("hidden");
  const shut = (back) => { if (!isOpen()) return; menu.classList.add("hidden"); if (back) before?.focus?.({ preventScroll: true }); };
  function open(e, { title, items }) {
    const list = items.filter(Boolean).filter((x, i, a) => x !== "-" || (i && i < a.length - 1 && a[i - 1] !== "-"));
    runs = list.map((x) => x[2]);
    menu.innerHTML = (title ? `<small>${esc(title)}</small>` : "") + list.map((x, i) => (x === "-" ? "<hr>" : `<button type="button" role="menuitem" data-i="${i}"><svg viewBox="0 0 20 20" aria-hidden="true">${I[x[0]]}</svg><span>${esc(x[1])}</span>${x[3] ? `<em>${esc(x[3])}</em>` : ""}</button>`)).join("");
    before = document.activeElement;
    (document.fullscreenElement || document.body).append(menu); // full screen shows only what is inside it
    menu.classList.remove("hidden");
    const r = e.clientX || e.clientY ? { x: e.clientX, y: e.clientY } : (() => { const b = e.target.getBoundingClientRect(); return { x: b.left + 12, y: b.top + 12 }; })(); // the keyboard's menu key
    const w = menu.offsetWidth, h = menu.offsetHeight;
    menu.style.left = `${Math.max(6, r.x + w + 6 > innerWidth ? r.x - w : r.x)}px`;
    menu.style.top = `${Math.max(6, Math.min(r.y, innerHeight - h - 6))}px`;
  }
  document.addEventListener("contextmenu", (e) => {
    if (e.shiftKey || !(e.target instanceof Element)) return;
    if (menu.contains(e.target)) return e.preventDefault();
    if (e.target.closest('input:not([type=checkbox]):not([type=range]):not([type=radio]):not([type=color]), textarea, [contenteditable=true], a[href^="http"]') || String(getSelection())) return shut();
    e.preventDefault();
    shut();
    const what = find(e);
    if (what) open(e, what);
  });
  menu.addEventListener("click", (e) => {
    e.stopPropagation();
    const i = e.target.closest("button")?.dataset.i;
    if (i == null) return;
    shut();
    runs[i]();
  });
  addEventListener("pointerdown", (e) => { if (!menu.contains(e.target)) shut(); }, true);
  addEventListener("wheel", (e) => { if (!menu.contains(e.target)) shut(); }, { capture: true, passive: true });
  addEventListener("blur", () => shut());
  addEventListener("resize", () => shut());
  addEventListener("keydown", (e) => { // before the page's own keys (arrows move the replay, B buys in it)
    if (!isOpen()) return;
    const all = [...menu.querySelectorAll("button")], at = all.indexOf(document.activeElement);
    if (e.key === "Tab") return shut(true);
    if (e.key === "Escape") shut(true);
    else if (e.key === "ArrowDown") all[(at + 1) % all.length].focus();
    else if (e.key === "ArrowUp") all[(at <= 0 ? all.length : at) - 1].focus();
    else if ((e.key === "Enter" || e.key === " ") && at >= 0) all[at].click();
    else if (e.ctrlKey || e.metaKey) return;
    e.preventDefault(); e.stopPropagation();
  }, true);
}
