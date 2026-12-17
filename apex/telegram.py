"""Trade signals to Telegram.

Every minute, for each market in APEX_TELEGRAM_SYMBOLS (gold and Bitcoin by default), the latest
closed candle is checked. When the signal is BUY or SELL with a confidence of at least
APEX_TELEGRAM_MIN_CONFIDENCE percent (50 by default), one message goes to the Telegram chat: entry, five take-profits, stop loss, confidence, reasons and the time (Ghana time = GMT).

It runs whether or not the practice bot is switched on, and each signal is sent once when it
starts. Every 4 hours from 00:00 GMT, the signals still running are sent again as an update.

Setup (in .env):
  APEX_TELEGRAM_TOKEN=<the token BotFather gave you>
  APEX_TELEGRAM_CHAT=<chat id, or @channelname>   optional: without it, the chat that last wrote
                                                   to the bot (e.g. "/start") is used and remembered.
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

from apex.news import GUARD as NEWS
from apex.profiles import risk_for
from apex.signals import BUY, SELL
from apex.strategy import CHOOSER, NAMES

log = logging.getLogger("apex.telegram")
TP_STEPS = (0.5, 1.0, 1.5, 2.0, 2.5)  # take-profits in multiples of the stop distance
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
    head = f"{'🟢' if side == BUY else '🔴'} {icon(symbol)} {symbol} - {side}".replace("  ", " ")
    return (
        f"{head}\n@{entry:.{d}f}\n\n{tps}\n💸 SL {stop:.{d}f}\n🎯 Confidence: {conf}\n"
        f"📊 Reasons: {reasons}\n⏰ Time (Ghana GMT): {when.strftime('%H:%M:%S')}\n\n🤖 APEX Trading Bot"
    )


class TelegramSignals:
    def __init__(self, fetch, engine, risk, path: Path, quote=None, interval: float = 60.0):
        self.fetch = fetch  # symbol -> (df, meta)
        self.engine = engine
        self.risk = risk
        self.path = path
        self.quote = quote
        self.interval = interval
        self.state = self._load()
        self._stop = threading.Event()
        self.active = None  # () -> bool: False while another laptop is the active one (apex.active)

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {"sent": {}, "chat": None}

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
        return [
            s.strip().upper()
            for s in os.getenv("APEX_TELEGRAM_SYMBOLS", "XAUUSD,BTCUSD").split(",")
            if s.strip()
        ]

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state))
        tmp.replace(self.path)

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

    def send(self, text: str) -> bool:
        chat = self.chat()
        if not (self.token and chat):
            return False
        for attempt in range(3):  # the connection to Telegram sometimes drops: try again
            try:
                if _api(self.token, "sendMessage", {"chat_id": chat, "text": text}).get("ok"):
                    return True
            except Exception:  # noqa: BLE001 - a failed message must not stop anything
                log.warning("telegram: send failed (try %d)", attempt + 1, exc_info=attempt == 2)
            self._stop.wait(3 * (attempt + 1))
        return False

    def check(self, symbol: str, now: pd.Timestamp, update: bool = False) -> str | None:
        """The message for a new BUY/SELL on the last closed candle, or None. With `update`, the
        signal that is running now, even if it was sent before (the 4-hourly round-up)."""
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
        if not update and self.state["sent"].get(symbol) == when:
            return None
        if abs(float(row["score"]) if not pd.isna(row["score"]) else 0) * 100 < self.min_confidence:
            return None
        atr = row["atr"]
        if pd.isna(atr) or atr <= 0:
            return None
        price = float(df["close"].iloc[-1])
        q = None
        try:
            q = self.quote(symbol) if self.quote else None
        except Exception:  # noqa: BLE001
            q = None
        entry = (q["ask"] if sig == BUY else q["bid"]) if q and q.get("ask") else price
        dirn = 1 if sig == BUY else -1
        stop = entry - dirn * float(atr) * risk_for(self.risk, symbol).stop_atr_multiple
        regime = row.get("regime")
        reasons = f"{sig} signal · {NAMES[choice.variant]}" + (
            f" · {regime} market" if isinstance(regime, str) else ""
        )
        news = NEWS.blocked(symbol, now)
        if news:
            reasons += f" · ⚠️ {news['currency']} {news['title']} due soon"
        if update:
            reasons += f" · 🔁 4-hour update, running since {pd.Timestamp(when).strftime('%H:%M')} GMT"
        else:
            self.state["sent"][symbol] = when
        return format_signal(
            symbol, sig, entry, stop, None if pd.isna(row["score"]) else float(row["score"]), reasons, now
        )

    def step(self, now: pd.Timestamp | None = None) -> None:
        if not self.token or (self.active and not self.active()):
            return
        now = now or pd.Timestamp.now(tz="UTC")
        # Every 4 hours from 00:00 GMT (00, 04, 08, 12, 16, 20) the signals that are running are sent
        # again, so the group sees them even when they started long ago.
        slot = now.floor("4h").isoformat()
        round_up = self.state.get("slot") not in (None, slot)
        self.state["slot"] = slot
        for symbol in self.symbols:
            try:
                first = symbol not in self.state["sent"]
                pending = self.state.setdefault("pending", {}).get(symbol)
                if pending and now - pd.Timestamp(pending["at"]) < pd.Timedelta(minutes=15):
                    # Not delivered last time: keep trying while the signal is still fresh.
                    if self.send(pending["text"]):
                        self.state["pending"].pop(symbol, None)
                elif pending:
                    self.state["pending"].pop(symbol, None)
                msg = self.check(symbol, now)
                if (
                    msg and not first
                ):  # on the very first look, remember the current signal without sending an old one
                    if not self.send(msg):
                        self.state["pending"][symbol] = {"text": msg, "at": now.isoformat()}
                elif first:
                    self.state["sent"].setdefault(symbol, "")
                if round_up and not first and not msg:
                    update = self.check(symbol, now, update=True)
                    if update and not self.send(update):
                        self.state["pending"][symbol] = {"text": update, "at": now.isoformat()}
                self._save()
            except Exception:  # noqa: BLE001 - one market failing must not stop the other
                log.warning("telegram signal for %s failed", symbol, exc_info=True)

    def start(self) -> None:
        def run():
            while not self._stop.wait(self.interval):
                self.step()

        threading.Thread(target=run, name="apex-telegram", daemon=True).start()
