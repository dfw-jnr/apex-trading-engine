// Prop firm cards for the Challenge page: pick a firm, one or two steps and the account size, then a program by its rules.
// The rules come from the server (apex/propwatch.py programs()). This file only shows them; the page decides what a button does.

const SIZES = [5000, 10000, 25000, 50000, 100000, 200000];
const MARK = { FTMO: "FT", FundedNext: "FN", FundingPips: "FP" };
const short = (v) => (v % 1000 ? String(v) : `${v / 1000}K`);
const range = (list) => { const lo = Math.min(...list), hi = Math.max(...list); return lo === hi ? `${lo}%` : `${lo} to ${hi}%`; };
const last = {}; // what was picked stays picked while the app is open

/** Draws the cards into `el`. `practise(program, size, who)` starts a practice run; `.demo({label, current, size, use})` adds the demo's button. */
export function firmCards(el, { programs, esc, fmt, practising, practise, mine }) {
  if (!programs.length) { el.innerHTML = '<p class="muted">The prop firms load when APEX has restarted. Reload in a minute.</p>'; return { demo() {} }; }
  const names = [...new Set(programs.map((p) => p.firm))];
  const firmOf = (key) => programs.find((p) => p.key === key)?.firm;
  let demo = null, firm = last.firm || firmOf(practising) || names[0], steps = last.steps || 0, size = last.size || 10000, who = last.who || "bot";

  const firmCard = (name) => {
    const own = programs.filter((p) => p.firm === name);
    const tag = demo?.current && firmOf(demo.current) === name ? "On your demo" : firmOf(practising) === name ? "Practising" : "";
    return `<button type="button" class="firm" data-tint="${MARK[name] || "other"}" data-firm="${esc(name)}" aria-pressed="${name === firm}">
      <span class="firm-top"><i aria-hidden="true">${MARK[name] || "··"}</i><b>${esc(name)}</b>${tag ? `<em>${tag}</em>` : ""}</span>
      <span class="firm-row"><small>First target</small>${range(own.map((p) => p.phases[0]))}</span>
      <span class="firm-row"><small>Daily loss</small>${range(own.map((p) => p.daily_loss_pct))}</span>
      <span class="firm-row"><small>Max loss</small>${range(own.map((p) => p.max_loss_pct))}</span>
      <span class="firm-n">${own.length} program${own.length > 1 ? "s" : ""}</span></button>`;
  };
  const row = (name, value, note = "") => `<div><dt>${name}</dt><dd>${value}${note ? ` <small>${note}</small>` : ""}</dd></div>`;
  const cash = (pct) => fmt((size * pct) / 100, 0);
  const card = (p) => {
    const onDemo = demo?.current === p.key, now = practising === p.key;
    const follows = p.trailing === "eod" ? "follows your best day's end" : p.trailing ? "climbs with your balance" : "line never moves";
    return `<article class="plan${onDemo || now ? " now" : ""}" data-tint="${MARK[p.firm] || "other"}">
      <header><h4>${esc(p.program)}</h4>${onDemo ? "<em>On your demo</em>" : ""}${now ? "<em>Practising</em>" : ""}</header>
      <ol class="plan-road">${p.phases.map((t, k) => `<li><small>${p.phases.length > 1 ? `Phase ${k + 1}` : "Target"}</small><b>+${t}%</b><span>${cash(t)}</span></li>`).join("")}<li><small>Then</small><b>Funded</b><span>no target</span></li></ol>
      <dl>${row("Daily loss", `${p.daily_loss_pct}%`, cash(p.daily_loss_pct))}
        ${row("Max loss", `${p.max_loss_pct}%`, `${cash(p.max_loss_pct)}, ${follows}`)}
        ${row("Minimum days", p.min_days || "None", p.min_days && p.phases.length > 1 ? "in each phase" : "")}
        ${row("News trading", p.news ? "Allowed" : "Not allowed")}
        ${row("Over the weekend", p.weekend ? "Allowed" : "Not allowed")}
        ${p.consistency ? row("Best day", `${p.consistency}% at most`, "of all profit") : ""}
        ${p.leverage ? row("Leverage", esc(p.leverage)) : ""}</dl>
      <p class="plan-fit">${esc(p.fit)}</p>
      <details><summary>The fine print</summary><ul>
        <li>A new day starts at midnight ${p.tz === "Europe/Athens" ? "server time (GMT+2, GMT+3 in summer)" : "Prague time"}.</li>
        <li>The day's loss counts from the ${p.higher ? "higher of balance and equity" : "balance"} at that moment, open trades included.</li>
        ${p.min_days ? `<li>A trading day is a day with a trade ${p.day_rule === "pnl" ? "closed" : "opened"}.</li>` : ""}
        <li>${p.inactivity_days ? `${p.inactivity_days} days without a trade ends the account.` : "No limit here on days without a trade."}</li>
        <li>${p.source ? `From ${esc(p.source)}, read ${esc(p.read)}.` : "A general example, not one firm's page."} Check the firm's page before you pay.</li></ul></details>
      <footer>${demo ? `<button type="button" class="primary" data-demo="${p.key}" ${onDemo ? "disabled" : ""}>${onDemo ? "In use on your demo" : demo.label}</button>` : ""}
        ${practising ? "" : `<button type="button" class="${demo ? "ghost" : "primary"}" data-practise="${p.key}">Practise this</button>`}</footer></article>`;
  };
  const draw = () => {
    const own = programs.filter((p) => p.firm === firm), kinds = [...new Set(own.map((p) => p.phases.length))];
    const kind = kinds.length > 1 && kinds.includes(steps) ? steps : 0;
    el.innerHTML = `<h3>Prop firms</h3><p class="muted">Pick a firm to see its challenges and their rules.</p>
      <div class="firm-grid">${names.map(firmCard).join("")}</div>
      <div class="firm-bar">
        ${kinds.length > 1 ? `<div><small>Steps</small><div class="chips" role="group" aria-label="Steps">${[[0, "All"], [2, "2-step"], [1, "1-step"]].map(([v, n]) => `<button type="button" data-steps="${v}" aria-pressed="${kind === v}">${n}</button>`).join("")}</div></div>` : ""}
        <div><small>Account size</small><div class="chips" role="group" aria-label="Account size">${SIZES.map((v) => `<button type="button" data-size="${v}" aria-pressed="${size === v}">${short(v)}</button>`).join("")}<input type="number" min="1" inputmode="decimal" aria-label="Another account size" placeholder="Other" value="${SIZES.includes(size) ? "" : size}"/></div></div>
        ${practising ? "" : `<div><small>Practice counts trades from</small><div class="chips" role="group" aria-label="Practice counts trades from">${[["bot", "Practice bot"], ["you", mine]].map(([v, n]) => `<button type="button" data-who="${v}" aria-pressed="${who === v}">${esc(n)}</button>`).join("")}</div></div>`}
      </div>
      <div class="plan-grid">${own.filter((p) => !kind || p.phases.length === kind).map(card).join("")}</div>`;
  };
  // Drawing again replaces the buttons, so the keyboard's place is put back on the one just pressed.
  const redraw = (focus) => { draw(); el.querySelector(focus)?.focus({ preventScroll: true }); };
  el.onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const d = b.dataset, plan = (key) => programs.find((p) => p.key === key);
    if (d.firm) { firm = last.firm = d.firm; redraw(`[data-firm="${CSS.escape(firm)}"]`); }
    else if (d.steps) { steps = last.steps = +d.steps; redraw(`[data-steps="${steps}"]`); }
    else if (d.size) { size = last.size = +d.size; redraw(`[data-size="${size}"]`); }
    else if (d.who) { who = last.who = d.who; redraw(`[data-who="${who}"]`); }
    else if (d.demo) demo.use(plan(d.demo), size);
    else if (d.practise) practise(plan(d.practise), size, who);
  };
  el.onchange = (e) => { if (e.target.matches("input") && +e.target.value > 0) { size = last.size = +e.target.value; draw(); } };
  draw();
  return { demo(o) { demo = o; if (!last.firm && o.current) firm = firmOf(o.current) || firm; if (!last.size && o.size) size = o.size; draw(); } };
}
