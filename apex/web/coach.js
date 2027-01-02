// Two helpers around a trade, both on this page only. Nothing here places or closes a broker trade.
// 1. "What this trade means": the size, the loss, the win and the costs of the trade you're about to take.
// 2. Prop-firm rules on the chart replay: practise a challenge on past candles.

// ---------------------------------------------------------------- the rules (pure, no page needed)
export const PROGRAMS = {
  "ftmo-2step": { name: "FTMO 2-Step", phases: [10, 5], daily: 5, max: 10, minDays: 4, tz: "Europe/Prague" },
  "fundednext-stellar-2": { name: "FundedNext Stellar 2-Step", phases: [8, 5], daily: 5, max: 10, minDays: 5, tz: "Europe/Athens" },
  "fundednext-stellar-1": { name: "FundedNext Stellar 1-Step", phases: [10], daily: 3, max: 6, minDays: 2, tz: "Europe/Athens" },
  // FundingPips counts a day's loss from the higher of balance and equity, as a % of that (apex/mytrades.py says where from)
  "fundingpips-2step": { name: "FundingPips 2 Step Standard", phases: [8, 5], daily: 5, max: 10, minDays: 3, tz: "Europe/Athens", higher: true },
  "fundingpips-2step-3": { name: "FundingPips 2 Step Standard", phases: [8, 5], daily: 3, max: 10, minDays: 0, tz: "Europe/Athens", higher: true },
  "fundingpips-pro": { name: "FundingPips 2 Step Pro", phases: [6, 6], daily: 3, max: 6, minDays: 0, tz: "Europe/Athens", higher: true },
  "fundingpips-flex": { name: "FundingPips 2 Step Flex", phases: [10, 8], daily: 4, max: 12, minDays: 1, tz: "Europe/Athens", higher: true },
  "fundingpips-1step": { name: "FundingPips 1 Step Flex", phases: [12], daily: 3, max: 12, minDays: 0, tz: "Europe/Athens", higher: true },
  "fundingpips-1step-2": { name: "FundingPips 1 Step Flex", phases: [12], daily: 2, max: 12, minDays: 0, tz: "Europe/Athens", higher: true },
};
const dayIn = {};
// The firm's trading day of a moment: it turns at midnight in the firm's time zone.
export const firmDay = (time, tz) => (dayIn[tz] ??= new Intl.DateTimeFormat("en-CA", { timeZone: tz })).format(time * 1000);

export const newRun = (program, start, phase = 0, tries = 1) => ({ program, start, phase, tries, day: null, dayStart: start, result: null, why: "" });

// Before a candle's trades are settled: a new day's loss counts from the balance it starts with (or the equity, if that's higher
// and the firm counts it so).
export function newCandle(run, time, balance, equity = balance) {
  const p = PROGRAMS[run.program], day = firmDay(time, p.tz);
  if (run.day !== day) { run.day = day; run.dayStart = p.higher ? Math.max(balance, equity) : balance; }
}

// Where the run stands. `lowest` is the worst equity inside the candle: touching a limit once is enough.
export function judge(run, { balance, equity, lowest = equity, open, opened }) {
  const p = PROGRAMS[run.program], pct = (x) => (run.start * x) / 100;
  const daily = p.higher ? (run.dayStart * p.daily) / 100 : pct(p.daily), dayFloor = run.dayStart - daily, floor = run.start - pct(p.max), target = run.start + pct(p.phases[run.phase]);
  const days = new Set(opened.map((t) => firmDay(t, p.tz))).size;
  if (!run.result) {
    if (lowest <= floor) { run.result = "failed"; run.why = `The account touched the maximum loss, ${floor.toFixed(0)}.`; }
    else if (lowest <= dayFloor) { run.result = "failed"; run.why = `The account touched the daily loss limit, ${daily.toFixed(0)} in one day.`; }
    else if (balance >= target && !open && days >= p.minDays) { run.result = "passed"; run.why = `Target reached with ${days} trading days.`; }
  }
  return { target, made: balance - run.start, goal: target - run.start, days, minDays: p.minDays,
    dayLimit: daily, dayLeft: Math.max(0, equity - dayFloor), maxLimit: pct(p.max), maxLeft: Math.max(0, equity - floor) };
}

// ---------------------------------------------------------------- the page
export function initCoach({ state, account, api, fmt, decimals, lots, escapeHtml, toast, note, pause, stats, renderAccount, save }) {
  const $ = (id) => document.getElementById(id);
  const cash = (v) => fmt(Math.abs(v), 2);

  // ---- 1. what this trade means
  const box = document.createElement("section");
  box.id = "explain-box"; box.className = "explain-box hidden"; box.setAttribute("aria-label", "What this trade means");
  document.body.append(box);
  let side = "BUY", asked = 0;
  const hide = () => { box.classList.add("hidden"); $("explain").setAttribute("aria-expanded", "false"); };
  async function explain() {
    const turn = ++asked;
    const p = await account.plan(side).catch((e) => ({ error: e.message }));
    if (turn !== asked || box.classList.contains("hidden")) return;
    const head = `<header><b>What this trade means</b><button type="button" data-x aria-label="Close">×</button></header>
      <div class="seg"><button type="button" data-side="BUY" class="${side === "BUY" ? "on" : ""}">Buy</button><button type="button" data-side="SELL" class="${side === "SELL" ? "on" : ""}">Sell</button></div>`;
    if (p.error) { box.innerHTML = `${head}<p class="muted">${escapeHtml(p.error)}</p>`; return; }
    const d = decimals(p.price), z = p.sized, dist = Math.abs(p.price - p.stop), up = p.dir > 0;
    const win = Math.abs(p.target - p.price) * z.volume * z.usd_per_unit, cost = p.spread * z.volume * z.usd_per_unit;
    const need = (100 * z.risk_cash) / (z.risk_cash + win || 1);
    const left = room();
    const after = left && z.risk_cash >= left.room;
    box.innerHTML = head + (z.too_small ? `<p>Too small to place: even 0.01 lot risks ${cash(z.min_risk)}, more than your ${p.riskPct}%.</p>` : `
      <div class="explain-ends"><div><small>If the stop is hit</small><b class="neg">−${cash(z.risk_cash)}</b></div><div><small>If the target is hit</small><b class="pos">+${cash(win)}</b></div></div>
      <ol>
        <li><b>Your risk.</b> ${p.riskPct}% of ${cash(p.equity)} is ${cash(z.wanted_risk)}.</li>
        <li><b>Your stop.</b> You ${up ? "buy" : "sell"} at ${fmt(p.price, d)}. The stop is at ${fmt(p.stop, d)}, ${fmt(dist, d)} ${up ? "below" : "above"}.</li>
        <li><b>Your size.</b> ${lots(state.symbol, z.volume)}. A wider stop would make it smaller, so the loss stays the same.</li>
        <li><b>Your target.</b> ${fmt(p.target, d)}, ${fmt(win / (z.risk_cash || 1), 1)} times what you risk. You break even by winning about ${Math.ceil(need)} of 100 trades like this.</li>
        ${cost ? `<li><b>The cost.</b> The spread is about ${cash(cost)}, so the trade starts a little negative.</li>` : ""}
      </ol>`) + (left ? `<div class="explain-room ${after ? "bad" : ""}"><span>${left.label}</span><b>${cash(left.room)}</b><small>${after ? "This trade's stop would break it." : `${Math.round((100 * z.risk_cash) / (left.room || 1))}% of it is at risk in this trade.`}</small></div>` : "")
      + `<p class="muted">${state.replay ? "Replay balance: made-up money on past prices." : "Practice account. A fast market can fill a stop at a slightly worse price."}</p>`;
  }
  // What may still be lost: the challenge's nearer limit in a replay, otherwise today's limit on the practice account.
  function room() {
    if (state.replay) {
      if (!run || run.result) return null;
      const s = look();
      return s.dayLeft <= s.maxLeft ? { label: "Left before the daily limit", room: s.dayLeft } : { label: "Left before the maximum loss", room: s.maxLeft };
    }
    const pct = state.config?.risk?.daily_loss_limit;
    if (!pct) return null;
    const midnight = new Date().setHours(0, 0, 0, 0) / 1000;
    const today = account.closed.filter((t) => t.exitTime >= midnight).reduce((s, t) => s + t.pnl, 0);
    const start = account.balance - today;
    return { label: `Left of today's ${fmt(pct * 100, 0)}% loss limit`, room: Math.max(0, start * pct + account.equity() - start) };
  }
  $("explain").addEventListener("click", () => {
    if (!box.classList.contains("hidden")) return hide();
    box.classList.remove("hidden"); $("explain").setAttribute("aria-expanded", "true");
    box.innerHTML = '<div class="skeleton"></div>';
    explain();
  });
  box.addEventListener("click", (e) => {
    if (e.target.closest("[data-x]")) return hide();
    const s = e.target.closest("[data-side]")?.dataset.side;
    if (s) { side = s; explain(); }
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") hide(); });
  for (const id of ["risk-up", "risk-down"]) $(id).addEventListener("click", () => { if (!box.classList.contains("hidden")) explain(); });
  $("risk").addEventListener("change", () => { if (!box.classList.contains("hidden")) explain(); });
  for (const id of ["buy", "sell"]) $(id).addEventListener("click", hide);
  $("symbol").addEventListener("change", hide);

  // ---- 2. a challenge on the replay
  let run = null;
  const pick = $("bt-rules");
  pick.innerHTML = `<option value="">No, just my strategy</option>${Object.entries(PROGRAMS).map(([k, p]) => `<option value="${k}">${p.name}: ${p.phases.map((x) => `+${x}%`).join(", then ")}, daily ${p.daily}%, max ${p.max}%</option>`).join("")}`;
  const strip = document.createElement("div");
  strip.id = "rb-rules"; strip.className = "rb-rules hidden";
  $("replay-bar").prepend(strip);

  const here = () => account.open.filter((t) => t.symbol === state.symbol);
  const look = (lowest) => judge(run, { balance: account.balance, equity: account.equity(), lowest, open: account.open.length,
    opened: [...account.open, ...account.closed].map((t) => t.time) });
  const tries = () => JSON.parse(localStorage.getItem("apex-replay-tries") || "[]");
  function draw(s) {
    strip.classList.toggle("hidden", !run);
    if (!run) return;
    const p = PROGRAMS[run.program], last = run.phase === p.phases.length - 1;
    const meter = (part, bad) => `<u><s class="${bad ? (part >= 0.8 ? "hot" : part >= 0.5 ? "warm" : "") : ""}" style="width:${Math.max(0, Math.min(1, part)) * 100}%"></s></u>`;
    const html = `<b>${p.name}${p.phases.length > 1 ? `, phase ${run.phase + 1}` : ""}</b>` + (run.result
      ? `<span class="${run.result}">${run.result === "failed" ? `Failed. ${run.why}` : last ? "Challenge passed ✓" : `Phase ${run.phase + 1} passed ✓`}</span><button type="button" id="rb-again">${run.result === "passed" && !last ? `Start phase ${run.phase + 2}` : "New try"}</button>`
      : `<i>Target ${meter(s.made / s.goal)}${fmt(s.made, 0)} of ${fmt(s.goal, 0)}</i><i>Day ${meter(1 - s.dayLeft / s.dayLimit, true)}${fmt(s.dayLeft, 0)} left</i>
        <i>Max ${meter(1 - s.maxLeft / s.maxLimit, true)}${fmt(s.maxLeft, 0)} left</i><i>${Math.min(s.days, s.minDays)} of ${s.minDays} days</i>`);
    if (strip.dataset.html !== html) { strip.dataset.html = html; strip.innerHTML = html; }
  }
  function check(lowest) {
    if (!run || !state.replay) return;
    const was = run.result, s = look(lowest);
    if (!was && run.result) {
      pause();
      const p = PROGRAMS[run.program];
      const whole = run.result === "passed" && run.phase === p.phases.length - 1;
      localStorage.setItem("apex-replay-tries", JSON.stringify([{ at: Date.now(), program: run.program, phase: run.phase + 1, result: run.result, whole, symbol: state.symbol, why: run.why }, ...tries()].slice(0, 100)));
      if (note) note(run.result === "failed" ? "warn" : "tp", run.result === "failed" ? "Practice challenge failed" : "Practice challenge passed", run.why || "", { urgent: false });
      else toast(run.result === "failed" ? `Challenge failed. ${run.why}` : run.why);
      for (const t of [...account.open]) account.close(t.id, undefined, "challenge ended");
      history();
    }
    draw(s);
  }
  strip.addEventListener("click", (e) => {
    if (!e.target.closest("#rb-again")) return;
    save(); // the finished phase goes to your past backtests and the journal
    const on = run.result === "passed" && run.phase + 1 < PROGRAMS[run.program].phases.length;
    run = newRun(run.program, account.start, on ? run.phase + 1 : 0, run.tries + (on ? 0 : 1));
    Object.assign(account, { balance: account.start, open: [], closed: [] });
    newCandle(run, state.candles.at(-1).time, account.balance);
    renderAccount(); // the fresh balance shows straight away
    stats();
  });
  function history() {
    const all = tries();
    $("bt-tries").innerHTML = all.length ? `<h3>Your challenge practice</h3><div class="bt-trades">${Object.entries(PROGRAMS).map(([k, p]) => {
      const t = all.filter((x) => x.program === k);
      return t.length ? `<div><span>${p.name}</span><span>${t.filter((x) => x.whole).length} passed</span><span>${t.filter((x) => x.result === "failed").length} failed</span></div>` : "";
    }).join("")}</div>` : "";
  }
  history();

  return {
    // A fresh replay takes the rules picked in the panel; a change of market keeps the run going.
    start(kept) {
      if (!kept) run = pick.value ? newRun(pick.value, account.start) : null;
      if (run && !kept) newCandle(run, state.candles.at(-1).time, account.balance);
      draw(run && look());
    },
    candle(bar) { if (run && !run.result) newCandle(run, bar.time, account.balance, account.equity()); },
    after(bar) {
      if (!run || run.result) return;
      const worst = here().reduce((s, t) => s + account.pnlAt(t, account.exitPrice(t, t.dir > 0 ? bar.low : bar.high)), account.balance);
      check(Math.min(worst, account.equity()));
    },
    check: () => check(),
    ended: () => !!run?.result,
    on: () => !!run,
    end() { run = null; draw(); hide(); },
  };
}
