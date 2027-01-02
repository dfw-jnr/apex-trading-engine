"""Always-on practice bot. It runs inside the APEX server on the laptop, so it keeps trading
(on paper) while every phone and browser is closed.

- Trades several markets at once, each with whichever approach apex.strategy put in charge.
- Acts only on closed candles, like the backtest.
- Sits out high-impact economic releases (apex.news) and stops after the loss limits.
- Watches every position's stop loss and take profit every minute.
- Sends a phone notification through ntfy.sh for every open and close when APEX_NTFY_TOPIC is set.
- Its account is saved in data/bot_account.json, so a restart loses nothing.

It is a paper account only: it never sends an order to MetaTrader or any broker.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import replace
from pathlib import Path

import pandas as pd

from apex import asia_trial, brake, ntfy, structure_trial, trial
from apex.checks import stale_reason
from apex.config import RiskSettings
from apex.data import resample
from apex.files import read_json, save_text
from apex.hours import closed_reason, market_open
from apex.news import GUARD as NEWS
from apex.practice import settle
from apex.profiles import risk_for
from apex.providers import watch_only
from apex.risk import LossProtection
from apex.signals import BUY, SELL, SignalEngine
from apex.strategy import CHOOSER, NAMES

log = logging.getLogger("apex.autobot")

from apex.money import contract_size  # noqa: E402,F401 (re-exported)
from apex.money import size as money_size  # noqa: E402

# practice trials: their part of the state file, and their rules
TRIALS = {
    "trial": trial,
    "asia_trial": asia_trial,
    "valid_break_trial": structure_trial.VALID,
    "external_trial": structure_trial.EXTERNAL,
}
ALONE = ("valid_break_trial", "external_trial")  # these also run on markets the bot itself doesn't trade
DEFAULT_STATE = {
    "enabled": False,
    "symbols": ["XAUUSD", "NAS100"],
    "risk_pct": 1.0,
    "start": 10_000.0,
    "balance": 10_000.0,
    "open": [],
    "closed": [],
    "last_signal": {},
    "log": [],
}


def _plausible(entry: float, price: float) -> bool:
    return price > 0 and entry > 0 and price / entry < 1.25 and entry / price < 1.25


class AutoBot:
    def __init__(self, fetch, engine: SignalEngine, risk: RiskSettings, path: Path,
                 notify_topic: str | None = None, interval: float = 60.0, fx=None, quote=None):  # fmt: skip
        self.fetch = fetch  # symbol -> (DataFrame, meta)
        self.engine = engine
        self.risk = risk
        self.path = path
        self.notify_topic = notify_topic
        self.interval = interval
        self.fx = fx  # apex.money.Fx: dollars per price unit on non-dollar markets
        self.trial = False  # the owner's bot also runs the practice trials (TRIALS)
        self.learner = None  # the owner's bot: writes the diary and the lessons on each trade (apex.lessons)
        self.telegram = False  # the Telegram signals follow this bot's markets (the owner's bot)
        self.tell = (
            None  # the owner's bot: (message) -> sends the important ones privately (apex.owner_alerts)
        )
        self.quote = quote  # symbol -> {"bid", "ask"}: entries pay the spread like a real account
        self.lock = threading.RLock()
        self.state = self._load()
        self.guard = self._load_guard()
        self._bar: pd.Timestamp | None = None  # the candle the pause after a losing streak last counted
        self.status: dict[str, dict] = {}
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.mirror = (
            None  # (event, trade, **details) -> None: copies trades into the person's practice account
        )

    def _mirror(self, event: str, t: dict, **details) -> None:
        if self.mirror:
            try:
                self.mirror(event, t, **details)
            except Exception:  # noqa: BLE001 - the copy must never stop the bot
                log.warning("couldn't copy bot trade to the practice account", exc_info=True)

    def mirror_open_trades(self) -> None:
        with self.lock:
            for t in list(self.state["open"]):
                self._mirror("open", t)

    # ---------------------------------------------------------------- persistence

    def _load(self) -> dict:
        doc = read_json(self.path, None)
        fresh = json.loads(json.dumps(DEFAULT_STATE))
        return {**fresh, **doc} if isinstance(doc, dict) else fresh

    def _load_guard(self) -> LossProtection:
        """Loss protection with its losing streak and pause as they were: a restart used to end the pause."""
        guard = LossProtection(replace(self.risk))
        was = self.state.get("streak") or {}
        guard.consecutive_losses = int(was.get("losses") or 0)
        guard.cooldown_left = int(was.get("pause") or 0)
        return guard

    def _save(self) -> None:
        self.state["streak"] = {"losses": self.guard.consecutive_losses, "pause": self.guard.cooldown_left}
        save_text(self.path, json.dumps(self.state, default=str))

    def _log(self, msg: str, notify: bool = False) -> None:
        entry = {"time": pd.Timestamp.now(tz="UTC").isoformat(), "msg": msg}
        self.state["log"] = ([entry] + self.state["log"])[:200]
        log.info(msg)
        if notify:
            self._notify(msg)

    def topic(self) -> str | None:
        return self.notify_topic() if callable(self.notify_topic) else self.notify_topic

    def _notify(self, msg: str) -> None:
        if self.tell:
            try:
                self.tell(msg)
            except Exception:  # noqa: BLE001 - a lost alert must not stop trading
                log.warning("bot alert failed", exc_info=True)
        ntfy.post(self.topic(), msg, title="APEX bot")  # never raises: a lost alert must not stop trading

    # ---------------------------------------------------------------- control

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="apex-autobot", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def configure(self, enabled: bool | None = None, symbols: list[str] | None = None,
                  risk_pct: float | None = None, protect: bool | None = None) -> dict:  # fmt: skip
        with self.lock:
            if protect is not None:
                self.state["protect"] = bool(protect)
                self._log(
                    "Profit protection "
                    + ("on: stops trail 1.5 ATR behind price once a trade is 1.5R up." if protect else "off.")
                )
            if symbols is not None:
                self.state["symbols"] = [s for s in dict.fromkeys(symbols) if s and not watch_only(s)][:12]
            if risk_pct is not None:
                self.state["risk_pct"] = max(0.1, min(float(risk_pct), 100 * self.risk.max_risk_per_trade))
            if enabled is not None and enabled != self.state["enabled"]:
                self.state["enabled"] = bool(enabled)
                # Like the phone bot: join the signal already showing instead of waiting hours for a new one.
                self.state["last_signal"] = {}
                self._log(
                    f"Bot switched {'on' if enabled else 'off'} for {', '.join(self.state['symbols'])}.", True
                )
            self._save()
        return self.snapshot()

    def reset(self) -> dict:
        with self.lock:
            keep = {
                k: self.state[k] for k in ("enabled", "symbols", "risk_pct", "protect") if k in self.state
            }
            # the record is the point of a trial
            keep |= {k: self.state[k] for k in TRIALS if k in self.state}
            self.state = {**json.loads(json.dumps(DEFAULT_STATE)), **keep}
            self.guard = LossProtection(replace(self.risk))
            self._log("Bot account reset to 10,000.")
            self._save()
        return self.snapshot()

    def close(self, position_id: str, reason: str = "closed by you") -> dict:
        with self.lock:
            t = next((p for p in self.state["open"] if p["id"] == position_id), None)
        price = self._exit_price(t) if t else None  # asks the broker: not while holding the lock
        with self.lock:
            t = next((p for p in self.state["open"] if p["id"] == position_id), None)
            if t:
                self._close(t, price, reason)
                self._save()
        return self.snapshot()

    def _exit_price(self, t: dict) -> float:
        """What closing this trade now really gives: the bid for a buy, the ask for a sell."""
        q = self._safe_quote(t["symbol"])
        if q and q.get("bid") and q.get("ask"):
            return float(q["bid"] if t["dir"] > 0 else q["ask"])
        bid = self.status.get(t["symbol"], {}).get("price")
        if not bid:  # just started: no round has looked at this market yet
            try:
                bid = float(self.fetch(t["symbol"])[0]["close"].iloc[-1])
            except Exception:  # noqa: BLE001 - no price at all: out where it got in
                return t["entry"]
        return bid + (float(t.get("spread") or 0) if t["dir"] < 0 else 0)

    # ---------------------------------------------------------------- account

    def _pnl(self, t: dict, bid: float | None = None) -> float:
        """Profit at the current bid (a short buys back at the ask, so it pays the spread too)."""
        bid = bid if bid is not None else (self.status.get(t["symbol"], {}).get("price") or t["entry"])
        exit_ = bid + (float(t.get("spread") or 0) if t["dir"] < 0 else 0)
        return (exit_ - t["entry"]) * t["volume"] * t["dir"] * float(t.get("usd") or 1)

    def equity(self) -> float:
        return self.state["balance"] + sum(self._pnl(t) for t in self.state["open"])

    def snapshot(self) -> dict:
        with self.lock:
            closed = [t for t in self.state["closed"] if not t.get("voided")]
            wins = sum(t["pnl"] > 0 for t in closed)
            return {
                "enabled": self.state["enabled"],
                "symbols": self.state["symbols"],
                "risk_pct": self.state["risk_pct"],
                "protect": self.state.get("protect", True),
                "balance": round(self.state["balance"], 2),
                "equity": round(self.equity(), 2),
                "closed_pnl": round(sum(t["pnl"] for t in closed), 2),
                "win_rate_pct": round(100 * wins / len(closed)) if closed else None,
                "open": [
                    {
                        **t,
                        "price": self.status.get(t["symbol"], {}).get("price"),
                        "pnl": round(self._pnl(t), 2),
                    }
                    for t in self.state["open"]
                ],  # fmt: skip
                "closed": self.state["closed"][-30:][::-1],
                "log": self.state["log"][:50],
                "markets": {k: dict(v) for k, v in self.status.items()},  # copies: the bot keeps writing
                "notifications": bool(self.topic()),
                "telegram": self.telegram,
                "protection": self.guard.status(),
                "paused": brake.paused(self.state["closed"], pd.Timestamp.now(tz="UTC")),
                "learning": self.learner.summary() if self.learner else None,
                "trials": [
                    m.summary(self._trial(k), {k: v.get("price") for k, v in self.status.items()})
                    for k, m in TRIALS.items()
                ]
                if self.trial
                else [],
            }

    def _close(self, t: dict, price: float, reason: str, when: str | None = None) -> None:
        if not _plausible(t["entry"], price):
            price = t["entry"]
        pnl = (price - t["entry"]) * t["volume"] * t["dir"] * float(t.get("usd") or 1)
        self.state["open"] = [p for p in self.state["open"] if p["id"] != t["id"]]
        self.state["balance"] += pnl
        self.state["closed"].append({**t, "exit": price, "exit_time": when or pd.Timestamp.now(tz="UTC").isoformat(),
                                     "pnl": pnl, "reason": reason})  # fmt: skip
        self.state["closed"] = self.state["closed"][-500:]
        self.guard.on_trade_closed(pnl)
        self._mirror("close", t, price=price, reason=reason, when=when)
        self._log(f"{t['symbol']}: closed {t['side']} ({reason}), {'+' if pnl >= 0 else ''}{pnl:,.2f}.", True)

    def _protect(self, t: dict, bars: pd.DataFrame) -> None:
        """Profit protection: once a trade has been 1.5R in profit, its stop trails 1.5 ATR behind the best
        price, and only ever moves in the trade's favour.

        Tested 2026-12-16 on 2.5 years of 15-minute MetaTrader data against the plain 2 ATR / 3R plan:
        the win rate rose from about 27% to about 40%, while total profit was roughly the same
        (gold about the same, NAS100 better, BTC worse on the last 9 months). Moving to breakeven at 1R
        cut profits on gold and BTC, so it is not used."""
        opened = pd.Timestamp(t["time"])
        since = bars[bars.index >= opened.floor(bars.index.freq or "15min")]
        if since.empty:
            return
        d = t["dir"]
        risk = abs(t["entry"] - t.get("stop0", t["stop"]))
        t.setdefault("stop0", t["stop"])
        if risk <= 0:
            return
        best = float(since["high"].max()) if d > 0 else float(since["low"].min())
        if (best - t["entry"]) * d < 1.5 * risk:
            return
        tr = pd.concat([bars["high"] - bars["low"], (bars["high"] - bars["close"].shift()).abs(),
                        (bars["low"] - bars["close"].shift()).abs()], axis=1).max(axis=1)  # fmt: skip
        atr = float(tr.rolling(14).mean().iloc[-1])
        new = best - d * 1.5 * atr
        price = float(bars["close"].iloc[-1])
        if (new - t["stop"]) * d <= 0 or (price - new) * d <= 0:
            return  # never loosen, never past the price
        old, t["stop"] = t["stop"], new
        t["stop_at"] = int(time.time())  # the new stop only counts from now (see practice.settle)
        self._mirror("modify", t)
        locked = (new - t["entry"]) * d / risk
        self._log(
            f"{t['symbol']}: stop moved {old:,.5g} -> {new:,.5g} ({'locks ' + format(locked, '.1f') + 'R profit' if locked > 0 else 'cuts the risk to ' + format(-locked, '.1f') + 'R'}).",
            True,
        )

    # ---------------------------------------------------------------- the practice trials

    def _trial(self, key: str) -> dict:
        return self.state.setdefault(key, trial.fresh())

    def _step_trials(self, symbol: str, work, keys=tuple(TRIALS)) -> None:
        """Runs one part of each trial. Whatever goes wrong there must not stop the bot's own trading."""
        if not self.trial:
            return
        for key in keys:
            module = TRIALS[key]
            try:
                with self.lock:
                    said = work(module, self._trial(key))
                    for msg in said if key not in ALONE else ():  # those are many, and on their own card
                        self._log(msg)
            except Exception:  # noqa: BLE001
                log.warning("practice trial %s failed on %s", key, symbol, exc_info=True)

    def _safe_quote(self, symbol: str) -> dict | None:
        try:
            return self.quote(symbol) if self.quote else None
        except Exception:  # noqa: BLE001 - trade without the spread rather than not at all
            return None

    # ---------------------------------------------------------------- the loop

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.step()
            except Exception:  # noqa: BLE001 - keep the bot alive through a bad round
                log.exception("bot round failed")
            self._stop.wait(self.interval)

    def step(self, now: pd.Timestamp | None = None) -> None:
        now = now or pd.Timestamp.now(tz="UTC")
        with self.lock:
            running = list(self.state["open"])
            for key in TRIALS if self.trial else ():
                running += self._trial(key)["open"]
            enabled = self.state["enabled"]
            watched = structure_trial.MARKETS if self.trial and enabled else ()
            symbols = list(
                dict.fromkeys(self.state["symbols"] + [t["symbol"] for t in running] + list(watched))
            )
        for symbol in symbols:
            try:
                self._step_symbol(
                    symbol, now, enabled and symbol in self.state["symbols"] and not watch_only(symbol)
                )
            except Exception as exc:  # noqa: BLE001
                with self.lock:
                    self.status[symbol] = {**self.status.get(symbol, {}), "error": str(exc)[:200]}
        with self.lock:
            bar = now.floor(self.engine.timeframes[0])
            self.guard.on_bar(now, self.equity(), new_bar=self._bar is not None and bar > self._bar)
            self._bar = bar
            self._save()

    def _step_symbol(self, symbol: str, now: pd.Timestamp, trade: bool) -> None:
        df, _meta = self.fetch(symbol)
        rule = self.engine.timeframes[0]
        bars = resample(df, rule)
        price = float(bars["close"].iloc[-1])
        bar_len = pd.Timedelta(rule)
        with self.lock:
            self.status[symbol] = {**self.status.get(symbol, {}), "price": price, "error": None}
            # 1) stops and targets, on every candle since each position opened
            for t in list(self.state["open"]):
                if t["symbol"] != symbol:
                    continue
                hit = settle({**t, "time": int(pd.Timestamp(t["time"]).timestamp())}, bars)
                if hit:
                    exit_price, reason, when = hit
                    if reason == "stop loss" and (exit_price - t["entry"]) * t["dir"] >= 0:
                        reason = "protected stop"
                    self._close(t, exit_price, reason, pd.Timestamp(when, unit="s", tz="UTC").isoformat())
                elif self.state.get("protect", True):
                    self._protect(t, bars)
        self._step_trials(symbol, lambda m, book: m.check_exits(book, symbol, bars, now))
        if trade and not market_open(symbol, now):
            # Weekend or holiday: no new trades until the market opens again, then the bot carries on by itself.
            with self.lock:
                self.status[symbol].update(
                    {"closed": closed_reason(symbol, now) or "Closed", "checked": now.isoformat()}
                )
            return
        with self.lock:
            self.status[symbol].pop("closed", None)
        done = bars[bars.index + bar_len <= now]
        if not trade:
            if self.state["enabled"] and len(done) > 1 and market_open(symbol, now):
                self._step_trials(symbol, lambda m, book: m.check_entry(
                    book, symbol, done, 0.0, price, lambda: self._safe_quote(symbol), now), ALONE)  # fmt: skip
            return

        # 2) signals of closed candles only
        sigs, choice, _ = CHOOSER.analyse(df, self.engine, symbol)
        closed = sigs[sigs.index + bar_len <= now]
        if len(closed) < 2:
            return
        trend = float(closed[f"score_{self.engine.timeframes[-1]}"].iloc[-1])
        self._step_trials(symbol, lambda m, book: m.check_entry(
            book, symbol, done, trend, price, lambda: self._safe_quote(symbol), now))  # fmt: skip
        row, prev = closed.iloc[-1], closed.iloc[-2]
        sig, when = row["signal"], closed.index[-1].isoformat()
        news = NEWS.blocked(symbol, now)
        with self.lock:
            self.status[symbol].update({
                "signal": sig, "score": None if pd.isna(row["score"]) else round(float(row["score"]), 3),
                "strategy": NAMES[choice.variant], "regime": row.get("regime"),
                "news_block": NEWS.to_json(news) if news else None, "checked": now.isoformat(),
            })  # fmt: skip
            if sig not in (BUY, SELL):
                return
            seen = self.state["last_signal"].get(symbol)
            joined = seen is None  # first look since being switched on: join the current signal
            if seen == when or (not joined and sig == prev["signal"]):
                return
            self.state["last_signal"][symbol] = when
            dirn = 1 if sig == BUY else -1
            mine = [t for t in self.state["open"] if t["symbol"] == symbol]
            if any(t["dir"] == dirn for t in mine):
                return
            for t in mine:
                self._close(
                    t, price + (float(t.get("spread") or 0) if t["dir"] < 0 else 0), "opposite signal"
                )
            if news:
                self._log(f"{symbol}: {sig} signal skipped, {news['currency']} {news['title']} is due.", True)
                return
            ok, why = self.guard.can_trade(self.equity())
            if not ok:
                self._log(f"{symbol}: {sig} signal skipped, loss protection: {why}.")
                return
            atr = row["atr"]
            if pd.isna(atr) or atr <= 0:
                return
            risk = risk_for(self.risk, symbol)
            stop_dist = float(atr) * risk.stop_atr_multiple
            q = self._safe_quote(symbol)
            spread = max(0.0, q["ask"] - q["bid"]) if q else 0.0
            entry = price + spread if dirn > 0 else price  # buys fill at the ask, sells at the bid
            ref = float(bars["close"].get(closed.index[-1], price))
            stale = stale_reason(dirn, ref, stop_dist, q["bid"], q["ask"]) if q else None
            if stale:
                self._log(f"{symbol}: {sig} signal skipped, {stale}.")
                return
            usd = self.fx.usd_per_unit(symbol) if self.fx else 1.0
            sized = money_size(
                self.equity(), self.state["risk_pct"], entry, entry - dirn * stop_dist, symbol, usd
            )
            if sized["too_small"]:
                self._log(f"{symbol}: {sig} signal skipped, even 0.01 lot would risk {sized['min_risk']:,.2f}, "
                          f"more than {self.state['risk_pct']}% of the account.")  # fmt: skip
                return
            volume = sized["volume"]
            t = {
                "id": uuid.uuid4().hex[:6], "symbol": symbol, "by": "bot", "side": sig, "dir": dirn,
                "entry": entry, "stop": entry - dirn * stop_dist,
                "target": entry + dirn * stop_dist * risk.reward_risk_ratio,
                "volume": volume, "time": now.isoformat(), "strategy": NAMES[choice.variant],
                "spread": spread, "usd": usd, "score": None if pd.isna(row["score"]) else round(float(row["score"]), 3),
            }  # fmt: skip
            until = brake.paused_until(self.state["closed"], symbol, t["strategy"], now)
            if until is not None:  # practice only: real accounts sit this strategy out for now
                t["paused_until"] = until.isoformat()
            if self.learner:
                try:  # for the diary and the practice account with lessons: the trade itself stays as it is
                    due = [e["time"] for e in NEWS.upcoming(symbol, now) if e["time"] >= now]
                    wait = int((due[0] - now).total_seconds() // 60) if due else None
                    self.learner.stamp(t, row, done, now, wait)
                except Exception:  # noqa: BLE001
                    log.warning("couldn't write down what %s looked like", symbol, exc_info=True)
            self.state["open"].append(t)
            self._mirror("open", t)
            self._log(
                f"{symbol}: opened {sig} {volume / contract_size(symbol):,.2f} lots @ {entry:,.5g}, stop {t['stop']:,.5g}, "
                f"target {t['target']:,.5g} ({NAMES[choice.variant]}).",
                True,
            )


class BotBook:
    """One always-on bot per signed-in person. The owner's bot keeps its old file; everyone else's
    lives in data/bots/<account id>.json. A single thread steps every bot that is on or still has
    open positions, so a friend's bot trades for them while all phones are closed, and no one can
    see or change another person's bot."""

    def __init__(self, folder: Path, owner_path: Path, owner_id: str, make, interval: float = 60.0):
        self.folder = folder
        self.owner_path = owner_path
        self.owner_id = owner_id
        self.make = make  # (path, account id) -> AutoBot
        self.interval = interval
        self.bots: dict[str, AutoBot] = {}
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self.active = None  # () -> bool: False while another laptop is the active one (apex.active)
        self.get(owner_id)
        for f in folder.glob("*.json") if folder.is_dir() else []:
            self.get(f.stem)

    def path(self, account: str) -> Path:
        return self.owner_path if account == self.owner_id else self.folder / f"{account}.json"

    def get(self, account: str) -> AutoBot:
        with self.lock:
            if account not in self.bots:
                self.bots[account] = self.make(self.path(account), account)
            return self.bots[account]

    @property
    def owner(self) -> AutoBot:
        return self.get(self.owner_id)

    def reload(self) -> None:
        """Read every bot's file again (another laptop may have traded while this one stood by)."""
        with self.lock:
            bots = list(self.bots.values())
        for b in bots:
            with b.lock:
                b.state = b._load()
                b.guard = b._load_guard()
        for f in self.folder.glob("*.json") if self.folder.is_dir() else []:
            self.get(f.stem)

    def step(self, now: pd.Timestamp | None = None) -> None:
        if self.active and not self.active():
            return  # another laptop is trading
        with self.lock:
            bots = list(self.bots.values())
        for b in bots:
            if (
                b.state["enabled"]
                or b.state["open"]
                or (b.trial and any(b.state.get(k, {}).get("open") for k in TRIALS))
            ):
                try:
                    b.step(now)
                except Exception:  # noqa: BLE001 - one person's bot failing must not stop the others
                    log.exception("bot round failed")

    def start(self) -> None:
        def run():
            while not self._stop.is_set():
                try:
                    self.step()
                except Exception:  # noqa: BLE001 - the thread must outlive any bad round
                    log.exception("bots round failed")
                self._stop.wait(self.interval)

        threading.Thread(target=run, name="apex-bots", daemon=True).start()
