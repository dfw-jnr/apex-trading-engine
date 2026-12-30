// The settings window of a chart indicator: Inputs, Style and Visibility, the way chart platforms do it.
// Changes show on the chart while the window is open; Cancel puts everything back, Ok keeps it.
export const PALETTE = [
  "#ffffff #d1d4dc #b2b5be #9598a1 #787b86 #5d606b #434651 #2a2e39 #131722 #000000",
  "#f23645 #ff9800 #ffeb3b #4caf50 #089981 #00bcd4 #2962ff #673ab7 #9c27b0 #e91e63",
  "#fccbcd #ffe0b2 #fff9c4 #c8e6c9 #ace5dc #b2ebf2 #bbd9fb #d1c4e9 #e1bee7 #f8bbd0",
  "#f77c80 #ffb74d #fff176 #81c784 #42bda8 #4dd0e1 #5b9cf6 #9575cd #ba68c8 #f06292",
  "#b22833 #f57c00 #fbc02d #388e3c #056656 #0097a7 #1848cc #512da8 #7b1fa2 #c2185b",
].join(" ").split(" ");
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const clock = (s) => `${s.slice(0, 2)}:${s.slice(2)}`;
export const SHOWS = [["boxes", "Boxes"], ["labels", "Labels"], ["lines", "Lines"], ["tables", "Tables"], ["inputs", "Name and inputs on the chart"]];

let open = null;
export function closeSettings(keep = false) {
  if (!open) return;
  const { el, before, change } = open;
  open = null; el.remove();
  if (!keep) change(before);
}
/** `set`: { v: values, show: {boxes…}, tfs: [minutes] }. `presets`: [[name, values]]. `change(set)` draws and saves. */
export function openSettings({ title, form, set, presets, timeframes, change, problems }) {
  closeSettings();
  const now = JSON.parse(JSON.stringify(set)), el = document.createElement("div");
  let tab = "inputs", hue = null;
  el.className = "indset"; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", `${title} settings`);
  const control = (c) => {
    const v = now.v[c.k];
    if (c.type === "bool") return `<label class="ck" ${c.tip ? `title="${esc(c.tip)}"` : ""}><input type="checkbox" data-k="${c.k}" ${v ? "checked" : ""} aria-label="${esc(c.name || c.k)}">${c.name ? `<span>${esc(c.name)}</span>` : ""}</label>`;
    if (c.type === "pick") return `<select data-k="${c.k}">${c.options.map((x, i) => `<option value="${x}" ${x === v ? "selected" : ""}>${c.names?.[i] || x}</option>`).join("")}</select>`;
    if (c.type === "num") return `<input type="number" data-k="${c.k}" value="${v}" min="${c.min}" max="${c.max}">`;
    if (c.type === "color") return `<button class="sw${v ? "" : " auto"}" data-hue-of="${c.k}" style="--s:${v || "var(--text)"}" aria-label="Colour"></button>`;
    if (c.type === "text") return `<input type="text" data-k="${c.k}" value="${esc(v)}" maxlength="12" class="${c.short ? "short" : ""}">`;
    if (c.type === "times") { const [a, z] = v.split("-"); return `<span class="times"><input type="time" data-k="${c.k}" data-side="0" value="${clock(a)}"> – <input type="time" data-k="${c.k}" data-side="1" value="${clock(z)}"></span>`; }
    if (c.type === "area") return `<textarea data-k="${c.k}" rows="5" spellcheck="false">${esc(v)}</textarea>`;
    return `<span class="lb">${esc(c.name)}</span>`;
  };
  const line = (r) => {
    const text = typeof r[0] === "string" ? r[0] : null, tip = typeof r.at(-1) === "string" && r.length > 1 ? r.at(-1) : "";
    const parts = r.filter((x) => typeof x === "object"), wide = parts.some((c) => c.type === "area");
    const html = `<div class="ln${wide ? " wide" : ""}" ${tip ? `title="${esc(tip)}"` : ""}>${text ? `<span class="lb">${esc(text)}</span>` : ""}${parts.map(control).join("")}</div>`;
    return html + (parts.some((c) => c.k === hue || c.type === "color" && c.k === hue) ? palette() : "");
  };
  const palette = () => `<div class="pal"><button data-hue="" class="${now.v[hue] ? "" : "on"} auto">Automatic</button>${PALETTE.map((c) => `<button data-hue="${c}" style="background:${c}" class="${now.v[hue] === c ? "on" : ""}" aria-label="${c}"></button>`).join("")}</div>`;
  const TABS = {
    inputs: () => form.map(([name, ...rows]) => `${name ? `<h5>${esc(name)}</h5>` : ""}${rows.map(line).join("")}`).join(""),
    style: () => `<h5>Show on the chart</h5>${SHOWS.map(([k, name]) => `<div class="ln"><label class="ck"><input type="checkbox" data-show="${k}" ${now.show[k] ? "checked" : ""}><span>${name}</span></label></div>`).join("")}`,
    visibility: () => `<h5>Show on these timeframes</h5>${timeframes.map(([m, name]) => `<div class="ln"><label class="ck"><input type="checkbox" data-tfm="${m}" ${now.tfs.includes(m) ? "checked" : ""}><span>${name}</span></label></div>`).join("")}`,
  };
  const warn = () => { const p = problems?.(now.v) || []; el.querySelector(".warn").textContent = p.length ? `Can't read: ${p.join(" · ")}` : ""; };
  const draw = () => {
    const at = el.querySelector(".body")?.scrollTop || 0;
    el.innerHTML = `<header><b>${esc(title)}</b><button data-end="0" aria-label="Close">✕</button></header>
      <nav>${[["inputs", "Inputs"], ["style", "Style"], ["visibility", "Visibility"]].map(([k, n]) => `<button data-tab="${k}" class="${k === tab ? "on" : ""}">${n}</button>`).join("")}</nav>
      <div class="body">${TABS[tab]()}</div><p class="warn"></p>
      <footer><select data-preset aria-label="Defaults"><option value="">Defaults</option>${presets.map(([n], i) => `<option value="${i}">${n}</option>`).join("")}</select><i></i><button data-end="0">Cancel</button><button data-end="1" class="ok">Ok</button></footer>`;
    el.querySelector(".body").scrollTop = at;
    warn();
  };
  const tell = () => { change(now); warn(); };
  el.addEventListener("click", (e) => {
    e.stopPropagation();
    const t = e.target.closest("button"); if (!t) return;
    if (t.dataset.end) return closeSettings(t.dataset.end === "1");
    if (t.dataset.tab) { tab = t.dataset.tab; hue = null; draw(); el.querySelector(".body").scrollTop = 0; return; }
    if (t.dataset.hueOf) { hue = hue === t.dataset.hueOf ? null : t.dataset.hueOf; return draw(); }
    if (t.dataset.hue != null) { now.v[hue] = t.dataset.hue; hue = null; draw(); tell(); }
  });
  el.addEventListener("change", (e) => {
    const t = e.target, k = t.dataset.k;
    if (t.dataset.show) now.show[t.dataset.show] = t.checked;
    else if (t.dataset.tfm) now.tfs = t.checked ? [...now.tfs, +t.dataset.tfm] : now.tfs.filter((m) => m !== +t.dataset.tfm);
    else if (t.dataset.preset != null) { if (t.value !== "") { now.v = JSON.parse(JSON.stringify(presets[+t.value][1])); draw(); } }
    else if (!k) return;
    else if (t.type === "checkbox") now.v[k] = t.checked;
    else if (t.type === "number") { const n = Math.round(+t.value); now.v[k] = Math.max(+t.min, Math.min(+t.max, n || +t.min)); t.value = now.v[k]; }
    else if (t.type === "time") { if (!t.value) return draw(); const p = now.v[k].split("-"); p[+t.dataset.side] = t.value.replace(":", ""); now.v[k] = p.join("-"); }
    else if (t.tagName === "SELECT") now.v[k] = typeof now.v[k] === "number" ? +t.value : t.value;
    else now.v[k] = t.value;
    tell();
  });
  // Dragged by its title on a big screen.
  let grab = null;
  el.addEventListener("pointerdown", (e) => { if (!e.target.closest("header") || e.target.closest("button") || innerWidth < 760) return; const r = el.getBoundingClientRect(); grab = [e.clientX - r.left, e.clientY - r.top]; el.setPointerCapture(e.pointerId); });
  el.addEventListener("pointermove", (e) => { if (grab) Object.assign(el.style, { left: `${Math.max(0, Math.min(innerWidth - 80, e.clientX - grab[0]))}px`, top: `${Math.max(0, Math.min(innerHeight - 60, e.clientY - grab[1]))}px`, right: "auto", transform: "none" }); });
  el.addEventListener("pointerup", () => { grab = null; });
  el.addEventListener("keydown", (e) => { e.stopPropagation(); if (e.key === "Escape") closeSettings(); });
  open = { el, before: JSON.parse(JSON.stringify(set)), change };
  draw();
  document.body.appendChild(el);
}
