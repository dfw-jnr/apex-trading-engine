"""Trade signals to Telegram.

Every minute, for each market ticked in the owner's bot (Bot tab), the latest closed candle is checked. When the signal is BUY or SELL with a confidence of at least
APEX_TELEGRAM_MIN_CONFIDENCE percent (50 by default), one message goes to the Telegram chat: entry, five take-profits, stop loss, confidence, reasons and the time (Ghana time = GMT).

It runs whether or not the practice bot is switched on, and each signal is sent once when it
starts. A market that is ticked joins the signal it is showing within a minute; one that is unticked gets no
new signals, but the one already sent is still followed to its end. A signal still running 4 hours after it was sent
(and every 4 hours after that) gets a short update as a reply under it.

- Stale signals are skipped: when the spread is more than half the stop distance, or the price has
  already gone through the stop or run a whole stop distance (apex.checks.stale_reason).
- Follow-ups: each signal is followed, and replies go under it: take-profits reached, "move the stop loss to
  entry" at TP3 (MOVE_STOP_AT), stop loss hit, back to entry, replaced by a signal the other way.
- While a signal runs, a new one the same way is not posted: the first keeps running to its targets.
- Every Friday from 21:00 GMT the week's results (win rate, pips) are posted.

Setup (in .env):
  APEX_TELEGRAM_TOKEN=<the token BotFather gave you>
  APEX_TELEGRAM_CHAT=<chat id, or @channelname>   optional: without it, the chat that last wrote
                                                   to the bot (e.g. "/start") is used and remembered.
  APEX_TELEGRAM_OWNER=<user id>                   optional: who may ask for /status in a private chat
                                                   (apex.status_bot); by default the group's creator.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

from apex.checks import pips, stale_reason, unit
from apex.data import resample
from apex.files import read_json, save_text
from apex.hours import is_synthetic, market_open, reopened
from apex.news import GUARD as NEWS
from apex.practice import past_stop
from apex.profiles import risk_for
from apex.providers import watch_only
from apex.signals import BUY, SELL
from apex.strategy import CHOOSER, NAMES

log = logging.getLogger("apex.telegram")
LIFE = pd.Timedelta(days=3)  # of trading, after which a signal is no longer followed
TP_STEPS = (0.5, 1.0, 1.5, 2.0, 2.5)  # take-profits in multiples of the stop distance
# The take-profit at which the stop goes to the entry. It was TP1 until 2026-12-29: a normal pullback then ended
# many signals before price went on to the later targets. Tested on 4 years of Exness prices (BTC: 3), spread paid,
# together with letting a signal run when a new one comes the same way: gold -25R -> +33R, NAS100 -30R -> +27R,
# BTC +2R -> +7R, and gold signals reaching TP5 7% -> 23%. Fewer signals win (gold 60% -> 52%). The other five
# markets lose either way.
UPDATE_EVERY = pd.Timedelta(hours=4)
SHOWN = {"SPX500": "SPX500 (S&P500)"}  # how the group sees a market's name: the symbol stays as it is


def shown(symbol: str) -> str:
    return SHOWN.get(symbol, symbol)


MOVE_STOP_AT = 3  # signals sent before 2026-12-31 keep the TP2 they were told (their own move_at)
ICON = {
    "XAUUSD": "🥇",
    "BTCUSD": "₿",
    "XAGUSD": "🥈",
    "ETHUSD": "Ξ",
    "NAS100": "📈",
    "US30": "📈",
    "SPX500": "📈",
    "GER40": "📈",
    "USOIL": "🛢",
    "UKOIL": "🛢",
    "CRASH1000": "📉",
}
CRYPTO = {"SOLUSD", "XRPUSD", "BNBUSD", "DOGEUSD", "ADAUSD", "LTCUSD"}


def icon(symbol: str) -> str:
    if symbol in ICON:
        return ICON[symbol]
    if symbol in CRYPTO:
        return "🪙"
    return "💱" if len(symbol) == 6 and symbol.isalpha() else ""


def _api(token: str, method: str, params: dict | None = None) -> dict:
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = urllib.parse.urlencode(params).encode() if params else None
    with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=15) as r:  # noqa: S310 (fixed https host)
        return json.loads(r.read())


def digits(price: float) -> int:
    return 2 if price >= 100 else 5


def format_signal(symbol: str, side: str, entry: float, stop: float, score: float | None, reasons: str,
                  when: pd.Timestamp) -> str:  # fmt: skip
    d = digits(entry)
    dirn = 1 if side == BUY else -1
    dist = abs(entry - stop)
    tps = "\n".join(f"💰 TP{i} {entry + dirn * k * dist:.{d}f}" for i, k in enumerate(TP_STEPS, 1))
    conf = f"{min(abs(score or 0), 1) * 100:.1f}%"
    head = f"{'🟢' if side == BUY else '🔴'} {icon(symbol)} {shown(symbol)} - {side}".replace("  ", " ")
    warn = "⚠️ Drops can jump past the SL\n" if is_synthetic(symbol) and side == BUY else ""
    return (
        f"{head}\n@{entry:.{d}f}\n\n{tps}\n💸 SL {stop:.{d}f}\n🔒 Move SL to entry at TP{MOVE_STOP_AT}\n{warn}🎯 Confidence: {conf}\n"
        f"📊 Reasons: {reasons}\n⏰ Time (Ghana GMT): {when.strftime('%H:%M:%S')}\n\n🤖 APEX Trading Bot"
    )


def format_update(s: dict, now: pd.Timestamp, price: float | None = None) -> str:
    """The 4-hourly word on a signal that is still running: one short reply under it."""
    d = digits(s["entry"])
    bits = []
    if price:
        change = (price - s["entry"]) / s["entry"] * 100 * s["dir"]  # + when it's going the signal's way
        bits.append(f"Price {price:,.{d}f} ({change:+.1f}%)")
    if s["hit"]:
        bits.append(f"TP{s['hit']} hit")
    moved = s["hit"] >= s.get("move_at", 1)
    bits.append("stop loss at entry" if moved else f"stop loss {s['stop']:,.{d}f}")
    return f"🔁 4-hour update: {shown(s['symbol'])} {s['side']} still running. " + ", ".join(bits)


class TelegramSignals:
    def __init__(self, fetch, engine, risk, path: Path, quote=None, interval: float = 60.0,
                 markets=None):  # fmt: skip
        self.fetch = fetch  # symbol -> (df, meta)
        self.engine = engine
        self.risk = risk
        self.path = path
        self.quote = quote
        self.markets = markets  # () -> the markets to post; without it, APEX_TELEGRAM_SYMBOLS
        self.interval = interval
        self.state = self._load()
        self._stop = threading.Event()
        self.active = None  # () -> bool: False while another laptop is the active one (apex.active)

    def _load(self) -> dict:
        doc = read_json(self.path, None)
        return doc if isinstance(doc, dict) else {"sent": {}, "chat": None}

    def reload(self) -> None:
        self.state = self._load()

    @property
    def token(self) -> str | None:
        return os.getenv("APEX_TELEGRAM_TOKEN") or None

    @property
    def min_confidence(self) -> float:
        return float(os.getenv("APEX_TELEGRAM_MIN_CONFIDENCE", "50"))

    @property
    def symbols(self) -> list[str]:
        if self is not None and self.markets:
            names = self.markets()
        else:
            names = os.getenv("APEX_TELEGRAM_SYMBOLS", "XAUUSD,BTCUSD").split(",")
        return [s.strip().upper() for s in names if s.strip() and not watch_only(s)]

    def _sync(self, symbols: list[str]) -> None:
        """Notes which markets were added or removed since the last look. An added one joins the signal it is
        showing (`join`), instead of staying quiet until the next one starts."""
        before = self.state.get("markets")
        if before is not None:  # None: the first look ever, when nothing was added by hand
            added = [s for s in symbols if s not in before]
            self.state["join"] = [s for s in [*self.state.get("join", []), *added] if s in symbols]
            for s in set(before) - set(symbols):
                self.state.get("pending", {}).pop(s, None)
        self.state["markets"] = symbols

    def _save(self) -> None:
        # The record sits in OneDrive, which can hold the file for longer than save_text waits. The message is
        # already out by then, and the record stays in memory: say so and save it next time, instead of the
        # caller logging the signal as failed.
        try:
            save_text(self.path, json.dumps(self.state))
        except OSError as e:
            log.warning(
                "telegram: record not saved this time (%s); it is kept and saved on the next change", e
            )

    def chat(self) -> str | None:
        if os.getenv("APEX_TELEGRAM_CHAT"):
            return os.getenv("APEX_TELEGRAM_CHAT")
        if not self.state.get("chat") and self.token:
            # No chat set: use the chat that last messaged the bot (send it /start once).
            try:
                for u in reversed(_api(self.token, "getUpdates").get("result", [])):
                    msg = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}
                    if msg.get("chat", {}).get("id"):
                        self.state["chat"] = str(msg["chat"]["id"])
                        self._save()
                        break
            except Exception:  # noqa: BLE001
                log.warning("telegram: couldn't read updates", exc_info=True)
        return self.state.get("chat")

    def send(self, text: str, reply_to: int | None = None) -> int | bool:
        """Sends `text` (as a reply under message `reply_to` when given). Returns the new message's id
        (truthy), or False when it could not be delivered."""
        chat = self.chat()
        if not (self.token and chat):
            return False
        params = {"chat_id": chat, "text": text}
        if reply_to:
            params.update(reply_to_message_id=reply_to, allow_sending_without_reply="true")
        for attempt in range(3):  # the connection to Telegram sometimes drops: try again
            try:
                r = _api(self.token, "sendMessage", params)
                if r.get("ok"):
                    mid = int((r.get("result") or {}).get("message_id") or 0)
                    if mid:
                        # Every post's number, so a wrong post can be deleted later without hunting for it.
                        posts = self.state.setdefault("posts", [])
                        posts.append(
                            {"id": mid, "at": pd.Timestamp.now(tz="UTC").isoformat(), "text": text[:80]}
                        )
                        del posts[:-300]
                    return mid or True
            except Exception:  # noqa: BLE001 - a failed message must not stop anything
                log.warning("telegram: send failed (try %d)", attempt + 1, exc_info=attempt == 2)
            self._stop.wait(3 * (attempt + 1))
        return False

    def _quote(self, symbol: str) -> dict | None:
        try:
            q = self.quote(symbol) if self.quote else None
        except Exception:  # noqa: BLE001
            return None
        return q if q and q.get("ask") and q.get("bid") else None

    def check(self, symbol: str, now: pd.Timestamp) -> str | None:
        """The message for a new BUY/SELL on the last closed candle, or None.

        A new signal's details (side, entry, stop) are left in self.last_info, for the follow-ups."""
        self.last_info = None
        df, _ = self.fetch(symbol)
        sigs, choice, _ = CHOOSER.analyse(df, self.engine, symbol)
        closed = sigs[sigs.index + pd.Timedelta(self.engine.timeframes[0]) <= now]
        if len(closed) < 2:
            return None
        row = closed.iloc[-1]
        sig = row["signal"]
        if sig not in (BUY, SELL):
            return None
        # One message per run of the same signal: the run is named by the candle it started on. A run that
        # starts weak is sent once it gets strong enough, not again after that.
        changed = closed["signal"].ne(closed["signal"].shift())
        when = changed[changed].index[-1].isoformat()
        if self.state["sent"].get(symbol) == when:
            return None
        if abs(float(row["score"]) if not pd.isna(row["score"]) else 0) * 100 < self.min_confidence:
            return None
        atr = row["atr"]
        if pd.isna(atr) or atr <= 0:
            return None
        price = float(df["close"].iloc[-1])
        q = self._quote(symbol)
        entry = (q["ask"] if sig == BUY else q["bid"]) if q else price
        dirn = 1 if sig == BUY else -1
        stop_dist = float(atr) * risk_for(self.risk, symbol).stop_atr_multiple
        stop = entry - dirn * stop_dist
        # Stale-signal check: the spread or the price may already have killed this signal.
        try:
            ref = float(resample(df, self.engine.timeframes[0])["close"].loc[closed.index[-1]])
        except (KeyError, ValueError, TypeError):
            ref = price
        stale = stale_reason(dirn, ref, stop_dist, q["bid"], q["ask"]) if q else None
        if stale:
            self.state["sent"][symbol] = when  # this run is skipped, not sent later
            self._remember_skip(symbol, sig, stale, now)
            return None
        regime = row.get("regime")
        reasons = f"{sig} signal · {NAMES[choice.variant]}" + (
            f" · {regime} market" if isinstance(regime, str) else ""
        )
        news = NEWS.blocked(symbol, now)
        if news:
            reasons += f" · ⚠️ {news['currency']} {news['title']} due soon"
        self.state["sent"][symbol] = when
        self.last_info = {"symbol": symbol, "side": sig, "dir": dirn, "entry": entry, "stop": stop,
                          "dist": stop_dist, "at": now.isoformat(), "strategy": NAMES[choice.variant],
                          "score": None if pd.isna(row["score"]) else round(float(row["score"]), 3),
                          "mood": regime if isinstance(regime, str) else None}  # fmt: skip
        return format_signal(
            symbol, sig, entry, stop, None if pd.isna(row["score"]) else float(row["score"]), reasons, now
        )

    def _remember_skip(self, symbol: str, side: str, why: str, now: pd.Timestamp) -> None:
        log.info("telegram: %s %s signal skipped, %s", symbol, side, why)
        skipped = self.state.setdefault("skipped", [])
        skipped.insert(0, {"symbol": symbol, "side": side, "why": why, "at": now.isoformat()})
        del skipped[30:]

    # ------------------------------------------------------------------ follow-ups under each signal

    def _track(self, info: dict | None, message_id: int | bool) -> None:
        """Start following a signal that was just sent. An older signal on the same market ends here."""
        if not info:
            return
        live = self.state.setdefault("live", [])
        for old in [s for s in live if s["symbol"] == info["symbol"]]:
            price = self._price_for(old)
            self._finish(old, price, "new signal", pd.Timestamp(info["at"]))
        live.append({**info, "msg": message_id if isinstance(message_id, int) and message_id > 1 else None,
                     "hit": 0, "move_at": MOVE_STOP_AT})  # fmt: skip

    def _running(self, symbol: str, info: dict | None) -> bool:
        live = self.state.get("live", [])
        return bool(info) and any(s["symbol"] == symbol and s["dir"] == info["dir"] for s in live)

    def _price_for(self, s: dict) -> float | None:
        q = self._quote(s["symbol"])
        if q:
            return q["bid"] if s["dir"] > 0 else q["ask"]  # where the trade would close now
        try:
            df, _ = self.fetch(s["symbol"])
            return float(df["close"].iloc[-1])
        except Exception:  # noqa: BLE001
            return None

    def _pips(self, s: dict, distance: float) -> float:
        return pips(s["symbol"], distance, s["entry"])

    @staticmethod
    def _unit(s: dict) -> str:
        return unit(s["symbol"], s["entry"])

    def _say(self, s: dict, text: str) -> None:
        d = digits(s["entry"])
        head = f"{shown(s['symbol'])} {s['side']} @{s['entry']:.{d}f}"
        self.send(f"{head}\n{text}\n\n🤖 APEX Trading Bot", reply_to=s.get("msg"))

    def _finish(self, s: dict, price: float | None, why: str, now: pd.Timestamp) -> None:
        """Close a followed signal. Its result is what someone following it really got: a fifth of the
        position closed at each take-profit reached, the rest out where the signal ended (the full stop
        before TP1, the entry after it, or the price when a new signal replaced it or it expired).
        Counting the highest take-profit reached as the whole result made a losing week look like a
        winning one."""
        if s not in self.state.get("live", []):
            return
        self.state["live"].remove(s)
        share = 1 / len(TP_STEPS)
        hit = s["hit"]
        banked_r = sum(share * k for k in TP_STEPS[:hit])  # in multiples of the stop distance
        left = 1 - share * hit
        dist = s["dist"] or 1e-12
        d = digits(s["entry"])
        jumped = why in ("stop loss", "breakeven") and price is not None and is_synthetic(s["symbol"])
        if why == "stop loss" and not jumped:
            rest_r = -1.0
        elif why in ("breakeven", "all targets") and not jumped:
            rest_r = 0.0
        else:
            rest_r = (price - s["entry"]) * s["dir"] / dist if price else 0.0
        r = banked_r + left * rest_r
        result = round(self._pips(s, abs(r) * dist), 1) * (1 if r >= 0 else -1)
        sign = "+" if result >= 0 else ""
        if why == "stop loss":
            text = f"❌ Stop loss hit: {result:g} {self._unit(s)}"
            if hit:
                text = f"❌ Stop loss hit after TP{hit}: {sign}{result:g} {self._unit(s)} with a fifth closed at each target"
        if why == "breakeven":
            text = (f"⚪ Back to entry after TP{hit}: closed at breakeven, {sign}{result:g} {self._unit(s)} banked "
                    f"(a fifth closed at each target)")  # fmt: skip
            if jumped and (s["entry"] - price) * s["dir"] > 0:
                text = (f"⚪ Dropped past the entry after TP{hit}, out at {price:.{d}f}: {sign}{result:g} {self._unit(s)} "
                        f"with a fifth closed at each target")  # fmt: skip
        elif why == "all targets":
            text = f"🏁 TP{len(TP_STEPS)} hit: all targets done, +{result:g} {self._unit(s)}"
        elif why != "stop loss":
            now_pips = self._pips(s, (price - s["entry"]) * s["dir"]) if price else 0.0
            label = {
                "new signal": "A new signal replaced it",
                "expired": "Stopped following after 3 trading days",
            }.get(why, why)
            at = f" at {price:.{d}f}" if price else ""
            text = f"🔁 {label}{at}: {'+' if now_pips >= 0 else ''}{now_pips:g} {self._unit(s)}"
            if hit:
                text += f"\n🎯 Best target reached: TP{hit}. Result with a fifth closed at each target: {sign}{result:g} {self._unit(s)}"
        self._say(s, text)
        results = self.state.setdefault("results", [])
        results.append({"symbol": s["symbol"], "side": s["side"], "sent": s["at"], "closed": now.isoformat(),
                        "pips": result, "r": round(r, 2), "unit": self._unit(s), "outcome": why, "tp": hit,
                        **{k: s[k] for k in ("entry", "stop", "strategy", "score", "mood") if k in s}})  # fmt: skip
        del results[:-500]

    def _walk(
        self, s: dict, high: float, low: float, now: pd.Timestamp, start: pd.Timestamp | None = None
    ) -> bool:
        """Move a followed signal through one candle that began at `start` (or one live price, without it).
        True when it closed."""
        d = s["dir"]
        worst, best = (low, high) if d > 0 else (high, low)
        move_at = s.get("move_at", 1)  # signals from before 2026-12-29 were told to move it at TP1
        moved = s["hit"] >= move_at
        stop = s["entry"] if moved else s["stop"]
        if (worst - stop) * d <= 0:  # the stop is checked first: the careful assumption
            fill = stop
            if d > 0 and is_synthetic(s["symbol"]):  # Crash 1000 jumps past the stop: where it landed counts
                fill = worst
                if start is not None:
                    t = {"symbol": s["symbol"], "time": pd.Timestamp(s["at"]).timestamp()}
                    fill = past_stop(t, stop, worst, int(start.timestamp()), int(now.timestamp()))
            self._finish(s, fill, "breakeven" if moved else "stop loss", now)
            return True
        reached = s["hit"]
        for i, k in enumerate(TP_STEPS, 1):
            if (best - (s["entry"] + d * k * s["dist"])) * d >= 0:
                reached = i
        if reached > s["hit"]:
            s["hit"] = reached
            if reached == len(TP_STEPS):
                self._finish(s, None, "all targets", now)
                return True
            text = (
                f"✅ TP{reached} hit: +{self._pips(s, TP_STEPS[reached - 1] * s['dist']):g} {self._unit(s)}"
            )
            if reached >= move_at and not moved:
                text += f"\n🔒 Move the stop loss to entry ({s['entry']:.{digits(s['entry'])}f})"
            elif reached < move_at:
                text += f"\n✋ Keep the stop loss at {s['stop']:.{digits(s['entry'])}f} until TP{move_at}"
            self._say(s, text)
        return False

    def follow(self, now: pd.Timestamp) -> None:
        """Every followed signal: take-profits reached, stop moved to entry, closed."""
        for s in list(self.state.get("live", [])):
            try:
                df, _ = self.fetch(s["symbol"])
                at = pd.Timestamp(s["at"])
                seen = pd.Timestamp(s.get("seen") or s["at"])
                step = pd.Timedelta(getattr(df.index, "freq", None) or (df.index[-1] - df.index[-2]))
                # Whole candles that started after the signal (and after the last look), then the live price.
                bars = df[(df.index >= at.ceil(step)) & (df.index + step <= now) & (df.index >= seen)]
                done = False
                for t, b in bars.iterrows():
                    if self._walk(s, float(b["high"]), float(b["low"]), t + step, t):
                        done = True
                        break
                    s["seen"] = (t + step).isoformat()
                if done:
                    continue
                if not market_open(s["symbol"], now):
                    continue  # shut: the last quote is old and its spread wide, so it decides nothing
                price = self._price_for(s)
                if price and self._walk(s, price, price, now):
                    continue
                if traded_time(df.index, at, now) >= LIFE:
                    self._finish(s, price, "expired", now)
            except Exception:  # noqa: BLE001 - one market failing must not stop the others
                log.warning("telegram follow-up for %s failed", s.get("symbol"), exc_info=True)

    # ------------------------------------------------------------------ weekly results

    def weekly(self, now: pd.Timestamp) -> str | None:
        """Friday from 21:00 GMT (markets closing), once a week: the week's results."""
        if now.weekday() != 4 or now.hour < 21:
            return None
        week = f"{now.isocalendar().year}-W{now.isocalendar().week}"
        if self.state.get("weekly") == week:
            return None
        self.state["weekly"] = week
        start = now - pd.Timedelta(days=7)
        done = [r for r in self.state.get("results", []) if pd.Timestamp(r["closed"]) > start]
        if not done:
            return None
        return format_weekly(done, len(self.state.get("live", [])), start, now)

    # ------------------------------------------------------------------ the loop

    def step(self, now: pd.Timestamp | None = None) -> None:
        if not self.token or (self.active and not self.active()):
            return
        now = now or pd.Timestamp.now(tz="UTC")
        symbols = self.symbols
        self._sync(symbols)
        self.follow(now)  # first, so a signal that has just ended doesn't hold back a new one
        for symbol in symbols:
            if not market_open(symbol, now) and not reopened(symbol, now, self.fetch):
                # Weekend: nothing to send for a shut market. Its signals start again once it opens.
                self.state.setdefault("pending", {}).pop(symbol, None)
                continue
            try:
                joining = symbol in self.state.get("join", [])
                first = symbol not in self.state["sent"] and not joining
                pending = self.state.setdefault("pending", {}).get(symbol)
                if pending and now - pd.Timestamp(pending["at"]) < pd.Timedelta(minutes=15):
                    # Not delivered last time: keep trying while the signal is still fresh.
                    sent = self.send(pending["text"])
                    if sent:
                        self.state["pending"].pop(symbol, None)
                        self._track(pending.get("info"), sent)
                elif pending:
                    self.state["pending"].pop(symbol, None)
                msg = self.check(symbol, now)
                info = getattr(self, "last_info", None)
                if (
                    msg and not first and self._running(symbol, info)
                ):  # one the same way is still running: it goes on to its targets, and no second one is posted
                    log.info("telegram: %s signal not posted, one the same way is running", symbol)
                elif (
                    msg and not first
                ):  # on the very first look, remember the current signal, don't send an old one
                    sent = self.send(msg)
                    if sent:
                        self._track(info, sent)
                    else:
                        self.state["pending"][symbol] = {"text": msg, "at": now.isoformat(), "info": info}
                elif first:
                    self.state["sent"].setdefault(symbol, "")
                if joining:
                    self.state["join"].remove(symbol)
                    self.state["sent"].setdefault(symbol, "")
                self._save()
            except Exception:  # noqa: BLE001 - one market failing must not stop the other
                log.warning("telegram signal for %s failed", symbol, exc_info=True)
        # A signal still running 4 hours after it was sent, or after its last update, gets a short reply.
        for s in self.state.get("live", []):
            last = pd.Timestamp(s.get("updated") or s["at"])
            if not s.get("updated") and self.state.get("slot"):  # older versions sent every 00/04/08... GMT
                last = max(last, pd.Timestamp(self.state["slot"]))
            if s["symbol"] in symbols and now - last >= UPDATE_EVERY and market_open(s["symbol"], now):
                s["updated"] = now.isoformat()
                self.send(format_update(s, now, self._price_for(s)), reply_to=s.get("msg"))
        report = self.weekly(now)
        if report and not self.send(report):
            self.state.pop("weekly", None)  # not delivered: the next round tries again
        self._save()

    def start(self) -> None:
        def run():
            while not self._stop.wait(self.interval):
                try:
                    self.step()
                except Exception:  # noqa: BLE001 - one bad round must not end the signals
                    log.exception("telegram round failed")

        threading.Thread(target=run, name="apex-telegram", daemon=True).start()


def traded_time(index: pd.DatetimeIndex, start: pd.Timestamp, end: pd.Timestamp) -> pd.Timedelta:
    """How long the market really traded between two moments: a weekend, a holiday or an early close has no
    candles, so it doesn't count."""
    step = pd.Series(index[-50:]).diff().min()
    return step * int(((index >= start) & (index < end)).sum())


def format_weekly(results: list[dict], running: int, start: pd.Timestamp, end: pd.Timestamp) -> str:
    wins = [r for r in results if r["pips"] > 0]
    losses = [r for r in results if r["pips"] < 0]
    even = len(results) - len(wins) - len(losses)

    def u(r: dict) -> str:
        return r.get("unit") or unit(r["symbol"])

    nets = {}
    for r in results:
        nets[u(r)] = nets.get(u(r), 0.0) + r["pips"]
    net = ", ".join(f"{'+' if v >= 0 else ''}{round(v, 1):g} {k}" for k, v in sorted(nets.items()))
    best = max(results, key=lambda r: r["pips"])
    worst = min(results, key=lambda r: r["pips"])
    span = f"{start.strftime('%b %d')} - {end.strftime('%b %d')}"
    lines = [
        f"📊 APEX weekly results ({span})",
        "",
        f"Signals closed: {len(results)}",
        f"✅ Wins: {len(wins)}   ❌ Losses: {len(losses)}" + (f"   ⚪ Breakeven: {even}" if even else ""),
        f"🎯 Win rate: {round(100 * len(wins) / len(results))}%",
        f"💰 Net: {net}",
        f"🏆 Best: {shown(best['symbol'])} {best['side']} {'+' if best['pips'] >= 0 else ''}{best['pips']:g} {u(best)}",
    ]
    if worst["pips"] < 0:
        lines.append(f"📉 Worst: {shown(worst['symbol'])} {worst['side']} {worst['pips']:g} {u(worst)}")
    if running:
        lines.append(f"⏳ Still running: {running}")
    lines += ["", "Results count a fifth of the trade closed at each take-profit, and the rest where the signal ended.",
              "", "🤖 APEX Trading Bot"]  # fmt: skip
    return "\n".join(lines)
