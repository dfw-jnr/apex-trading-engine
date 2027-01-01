// Cleans old backtest records. Until 1 Jan 2027 the bot, when switched on, also traded inside your own backtests
// and its trades were saved with yours, without a mark for who placed them. This works out which ones were the
// bot's, takes out the ones you tick, and keeps a backup so it can be undone. Only the
// backtest records in this browser are touched: never live, demo or practice trades.

const LATE = 6; // the bot's order was worked out while the replay played on: it could land a few candles later

// ---------------------------------------------------------------- the rules (pure, no page needed)
/** Sorts saved trades (newest first) into the bot's for certain, the ones that can't be told, your own ones the bot
 *  ended early, and the ones with no candles left to check. `data[symbol]` = { candles, series }. */
export function classify(trades, data) {
  const maps = {};
  for (const [s, d] of Object.entries(data)) {
    maps[s] = { c: d.candles, at: new Map(d.candles.map((c, i) => [c.time, i])), sig: new Map(d.series.map((x) => [x.time, x.signal])) };
  }
  const same = (a, b) => Math.abs(a - b) <= Math.abs(b) * 1e-7;
  // The candles whose closing price this trade was opened at (a buy pays the spread on top).
  const entries = (t, m) => {
    const i = m.at.get(t.open), out = [];
    if (i == null) return null;
    for (let b = i; b > Math.max(0, i - LATE); b--) {
      const over = t.entry - m.c[b].close;
      if (same(t.entry, m.c[b].close) || (t.side === "BUY" && over > 0 && over < t.entry * 0.0003)) out.push(b);
    }
    return out;
  };
  const turned = (m, b, side) => m.sig.get(m.c[b].time) === side && b > 0 && m.sig.has(m.c[b - 1].time) && m.sig.get(m.c[b - 1].time) !== side;
  // The bot turned `y` into `x` on candle b: y closed at exactly that candle's price and x opened from it.
  const turnedInto = (y, x, m, b) => y.symbol === x.symbol && y.side !== x.side && y.close === m.c[b].time && same(y.exit, m.c[b].close);
  const near = (i) => trades.slice(Math.max(0, i - 6), i + 7).filter((t) => t !== trades[i] && !t.by);

  const out = { bot: [], maybe: [], cut: [], unchecked: [] }, cut = new Set(), first = new Map();
  trades.forEach((x, i) => {
    if (x.by) return; // saved after the fix: your own
    const m = maps[x.symbol], from = m && entries(x, m);
    if (!from) { out.unchecked.push(x); return; }
    const signal = from.some((b) => turned(m, b, x.side));
    for (const b of from) for (const y of near(i)) {
      if (!turnedInto(y, x, m, b)) continue;
      // A short you close yourself pays the spread; the bot's closing of it didn't. That alone gives it away.
      const noSpread = y.side === "SELL" && !same(x.entry, y.exit);
      if (turned(m, b, x.side) || noSpread) { first.set(x, "bot"); cut.add(y); }
    }
    if (!first.has(x) && signal) first.set(x, "maybe");
  });
  for (const x of trades) {
    const kind = first.get(x);
    // Opened on a fresh signal and ended by the bot's next turn: the bot was running, so this one was its own too.
    if (kind === "bot" || (kind === "maybe" && cut.has(x))) out.bot.push(x);
    else if (kind === "maybe") out.maybe.push(x);
    else if (cut.has(x)) out.cut.push(x);
  }
  return out;
}

/** The records without the trades in `keys`: each past backtest's totals are worked out again from its own trades. */
export function without(list, trades, keys) {
  let at = 0, exact = true;
  const next = [];
  for (const b of list) {
    const own = trades.slice(at, at + b.n);
    at += b.n;
    // Totals are only changed while they still match the trades saved with them.
    exact &&= own.length === b.n && Math.abs(own.reduce((s, t) => s + t.pnl, 0) - b.pnl) < 0.01;
    const left = own.filter((t) => !keys.has(t.key));
    if (!exact || left.length === own.length) { next.push(b); continue; }
    const { avgR, ...rest } = b; // the average R needs each stop, which wasn't saved
    if (left.length) next.push({ ...rest, n: left.length, wins: left.filter((t) => t.pnl > 0).length, pnl: left.reduce((s, t) => s + t.pnl, 0) });
  }
  return { list: next, trades: trades.filter((t) => !keys.has(t.key)), exact };
}

/** The records without one whole past backtest (`at`: when it was saved) and the trades saved with it. */
export function withoutRun(list, trades, at) {
  const i = list.findIndex((b) => b.at === at);
  if (i < 0) return { list, trades, own: [] };
  const from = list.slice(0, i).reduce((n, b) => n + b.n, 0), own = trades.slice(from, from + list[i].n);
  // Only trades that add up to this backtest's own total are its trades.
  const fits = own.length === list[i].n && Math.abs(own.reduce((s, t) => s + t.pnl, 0) - list[i].pnl) < 0.01;
  return { list: list.filter((b) => b.at !== at), trades: fits ? trades.filter((t) => !own.includes(t)) : trades, own: fits ? own : [] };
}

/** Puts the removed trades back; backtests and notes made since then stay. */
export function restored(now, backup) {
  const had = new Set(backup.trades.map((t) => t.key)), ats = new Set(backup.list.map((b) => b.at));
  const mine = new Map(now.trades.map((t) => [t.key, t]));
  return { list: [...now.list.filter((b) => !ats.has(b.at)), ...backup.list],
    trades: [...now.trades.filter((t) => !had.has(t.key)), ...backup.trades.map((t) => mine.get(t.key) ?? t)] };
}

// ---------------------------------------------------------------- the card on the Backtest panel
const LIST = "apex-backtests", TRADES = "apex-backtest-trades", BACKUP = "apex-backtests-backup";
const get = (k) => JSON.parse(localStorage.getItem(k) || "null");

export function initClean({ box, history, api, fmt, decimals, escapeHtml, stamp, toast, changed }) {
  const money = (v) => `${v >= 0 ? "+" : "−"}${fmt(Math.abs(v), 2)}`;
  const sum = (ts) => ts.reduce((s, t) => s + t.pnl, 0);
  const won = (ts) => (ts.length ? `${ts.length} trades · ${Math.round((100 * ts.filter((t) => t.pnl > 0).length) / ts.length)}% won · ${money(sum(ts))}` : "no trades");
  const rows = (ts, tick) => `<div class="bt-trades">${ts.map((t) => `<div><span class="${t.side === "BUY" ? "pos" : "neg"}">${t.side}</span><span>${tick == null ? "" : `<input type="checkbox" data-key="${escapeHtml(t.key)}" aria-label="Remove this trade"${tick ? " checked" : ""}> `}${escapeHtml(t.symbol)} · ${stamp(t.open, true)}<br>${fmt(t.entry, decimals(t.entry))} → ${fmt(t.exit, decimals(t.exit))}</span><span class="${t.pnl >= 0 ? "pos" : "neg"}">${money(t.pnl)}</span></div>`).join("")}</div>`;
  const part = (title, ts, tick) => (ts.length ? `<details${tick ? " open" : ""}><summary>${title} (${ts.length})</summary>${rows(ts, tick)}</details>` : "");
  const draw = (html) => { box.innerHTML = html && `<h3>Clean up your backtests</h3>${html}`; };

  function start() {
    const old = (get(TRADES) || []).some((t) => !t.by), backup = get(BACKUP);
    draw((backup ? `<p class="muted">${backup.text}</p><button type="button" class="ghost" data-do="undo">Put back what I removed</button>` : "")
      + (old ? '<p class="muted">The bot used to trade inside your backtests. This finds its trades and shows them before anything is removed.</p><button type="button" class="ghost" data-do="find">Find the bot\'s trades</button>' : ""));
  }

  // The backup goes first: if it can't be kept, nothing is removed. A second removal adds to the same backup.
  function keep(next, text) {
    const now = { list: get(LIST) || [], trades: get(TRADES) || [] }, backup = get(BACKUP);
    localStorage.setItem(BACKUP, JSON.stringify({ at: Date.now(), text, ...(backup ? restored(now, backup) : now) }));
    localStorage.setItem(TRADES, JSON.stringify(next.trades));
    localStorage.setItem(LIST, JSON.stringify(next.list));
    changed(); start();
  }

  function removeRun(at) {
    const list = get(LIST) || [], b = list.find((x) => x.at === at);
    if (!b) return;
    const w = withoutRun(list, get(TRADES) || [], at);
    keep(w, `Removed the ${escapeHtml(b.symbol)} backtest (${money(b.pnl)})${w.own.length ? ` and its ${w.own.length} trade${w.own.length === 1 ? "" : "s"}` : ". Its trades couldn't be told apart in the Journal, so they stay there"}.`);
    toast("Backtest removed. You can put it back below the list.");
  }

  async function find() {
    const trades = get(TRADES) || [], data = {}, failed = [];
    const symbols = [...new Set(trades.filter((t) => !t.by).map((t) => t.symbol))];
    for (const [i, symbol] of symbols.entries()) { // one at a time, so the PC isn't kept busy
      draw(`<p class="muted">Checking ${escapeHtml(symbol)} (${i + 1} of ${symbols.length})…</p>`);
      try {
        const { candles } = await api(`/api/candles?symbol=${encodeURIComponent(symbol)}&limit=6000`);
        data[symbol] = { candles, series: (await api("/api/analyze", { symbol })).series };
      } catch { failed.push(symbol); }
    }
    const r = classify(trades, data), lost = r.bot.filter((t) => t.pnl < 0), up = r.bot.filter((t) => t.pnl >= 0);
    draw(`${r.bot.length || r.maybe.length ? `<p data-sum></p><button type="button" class="primary" data-do="remove"></button>
        <p class="muted">The bot's losing trades are ticked. Tick or untick any trade to choose for yourself.</p>` : '<p class="muted">None of your saved trades look like the bot\'s.</p>'}
      ${part("The bot's losing trades", lost, true)}${part("The bot's winning trades", up, false)}${part("Could be yours or the bot's", r.maybe, false)}${part("Your own trades the bot ended early, kept", r.cut)}
      ${r.unchecked.length ? `<p class="muted">${r.unchecked.length} trade${r.unchecked.length === 1 ? "" : "s"} couldn't be checked${failed.length ? ` (no prices for ${escapeHtml(failed.join(", "))})` : " (too old)"}: kept.</p>` : ""}`);
    const button = box.querySelector('[data-do="remove"]');
    if (!button) return;
    const ticked = () => new Set([...box.querySelectorAll("input[data-key]:checked")].map((i) => i.dataset.key));
    const show = () => {
      const keys = ticked();
      box.querySelector("[data-sum]").innerHTML = `All your saved backtests now: <b>${won(trades)}</b><br>Without the ticked trades: <b>${won(trades.filter((t) => !keys.has(t.key)))}</b>`;
      button.textContent = `Remove ${keys.size} ticked trade${keys.size === 1 ? "" : "s"}`;
      button.disabled = !keys.size;
    };
    box.querySelectorAll("input[data-key]").forEach((i) => i.addEventListener("change", show));
    button.addEventListener("click", () => remove(ticked()));
    show();
  }

  function remove(keys) {
    const list = get(LIST) || [], trades = get(TRADES) || [], w = without(list, trades, keys);
    const text = `Removed ${keys.size} trade${keys.size === 1 ? "" : "s"}. Before: ${won(trades)}. After: ${won(w.trades)}.${w.exact ? "" : " Some older totals in the list above couldn't be matched to their trades, so they stay as they were."}`;
    keep(w, text);
    toast("Those trades are out of your backtests");
  }

  function undo() {
    const r = restored({ list: get(LIST) || [], trades: get(TRADES) || [] }, get(BACKUP));
    localStorage.setItem(TRADES, JSON.stringify(r.trades));
    localStorage.setItem(LIST, JSON.stringify(r.list));
    localStorage.removeItem(BACKUP);
    changed(); start(); toast("Put back as it was");
  }

  box.addEventListener("click", (e) => {
    const what = e.target.dataset.do;
    if (what === "find") find().catch((err) => { toast(err.message); start(); });
    if (what === "undo") undo();
  });
  history.addEventListener("click", (e) => { const at = e.target.closest("[data-bt-remove]")?.dataset.btRemove; if (at) removeRun(+at); });
  start();
}
