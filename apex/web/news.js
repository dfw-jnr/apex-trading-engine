// The News page: Overview, Headlines, Calendar and Markets. Reads only (server: apex/headlines.py,
// apex/plainnews.py and the watchlist).
import { flagIcon as flag, marketIcon } from "/static/market.js?v=20261230aa";

const TABS = [["overview", "Overview"], ["headlines", "Headlines"], ["calendar", "Calendar"], ["markets", "Markets"]];
const DAY = 86400000, LEVEL = { High: 3, Medium: 2, Low: 1 };
const PLACES = { USD: "United States", EUR: "Euro area", GBP: "United Kingdom", JPY: "Japan", CHF: "Switzerland", AUD: "Australia", NZD: "New Zealand", CAD: "Canada", CNY: "China" };

const CHINA = '<svg class="mi" viewBox="0 0 20 20" aria-hidden="true"><path fill="#d8232a" d="M0 0h20v20H0z"/><path fill="#ffde00" d="m7.500 4.500 1.250 3.700h3.900l-3.150 2.300 1.200 3.700-3.200-2.300-3.200 2.300 1.200-3.700-3.150-2.300h3.900z"/></svg>';
const flagIcon = (cur) => (cur === "CNY" ? CHINA : flag(cur));

export function initNews(A, root) {
  const esc = (s) => A.escapeHtml(s ?? "");
  const saved = JSON.parse(localStorage.getItem("apex-news") || "{}");
  const ui = { tab: "overview", range: "today", impact: "mid", mine: false, kind: "All", group: "All", q: "", market: "", ...saved };
  const save = () => localStorage.setItem("apex-news", JSON.stringify({ tab: ui.tab, range: ui.range, impact: ui.impact, mine: ui.mine }));
  const got = { week: null, stories: null, markets: null }, fault = {}, folded = new Set();
  let shown = 40, asked = 0;

  root.innerHTML = `<h2>News</h2><p class="muted">What's moving the markets, and the big reports coming up that could move your trades.</p>
    <div class="mine-tabs" role="tablist">${TABS.map(([k, l]) => `<button role="tab" data-nt="${k}">${l}</button>`).join("")}</div><div class="nw-body"></div>`;
  const body = root.querySelector(".nw-body");

  // ------------------------------------------------------------ small pieces
  const clock = (t) => new Date(t).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  const dayKey = (t) => new Date(t).toDateString();
  const dayName = (t) => new Date(t).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "short" });
  const until = (t) => { const m = Math.max(0, Math.round((Date.parse(t) - Date.now()) / 60000)); return m < 60 ? `${m} min` : m < 1440 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${Math.floor(m / 1440)} d ${Math.floor((m % 1440) / 60)} h`; };
  const ago = (t) => { const m = Math.max(0, Math.round((Date.now() - Date.parse(t)) / 60000)); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.floor(m / 60)} h ago` : `${Math.floor(m / 1440)} d ago`; };
  const bars = (impact) => `<i class="mine-level l${LEVEL[impact] || 0}" title="${impact === "Holiday" ? "Bank holiday" : `${impact} impact`}"><u></u><u></u><u></u></i>`;
  const coming = (list) => list.filter((e) => Date.parse(e.time) >= Date.now());
  const seg = (key, options) => `<div class="nw-seg" role="group">${options.map(([v, l]) => `<button data-set="${key}" data-v="${v}" aria-pressed="${ui[key] === v}" class="${ui[key] === v ? "on" : ""}">${l}</button>`).join("")}</div>`;
  const wait = '<div class="skeleton"></div><div class="skeleton"></div>';
  const note = (text) => `<p class="nw-note muted">${text}</p>`;
  const pct = (v) => (v == null ? "-" : `<span class="${v > 0 ? "pos" : v < 0 ? "neg" : ""}">${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(2)}%</span>`);
  const tags = (s) => s.markets.slice(0, 4).map((m) => `<button class="nw-tag" data-chart="${m}" title="Open ${m}">${marketIcon(m)}${m}</button>`).join("");
  const storiesOn = (m) => (got.stories?.stories || []).filter((s) => s.markets.includes(m)).length;
  const picture = (s) => (s.image ? `<img src="${esc(s.image)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : "");
  const link = (s, cls = "") => `<a class="${cls}" href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.title)}</a>`;

  function rows(list, withDay = false) {
    const next = coming(list).find((e) => e.impact !== "Holiday");
    return `<div class="nw-table nw-cal" role="table"><div class="nw-row head" role="row"><span>Time</span><span>Currency</span><span>Impact</span><span>Report</span><span>Expected</span><span>Last time</span></div>
      ${list.map((e) => {
        const past = Date.parse(e.time) < Date.now(), all = e.impact === "Holiday", soon = !past && !all && Date.parse(e.time) - Date.now() < DAY;
        const more = e.what ? `<p>${esc(e.what)} <span class="muted">${esc(e.move)}</span></p>` : "";
        const cells = `<span class="t">${withDay ? `<small>${new Date(e.time).toLocaleDateString(undefined, { weekday: "short" })}</small> ` : ""}${all ? "All day" : clock(e.time)}</span><span class="c" title="${PLACES[e.currency] || ""}">${flagIcon(e.currency)}${esc(e.currency)}</span><span class="i">${bars(e.impact)}</span><span class="r"><b>${esc(e.title)}</b>${soon ? `<em data-until="${e.time}">in ${until(e.time)}</em>` : past && !all ? "<em>done</em>" : ""}</span><span class="n" data-l="Expected">${esc(e.forecast) || "-"}</span><span class="n" data-l="Last time">${esc(e.previous) || "-"}</span>`;
        const cls = `nw-row${past ? " past" : ""}${e === next ? " next" : ""}`;
        return more ? `<details><summary class="${cls}" role="row">${cells}</summary>${more}</details>` : `<div class="${cls}" role="row">${cells}</div>`;
      }).join("")}</div>`;
  }

  // ------------------------------------------------------------ the four tabs
  function calendar() {
    if (!got.week) return fault.week ? note(`The calendar didn't load: ${esc(fault.week)}`) : wait;
    const { events, guard } = got.week, currencies = got.week.currencies.filter((c) => PLACES[c]);
    const today = dayKey(Date.now()), tomorrow = dayKey(Date.now() + DAY);
    const list = events.filter((e) => (ui.range === "today" ? dayKey(e.time) === today : ui.range === "tomorrow" ? dayKey(e.time) === tomorrow : true)
      && (ui.impact === "all" || (LEVEL[e.impact] || 0) >= (ui.impact === "big" ? 3 : 2)) && (!ui.mine || currencies.includes(e.currency)));
    const days = {};
    for (const e of list) (days[dayKey(e.time)] ??= []).push(e);
    const empty = !events.length ? "The calendar isn't answering right now, so APEX can't tell you if a report is coming. It tries again every 5 minutes." : `No ${ui.impact === "big" ? "big " : ""}reports ${ui.range === "week" ? "this week" : ui.range}${ui.mine ? " for your markets" : ""}. ${ui.impact === "all" ? "" : "Smaller ones are under All reports."}`;
    return `<h3 class="nw-h">Economic calendar</h3>
      <p class="nw-lead"><b>Around a big report, spreads widen and prices jump.</b> A tight stop can be hit by the spread alone. APEX's bot opens no new trades on the markets a big report moves, from ${guard[0]} minutes before to ${guard[1]} minutes after.</p>
      <div class="nw-bar">${seg("range", [["today", "Today"], ["tomorrow", "Tomorrow"], ["week", "This week"]])}<i></i>${seg("impact", [["all", "All reports"], ["mid", "Medium & big"], ["big", "Big only"]])}
        ${currencies.length ? `<label class="nw-mine" title="${currencies.join(", ")}: they move the markets your bot follows"><input type="checkbox" data-mine ${ui.mine ? "checked" : ""}> ${currencies.length < 3 ? `Only ${currencies.join(" & ")} (my markets)` : "Only my markets"}</label>` : ""}</div>
      ${Object.entries(days).map(([k, es]) => `<section class="nw-day${folded.has(k) ? " shut" : ""}"><button class="nw-dayhead" data-fold="${k}" aria-expanded="${!folded.has(k)}"><svg viewBox="0 0 12 8" aria-hidden="true"><path d="m1.500 1.500 4.500 4.500 4.500-4.500"/></svg><b>${esc(dayName(es[0].time))}</b>${k === today ? "<span>Today</span>" : k === tomorrow ? "<span>Tomorrow</span>" : ""}<small>${es.length} report${es.length > 1 ? "s" : ""}</small></button>${rows(es)}</section>`).join("") || `<div class="mine-empty"><b>Nothing here</b><p class="muted">${empty}</p></div>`}
      ${note(`Times are in your time zone. Tap a report to see what it means. Data: Forex Factory's weekly calendar, checked every hour. It has the expected and last numbers, not the result.${got.week.failed && events.length ? " The last check failed, so changes since then may be missing." : ""}`)}`;
  }

  const story = (s) => `<article class="nw-story${s.image ? "" : " bare"}">${picture(s)}<div>${link(s)}<p>${esc(s.text)}</p><footer><span>${ago(s.time)}</span><b>${esc(s.source)}</b>${tags(s)}</footer></div></article>`;
  function headlineList() {
    const q = ui.q.trim().toLowerCase(), mine = got.week?.symbols || [];
    const list = got.stories.stories.filter((s) => (ui.market ? s.markets.includes(ui.market) : ui.kind === "All" ? true : ui.kind === "mine" ? s.markets.some((m) => mine.includes(m)) : s.kind === ui.kind)
      && (!q || `${s.title} ${s.text} ${s.source} ${s.markets.join(" ")}`.toLowerCase().includes(q)));
    return (list.slice(0, shown).map(story).join("") || `<div class="mine-empty"><b>No stories</b><p class="muted">${got.stories.stories.length ? "Nothing matches. Try another group or word." : "No publisher answered. APEX tries again in a minute."}</p></div>`)
      + (list.length > shown ? '<button class="ghost nw-more" data-more>Show more</button>' : "");
  }
  function headlines() {
    if (!got.stories) return fault.stories ? note(`The headlines didn't load: ${esc(fault.stories)}`) : wait;
    return `<h3 class="nw-h">Latest headlines</h3><div class="nw-bar">${ui.market ? `<div class="nw-seg"><button class="on" data-clear>${marketIcon(ui.market)} ${esc(ui.market)} ✕</button></div>` : seg("kind", [["All", "All"], ["Crypto", "Crypto"], ["Forex", "Forex"], ["Stocks", "Stocks"], ["mine", "My markets"]])}
      <input type="search" class="nw-find" placeholder="Search headlines" aria-label="Search headlines" value="${esc(ui.q)}"></div><div class="nw-list">${headlineList()}</div>
      ${note(`Titles and summaries come from the publishers' own feeds, refreshed every 10 minutes. Tap one to read it on their site.${got.stories.failed.length ? ` Not answering right now: ${got.stories.failed.map(esc).join(", ")}.` : ""}`)}`;
  }

  const spark = (v) => { if (!v?.length) return ""; const a = Math.min(...v), b = Math.max(...v); return `<svg class="nw-spark ${v.at(-1) >= v[0] ? "up" : "down"}" viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true"><path d="M${v.map((y, i) => `${((i / (v.length - 1 || 1)) * 100).toFixed(1)},${(28 - ((y - a) / (b - a || 1)) * 26).toFixed(1)}`).join("L")}"/></svg>`; };
  const price = (p) => (p == null ? "-" : A.fmt(p, p >= 1000 ? 2 : p >= 10 ? 3 : 5));
  const marketRow = (m) => { const n = storiesOn(m.symbol); return `<div class="nw-row" role="row"><button class="m" data-chart="${esc(m.symbol)}" title="Open the chart">${marketIcon(m.symbol)}<span><b>${esc(m.symbol)}</b><small>${esc(m.name)}${m.open === false ? " · closed" : ""}</small></span></button><span class="s">${spark(m.spark)}</span><span class="n">${price(m.price)}</span><span class="n">${pct(m.change_pct)}</span><span class="n">${n ? `<button class="nw-link" data-stories="${esc(m.symbol)}">${n} stor${n > 1 ? "ies" : "y"} ›</button>` : "-"}</span></div>`; };
  const marketTable = (list) => `<div class="nw-table nw-mk" role="table"><div class="nw-row head" role="row"><span>Market</span><span>Lately</span><span>Last</span><span>24 h</span><span>In the news</span></div>${list}</div>`;
  function markets() {
    if (!got.markets) return fault.markets ? note(`The markets didn't load: ${esc(fault.markets)}`) : wait;
    const groups = [...new Set(got.markets.map((m) => m.category))];
    return `<h3 class="nw-h">Markets</h3><div class="nw-bar">${seg("group", [["All", "All"], ...groups.map((g) => [g, g])])}</div>
      ${groups.filter((g) => ui.group === "All" || g === ui.group).map((g) => `<section class="nw-group"><h4>${esc(g)}</h4>${marketTable(got.markets.filter((m) => m.category === g).map(marketRow).join(""))}</section>`).join("")}`;
  }

  const share = (title, counts, total, name) => { const top = Object.entries(counts).sort((a, b) => b[1] - a[1]), max = top[0]?.[1] || 1; return top.length ? `<section><h4>${title} <small>${total}</small></h4>${top.slice(0, 7).map(([k, n]) => `<div class="nw-share">${name(k)}<i><u style="width:${(n / max) * 100}%"></u></i><b>${n}</b></div>`).join("")}</section>` : ""; };
  function overview() {
    const events = got.week?.events || [], today = events.filter((e) => e.impact === "High" && dayKey(e.time) === dayKey(Date.now())).length;
    const next = coming(events).find((e) => e.impact === "High");
    const mood = today > 2 ? ["Busy day", "Prices can jump around the reports."] : today ? ["Some big news", "Prices can jump around that time."] : ["Calm day", "No big reports today."];
    const strip = got.week && !events.length ? `<section class="mine-day"><div><b>No calendar right now</b><span class="muted">It isn't answering, so check for big reports elsewhere. APEX tries again every 5 minutes.</span></div></section>` : got.week ? `<section class="mine-day"><div>${`<i class="mine-level l${Math.min(3, today + 1)}"><u></u><u></u><u></u></i>`}<b>${mood[0]}</b><span class="muted">${today ? `${today} big report${today > 1 ? "s" : ""} today. ` : ""}${mood[1]}</span></div>${next ? `<div>Next big report ${flagIcon(next.currency)}<b>${esc(next.title)}</b><b data-until="${next.time}">in ${until(next.time)}</b></div>` : ""}</section>` : fault.week ? "" : wait;
    const list = got.stories?.stories || [], fresh = list.filter((s) => Date.now() - Date.parse(s.time) < DAY), // stories about a market before the rest
      best = [...fresh.filter((s) => s.markets.length), ...fresh.filter((s) => !s.markets.length)], lead = best.find((s) => s.image) || best[0], rest = best.filter((s) => s !== lead);
    const mini = (s) => `<li>${link(s)}<small>${ago(s.time)} · ${esc(s.source)}</small></li>`;
    const top = lead ? `<div class="nw-top"><article class="nw-lead-story${lead.image ? "" : " bare"}">${picture(lead)}<div>${link(lead)}<p>${esc(lead.text)}</p><small>${ago(lead.time)} · ${esc(lead.source)}</small></div></article><ul class="nw-mini">${rest.slice(0, 5).map(mini).join("")}</ul></div>` : got.stories || fault.stories ? note("No publisher answered yet. APEX tries again in a minute.") : wait;
    const soon = coming(events).filter((e) => (LEVEL[e.impact] || 0) >= 2).slice(0, 6);
    const mk = got.markets || [], own = mk.filter((m) => (got.week?.symbols || []).includes(m.symbol)).slice(0, 6);
    const moves = mk.filter((m) => m.change_pct != null && m.open !== false).sort((a, b) => Math.abs(b.change_pct) - Math.abs(a.change_pct)).slice(0, 5);
    const about = {}, still = {};
    for (const s of list) for (const m of s.markets) about[m] = (about[m] || 0) + 1;
    const left = coming(events).filter((e) => e.impact !== "Holiday");
    for (const e of left) still[e.currency] = (still[e.currency] || 0) + 1;
    const head = (title, tab, text) => `<div class="nw-head"><h3 class="nw-h">${title}</h3><button class="nw-link" data-nt="${tab}">${text} ›</button></div>`;
    return `${strip}${head("Top stories", "headlines", "All headlines")}${top}
      ${events.length ? head("Coming up", "calendar", "Full calendar") + (soon.length ? rows(soon, true) : note("No more medium or big reports this week.")) : ""}
      ${own.length ? head("Your markets", "markets", "All markets") + marketTable(own.map(marketRow).join("")) : ""}
      ${moves.length ? `${head("Biggest moves", "markets", "All markets")}<div class="nw-moves">${moves.map((m) => `<button data-chart="${esc(m.symbol)}">${marketIcon(m.symbol)}<span><b>${esc(m.symbol)}</b><small>${esc(m.name)}</small></span>${spark(m.spark)}<strong>${pct(m.change_pct)}</strong></button>`).join("")}</div>` : ""}
      <div class="nw-two">${share("What the news is about", about, `${list.length} stories`, (k) => `<button class="nw-link" data-stories="${k}">${marketIcon(k)}${k}</button>`)}${share("Reports still to come this week", still, `${left.length} reports`, (k) => `<span>${flagIcon(k)}${esc(k)}</span>`)}</div>`;
  }

  function draw() {
    root.querySelectorAll(".mine-tabs button").forEach((b) => { const on = b.dataset.nt === ui.tab; b.classList.toggle("on", on); b.setAttribute("aria-selected", on); });
    const open = [...body.querySelectorAll("details[open] summary .r b")].map((b) => b.textContent);
    body.innerHTML = { overview, headlines, calendar, markets }[ui.tab]();
    body.querySelectorAll("details").forEach((d) => { if (open.includes(d.querySelector(".r b").textContent)) d.open = true; });
    body.querySelectorAll("img").forEach((i) => i.addEventListener("error", () => { i.parentElement.classList.add("bare"); i.remove(); }));
  }

  // ------------------------------------------------------------ what a tap does
  const go = (tab) => { ui.tab = tab; save(); draw(); document.getElementById("panel").scrollTop = 0; };
  root.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    const d = b.dataset;
    if (d.nt) { ui.market = ""; go(d.nt); }
    else if (d.set) { ui[d.set] = d.v; shown = 40; save(); draw(); }
    else if (d.fold) { if (!folded.delete(d.fold)) folded.add(d.fold); draw(); }
    else if (d.stories) { ui.market = d.stories; ui.q = ""; shown = 40; go("headlines"); }
    else if (d.clear != null) { ui.market = ""; draw(); }
    else if (d.more != null) { shown += 40; body.querySelector(".nw-list").innerHTML = headlineList(); }
    else if (d.chart) {
      const pick = document.getElementById("symbol");
      if (![...pick.options].some((o) => o.value === d.chart)) return A.toast("That market isn't in APEX's list");
      if (pick.value !== d.chart) { pick.value = d.chart; pick.dispatchEvent(new Event("change")); }
      A.closePanel();
    }
  });
  root.addEventListener("change", (e) => { if (e.target.dataset.mine != null) { ui.mine = e.target.checked; save(); draw(); } });
  root.addEventListener("input", (e) => { if (e.target.matches(".nw-find")) { ui.q = e.target.value; shown = 40; body.querySelector(".nw-list").innerHTML = headlineList(); } });

  const visible = () => !document.hidden && !root.classList.contains("hidden") && !document.getElementById("panel").classList.contains("closed");
  function load() {
    asked = Date.now();
    for (const [key, path, pick] of [["week", "/api/news/week", (r) => r], ["stories", "/api/news/headlines", (r) => r], ["markets", "/api/watchlist", (r) => r.markets]]) {
      A.api(path).then((r) => { got[key] = pick(r); delete fault[key]; }, (err) => { fault[key] = err.message; }).then(() => {
        if (visible() && document.activeElement?.className !== "nw-find") draw(); // never while a search is being typed
      });
    }
    draw();
  }
  setInterval(() => {
    if (!visible()) return;
    body.querySelectorAll("[data-until]").forEach((x) => { x.textContent = Date.parse(x.dataset.until) > Date.now() ? `in ${until(x.dataset.until)}` : "now"; });
    if (Date.now() - asked > 120000) load();
  }, 15000);
  return load;
}
