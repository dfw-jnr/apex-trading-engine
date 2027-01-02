// Ctrl+K (or ⌘K): one box that finds any market, page, candle size or look by typing a few letters.
// It presses the page's own buttons, so it can do nothing they can't, and it never trades.

const ICON = '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="9" cy="9" r="5.500"/><path d="m13.200 13.200 3.800 3.800"/></svg>';
const PAGE = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 10h11M11 6l4 4-4 4"/></svg>';
const RECENT = "apex-find-recent";

export function initPalette({ select, marketIcon, escapeHtml }) {
  const mac = /Mac|iPhone|iPad/.test(navigator.platform);
  const button = document.createElement("button");
  button.id = "find-btn"; button.className = "ghost"; button.type = "button";
  button.title = `Find a market or page (${mac ? "⌘" : "Ctrl+"}K)`; button.setAttribute("aria-label", "Find a market or page");
  button.innerHTML = `${ICON}<span>Search</span><kbd>${mac ? "⌘" : "Ctrl"} K</kbd>`;
  document.getElementById("ind-btn").before(button);

  const box = document.createElement("dialog");
  box.className = "palette"; box.setAttribute("aria-label", "Find a market or page");
  box.innerHTML = `<div class="pl-top">${ICON}<input type="search" placeholder="Gold, EURUSD, journal, dark…" autocomplete="off" spellcheck="false" role="combobox" aria-expanded="true" aria-controls="pl-list" aria-label="Find a market or page"><kbd>Esc</kbd></div>
    <div class="pl-list" id="pl-list" role="listbox"></div>
    <div class="pl-foot"><span><kbd>↑</kbd><kbd>↓</kbd> move</span><span><kbd>Enter</kbd> open</span></div>`;
  document.body.append(box);
  const input = box.querySelector("input"), list = box.querySelector(".pl-list");
  let found = [], at = 0;

  const press = (q) => document.querySelector(q)?.click();
  const page = (name) => { if (!document.querySelector(`.rail [data-open="${name}"].on`)) press(`.rail [data-open="${name}"]`); };
  function everything() {
    const markets = [...select.options].map((o) => ({
      id: `m:${o.value}`, name: o.value.replace("DEMO:", ""), more: o.textContent.replace(/^.*? · /, ""), kind: "Market", icon: marketIcon(o.value),
      run() {
        document.getElementById("panel-close").click(); // Home and full pages cover the chart
        if (select.value === o.value) return;
        select.value = o.value; select.dispatchEvent(new Event("change"));
      },
    }));
    const pages = [...document.querySelectorAll(".rail button[data-open]")].map((b) => ({ id: `p:${b.dataset.open}`, name: b.getAttribute("aria-label"), kind: "Page", run: () => page(b.dataset.open) }));
    const mine = [...document.querySelectorAll(".mine-tabs [data-tab]")].filter((b) => b.closest('[data-panel="me"]'))
      .map((b) => ({ id: `t:${b.dataset.tab}`, name: b.textContent, more: "in Me", kind: "Page", run: () => { page("me"); b.click(); } }));
    const sizes = [...document.querySelectorAll("#tf [data-tf]")].map((b) => ({ id: `c:${b.dataset.tf}`, name: `${b.textContent} candles`, kind: "Chart", run: () => b.click() }));
    const looks = [["light", "Light"], ["dark", "Dark"], ["minimal", "Minimal"]].map(([k, n]) => ({ id: `l:${k}`, name: `${n} look`, kind: "Look", run: () => press(`.look-menu [data-theme="${k}"]`) }));
    const chart = [["ind", "Indicators"], ["replay", "Bar replay"], ["shot", "Save a picture of the chart"], ["full", "Full screen"]]
      .map(([k, n]) => ({ id: `b:${k}`, name: n, kind: "Chart", run: () => press(`.chart-bar [data-cb="${k}"]`) }));
    return [...markets, ...pages, ...mine, ...chart, ...sizes, ...looks];
  }
  // Starts with the letters first, then a word that does, then anywhere in it.
  function rank(x, words) {
    const name = x.name.toLowerCase(), all = `${name} ${x.more || ""} ${x.kind}`.toLowerCase();
    if (!words.every((w) => all.includes(w))) return -1;
    return name.startsWith(words[0]) ? 0 : all.split(/[\s/]+/).some((w) => w.startsWith(words[0])) ? 1 : 2;
  }
  function render() {
    const words = input.value.trim().toLowerCase().split(/\s+/).filter(Boolean), all = everything();
    let recent = [];
    try { recent = JSON.parse(localStorage.getItem(RECENT)) || []; } catch { /* none kept */ }
    found = words.length
      ? all.map((x) => [rank(x, words), x]).filter(([r]) => r >= 0).sort((a, b) => a[0] - b[0]).map(([, x]) => x).slice(0, 30)
      : [...recent.map((id) => all.find((x) => x.id === id)).filter(Boolean), ...all.filter((x) => x.kind === "Page" && !recent.includes(x.id))].slice(0, 14);
    at = 0;
    list.innerHTML = found.map((x, i) => `<button type="button" role="option" id="pl-${i}" data-i="${i}" tabindex="-1"><i>${x.icon || PAGE}</i><b>${escapeHtml(x.name)}</b><span>${escapeHtml(x.more || "")}</span><small>${x.kind}</small></button>`).join("")
      || `<p class="muted">Nothing called "${escapeHtml(input.value.trim())}".</p>`;
    mark();
  }
  function mark() {
    list.querySelectorAll("button").forEach((b, i) => { b.classList.toggle("on", i === at); b.setAttribute("aria-selected", i === at); });
    input.setAttribute("aria-activedescendant", found.length ? `pl-${at}` : "");
    list.children[at]?.scrollIntoView?.({ block: "nearest" });
  }
  function run(i) {
    const x = found[i]; if (!x) return;
    box.close();
    try { localStorage.setItem(RECENT, JSON.stringify([x.id, ...(JSON.parse(localStorage.getItem(RECENT)) || []).filter((id) => id !== x.id)].slice(0, 5))); } catch { /* storage full */ }
    x.run();
  }
  function open() { if (box.open) return box.close(); if (document.querySelector("dialog[open]")) return; input.value = ""; render(); box.showModal(); input.focus(); list.scrollTop = 0; }
  button.addEventListener("click", open);
  input.addEventListener("input", render);
  // Followed by the pointer only when it really moves: the list passing under it must not change the choice.
  list.addEventListener("pointermove", (e) => { const b = e.target.closest("button"); if (b && +b.dataset.i !== at) { at = +b.dataset.i; mark(); } });
  list.addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) run(+b.dataset.i); });
  box.addEventListener("click", (e) => { if (e.target === box) box.close(); });
  box.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") return; // closes it again, below
    e.stopPropagation(); // the chart's own keys (Delete, arrows, B and S in a replay) stay out of it
    if (e.key === "Escape") { e.preventDefault(); box.close(); } // a search box would only empty itself first
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); at = (at + (e.key === "ArrowDown" ? 1 : found.length - 1)) % (found.length || 1); mark(); }
    else if (e.key === "Enter") { e.preventDefault(); run(at); }
  });
  addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "k") { e.preventDefault(); open(); }
  });
}
