// Your own trading (server: apex/features_api.py): results, journal, weekly report, guardrails,
// challenge mode, remembered setups and the pre-trade checklist, in a "Me" panel; big news in plain
// words in a "News" panel. Everything here reads and warns: it never places or closes a broker trade.

import { flagIcon, marketIcon } from "/static/market.js";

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
    <p class="muted">Your own trading, read from MetaTrader. APEX only looks and warns here: it never touches your trades.</p>
    <div class="mine-tabs" role="tablist">${TABS.map(([k, l], i) => `<button role="tab" data-tab="${k}" class="${i ? "" : "on"}">${l}</button>`).join("")}</div>
    <div class="mine-filter">
      <div class="seg" id="mine-who"><button data-who="you" class="on">My trades</button><button data-who="apex">APEX copies</button><button data-who="bot">Practice bot</button><button data-who="backtest">Backtests</button></div>
      <div class="seg" id="mine-days"><button data-days="7">7d</button><button data-days="30">30d</button><button data-days="90" class="on">90d</button><button data-days="0">All</button></div>
    </div>
    <div id="mine-body"><div class="skeleton"></div></div>
  </div>
  <div class="panel-body hidden mine" data-panel="news">
    <h2>Big news, in plain words</h2>
    <p class="muted">This week's reports that move markets. What each one is, and what a surprise usually does. You get a phone alert 30 minutes before a big one for the bot's markets.</p>
    <div id="news-body"><div class="skeleton"></div></div>
  </div>`);

const ui = { tab: "results", who: "you", days: 90 };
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
  panel.querySelectorAll(".mine-tabs button").forEach((x) => x.classList.toggle("on", x === b));
  ui.tab = b.dataset.tab;
  load("me");
});

function load(name) {
  if (name === "news") return loadNews();
  const filtered = ["results", "journal", "report"].includes(ui.tab);
  panel.querySelector(".mine-filter").classList.toggle("hidden", !filtered);
  const fn = { results: showResults, journal: showJournal, report: showReport, guard: showGuard,
    challenge: showChallenge, setups: showSetups, checklist: showChecklist }[ui.tab];
  if (ui.who === "backtest" && (ui.tab === "results" || ui.tab === "report")) { $("mine-body").innerHTML = empty(BOOK, "Backtest trades are in the Journal", "Open the Journal tab to see and write notes on them; the Backtest panel shows their results."); return; }
  $("mine-body").innerHTML = '<div class="skeleton"></div><div class="skeleton"></div>';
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
  const r = await A.api(`/api/my/results?who=${ui.who}&days=${ui.days}`);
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
    <h3>By hour opened (GMT)</h3>${bars(s.by_hour, (x) => String(x.key).padStart(2, "0"))}
    <h3>By day</h3>${bars(s.by_day, (x) => x.key)}
    </div><div>
    <h3>By market</h3>
    <div class="table mine-table">${s.by_symbol.map((x) => `<div class="row"><b class="with-mi">${marketIcon(x.key)}${esc(x.key)}</b><span>${x.trades} trades</span><span>${x.win_rate_pct}%</span><span class="${cls(x.result)}">${money(x.result)}</span></div>`).join("")}</div>
    </div></div>`;
}

const MOODS = ["calm", "confident", "rushed", "angry", "scared", "bored"];
// Backtest trades live on this device (saved by the Backtest panel), with their notes.
const btTrades = () => JSON.parse(localStorage.getItem("apex-backtest-trades") || "[]");
async function showJournal() {
  const r = ui.who === "backtest" ? { trades: btTrades() } : await A.api(`/api/my/results?who=${ui.who}&days=${ui.days}`);
  if (!r.trades.length) { $("mine-body").innerHTML = none(); return; }
  $("mine-body").innerHTML = `<p class="muted">Tap a trade to write how it went, or see it on the chart.</p>
    <div class="mine-journal">${r.trades.map((t) => `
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
  $("mine-body").querySelectorAll("details").forEach((d) => {
    d.querySelector(".save").addEventListener("click", async () => {
      const mood = d.querySelector("input:checked")?.value || "";
      if (ui.who === "backtest") {
        const all = btTrades(), t = all.find((x) => x.key === d.dataset.key);
        if (t) { t.note = { text: d.querySelector("textarea").value, mood }; localStorage.setItem("apex-backtest-trades", JSON.stringify(all)); }
      } else await A.api("/api/my/note", { key: d.dataset.key, text: d.querySelector("textarea").value, mood });
      A.toast("Note saved");
      if (!d.querySelector(".has-note")) d.querySelector("summary").insertAdjacentHTML("beforeend", '<i class="has-note">✎</i>');
    });
    d.querySelector(".replay").addEventListener("click", (e) => showTrade(e.target.dataset.symbol, +e.target.dataset.open, +e.target.dataset.close));
  });
}

async function showReport() {
  const days = ui.days || 7;
  const r = await A.api(`/api/my/report?who=${ui.who}&days=${days}`);
  $("mine-body").innerHTML = `<h3>The last ${days} days</h3>
    <ul class="mine-leaks report">${r.lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>
    ${r.trades ? `<div class="metrics four">${metric("Result", money(r.result), cls(r.result))}${metric("Win rate", `${r.win_rate_pct}%`)}${metric("Best market", esc(r.best_market ?? "-"))}${metric("Worst losing run", r.worst_losing_streak)}</div>${curve(r.curve)}` : ""}`;
}

async function showGuard() {
  const g = await A.api("/api/my/guard");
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

async function showChallenge() {
  const c = await A.api("/api/my/challenge");
  const run = c.running;
  const opts = Object.entries(c.presets).map(([k, n]) => `<option value="${k}">${esc(n)}</option>`).join("");
  $("mine-body").innerHTML = `
    <p class="muted">Practise a prop-firm challenge by its published rules before you pay for the real one. Measured on closed trades, GMT days. Practice only: the firm's own fine print can differ.</p>
    ${run ? `
      <div class="mine-chal ${run.status}">
        <div class="mine-chal-head"><b>${esc(run.name)}</b><span class="badge">${run.status === "passed" ? "Passed ✓" : run.status === "failed" ? "Failed" : "Running"}</span></div>
        ${run.why ? `<p class="neg">${esc(run.why)}</p>` : ""}
        <div class="mine-progress" role="progressbar" aria-valuenow="${run.progress_pct}" aria-valuemin="0" aria-valuemax="100"><span style="width:${run.progress_pct}%"></span></div>
        <small class="muted">${run.gain_pct}% of a ${run.target_pct}% target</small>
        <div class="metrics four">${metric("Balance", A.fmt(run.balance, 2))}${metric("Trading days", `${run.days} / ${run.min_days}`)}
          ${metric("Room to max loss", A.fmt(run.room_to_max_loss, 2), run.room_to_max_loss > 0 ? "pos" : "neg")}${metric("Worst day", money(run.worst_day), cls(run.worst_day))}
          ${metric("Daily limit", A.fmt(run.daily_limit, 2))}${metric("Trades", run.trades)}</div>
        <button class="ghost" id="c-stop">Stop this challenge</button>
      </div>` : `
      <label class="mine-field">Challenge<span><select id="c-preset">${opts}</select></span></label>
      <label class="mine-field">Account<span><select id="c-who"><option value="bot">Practice bot</option><option value="you">My Exness trades</option></select></span></label>
      <label class="mine-field">Starting balance<span><input id="c-bal" type="number" min="1" value="10000"/> $</span></label>
      <button class="primary" id="c-start">Start the challenge now</button>`}`;
  $("c-stop")?.addEventListener("click", async () => { await A.api("/api/my/challenge", { stop: true }); showChallenge(); });
  $("c-start")?.addEventListener("click", async () => {
    try { await A.api("/api/my/challenge", { preset: $("c-preset").value, who: $("c-who").value, start_balance: $("c-bal").value }); showChallenge(); } catch (e) { A.toast(e.message); }
  });
  showProp();
}

// A real prop-firm account in its own MetaTrader: live progress against the firm's rules. Read and warn only.
async function showProp() {
  const box = document.createElement("section");
  box.className = "mine-prop";
  $("mine-body").appendChild(box);
  let s;
  try { s = await A.api("/api/prop"); } catch (e) { box.innerHTML = `<p class="muted">${esc(e.message)}</p>`; return; }
  const bar = (x, label) => `<div class="prop-rule"><div><b>${label}</b><span>${A.fmt(x.used, 2)} of ${A.fmt(x.limit, 2)} used · <b class="${x.pct >= 80 ? "neg" : ""}">${A.fmt(x.room, 2)} left</b></span></div>
    <div class="mine-progress ${x.pct >= 80 ? "hot" : x.pct >= 50 ? "warm" : ""}"><span style="width:${Math.min(100, x.pct)}%"></span></div></div>`;
  if (!s.linked) {
    const opts = Object.entries(s.presets).map(([k, n]) => `<option value="${k}">${esc(n)}</option>`).join("");
    box.innerHTML = `<h3>Challenge account on MetaTrader 5</h3>
      <p class="muted">Run a prop challenge on a free MetaTrader 5 demo account. The bot can copy its trades onto it, and APEX tracks the firm's rules and warns you here and on your phone at 50%, 80% and 95% of the daily or maximum loss. It's practice money: copying works only on a demo account.</p>
      <ol class="prop-steps">
        <li>Tap <b>Open its MetaTrader</b>. A second MetaTrader opens, separate from your Exness one.</li>
        <li>In that window: <b>File → Open an Account</b>, type <b>Exness</b>, pick it, then <b>Open a demo account</b>. Choose the balance of the challenge (for example 10,000 or 100,000) and finish. You're signed in straight away. APEX never sees the password.</li>
        <li>Back here, pick the challenge rules and the same balance, then <b>Link</b>.</li>
        <li>Switch on <b>Bot copies its trades here</b> when you're ready.</li></ol>
      <button class="ghost" id="p-open">Open its MetaTrader</button>
      <label class="mine-field">Challenge rules<span><select id="p-preset">${opts}</select></span></label>
      <label class="mine-field">Starting balance<span><input id="p-bal" type="number" min="1" value="10000"/> $</span></label>
      <button class="primary" id="p-link">Link</button>`;
  } else if (!s.connected) {
    box.innerHTML = `<h3>Challenge account · ${esc(s.rule.name)}</h3><p class="neg">${esc(s.error)}</p>
      <button class="ghost" id="p-open">Open its MetaTrader</button> <button class="ghost" id="p-unlink">Unlink</button>`;
  } else {
    box.innerHTML = `<h3>Challenge account · ${esc(s.rule.name)}</h3>
      <p class="muted">${esc(s.company || "")} · ${esc(String(s.login))} · ${esc(s.server || "")} · ${s.demo ? "demo" : "<b class='neg'>not a demo</b>"} · ${s.open} open trade${s.open === 1 ? "" : "s"}</p>
      ${s.broken ? `<p class="neg"><b>${esc(s.broken)}</b>: the challenge would be failed. The bot no longer copies onto it.</p>` : ""}
      <label class="prop-copy"><input type="checkbox" id="p-copy" ${s.copy ? "checked" : ""} ${s.demo ? "" : "disabled"}/>
        <span><b>Bot copies its trades here</b><small class="muted">${s.demo ? `At most 1% risk a trade. It stops for the day once 80% of the daily or maximum loss would be used at the stops.` : "Only a demo account can be copied onto."}</small></span></label>
      <div class="metrics four">${metric("Balance", A.fmt(s.balance, 2))}${metric("Equity", A.fmt(s.equity, 2))}
        ${metric("Profit", money(s.profit), cls(s.profit))}${metric("Target", `${s.target_pct_done}% of ${A.fmt(s.target, 0)}`)}
        ${metric("Trading days", `${s.days} / ${s.min_days}`)}${metric("Lowest allowed equity", A.fmt(s.max.floor, 2))}</div>
      ${bar(s.daily, "Daily loss (resets at midnight Prague time)")}${bar(s.max, s.rule.trailing ? "Maximum loss (trailing)" : "Maximum loss")}
      <button class="ghost" id="p-unlink">Unlink</button>`;
  }
  box.querySelector("#p-copy")?.addEventListener("change", async (e) => {
    try { await A.api("/api/prop", { copy: e.target.checked }); A.toast(e.target.checked ? "The bot now copies its trades onto the challenge" : "Copying stopped"); } catch (err) { e.target.checked = !e.target.checked; A.toast(err.message); }
  });
  box.querySelector("#p-open")?.addEventListener("click", async () => {
    try { await A.api("/api/prop", { open_terminal: true }); A.toast("Its MetaTrader is opening: open the demo account there, then Link"); } catch (e) { A.toast(e.message); }
  });
  box.querySelector("#p-link")?.addEventListener("click", async () => {
    try { await A.api("/api/prop", { preset: $("p-preset").value, start_balance: $("p-bal").value }); showChallenge(); } catch (e) { A.toast(e.message); }
  });
  box.querySelector("#p-unlink")?.addEventListener("click", async () => { await A.api("/api/prop", { unlink: true }); showChallenge(); });
}

async function showSetups() {
  const r = await A.api("/api/setups");
  $("mine-body").innerHTML = `
    <p class="muted"><b>Right-click a candle</b> on the chart (long-press on a phone) and choose <i>Remember this setup</i>. APEX checks every 15 minutes and alerts your phone when that market looks ${r.match_pct}%+ like it again. A reason to look, not a signal.</p>
    ${r.setups.length ? `<div class="table mine-table setups">${r.setups.map((s) => `<div class="row"><b class="with-mi">${marketIcon(s.symbol)}${esc(s.name)}</b><span>${esc(s.symbol)}</span><span title="How alike the newest candle is">${s.last_match == null ? "…" : `${Math.round(s.last_match)}%`}</span><button class="ghost" data-del="${s.id}" aria-label="Forget ${esc(s.name)}">×</button></div>`).join("")}</div>` : empty(TARGET, "No setups saved yet", "Save the first one from a candle where a trade you like started.")}`;
  $("mine-body").querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
    await fetch(`/api/setups?id=${encodeURIComponent(b.dataset.del)}`, { method: "DELETE" });
    showSetups();
  }));
}

async function showChecklist() {
  const r = await A.api("/api/my/checklist");
  const ask = localStorage.getItem("apex-checklist-ask") !== "off";
  $("mine-body").innerHTML = `
    <p class="muted">Your rules, ticked before every BUY or SELL you place in APEX. One rule per line.</p>
    <label class="mine-switch"><input type="checkbox" id="cl-ask" ${ask ? "checked" : ""}/> Ask me before each trade</label>
    <textarea id="cl-items" rows="8">${esc(r.items.join("\n"))}</textarea>
    <button class="primary" id="cl-save">Save my checklist</button>`;
  $("cl-ask").addEventListener("change", (e) => localStorage.setItem("apex-checklist-ask", e.target.checked ? "on" : "off"));
  $("cl-save").addEventListener("click", async () => {
    await A.api("/api/my/checklist", { items: $("cl-items").value.split("\n") });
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

// ---------------------------------------------------------------- right-click a candle: remember this setup
const chartEl = $("chart");
const menu = document.createElement("div");
menu.className = "mine-menu hidden";
menu.innerHTML = '<button type="button">⌖ Remember this setup</button>';
document.body.append(menu);
let pickedTime = null;
chartEl.addEventListener("contextmenu", (e) => {
  const rect = chartEl.getBoundingClientRect();
  const t = A.chart.timeScale().coordinateToTime(e.clientX - rect.left);
  if (t == null || A.state.replay) return;
  e.preventDefault();
  pickedTime = typeof t === "number" ? t : null;
  menu.style.left = `${Math.min(e.clientX, innerWidth - 220)}px`;
  menu.style.top = `${e.clientY}px`;
  menu.classList.remove("hidden");
});
document.addEventListener("click", (e) => { if (!menu.contains(e.target)) menu.classList.add("hidden"); });
menu.querySelector("button").addEventListener("click", async () => {
  menu.classList.add("hidden");
  if (pickedTime == null) return;
  const name = prompt("A name for this setup (optional):", "") ?? null;
  if (name === null) return;
  try {
    await A.api("/api/setups", { symbol: A.state.symbol, time: pickedTime, name });
    A.toast("Setup remembered: APEX will tell you when it comes back");
  } catch (e) { A.toast(e.message); }
});

// ---------------------------------------------------------------- news in plain words
async function loadNews() {
  const r = await A.api("/api/news/plain").catch((e) => ({ events: [], error: e.message }));
  if (!r.events.length) { $("news-body").innerHTML = empty(CAL, r.error ? "News didn't load" : "A quiet week", esc(r.error || "No big reports in the next 7 days.")); return; }
  const days = {};
  for (const e of r.events) (days[new Date(e.time).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "short" })] ??= []).push(e);
  const left = (m) => (m < 0 ? "done" : m < 60 ? `in ${m} min` : m < 1440 ? `in ${Math.round(m / 60)} h` : "");
  const today = new Date().toDateString(), big = r.events.filter((e) => e.impact === "High");
  const now = big.filter((e) => new Date(e.time).toDateString() === today).length, next = big.find((e) => e.minutes >= 0);
  const wait = (m) => (m < 60 ? `${m} min` : m < 1440 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${Math.floor(m / 1440)} d ${Math.floor((m % 1440) / 60)} h`);
  const mood = now > 2 ? ["Busy day", "Prices can jump around the reports."] : now ? ["Some news today", "Mind the minutes around it."] : ["Calm day", "No big reports today."];
  $("news-body").innerHTML = `<section class="mine-day"><div><i class="mine-level l${Math.min(3, now + 1)}"><u></u><u></u><u></u></i><b>${mood[0]}</b><span class="muted">${now ? `${now} big report${now > 1 ? "s" : ""}. ` : ""}${mood[1]}</span></div>
    ${next ? `<div>Next big report ${flagIcon(next.currency)}<b>${esc(next.title)}</b><b>in ${wait(next.minutes)}</b></div>` : ""}</section>` + Object.entries(days).map(([day, list]) => `<h3>${esc(day)}</h3>${list.map((e) => `
    <div class="mine-news ${e.done ? "done" : ""} ${e.impact === "High" ? "high" : ""}">
      <div class="mine-news-head"><span class="cur">${flagIcon(e.currency)}${esc(e.currency)}</span><b>${esc(e.title)}${e.impact === "High" ? '<em>Big</em>' : ""}</b>
        <small class="muted">${new Date(e.time).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}${left(e.minutes) && ` · ${left(e.minutes)}`}</small></div>
      <p>${esc(e.what)} <span class="muted">${esc(e.move)}</span></p>
    </div>`).join("")}`).join("");
}

// Show a closed trade on the chart: switch to its market and frame the time it was open.
function showTrade(symbol, open, close) {
  const sel = document.getElementById("symbol");
  if (sel.value !== symbol && [...sel.options].some((o) => o.value === symbol)) { sel.value = symbol; sel.dispatchEvent(new Event("change")); }
  A.closePanel();
  const span = Math.max((close || open) - open, 3600);
  let tries = 0;
  const frame = () => {
    try { A.chart.timeScale().setVisibleRange({ from: open - span * 2, to: (close || open) + span * 2 }); }
    catch { if (++tries < 10) setTimeout(frame, 500); }
  };
  setTimeout(frame, 1200);
}
