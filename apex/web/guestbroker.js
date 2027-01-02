// Guests' own MetaTrader accounts (apex/guest_broker.py), in the Account tab.
// A guest links their own account, trades it by hand and may let the bot trade it.
// The owner sees the switches: allow linking, allow real money, stop all guest trading, unlink everyone.

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const money = (x, cur = "") => (x == null ? "-" : `${Number(x).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${cur}`.trim());

export async function show(A) {
  const el = document.getElementById("guest-broker");
  if (!el) return;
  if (A.state.config?.guest) return guestView(el, A);
  return ownerView(el, A);
}

// ---------------------------------------------------------------- the owner's switches
async function ownerView(el, A) {
  let s;
  try { s = await A.api("/api/guest-brokers"); } catch (e) { el.innerHTML = ""; return; }
  el.innerHTML = `<div class="gb gb-owner">
    <h3>Other people's broker accounts</h3>
    <p class="muted small-note">People you let in through the phone link can link their own MetaTrader account and trade it from their own space, each in its own MetaTrader on this PC (at most 3 at once). They can never see or touch your accounts.</p>
    <label class="row-check"><input type="checkbox" data-k="allow_link" ${s.allow_link ? "checked" : ""}> Allow guests to link accounts</label>
    <label class="row-check"><input type="checkbox" data-k="allow_real" ${s.allow_real ? "checked" : ""}> Allow real-money guest accounts <small class="muted">(off: demo accounts only)</small></label>
    <label class="row-check gb-kill"><input type="checkbox" data-k="stopped" ${s.stopped ? "checked" : ""}> Stop all guest trading now <small class="muted">(orders refused, every guest's bot off)</small></label>
    <div class="gb-list">${(s.guests || []).map((g) => `<div class="row"><span>${esc(g.email || g.gid)}</span><span>${esc(g.login)} · ${esc(g.server)}</span>
      <b class="${g.kind === "real" ? "neg" : ""}">${g.kind === "real" ? "REAL" : esc(g.kind || "")}</b><span class="muted">${g.bot ? "bot on" : ""}${g.running ? " · running" : ""}</span></div>`).join("") || '<p class="muted">No guest has linked an account.</p>'}</div>
    ${(s.guests || []).length ? '<button class="ghost danger" data-act="unlink_all">Unlink all guests (deletes their saved passwords)</button>' : ""}
  </div>`;
  el.onchange = async (e) => {
    const k = e.target.dataset.k; if (!k) return;
    try { await A.api("/api/guest-brokers", { [k]: e.target.checked }); A.toast("Saved"); } catch (err) { e.target.checked = !e.target.checked; A.toast(err.message); }
    ownerView(el, A);
  };
  el.onclick = async (e) => {
    if (e.target.dataset.act !== "unlink_all") return;
    if (!confirm("Unlink every guest's broker account and delete their saved passwords?")) return;
    try { await A.api("/api/guest-brokers", { action: "unlink_all" }); A.toast("All guest accounts unlinked"); } catch (err) { A.toast(err.message); }
    ownerView(el, A);
  };
}

// ---------------------------------------------------------------- a guest's own account
async function guestView(el, A) {
  let s;
  try { s = await A.api("/api/my/broker"); } catch (e) { el.innerHTML = `<p class="muted">${esc(e.message)}</p>`; return; }
  const post = async (body, busy) => {
    if (busy) busy.disabled = true;
    try { s = await A.api("/api/my/broker", body); render(); return true; } catch (err) { A.toast(err.message); if (busy) busy.disabled = false; return false; }
  };
  const render = () => {
    if (!s.linked) {
      el.innerHTML = `<div class="gb">
        <h3>My broker account</h3>
        ${!s.allowed ? `<p class="muted">${s.stopped ? "Guest trading is stopped by the owner for now." : "Linking a broker account isn't switched on yet. Ask the owner."}</p>` : `
        <p class="muted small-note">Link your own MetaTrader 5 account to trade it from here. It runs in its own MetaTrader on the owner's PC. Your password is locked with Windows and never shown again; unlinking deletes it.${s.allow_real ? "" : " Demo accounts only for now."}</p>
        <form class="gb-link" autocomplete="off">
          <label>Server <input name="server" placeholder="e.g. Exness-MT5Trial9" required></label>
          <label>Account number <input name="login" inputmode="numeric" required></label>
          <label>Password <input name="password" type="password" autocomplete="new-password" required></label>
          ${s.allow_real ? '<label class="row-check gb-risk"><input type="checkbox" name="real_ack"> I trade at my own risk (needed to link a real-money account)</label>' : ""}
          <button class="primary" type="submit">Link my account</button>
          <small class="muted">Opening MetaTrader and logging in can take up to a minute.</small>
        </form>`}
      </div>`;
      el.querySelector(".gb-link")?.addEventListener("submit", async (e) => {
        e.preventDefault();
        const f = new FormData(e.target), btn = e.target.querySelector("button");
        btn.textContent = "Linking…";
        const ok = await post({ action: "link", server: f.get("server"), login: f.get("login"), password: f.get("password"), real_ack: f.get("real_ack") === "on" }, btn);
        if (!ok) btn.textContent = "Link my account";
      });
      return;
    }
    const real = s.kind === "real", acc = s.account || {}, cur = acc.currency || "";
    const sym = A.state.symbol || "XAUUSD";
    el.innerHTML = `<div class="gb ${real ? "gb-real" : ""}">
      <h3>My broker account</h3>
      <div class="gb-head"><b>${esc(s.company || "")}</b> · ${esc(s.login)} · ${esc(s.server)} <span class="gb-kind ${real ? "real" : ""}">${real ? "REAL MONEY" : esc(s.kind)}</span>
        <button class="ghost tiny" data-act="unlink">Unlink</button></div>
      <div class="gb-nums"><span>Balance <b>${money(acc.balance, cur)}</b></span><span>Equity <b>${money(acc.equity, cur)}</b></span></div>
      ${s.error ? `<p class="neg small-note">${esc(s.error)}</p>` : ""}
      ${s.stopped ? '<p class="neg small-note">The owner has stopped guest trading for now. You can still close trades.</p>' : ""}
      <h4>Place an order</h4>
      <form class="gb-order">
        <label>Market <input name="symbol" value="${esc(sym)}" required></label>
        <div class="seg gb-side"><button type="button" data-side="BUY" class="on">Buy</button><button type="button" data-side="SELL">Sell</button></div>
        <div class="seg gb-otype"><button type="button" data-kind="market" class="on">Market</button><button type="button" data-kind="limit">Limit</button><button type="button" data-kind="stop">Stop</button></div>
        <label class="gb-at hidden">Order price <input name="price" type="number" step="any" placeholder="limit: better price · stop: breakout"></label>
        <label class="gb-at hidden">Waits <select name="expiry"><option value="gtc">Until cancelled</option><option value="day">Today only</option></select></label>
        <label>Lots <input name="volume" type="number" step="0.01" min="0.01" value="0.01" required></label>
        <label>Stop loss <input name="sl" type="number" step="any" required placeholder="required"></label>
        <label>Take profit <input name="tp" type="number" step="any" placeholder="optional"></label>
        <button class="primary" type="submit">${real ? "Place REAL order…" : "Place order…"}</button>
      </form>
      ${s.orders?.length ? `<h4>Waiting orders</h4><div class="table gb-orders">${s.orders.map((o) => `<div class="row">
        <b class="${o.kind.startsWith("Buy") ? "pos" : "neg"}">${esc(o.kind)}</b><span><b>${esc(o.symbol)}</b> ${o.volume} @ ${o.price}${o.day ? ' <small class="muted">today</small>' : ""}<br><small class="muted">SL ${o.sl || "-"} · TP ${o.tp || "-"}</small></span>
        <button data-move="${o.ticket}" data-price="${o.price}" data-sl="${o.sl}" data-tp="${o.tp}">Move</button><button data-cancel="${o.ticket}">Cancel</button></div>`).join("")}</div>` : ""}
      <h4>Open trades</h4>
      <div class="table gb-pos">${s.positions == null ? '<p class="muted">Press Refresh to start your MetaTrader and see your trades.</p>' : s.positions.map((p) => `<div class="row">
        <b class="${p.side === "BUY" ? "pos" : "neg"}">${p.side}</b><span><b>${esc(p.symbol)}</b> ${p.volume} @ ${p.open}${p.bot ? ' <small class="muted">bot</small>' : ""}<br><small class="muted">SL ${p.sl || "-"} · TP ${p.tp || "-"}</small></span>
        <span class="${p.profit >= 0 ? "pos" : "neg"}">${money(p.profit)}</span><button data-close="${p.ticket}">Close</button></div>`).join("") || '<p class="muted">No open trades.</p>'}</div>
      <button class="ghost tiny" data-act="refresh">Refresh</button>
      <h4>Let the bot trade my account</h4>
      <div class="gb-bot">
        <p class="muted small-note">The APEX bot places its trades on your account too, sized so each one risks at most the % you choose (1% at most), with a daily loss stop.${real ? " <b class='neg'>This is real money: you can lose it.</b> Real accounts only take the bot's strongest trades (gold or NAS100 at 60%+)." : ""} You can switch it off at any time.</p>
        <label>Risk per trade <select name="risk">${[0.1, 0.25, 0.5, 0.75, 1].map((r) => `<option value="${r}" ${s.bot.risk_pct == r ? "selected" : ""}>${r}%</option>`).join("")}</select></label>
        <label>Daily loss stop <select name="daily">${[1, 2, 3, 5].map((r) => `<option value="${r}" ${s.bot.daily_loss_pct == r ? "selected" : ""}>${r}%</option>`).join("")}</select></label>
        ${s.bot.on ? "" : '<label class="row-check gb-risk"><input type="checkbox" name="accept"> I understand the bot trades my own money, at my own risk</label>'}
        <button class="${s.bot.on ? "ghost danger" : "primary"}" data-act="bot">${s.bot.on ? "Switch the bot off" : "Let the bot trade"}</button>
        ${s.bot.on ? `<p class="pos small-note">Bot on: risking ${s.bot.risk_pct}% a trade, daily stop ${s.bot.daily_loss_pct}%.</p>` : ""}
      </div>
      <details class="gb-log"><summary>What happened on my account</summary>${s.log.map((l) => `<div><small class="muted">${new Date(l.at * 1000).toLocaleString()}</small> ${esc(l.msg)}</div>`).join("") || '<p class="muted">Nothing yet.</p>'}</details>
    </div>`;
    let side = "BUY", kind = "market";
    el.querySelector(".gb-otype").onclick = (e) => {
      const b = e.target.closest("[data-kind]"); if (!b) return;
      kind = b.dataset.kind; el.querySelectorAll(".gb-otype button").forEach((x) => x.classList.toggle("on", x === b));
      el.querySelectorAll(".gb-at").forEach((x) => x.classList.toggle("hidden", kind === "market"));
    };
    el.querySelector(".gb-orders")?.addEventListener("click", async (e) => {
      const c = e.target.closest("[data-cancel]")?.dataset.cancel;
      if (c) { if (confirm("Cancel this waiting order?") && (await post({ action: "cancel", ticket: c }, e.target))) A.toast("Order cancelled"); return; }
      const mv = e.target.closest("[data-move]"); if (!mv) return;
      const was = +mv.dataset.price, to = parseFloat(prompt(`New price for the order (now ${was}). The stop loss and take profit move with it.`, was) || "");
      if (!(to > 0) || to === was) return;
      const shift = to - was, sl = +mv.dataset.sl ? +mv.dataset.sl + shift : 0, tp = +mv.dataset.tp ? +mv.dataset.tp + shift : 0;
      if (!confirm(`${real ? "REAL MONEY: " : ""}Move the order to ${to}, stop loss ${sl || "-"}, take profit ${tp || "-"}?`)) return;
      if (await post({ action: "modify", ticket: mv.dataset.move, price: to, sl, tp }, e.target)) A.toast("Order moved");
    });
    el.querySelector(".gb-side").onclick = (e) => {
      const b = e.target.closest("[data-side]"); if (!b) return;
      side = b.dataset.side; el.querySelectorAll(".gb-side button").forEach((x) => x.classList.toggle("on", x === b));
    };
    el.querySelector(".gb-order").onsubmit = async (e) => {
      e.preventDefault();
      const f = new FormData(e.target), btn = e.target.querySelector("[type=submit]");
      const at = kind === "market" ? "" : ` ${kind.toUpperCase()} at ${f.get("price")}${f.get("expiry") === "day" ? " (today only)" : ""}`;
      const what = `${side}${at} ${f.get("volume")} lots ${f.get("symbol")}, stop loss ${f.get("sl")}${f.get("tp") ? `, take profit ${f.get("tp")}` : ""}`;
      if (!confirm(`${real ? "REAL MONEY order on your own account:\n\n" : "Order on your demo account:\n\n"}${what}\n\nSend it?`)) return;
      if (await post({ action: "order", symbol: f.get("symbol"), side, volume: f.get("volume"), sl: f.get("sl"), tp: f.get("tp"), confirm: true, kind, price: f.get("price"), expiry: f.get("expiry") }, btn)) A.toast(kind === "market" ? "Order placed" : "Order placed, waiting for its price");
    };
    el.querySelector(".gb-pos").onclick = async (e) => {
      const t = e.target.closest("[data-close]")?.dataset.close; if (!t) return;
      if (!confirm("Close this trade at the market price?")) return;
      if (await post({ action: "close", ticket: t }, e.target)) A.toast("Trade closed");
    };
    el.querySelector(".gb-bot").onclick = async (e) => {
      if (e.target.dataset.act !== "bot") return;
      const box = el.querySelector(".gb-bot"), on = !s.bot.on;
      const accept = box.querySelector("[name=accept]")?.checked;
      if (on && !accept) return A.toast("Tick that you understand first");
      if (on && real && !confirm("The bot will place REAL-MONEY trades on your account. Switch it on?")) return;
      if (await post({ action: "bot", on, accept, risk_pct: +box.querySelector("[name=risk]").value, daily_loss_pct: +box.querySelector("[name=daily]").value }, e.target)) A.toast(on ? "Bot on for your account" : "Bot off");
    };
    el.querySelector(".gb-bot").onchange = (e) => {
      if (!s.bot.on || !["risk", "daily"].includes(e.target.name)) return;
      const box = el.querySelector(".gb-bot");
      post({ action: "bot", risk_pct: +box.querySelector("[name=risk]").value, daily_loss_pct: +box.querySelector("[name=daily]").value });
    };
    el.querySelector("[data-act=unlink]").onclick = async (e) => {
      if (!confirm("Unlink this account? Its saved password is deleted and the bot stops trading it.")) return;
      if (await post({ action: "unlink" }, e.target)) A.toast("Account unlinked");
    };
    el.querySelector("[data-act=refresh]").onclick = async () => {
      try { s = await A.api("/api/my/broker?start=1"); render(); } catch (err) { A.toast(err.message); }
    };
  };
  render();
}
