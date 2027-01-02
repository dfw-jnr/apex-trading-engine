// Your own trading (server: apex/features_api.py): results, journal, weekly report, guardrails,
// challenge mode, remembered setups and the pre-trade checklist, in a "Me" panel; the "News" page is in news.js. Everything here reads and warns: it never places or closes a broker trade.

import { marketIcon } from "/static/market.js?v=20261230aa";
import { firmCards } from "/static/firms.js?v=20270102c";
import { initNews } from "/static/news.js?v=20261231k";

const A = window.apex;
const $ = (id) => document.getElementById(id);
const esc = (s) => A.escapeHtml(s ?? "");
const money = (v) => (v == null ? "-" : `${v >= 0 ? "+" : "−"}${A.fmt(Math.abs(v), 2)}`);
const cls = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
const when = (t) => new Date(t * 1000).toLocaleString(undefined, { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
const ICON = {
  me: '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="7" r="3.2"/><path d="M3.5 17c1-3.300 3.500-5 6.500-5s5.500 1.700 6.500 5"/></svg>',
  news: '<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="3" y="4" width="14" height="12" rx="2"/><path d="M6 8h8M6 11h8M6 14h5"/></svg>',
};

// ---------------------------------------------------------------- the panels and their rail buttons
const rail = document.querySelector(".rail");
const before = rail.querySelector("hr");
for (const [name, label] of [["me", "Me"], ["news", "News"]]) {
  const b = document.createElement("button");
  b.dataset.open = name;
  b.setAttribute("aria-label", label);
  b.innerHTML = `<i>${ICON[name]}</i><span class="rl">${label}</span>`;
  b.addEventListener("click", () => { A.openPanel(name); if (b.classList.contains("on")) load(name); });
  rail.insertBefore(b, before);
}

const TABS = [["results", "Results"], ["journal", "Journal"], ["report", "Week"], ["guard", "Guardrails"],
  ["challenge", "Challenge"], ["setups", "Setups"], ["checklist", "Checklist"]];
const panel = $("panel");
panel.insertAdjacentHTML("beforeend", `
  <div class="panel-body hidden mine" data-panel="me">
    <h2>Me</h2>
    <p class="muted">Your own trading, read from MetaTrader. APEX only looks and warns here, except on a linked challenge demo, where it enforces the firm's rules like the firm would.</p>
    <div class="mine-tabs" role="tablist">${TABS.map(([k, l], i) => `<button role="tab" data-tab="${k}" class="${i ? "" : "on"}">${l}</button>`).join("")}</div>
    <div class="mine-filter">
      <div class="seg" id="mine-who"><button data-who="you" class="on">My trades</button><button data-who="apex">APEX copies</button><button data-who="bot">Practice bot</button><button data-who="backtest">Backtests</button></div>
      <div class="seg" id="mine-days"><button data-days="7">7d</button><button data-days="30">30d</button><button data-days="90" class="on">90d</button><button data-days="0">All</button></div>
    </div>
    <div id="mine-body"><div class="skeleton"></div></div>
  </div>
  <div class="panel-body hidden mine nw" data-panel="news"></div>`);

const loadNews = initNews(A, panel.querySelector('[data-panel="news"]'));
const ui = { tab: "results", who: "you", days: 90, turn: 0, month: null, day: null };
// Signed in as someone other than the owner: a space of their own, built on their practice account. The owner's
// broker, guardrails and saved setups aren't theirs (the server refuses them too), so they aren't shown.
(async function guestMe() {
  for (let i = 0; i < 50 && !A.state.config; i++) await new Promise((r) => setTimeout(r, 200));
  if (!A.state.config?.guest) return;
  const me = panel.querySelector('[data-panel="me"]');
  me.querySelector("p.muted").textContent = "Your own space: your practice trades, journal and challenge. Nobody else's account is shown here.";
  for (const k of ["guard", "setups"]) me.querySelector(`.mine-tabs [data-tab="${k}"]`)?.remove();
  for (const k of ["apex"]) me.querySelector(`#mine-who [data-who="${k}"]`)?.remove();
})();
// Reads for one tab. An answer that lands after another tab was opened is dropped, or it would draw over that tab.
// Every answer is kept: a page opens at once with what it showed last time, then quietly brings itself up to date.
const kept = new Map();
let quietTurn = -1; // a redraw with fresh answers asks nothing more
const read = (path) => {
  const turn = ui.turn, hit = kept.get(path);
  if (hit && quietTurn === turn) return Promise.resolve(hit);
  const fresh = A.api(path).then((r) => {
    const changed = !hit || JSON.stringify(hit) !== JSON.stringify(r);
    kept.set(path, r);
    if (hit && changed && turn === ui.turn && !panel.querySelector('[data-panel="me"]').classList.contains("hidden")) load("me", true);
    return r;
  });
  if (hit) { fresh.catch(() => {}); return Promise.resolve(hit); }
  return new Promise((ok, no) => fresh.then((r) => turn === ui.turn && ok(r), (e) => turn === ui.turn && no(e)));
};
const seg = (id, key, attr) => $(id).addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  $(id).querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
  ui[key] = attr === "days" ? +b.dataset.days : b.dataset[attr];
  load("me");
});
seg("mine-who", "who", "who");
seg("mine-days", "days", "days");
panel.querySelector(".mine-tabs").addEventListener("click", (e) => {
  const b = e.target.closest("[data-tab]"); if (!b) return;
  b.parentElement.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
  ui.tab = b.dataset.tab;
  load("me");
});

function load(name, quiet = false) {
  if (name === "news") return loadNews();
  ui.turn += 1;
  if (quiet) quietTurn = ui.turn;
  ui.day = null;
  const filtered = ["results", "journal", "report"].includes(ui.tab);
  panel.querySelector(".mine-filter").classList.toggle("hidden", !filtered);
  const fn = { results: showResults, journal: showJournal, report: showReport, guard: showGuard,
    challenge: showChallenge, setups: showSetups, checklist: showChecklist }[ui.tab];
  if (ui.who === "backtest" && (ui.tab === "results" || ui.tab === "report")) { $("mine-body").innerHTML = empty(BOOK, "Backtest trades are in the Journal", "Open the Journal tab to see and write notes on them; the Backtest panel shows their results."); return; }
  if (!quiet) $("mine-body").innerHTML = '<div class="skeleton"></div><div class="skeleton"></div>'; // a kept answer replaces it before it shows
  fn().catch((e) => ($("mine-body").innerHTML = `<p class="muted wide">${esc(e.message)}</p>`));
}

// A page with nothing on it yet says what will appear and how it gets there.
const empty = (icon, title, text) => `<div class="mine-empty"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="${icon}"/></svg><b>${title}</b><p class="muted">${text}</p></div>`;
const BOOK = "M5 3h10v14H5zM8 3v14M10.5 7h2.500M10.5 10h2.500", TARGET = "M10 3v3M10 14v3M3 10h3M14 10h3M10 6.500a3.500 3.500 0 1 0 0 7 3.500 3.500 0 0 0 0-7z", CAL = "M4 5h12v12H4zM4 8.500h12M7 3v3M13 3v3";
const none = () => empty(BOOK, "No closed trades here yet", `Trades you close show up by themselves. Try a longer period, or look at ${ui.who === "you" ? "the practice bot" : "your own trades"}.`);
// The big number of a page, with its pennies small.
const big = (v) => { const [a, b] = money(v).split("."); return `<span class="mine-big ${cls(v)}">${a}<small>.${b ?? "00"}</small></span>`; };

const metric = (label, value, c = "") => `<div><small>${label}</small><b class="${c}">${value}</b></div>`;

function curve(points) {
  if (points.length < 2) return "";
  const xs = points.map((p) => p[0]), ys = points.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(0, ...ys), y1 = Math.max(0, ...ys);
  const X = (x) => ((x - x0) / (x1 - x0 || 1)) * 300, Y = (y) => 100 - ((y - y0) / (y1 - y0 || 1)) * 94 - 3;
  const d = points.map((p, i) => `${i ? "L" : "M"}${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join("");
  const end = ys.at(-1), day = (t) => new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  return `<figure class="mine-curve ${end >= 0 ? "up" : "down"}"><svg viewBox="0 0 300 100" preserveAspectRatio="none" role="img" aria-label="Running result, now ${money(end)}">
    <path class="area" d="${d}L300,${Y(0).toFixed(1)}L0,${Y(0).toFixed(1)}z"/><line x1="0" x2="300" y1="${Y(0)}" y2="${Y(0)}" class="zero"/><path class="line" d="${d}"/></svg>
    <figcaption><span>${day(x0)}</span><span>best ${money(y1)} · lowest ${money(y0)}</span><span>${day(x1)}</span></figcaption></figure>`;
}

// Wins stand on the line, losses hang below it.
function bars(rows, label) {
  if (!rows.length) return "";
  const top = Math.max(...rows.map((r) => Math.abs(r.result))) || 1;
  return `<div class="mine-bars">${rows.map((r) => {
    const h = `${Math.max(4, (Math.abs(r.result) / top) * 100)}%`;
    return `<div title="${esc(label(r))}: ${r.trades} trades, ${r.win_rate_pct}% won, ${money(r.result)}"><i>${r.result >= 0 ? `<span class="up" style="height:${h}"></span>` : ""}</i><i>${r.result < 0 ? `<span class="down" style="height:${h}"></span>` : ""}</i><small>${esc(label(r))}</small></div>`;
  }).join("")}</div>`;
}

async function showResults() {
  const r = await read(`/api/my/results?who=${ui.who}&days=${ui.days}`);
  const s = r.summary;
  if (!s.trades) { $("mine-body").innerHTML = none(); return; }
  $("mine-body").innerHTML = `
    <section class="mine-top">
      <div><small class="muted">Result, ${ui.days ? `last ${ui.days} days` : "all time"}</small>${big(s.result)}
        <p>${s.trades} closed trades, <b>${s.win_rate_pct}%</b> won</p></div>
      ${curve(s.curve)}
    </section>
    <div class="metrics four">
      ${metric("Profit factor", s.profit_factor ?? "-", s.profit_factor >= 1 ? "pos" : "neg")}${metric("Worst losing run", s.worst_losing_streak)}
      ${metric("Average win", money(s.avg_win), "pos")}${metric("Average loss", money(s.avg_loss), "neg")}
      ${metric("Worst drop", money(-s.worst_drop), "neg")}${metric("Average trade", money(s.result / s.trades), cls(s.result))}
    </div>
    <div class="mine-cols"><div>
    ${s.leaks.length ? `<h3>Where it leaks</h3><ul class="mine-leaks">${s.leaks.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>` : ""}
    ${s.habits ? `<h3>How you trade</h3>
    <div class="mine-habits">${split("What came just before", s.habits.before)}${split("Session", s.habits.session)}${split("How long you held", s.habits.hold)}${split("Trade number of the day", s.habits.number)}</div>` : ""}
    </div><div>
    <div id="mine-turned"></div>
    <h3>By hour opened (GMT)</h3>${bars(s.by_hour, (x) => String(x.key).padStart(2, "0"))}
    <h3>By day</h3>${bars(s.by_day, (x) => x.key)}
    <h3>By market</h3>
    <div class="table mine-table">${s.by_symbol.map((x) => `<div class="row"><b class="with-mi">${marketIcon(x.key)}${esc(x.key)}</b><span>${x.trades} trades</span><span>${x.win_rate_pct}%</span><span class="${cls(x.result)}">${money(x.result)}</span></div>`).join("")}</div>
    </div></div>`;
  if (!s.losses) return;
  const t = await read(`/api/my/turned?who=${ui.who}&days=${ui.days}`).catch(() => null);
  if (t?.seen && $("mine-turned")) $("mine-turned").innerHTML = `<h3>Losers that were winning first</h3>
    <p class="mine-turned"><b>${t.turned} of ${t.seen}</b> ${t.turned ? `losing trades were once ahead by at least what they lost. They cost ${A.fmt(t.cost, 2)}. Moving the stop to your entry sooner may have saved some of it.` : "losing trades were ever ahead by as much as they lost. When they lost, they lost from the start."}</p>
    ${t.seen < t.losers ? `<small class="muted">Checked ${t.seen} of ${t.losers} losing trades: prices this far back aren't kept for the rest.</small>` : ""}`;
}

// One way of splitting your trades: a line per group, wins to the right and losses to the left of the middle.
function split(title, rows) {
  if (!rows.length) return "";
  const top = Math.max(...rows.map((r) => Math.abs(r.result))) || 1;
  return `<table><caption>${title}</caption>${rows.map((r) => `<tr><th scope="row">${esc(r.key)}<small>${r.trades} trade${r.trades === 1 ? "" : "s"}, ${r.win_rate_pct}% won</small></th>
    <td class="mh-bar" aria-hidden="true"><i class="${r.result >= 0 ? "up" : "down"}" style="width:${Math.max(1.5, (Math.abs(r.result) / top) * 50).toFixed(1)}%"></i></td><td class="${cls(r.result)}">${money(r.result)}</td></tr>`).join("")}</table>`;
}

// The month in days: what each one made or lost, by the day the trades closed, in your own time.
const dayOf = (t) => new Date(t * 1000).toLocaleDateString("en-CA");
function calendar(closes) {
  const days = {};
  for (const [t, pnl] of closes) { const d = (days[dayOf(t)] ??= { n: 0, sum: 0 }); d.n += 1; d.sum += pnl; }
  const months = [...new Set(Object.keys(days).map((d) => d.slice(0, 7)))].sort();
  if (!months.includes(ui.month)) ui.month = months.at(-1);
  const [y, m] = ui.month.split("-").map(Number), at = months.indexOf(ui.month);
  const mine = Object.entries(days).filter(([d]) => d.startsWith(ui.month)).map(([, d]) => d);
  const sum = mine.reduce((s, d) => s + d.sum, 0), up = mine.filter((d) => d.sum > 0).length, down = mine.filter((d) => d.sum < 0).length;
  const lead = (new Date(y, m - 1, 1).getDay() + 6) % 7, last = new Date(y, m, 0).getDate(), today = dayOf(Date.now() / 1000);
  const short = (v) => `${v < 0 ? "−" : "+"}${Math.abs(v) >= 1000 ? `${(Math.abs(v) / 1000).toFixed(1)}k` : Math.abs(v).toFixed(Math.abs(v) < 10 ? 1 : 0)}`;
  const cells = Array.from({ length: last }, (_, i) => {
    const key = `${ui.month}-${String(i + 1).padStart(2, "0")}`, d = days[key], c = d ? (d.sum > 0 ? "win" : d.sum < 0 ? "loss" : "flat") : "";
    return d ? `<button type="button" class="${c}${ui.day === key ? " on" : ""}${key === today ? " today" : ""}" data-day="${key}" aria-pressed="${ui.day === key}" aria-label="${i + 1}: ${money(d.sum)}, ${d.n} trades"><small>${i + 1}</small><b>${short(d.sum)}</b><i>${d.n} trade${d.n === 1 ? "" : "s"}</i></button>`
      : `<span class="${key === today ? "today" : ""}"><small>${i + 1}</small></span>`;
  }).join("");
  return `<section class="mine-cal"><header><button type="button" data-month="${months[at - 1] ?? ""}" ${at > 0 ? "" : "disabled"} aria-label="Earlier month">‹</button>
      <h3>${new Date(y, m - 1, 1).toLocaleDateString(undefined, { month: "long", year: "numeric" })}</h3><button type="button" data-month="${months[at + 1] ?? ""}" ${at < months.length - 1 ? "" : "disabled"} aria-label="Later month">›</button>
      <p><b class="${cls(sum)}">${money(sum)}</b> <span class="muted">${up} green day${up === 1 ? "" : "s"}, ${down} red</span></p></header>
    <div class="mc-grid">${["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => `<em>${d}</em>`).join("")}${"<span class='out'></span>".repeat(lead)}${cells}</div></section>`;
}

const MOODS = ["calm", "confident", "rushed", "angry", "scared", "bored"];
// Backtest trades live on this device (saved by the Backtest panel), with their notes.
const btTrades = () => JSON.parse(localStorage.getItem("apex-backtest-trades") || "[]");
async function showJournal() {
  const r = ui.who === "backtest" ? { trades: btTrades() } : await read(`/api/my/results?who=${ui.who}&days=${ui.days}`);
  if (!r.trades.length) { $("mine-body").innerHTML = none(); return; }
  drawJournal(r.trades, r.summary?.closes ?? r.trades.filter((t) => t.close).map((t) => [t.close, t.pnl]));
}

function drawJournal(all, closes) {
  const cal = closes.length ? calendar(closes) : "";
  const trades = ui.day ? all.filter((t) => dayOf(t.close) === ui.day) : all;
  $("mine-body").innerHTML = `${cal}<p class="muted mine-daybar">${ui.day ? `${new Date(`${ui.day}T12:00`).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}${trades.length ? "" : ": these trades are older than the newest 300 listed here"} <button type="button" class="ghost" data-day="">Show all trades</button>` : "Tap a day to see its trades. Tap a trade to write how it went, or see it on the chart."}</p>
    <div class="mine-journal">${trades.map((t) => `
      <details data-key="${esc(t.key)}">
        <summary><span class="side ${t.side === "BUY" ? "pos" : "neg"}">${t.side}</span><b class="with-mi">${marketIcon(t.symbol)}${esc(t.symbol)}</b>
          <small class="muted">${when(t.open)}<span class="long"> · </span><span>${t.minutes < 90 ? `${Math.round(t.minutes)} min` : `${(t.minutes / 60).toFixed(1)} h`}</span></small>
          <span class="${cls(t.pnl)}">${money(t.pnl)}</span>${t.note ? '<i class="has-note" title="Has a note">✎</i>' : ""}</summary>
        <div class="mine-note">
          <div class="chips">${MOODS.map((m) => `<label><input type="radio" name="m-${esc(t.key)}" value="${m}" ${t.note?.mood === m ? "checked" : ""}/> ${m}</label>`).join("")}</div>
          <textarea rows="3" placeholder="Why did you take it? What would you do differently?">${esc(t.note?.text)}</textarea>
          <div class="mine-actions"><button class="primary save">Save note</button><button class="ghost replay" data-symbol="${esc(t.symbol)}" data-open="${t.open}" data-close="${t.close}">Show on chart</button></div>
        </div>
      </details>`).join("")}</div>`;
  $("mine-body").querySelectorAll("[data-month], [data-day]").forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.month != null) { ui.month = b.dataset.month; ui.day = null; } else ui.day = b.dataset.day === ui.day ? null : b.dataset.day || null;
    drawJournal(all, closes);
  }));
  $("mine-body").querySelectorAll("details").forEach((d) => {
    d.querySelector(".save").addEventListener("click", async () => {
      const mood = d.querySelector("input:checked")?.value || "";
      if (ui.who === "backtest") {
        const all = btTrades(), t = all.find((x) => x.key === d.dataset.key);
        if (t) { t.note = { text: d.querySelector("textarea").value, mood }; localStorage.setItem("apex-backtest-trades", JSON.stringify(all)); }
      } else await A.api("/api/my/note", { key: d.dataset.key, text: d.querySelector("textarea").value, mood });
      const row = all.find((x) => x.key === d.dataset.key);
      if (row) row.note = { text: d.querySelector("textarea").value, mood }; // kept when a day is picked and the list is drawn again
      A.toast("Note saved");
      if (!d.querySelector(".has-note")) d.querySelector("summary").insertAdjacentHTML("beforeend", '<i class="has-note">✎</i>');
    });
    d.querySelector(".replay").addEventListener("click", (e) => showTrade(e.target.dataset.symbol, +e.target.dataset.open, +e.target.dataset.close));
  });
}

async function showReport() {
  const days = ui.days || 7;
  const r = await read(`/api/my/report?who=${ui.who}&days=${days}`);
  $("mine-body").innerHTML = `<h3>The last ${days} days</h3>
    <ul class="mine-leaks report">${r.lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>
    ${r.trades ? `<div class="metrics four">${metric("Result", money(r.result), cls(r.result))}${metric("Win rate", `${r.win_rate_pct}%`)}${metric("Best market", esc(r.best_market ?? "-"))}${metric("Worst losing run", r.worst_losing_streak)}</div>${curve(r.curve)}` : ""}`;
}

async function showGuard() {
  const g = await read("/api/my/guard");
  const r = g.rules;
  const field = (k, label, unit, step = 1) => `<label class="mine-field">${label}<span><input type="number" min="0" step="${step}" data-k="${k}" value="${r[k]}"/> ${unit}</span></label>`;
  $("mine-body").innerHTML = `
    ${g.warnings.length ? g.warnings.map((w) => `<div class="mine-warn" role="alert">⚠ ${esc(w.text)}</div>`).join("") : '<div class="mine-ok">✓ No rule broken today.</div>'}
    <p class="muted">Your own limits for the trades you place yourself. APEX warns you on the page and on your phone; it never blocks or closes a trade.</p>
    <label class="mine-switch"><input type="checkbox" id="g-on" ${r.on ? "checked" : ""}/> Guardrails on</label>
    ${field("daily_loss", "Stop for the day after losing", "$", 1)}
    ${field("max_trades", "Most trades a day", "trades")}
    ${field("cool_minutes", "Wait after a loss", "minutes")}
    ${field("max_losses_in_row", "Stop after losses in a row", "losses")}
    <button class="primary" id="g-save">Save my limits</button>`;
  $("g-save").addEventListener("click", async () => {
    const body = { on: $("g-on").checked };
    $("mine-body").querySelectorAll("input[data-k]").forEach((i) => (body[i.dataset.k] = i.value));
    try { await A.api("/api/my/guard", body); A.toast("Limits saved"); showGuard(); } catch (e) { A.toast(e.message); }
  });
}

// The practice challenge: which trades it counts is said on it, as it stands on the same page as the real demo's.
const paperRun = (run) => `
        <div class="mine-chal-head"><b>${esc(run.name)}</b><span class="badge">${run.status === "passed" ? "Passed ✓" : run.status === "failed" ? "Failed" : "Running"}</span></div>
        <small class="muted mine-chal-who">Counts ${run.who === "bot" ? "the practice bot's closed trades" : "the closed trades of your main MetaTrader account"} since ${when(run.started)}. Your challenge demo is not part of it.</small>
        ${run.why ? `<p class="neg">${esc(run.why)}</p>` : ""}
        <div class="mine-progress" role="progressbar" aria-valuenow="${run.progress_pct}" aria-valuemin="0" aria-valuemax="100"><span style="width:${run.progress_pct}%"></span></div>
        <small class="muted">${run.gain_pct}% of a ${run.target_pct}% target</small>
        <div class="metrics four">${metric("Balance", A.fmt(run.balance, 2))}${metric("Trading days", `${run.days} / ${run.min_days}`)}
          ${metric("Room to max loss", A.fmt(run.room_to_max_loss, 2), run.room_to_max_loss > 0 ? "pos" : "neg")}${metric("Worst day", money(run.worst_day), cls(run.worst_day))}
          ${metric("Daily limit", A.fmt(run.daily_limit, 2))}${metric("Trades", run.trades)}</div>`;
let firms = null; // the prop firm cards on the open page
async function showChallenge() {
  const c = await read("/api/my/challenge");
  const run = c.running;
  $("mine-body").innerHTML = `
    <section class="firms" id="firms"></section>
    <section id="c-box"><h3 class="prop-other">Practice challenge, from closed trades</h3>
    <p class="muted">Practise by a firm's published rules before you pay for the real one. It counts closed trades and GMT days only. The firm's own fine print can differ.</p>
    ${run ? `
      <div class="mine-chal ${run.status}"><div data-paper>${paperRun(run)}</div>
        <button class="ghost" id="c-stop">Stop this challenge</button>
      </div>` : '<p class="muted">None running. Pick a firm\'s program above and tap <b>Practise this</b>.</p>'}</section>`;
  firms = firmCards($("firms"), {
    programs: c.programs || [], esc, fmt: A.fmt, practising: run?.preset, mine: A.state.config?.guest ? "My practice trades" : "My Exness trades",
    practise: async (p, size, who) => {
      try { await A.api("/api/my/challenge", { preset: p.key, who, start_balance: size }); A.toast(`Practice started: ${p.firm} ${p.program}`); await showChallenge(); $("c-box")?.scrollIntoView({ block: "center" }); } catch (e) { A.toast(e.message); }
    },
  });
  const paper = $("mine-body").querySelector("[data-paper]");
  if (paper) { // its numbers follow the trades while the page is open
    const timer = setInterval(async () => {
      if (!paper.isConnected) { clearInterval(timer); return; }
      if (document.hidden) return;
      try {
        const now = (await A.api("/api/my/challenge", null, 1)).running;
        if (!now) return;
        paper.innerHTML = paperRun(now);
        paper.parentElement.className = `mine-chal ${now.status}`;
      } catch { /* the next look is seconds away */ }
    }, 10_000);
  }
  $("c-stop")?.addEventListener("click", async () => { await A.api("/api/my/challenge", { stop: true }); showChallenge(); });
  showProp();
}

// A real prop-firm account in its own MetaTrader: live progress against the firm's rules. Read and warn only.
// Balance through the phase, with the target and the max-loss floor.
function propCurve(s) {
  const pts = s.curve || [];
  if (pts.length < 2) return `<div class="prop-curve muted">The balance line fills in as the challenge runs.</div>`;
  const top = (s.base ?? s.start_balance) + (s.target || 0), lo = Math.min(s.max.floor, ...pts.map((p) => p[2])), hi = Math.max(top, ...pts.map((p) => p[1]));
  const y = (v) => 94 - ((v - lo) / (hi - lo || 1)) * 88, x = (k) => (k / (pts.length - 1)) * 100;
  const line = (k) => pts.map((p, n) => `${n ? "L" : "M"}${x(n).toFixed(2)},${y(p[k]).toFixed(2)}`).join("");
  // The words sit beside the drawing, not in it: stretched text can't be read.
  const mark = (v, cls, label) => `<span class="pc-mark ${cls}" style="top:calc(var(--h) * ${(y(v) / 100).toFixed(4)})">${label} <b>${A.fmt(v, 0)}</b></span>`;
  return `<figure class="prop-curve"><svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label="Balance through the phase">
    ${s.target ? `<path class="t" d="M0,${y(top)}H100"/>` : ""}<path class="f" d="M0,${y(s.max.floor)}H100"/>
    <path d="${line(2)}" class="eq"/><path d="${line(1)}" class="bal"/></svg>
    ${s.target ? mark(top, "t", "Target") : ""}${mark(s.max.floor, "f", "Max loss")}
    <figcaption><span><i class="bal"></i>Balance</span><span><i class="eq"></i>With open trades</span></figcaption></figure>`;
}

const propTargetLine = (s) => `${money(s.profit_open ?? s.profit)} with open trades · target ${A.fmt(s.target, 0)}`;
// The profit is there but the phase isn't passed yet: say what the firm still waits for.
const propLeft = (s) => {
  if (s.result || !s.target || s.profit < s.target) return "";
  const days = Math.max(0, (s.min_days || 0) - s.days), open = s.positions?.length ?? s.open ?? 0, many = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
  const todo = [
    days && `Open at least one trade on ${many(days, "more day")}; a small one is enough.`,
    open && `Close your ${many(open, "open trade")}: a phase is passed with nothing open.`,
    !days && !open && s.rule.consistency && `The firm's best-day rule still waits: no single day may make more than ${s.rule.consistency}% of the profit.`,
  ].filter(Boolean);
  const keep = s.profit - s.target;
  return `<div class="prop-banner"><b>Target reached${days ? `, ${many(days, "more trading day")} to go` : ""}</b><span>${todo.join(" ")} You are ${A.fmt(keep, 2)} above the target: stay there to pass.</span></div>`;
};
const propDailyLine = (s) => { const h = Math.floor(s.resets_in / 3600), m = Math.floor((s.resets_in % 3600) / 60); return `of ${A.fmt(s.daily.limit, 0)}. New day in ${h} h ${m} min`; };
// Red, on the Challenge page and the chart strip, while MetaTrader won't take APEX's orders.
const propAlgo = (s) => (s.algo ? `<div class="prop-banner bad prop-algo"><b>APEX can't trade here</b><span>${esc(s.algo)}</span></div>` : "");
const propEquityLine = (s) => `equity ${A.fmt(s.equity, 2)} · open ${money(s.open_pnl ?? 0)}`;
const propTrades = (list) => (list && list.length
  ? `<table class="prop-days"><tr><th>Market</th><th>Side</th><th>Lots</th><th>SL / TP</th><th>Now</th></tr>${list.map((t) => `<tr><td>${esc(t.symbol)}</td><td>${t.side}</td><td>${t.lots}</td><td>${t.sl ?? "–"} / ${t.tp ?? "–"}</td><td class="${cls(t.pnl)}">${money(t.pnl)}</td></tr>${t.close_error ? `<tr class="prop-closefail"><td colspan="5">Couldn't close: ${esc(t.close_error)}</td></tr>` : ""}`).join("")}</table>`
  : '<p class="muted">No open trades.</p>');

// While the challenge page is open and visible, the moving numbers update every 2 seconds, in place: the scroll,
// an open section and a half-chosen setting stay as they are.
function propLive(box, first) {
  let s = first, busy = false;
  const set = (sel, html) => { const el = box.querySelector(sel); if (el && el.innerHTML !== html) el.innerHTML = html; };
  const bar = (key, pct, cl) => { const c = box.querySelector(`[data-card="${key}"]`); if (!c) return; c.querySelector(".mine-progress span").style.width = `${Math.max(0, Math.min(100, pct))}%`; if (cl !== undefined) c.querySelector(".mine-progress").className = `mine-progress ${cl}`; };
  const heat = (x) => (x.pct >= 80 ? "hot" : x.pct >= 50 ? "warm" : "");
  const timer = setInterval(async () => {
    if (!box.isConnected) { clearInterval(timer); return; }
    if (document.hidden || busy) return;
    busy = true;
    try {
      const l = await A.api("/api/prop/live");
      if (!l.connected) return;
      if (l.result !== s.result) { clearInterval(timer); showChallenge(); return; } // passed or failed: the page changes
      s = { ...s, ...l };
      set('[data-card="target"] b', money(s.profit)); set('[data-card="target"] span', propTargetLine(s)); bar("target", s.target_pct_done);
      set('[data-card="daily"] b', A.fmt(s.daily.room, 2)); set('[data-card="daily"] span', propDailyLine(s)); bar("daily", s.daily.pct, heat(s.daily));
      set('[data-card="max"] b', A.fmt(s.max.room, 2)); bar("max", s.max.pct, heat(s.max));
      set('[data-live="room"]', A.fmt(s.room, 2)); set('[data-live="left"]', propLeft(s));
      set('[data-live="equity"]', propEquityLine(s)); set('[data-live="trades"]', propTrades(s.positions)); set('[data-live="algo"]', propAlgo(s));
      set('[data-rule="Daily loss"]', `${A.fmt(s.daily.used, 2)} of ${A.fmt(s.daily.limit, 2)} used today`);
      set('[data-rule="Profit target"]', `${money(s.profit)} of ${A.fmt(s.target, 2)}, with every trade closed`);
      const fig = box.querySelector(".prop-curve");
      if (fig && (first.curve || []).length > 1) { const html = propCurve({ ...s, curve: [...first.curve, [Date.now() / 1000, s.balance, s.equity]] }); if (fig.outerHTML !== html) fig.outerHTML = html; }
    } catch { /* the next look is 2 seconds away */ } finally { busy = false; }
  }, 2000);
}

async function showProp() {
  if (A.state.config?.guest) return; // the challenge demo link is the owner's alone
  const box = document.createElement("section");
  box.className = "mine-prop";
  const page = $("mine-body");
  page.appendChild(box);
  let s;
  try { s = await read("/api/prop"); } catch (e) { box.innerHTML = `<p class="muted">${esc(e.message)}</p>`; return; }
  const split = (d) => { // the day's trades and fees apart, where MetaTrader's history gave them
    const [t, f] = (s.split || {})[d] || [];
    return f ? ` <small class="muted">(trades ${money(t)}, fees ${money(f)})</small>` : "";
  };
  if (s.linked) { // the account being traded comes first, the firms and the paper challenge below it
    page.prepend(box);
  }
  if (!s.linked) {
    box.innerHTML = `<h3>Challenge account on MetaTrader 5</h3>
      <p class="muted">Run a prop challenge on a free MetaTrader 5 demo account. The bot can copy its trades onto it, and APEX tracks the firm's rules and warns you here and on your phone at 50%, 80% and 95% of the daily or maximum loss. It's practice money: copying works only on a demo account.</p>
      <ol class="prop-steps">
        <li>Tap <b>Open its MetaTrader</b>. A second MetaTrader opens, separate from your Exness one.</li>
        <li>In that window: <b>File → Open an Account</b>, type <b>Exness</b>, pick it, then <b>Open a demo account</b>. Choose the balance of the challenge (for example 10,000 or 100,000) and finish. You're signed in straight away. APEX never sees the password.</li>
        <li>Back here, choose the same account size on the firm cards above, then tap <b>Link my demo</b> on the program you want.</li>
        <li>Switch on <b>Bot copies its trades here</b> when you're ready.</li></ol>
      <button class="ghost" id="p-open">Open its MetaTrader</button>`;
  } else if (!s.connected) {
    box.innerHTML = `<h3>Challenge account · ${esc(s.rule.name)}</h3><p class="neg">${esc(s.error)}</p>
      <button class="ghost" id="p-open">Open its MetaTrader</button> <button class="ghost" id="p-unlink">Unlink</button>`;
  } else {
    const phases = s.phases || [];
    const road = [...phases.map((t, k) => `<li class="${s.phase > k + 1 ? "done" : s.phase === k + 1 ? "on" : ""}"><b>Phase ${k + 1}</b><small>+${t}%</small></li>`),
      `<li class="${s.funded ? "on" : ""}"><b>Funded</b><small>no target</small></li>`].join("");
    const card = (title, val, sub, pct, state = "", key = "") => `<div class="prop-card ${state}" data-card="${key}"><small>${title}</small><b>${val}</b><span>${sub}</span>
      <div class="mine-progress ${state === "bad" ? "hot" : state === "warn" ? "warm" : state === "good" ? "good" : ""}"><span style="width:${Math.max(0, Math.min(100, pct))}%"></span></div></div>`;
    const lvl = (x) => (x.pct >= 80 ? "bad" : x.pct >= 50 ? "warn" : "");
    const safe = s.safety_pct;
    const banner = s.result === "passed"
      ? `<div class="prop-banner good"><b>Phase ${s.phase} passed ✓</b><span>${esc(s.why || "")}. ${s.phase < phases.length ? `Next: phase ${s.phase + 1}, +${phases[s.phase]}%.` : "Next: the funded stage."}</span>
          <button class="primary" id="p-next">${s.phase < phases.length ? `Start phase ${s.phase + 1}` : "Go funded"}</button></div>`
      : s.result === "failed"
      ? `<div class="prop-banner bad"><b>Try ${s.try} failed</b><span>${esc(s.why || "")}. The try is over, as at the firm${s.enforce ? ": anything opened on this demo is closed at once" : ""}.</span>
          <button class="primary" id="p-retry">Start try ${s.try + 1}</button></div>` : "";
    box.innerHTML = `<div class="prop-head"><div>
        <p class="muted">${s.funded ? "Funded stage" : `Phase ${s.phase} of ${phases.length}`}, try ${s.try}</p>
        <h3>${esc(s.rule.name.replace(/ \(phase \d\)/, ""))} <span>${A.fmt(s.start_balance, 0)}</span> <button class="ghost prop-change" id="p-change">Change firm</button></h3>
        <p class="muted">${esc(s.company || "")} ${esc(String(s.login))}, ${s.demo ? "demo account" : "<b class='prop-bad'>not a demo account</b>"}. ${s.open ? `${s.open} open trade${s.open > 1 ? "s" : ""}.` : "No open trades."}</p></div>
        <ol class="prop-road">${road}</ol></div>
      <div data-live="algo">${propAlgo(s)}</div>${banner}<div data-live="left">${propLeft(s)}</div>
      <p class="prop-room ${s.room < s.daily.limit * 0.2 ? "neg" : ""}"><small>Room before a limit</small><b data-live="room">${A.fmt(s.room, 2)}</b></p>
      <p class="prop-enforce ${s.enforce ? "on" : ""}">${s.enforce ? "<b>Enforced like a prop firm on this demo:</b> breaking a rule closes everything and ends the try." : "<b>Watching only:</b> enforcing is switched off, so APEX warns but closes nothing."}</p>
      <div class="prop-cards">
        ${card("Profit target", s.target ? money(s.profit) : "No target", s.target ? propTargetLine(s) : "keep inside the limits", s.target ? s.target_pct_done : 0, s.target_pct_done >= 100 ? "good" : "", "target")}
        ${card("Trading days", s.min_days ? `${s.days} of ${s.min_days}` : s.days, s.min_days ? "days that count, as the firm counts them" : "no minimum", s.min_days ? (100 * s.days) / s.min_days : 100, s.days >= s.min_days ? "good" : "")}
        ${card("Left before the daily limit", A.fmt(s.daily.room, 2), propDailyLine(s), s.daily.pct, lvl(s.daily), "daily")}
        ${card("Left before the max loss", A.fmt(s.max.room, 2), `stay above ${A.fmt(s.max.floor, 0)}${s.rule.trailing ? ", which moves up with you" : ""}`, s.max.pct, lvl(s.max), "max")}
      </div>
      <section class="prop-open"><h4>Open trades <small class="muted" data-live="equity">${propEquityLine(s)}</small></h4><div data-live="trades">${propTrades(s.positions)}</div></section>
      ${propCurve(s)}
      <div class="prop-two">
        <section><h4>Your safety stop</h4>
          <p class="muted">Most challenges are lost on one bad day, not by a bad strategy. The bot stops copying for the day once <b>${safe}%</b> of a loss limit would be used, counting the open trades' stops.</p>
          <label class="mine-field">Stop at<span><select id="p-safe">${[50, 60, 70, 80, 90].map((v) => `<option ${v === safe ? "selected" : ""}>${v}</option>`).join("")}</select> % of a limit</span></label>
          <label class="prop-copy"><input type="checkbox" id="p-copy" ${s.copy ? "checked" : ""} ${s.demo && !s.result && (s.copy || !s.algo) ? "" : "disabled"}/>
            <span><b>Bot copies its trades here</b><small class="muted">${!s.demo ? "Only a demo account can be copied onto." : s.algo ? "Turn on Algo Trading in its MetaTrader first." : "At most 1% risk a trade, never more than your safety stop leaves."}</small></span></label>
          <label class="prop-copy warnbox"><input type="checkbox" id="p-enforce" ${s.enforce ? "checked" : ""} ${s.demo ? "" : "disabled"}/>
            <span><b>Enforce the rules like the firm</b><small class="muted">On this demo only. Breaking the daily or max loss closes every open trade, yours too, cancels pending orders and ends the try. While a try is over, anything opened here is closed at once.</small></span></label>
        </section>
        <section><h4>Day by day</h4>
          ${s.results.length ? `<table class="prop-days"><tr><th>Day</th><th>Result</th></tr>${s.results.slice().reverse().map(([d, v]) => `<tr><td>${esc(d)}</td><td class="${cls(v)}">${money(v)}${split(d)}</td></tr>`).join("")}</table>
          <p class="muted">A day's result is its closed trades minus the fees (commission, swap), as the balance moves. MetaTrader's history list shows trades without the fees.</p>` : `<p class="muted">The first day appears after the next check.</p>`}
          <h4>Tries</h4>
          ${s.tries.length ? `<table class="prop-days"><tr><th>Try</th><th>Phase</th><th>Result</th></tr>${s.tries.slice().reverse().map((t) => `<tr><td>${t.try}</td><td>${t.phase}</td><td class="${t.result === "passed" ? "pos" : t.result === "stopped" ? "" : "neg"}">${t.result === "passed" ? "Passed" : t.result === "stopped" ? "Stopped" : "Failed"} · ${money(t.profit)}</td></tr>`).join("")}</table>` : `<p class="muted">No finished phases yet.</p>`}
        </section>
      </div>
      <section class="prop-rulelist"><h4>The rules, live</h4>${(s.rules || []).map((r) => `<div class="pr ${r.state}"><b>${esc(r.name)}</b><span>${esc(r.value)}</span><span data-rule="${esc(r.name)}">${esc(r.live)}</span>${r.how ? `<small class="muted">How it works here: ${esc(r.how)}</small>` : ""}</div>`).join("")}
        <p class="muted">The firm's published rules${s.rule.source ? ` (${esc(s.rule.source)})` : ""}, read ${s.rule.read || "30 Dec 2026"}.</p></section>
      <details class="prop-rules"><summary>The rules, in plain words</summary>
        <p><b>Profit target.</b> Reach +${s.rule.target_pct || 0}% on the balance with every trade closed. Open profit doesn't count. No time limit.</p>
        <p><b>Daily loss ${s.rule.daily_loss_pct}%.</b> Each day starts at midnight ${s.tz === "Europe/Athens" ? "server time (GMT+2, GMT+3 in summer)" : "Prague time"}. That day's floor is the ${s.rule.day_from === "higher" ? "higher of balance and equity" : "balance"} at the start of the day minus ${A.fmt(s.daily.limit, 0)}. Open losses count: touching it even for a moment fails the try.</p>
        <p><b>Max loss ${s.rule.max_loss_pct}%${s.rule.trailing ? ", trailing" : ", static"}.</b> ${s.rule.trailing ? `The floor sits ${A.fmt(s.max.limit, 0)} under the highest balance and moves up with it.` : `Equity may never reach ${A.fmt(s.max.floor, 0)}. The line never moves.`}</p>
        ${s.min_days ? `<p><b>Minimum days ${s.min_days}.</b> ${s.rule.day_rule === "pnl" ? "Days with a trade closed" : "Days with a trade opened"}, in each phase.</p>` : "<p><b>No minimum days.</b></p>"}
        <p class="muted">Numbers from the firm's published rules. Check the firm's own page before you pay: the fine print (news, weekends, server time) can differ.</p>
      </details>
      <button class="ghost" id="p-unlink">Unlink</button>`;
  }
  box.querySelector("#p-next")?.addEventListener("click", async () => { try { await A.api("/api/prop", { action: "next_phase" }); showChallenge(); } catch (e) { A.toast(e.message); } });
  box.querySelector("#p-retry")?.addEventListener("click", async () => {
    if (!confirm("Start a new try? Reset the demo account's balance in MetaTrader first (or open a new demo), so the try starts fresh.")) return;
    try { await A.api("/api/prop", { action: "new_try" }); showChallenge(); } catch (e) { A.toast(e.message); }
  });
  box.querySelector("#p-change")?.addEventListener("click", () => $("firms").scrollIntoView({ behavior: "smooth", block: "start" }));
  if (!s.linked) firms?.demo({ label: "Link my demo", use: async (p, size) => {
    try { await A.api("/api/prop", { preset: p.key, start_balance: size }); showChallenge(); } catch (e) { A.toast(e.message); }
  } });
  else if (s.connected) firms?.demo({ label: "Use on my demo", current: s.preset, size: s.start_balance, use: async (p) => {
    if (!confirm(`Switch the demo to ${p.firm} ${p.program}? It starts again from phase 1 with today's balance. This doesn't change your copy or safety settings.`)) return;
    try { await A.api("/api/prop", { action: "change_firm", preset: p.key }); A.toast(`The demo now follows ${p.firm} ${p.program}`); await showChallenge(); $("mine-body").scrollIntoView({ block: "start" }); } catch (err) { A.toast(err.message); }
  } });
  box.querySelector("#p-safe")?.addEventListener("change", async (e) => { try { await A.api("/api/prop", { action: "settings", safety_pct: +e.target.value }); A.toast(`Safety stop at ${e.target.value}%`); } catch (err) { A.toast(err.message); } });
  box.querySelector("#p-enforce")?.addEventListener("change", async (e) => {
    if (!e.target.checked && !confirm("Stop enforcing? APEX will only warn: a broken rule won't close anything.")) { e.target.checked = true; return; }
    try { await A.api("/api/prop", { action: "settings", enforce: e.target.checked }); showChallenge(); } catch (err) { e.target.checked = !e.target.checked; A.toast(err.message); }
  });
  if (s.linked && s.connected) propLive(box, s);
  box.querySelector("#p-copy")?.addEventListener("change", async (e) => {
    try { await A.api("/api/prop", { copy: e.target.checked }); A.toast(e.target.checked ? "The bot now copies its trades onto the challenge" : "Copying stopped"); } catch (err) { e.target.checked = !e.target.checked; A.toast(err.message); }
  });
  box.querySelector("#p-open")?.addEventListener("click", async () => {
    try { await A.api("/api/prop", { open_terminal: true }); A.toast("Its MetaTrader is opening: open the demo account there, then Link"); } catch (e) { A.toast(e.message); }
  });
  box.querySelector("#p-unlink")?.addEventListener("click", async () => { await A.api("/api/prop", { unlink: true }); showChallenge(); });
}

async function showSetups() {
  const r = await read("/api/setups");
  $("mine-body").innerHTML = `
    <p class="muted"><b>Right-click a candle</b> on the chart (long-press on a phone) and choose <i>Remember this setup</i>. APEX checks every 15 minutes and alerts your phone when that market looks ${r.match_pct}%+ like it again. A reason to look, not a signal.</p>
    ${r.setups.length ? `<div class="table mine-table setups">${r.setups.map((s) => `<div class="row"><b class="with-mi">${marketIcon(s.symbol)}${esc(s.name)}</b><span>${esc(s.symbol)}</span><span title="How alike the newest candle is">${s.last_match == null ? "…" : `${Math.round(s.last_match)}%`}</span><button class="ghost" data-del="${s.id}" aria-label="Forget ${esc(s.name)}">×</button></div>`).join("")}</div>` : empty(TARGET, "No setups saved yet", "Save the first one from a candle where a trade you like started.")}`;
  $("mine-body").querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
    await fetch(`/api/setups?id=${encodeURIComponent(b.dataset.del)}`, { method: "DELETE" });
    showSetups();
  }));
}

async function showChecklist() {
  const r = await read("/api/my/checklist");
  const ask = localStorage.getItem("apex-checklist-ask") !== "off";
  $("mine-body").innerHTML = `
    <p class="muted">Your rules, ticked before every BUY or SELL you place in APEX. One rule per line.</p>
    <label class="mine-switch"><input type="checkbox" id="cl-ask" ${ask ? "checked" : ""}/> Ask me before each trade</label>
    <textarea id="cl-items" rows="8">${esc(r.items.join("\n"))}</textarea>
    <button class="primary" id="cl-save">Save my checklist</button>`;
  $("cl-ask").addEventListener("change", (e) => localStorage.setItem("apex-checklist-ask", e.target.checked ? "on" : "off"));
  $("cl-save").addEventListener("click", async () => {
    try { checklist = (await A.api("/api/my/checklist", { items: $("cl-items").value.split("\n") })).items; } catch (e) { A.toast(e.message); return; } // the next trade asks the new list
    A.toast("Checklist saved");
  });
}

// ---------------------------------------------------------------- the checklist before a trade
let checklist = null;
window.apexBeforeTrade = async (side) => {
  if (A.state.replay) return true; // a backtest: no checklist in the way
  if (localStorage.getItem("apex-checklist-ask") === "off") return true;
  try { checklist = checklist ?? (await A.api("/api/my/checklist")).items; } catch { return true; }
  if (!checklist.length) return true;
  return new Promise((done) => {
    const d = document.createElement("dialog");
    d.className = "mine-dialog";
    d.innerHTML = `<form method="dialog"><h3>Before you ${side === "BUY" ? "buy" : "sell"} ${esc(A.state.symbol)}</h3>
      ${checklist.map((x, i) => `<label class="mine-check"><input type="checkbox" data-i="${i}"/> ${esc(x)}</label>`).join("")}
      <div class="mine-actions"><button value="no" class="ghost">Not now</button><button value="yes" class="primary ${side === "BUY" ? "buy" : "sell"}" disabled>${side}</button></div></form>`;
    document.body.append(d);
    const go = d.querySelector('[value="yes"]');
    d.addEventListener("change", () => (go.disabled = [...d.querySelectorAll("input")].some((i) => !i.checked)));
    d.addEventListener("close", () => { done(d.returnValue === "yes"); d.remove(); });
    d.showModal();
  });
};

// ---------------------------------------------------------------- remember the setup at a candle (right-click menu)
A.rememberSetup = (time) => {
  const symbol = A.state.symbol, d = document.createElement("dialog");
  d.className = "mine-dialog";
  d.innerHTML = `<form method="dialog"><h3>Remember this setup</h3><p class="muted">APEX tells you when ${esc(symbol)} looks like this again.</p>
    <input name="name" maxlength="60" placeholder="A name (optional)" autocomplete="off" />
    <div class="mine-actions"><button type="button" class="ghost">Cancel</button><button value="yes" class="primary">Remember</button></div></form>`;
  document.body.append(d);
  d.querySelector(".ghost").addEventListener("click", () => d.close("no"));
  d.addEventListener("close", async () => {
    const name = d.querySelector("input").value.trim();
    d.remove();
    if (d.returnValue !== "yes") return;
    try { await A.api("/api/setups", { symbol, time, name }); A.toast("Setup remembered: APEX will tell you when it comes back"); } catch (e) { A.toast(e.message); }
  });
  d.showModal();
};

// Show a closed trade on the chart: switch to its market and frame the time it was open.
function showTrade(symbol, open, close) {
  const sel = document.getElementById("symbol");
  if (sel.value !== symbol && [...sel.options].some((o) => o.value === symbol)) { sel.value = symbol; sel.dispatchEvent(new Event("change")); }
  A.closePanel();
  const span = Math.max((close || open) - open, 3600);
  let tries = 0;
  const frame = () => {
    // Not before the market's own candles are in: loading them would put the chart back on today.
    if ((A.state.symbol !== symbol || !A.state.candles.length) && ++tries < 120) { setTimeout(frame, 500); return; }
    try { A.chart.timeScale().setVisibleRange({ from: open - span * 2, to: (close || open) + span * 2 }); }
    catch { if (++tries < 130) setTimeout(frame, 500); }
  };
  setTimeout(frame, 1200);
}

// A slim strip on the chart while a challenge account is linked: phase, target and the two loss limits.
async function propStrip() {
  if (document.hidden || A.state.config?.guest) return;
  let s;
  try { s = await A.api("/api/prop/live"); } catch { return; }
  let el = document.getElementById("prop-strip");
  if (!s.linked || !s.connected) { el?.remove(); return; }
  if (!el) {
    el = document.createElement("div");
    el.id = "prop-strip";
    el.title = "Open the challenge";
    el.addEventListener("click", () => { A.openPanel("me"); document.querySelector('.mine-tabs [data-tab="challenge"]')?.click(); });
    document.querySelector(".chart-wrap")?.appendChild(el);
  }
  const meter = (pct, bad) => `<u><s class="${bad ? (pct >= 80 ? "hot" : pct >= 50 ? "warm" : "") : ""}" style="width:${Math.max(0, Math.min(100, pct))}%"></s></u>`;
  el.classList.toggle("algo-off", !!s.algo);
  el.title = s.algo || "Open the challenge";
  el.innerHTML = `${s.algo ? '<b class="neg">Algo Trading off</b>' : ""}<b>${s.result === "passed" ? "Phase passed ✓" : s.result === "failed" ? "Try failed" : s.funded ? "Funded" : `Phase ${s.phase}`}</b>
    <i>Target ${meter(s.target_pct_done, false)}${Math.round(s.target_pct_done)}%</i>
    <i>Day ${meter(s.daily.pct, true)}${A.fmt(s.daily.room, 0)} left</i>
    <i>Max ${meter(s.max.pct, true)}${A.fmt(s.max.room, 0)} left</i>`;
}
propStrip();
setInterval(propStrip, 3000); // live while a trade runs; nothing is asked while the app is in the background

// Me and News are asked for quietly once the chart is up, so they open with something on them.
setTimeout(() => {
  read(`/api/my/results?who=${ui.who}&days=${ui.days}`).catch(() => {});
  loadNews();
}, 7000);
