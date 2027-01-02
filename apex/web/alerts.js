// Price alerts on the chart: the "+" beside the crosshair's price, and alert lines that can be dragged,
// edited (a click or tap) and deleted right on the chart.

const BELL = '<svg viewBox="0 0 20 20"><path d="M5 14V9a5 5 0 0 1 10 0v5l1.5 1.5h-13zM8.5 17.5h3"/></svg>', LINE = '<svg viewBox="0 0 20 20"><path d="M2 10h16"/><circle cx="10" cy="10" r="1.6"/></svg>', COPY = '<svg viewBox="0 0 20 20"><path d="M7 7h9v10H7zM4 13V3h9"/></svg>';

const BIN = '<svg viewBox="0 0 20 20"><path d="M4 6h12M8 6V4h4v2M6 6l.7 10.5h6.6L14 6M8.5 9v5M11.5 9v5"/></svg>', PEN = '<svg viewBox="0 0 20 20"><path d="M4 16l1-4 8.5-8.5 3 3L8 15z"/></svg>';

/** `on`: { active(), price(p) → text, name(), find(id), add(p), line(p), move(id, p, note), remove(id), redraw(), toast(text) } */
export function initAlerts({ chart, series, chartEl, layer, on }) {
  const plus = Object.assign(document.createElement("button"), { type: "button", className: "price-plus hidden", textContent: "+", title: "Set an alert at this price" });
  plus.setAttribute("aria-label", "Set an alert at this price");
  const menu = Object.assign(document.createElement("div"), { className: "price-menu hidden" });
  chartEl.append(plus, menu);
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  let at = null, over = false, timer;
  const shut = () => { menu.classList.add("hidden"); plus.classList.add("hidden"); over = false; };
  const isOpen = () => !menu.classList.contains("hidden");
  chart.subscribeCrosshairMove((p) => {
    if (isOpen()) return;
    clearTimeout(timer);
    // moving from the chart onto the button takes the crosshair away: the button waits a moment for the pointer
    if (!p.point || p.paneIndex || !p.sourceEvent || !on.active()) { timer = setTimeout(() => { if (!over && !isOpen()) shut(); }, 300); return; }
    const price = series.coordinateToPrice(p.point.y);
    if (!(price > 0) || p.point.x > chart.timeScale().width()) return shut();
    at = price;
    plus.style.top = `${p.point.y}px`;
    plus.style.right = `${chartEl.clientWidth - chart.timeScale().width() + 2}px`;
    plus.classList.remove("hidden");
  });
  // The "+" and the alert lines lie over the chart and take the pointer from it: keep the crosshair where the pointer is.
  const hold = (e) => {
    if (e.pointerType === "touch") return;
    const o = chartEl.getBoundingClientRect(), ts = chart.timeScale();
    const p = series.coordinateToPrice(e.clientY - o.top), t = ts.coordinateToTime(Math.min(e.clientX - o.left, ts.width() - 1)) ?? series.data().at(-1)?.time;
    if (p != null && t != null) chart.setCrosshairPosition(p, t, series);
  };
  const letGo = (e) => { if (!e.relatedTarget || !chartEl.contains(e.relatedTarget)) chart.clearCrosshairPosition(); };
  for (const el of [plus, layer]) { el.addEventListener("pointermove", hold); el.addEventListener("pointerleave", letGo); }
  // a finger "leaves" as it lifts, before the tap counts: only a mouse hides the button by leaving
  plus.addEventListener("pointerenter", (e) => { if (e.pointerType === "touch") return; over = true; clearTimeout(timer); });
  plus.addEventListener("pointerleave", (e) => { if (e.pointerType === "touch") return; over = false; if (!isOpen()) shut(); });
  for (const el of [plus, menu]) for (const k of ["pointerdown", "mousedown", "touchstart", "wheel", "dblclick"]) el.addEventListener(k, (e) => e.stopPropagation(), { passive: true });
  plus.addEventListener("click", (e) => {
    e.stopPropagation();
    if (isOpen()) return shut();
    const text = on.price(at);
    menu.innerHTML = `<button data-do="add">${BELL}<span>Add alert on ${on.name()} at <b>${text}</b></span></button><button data-do="line">${LINE}<span>Draw a line at <b>${text}</b></span></button><button data-do="copy">${COPY}<span>Copy price <b>${text}</b></span></button>`;
    menu.classList.remove("hidden");
    menu.style.right = `${parseFloat(plus.style.right) + plus.offsetWidth + 6}px`;
    menu.style.top = `${Math.max(6, Math.min(parseFloat(plus.style.top) - 20, chartEl.clientHeight - menu.offsetHeight - 6))}px`;
  });
  menu.addEventListener("click", (e) => {
    e.stopPropagation();
    const k = e.target.closest("button")?.dataset.do;
    if (!k) return;
    shut();
    if (k === "add") on.add(at);
    else if (k === "line") on.line(at);
    else navigator.clipboard?.writeText(on.price(at).replace(/,/g, "")).then(() => on.toast("Price copied"), () => on.toast("This browser didn't allow copying"));
  });
  document.addEventListener("pointerdown", (e) => { if (isOpen() && !menu.contains(e.target) && e.target !== plus) shut(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && isOpen()) shut(); });

  // The edit card of one alert: price, note, save, delete.
  function edit(id, y) {
    const x = on.find(id);
    if (!x) return;
    shut();
    menu.innerHTML = `<form><b>Alert on ${on.name()}</b><label>Price<input name="price" type="text" inputmode="decimal" value="${on.price(x.price).replace(/,/g, "")}"></label><label>Note<input name="note" type="text" maxlength="60" placeholder="Optional" value="${esc(x.note || "")}"></label><div><button type="button" data-do="del">${BIN}<span>Delete</span></button><button class="ok">Save</button></div></form>`;
    menu.classList.remove("hidden");
    menu.style.right = `${chartEl.clientWidth - chart.timeScale().width() + 8}px`;
    menu.style.top = `${Math.max(6, Math.min(y + 16, chartEl.clientHeight - menu.offsetHeight - 6))}px`;
    const form = menu.querySelector("form"), box = form.elements.price;
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const p = parseFloat(box.value.replace(/[^\d.]/g, "")), words = form.elements.note.value.trim();
      if (!(p > 0)) return on.toast("Type a price first");
      shut();
      if (!on.find(id)) return on.toast("This alert has already gone off or was deleted");
      if (p !== x.price || words !== (x.note || "")) on.move(id, p, words);
    });
    form.querySelector("[data-do=del]").addEventListener("click", (e) => { e.stopPropagation(); shut(); on.remove(id); });
    if (matchMedia("(pointer: fine)").matches) { box.focus(); box.select(); }
  }

  // The lines are drawn again several times a second, so what is dragged is remembered here and not on the page.
  let drag = null;
  layer.addEventListener("pointerdown", (e) => {
    const tag = e.target.closest("[data-alert]"), id = tag?.dataset.alert;
    if (!id || e.button) return;
    e.preventDefault(); e.stopPropagation();
    if (e.target.closest("[data-off-alert]")) return on.remove(id);
    drag = { id, y: e.clientY, price: null };
    document.documentElement.classList.add("drawing-drag"); // the hand stays while dragging
    if (isOpen()) shut();
  });
  document.addEventListener("pointermove", (e) => {
    if (!drag || (drag.price == null && Math.abs(e.clientY - drag.y) < 4)) return;
    const p = series.coordinateToPrice(e.clientY - chartEl.getBoundingClientRect().top);
    if (p > 0) { drag.price = p; on.redraw(); }
  });
  const drop = (keep) => { const d = drag; drag = null; if (d) document.documentElement.classList.remove("drawing-drag"); if (d && d.price == null) { if (keep) edit(d.id, series.priceToCoordinate(on.find(d.id)?.price ?? 0) ?? 40); } else if (d) { const x = on.find(d.id); if (keep && x) on.move(d.id, d.price, x.note); on.redraw(); } };
  document.addEventListener("pointerup", () => drop(true));
  document.addEventListener("pointercancel", () => drop(false));
  /** An alert's line: the price at rest; market, pencil and bin while the pointer is on it. */
  const html = (x, y, width) => `<div class="palert${drag?.id === x.id ? " held" : ""}" data-alert="${x.id}" style="top:${y}px;width:${width}px"><span title="Drag to move, click to edit">${BELL}<em>${on.name()} crossing </em>${on.price(drag?.id === x.id && drag.price != null ? drag.price : x.price)}${x.note ? ` · ${esc(x.note)}` : ""}<i title="Edit">${PEN}</i><i data-off-alert title="Delete">${BIN}</i></span></div>`;
  return { html, edit: (id) => edit(id, series.priceToCoordinate(on.find(id)?.price ?? 0) ?? 40), priceOf: (x) => (drag?.id === x.id && drag.price != null ? drag.price : x.price) };
}
