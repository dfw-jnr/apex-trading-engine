"""Practice trial of Boss's rule at yesterday's high and low, next to the bot and apart from it.

When a bullish 15-minute candle closes above yesterday's high, buy; when a bearish one closes below
yesterday's low, sell (apex.daily_levels). Only with the 4-hour trend and between 07:00 and 20:00 GMT, with
the stop 2 ATR beyond the level and a target of 3 times the risk. Boss chose practice only on 2026-12-27.

Tested on Exness gold, October 2022 to December 2026, spread paid: +84R over 196 trades, +42R of it on the
newest 30%, which wasn't used to pick the settings. Random gold trades with the same trend, hours and stops
made +34R on average, and the rule beat 97% of them. The same rule lost 20R on a gold token from September
2020 on, and it lost on every other market tested. So it has to prove itself on new prices first.

These trades are kept in their own part of the bot's file. They are never handed to the code that copies
trades, and don't touch the bot's balance, its loss protection or its own trades. Results are in R (1R is the
amount risked on one trade).
"""

from __future__ import annotations

import uuid

import numpy as np
import pandas as pd

from apex import daily_levels
from apex.practice import settle

NAME = "Yesterday's high/low"
MARKETS = ("XAUUSD",)
HOURS = (7, 20)
RULES = daily_levels.Rules(buffer_atr=2.0)
TARGET_R = 3.0
LOOKBACK = 1500  # candles: enough for the previous full day after a long weekend, and a settled ATR


def fresh() -> dict:
    return {"open": [], "closed": [], "last": {}}


def signal(bars: pd.DataFrame, trend: float) -> dict | None:
    """The rule's trade on the last of these closed candles, or None."""
    if not len(bars) or not HOURS[0] <= bars.index[-1].hour < HOURS[1]:
        return None
    part = bars.iloc[-LOOKBACK:]
    s = daily_levels.setups(part, RULES)
    s = s[(s["i"] == len(part) - 1) & (s["kind"] == daily_levels.CLOSE) & (s["dir"] == np.sign(trend))]
    return {"dir": int(s["dir"].iloc[0]), "stop": float(s["stop"].iloc[0])} if len(s) else None


def _close(book: dict, t: dict, price: float, reason: str, when: pd.Timestamp) -> str:
    r = (price - t["entry"]) * t["dir"] / abs(t["entry"] - t["stop"])
    book["open"] = [p for p in book["open"] if p["id"] != t["id"]]
    done = {**t, "exit": price, "exit_time": when.isoformat(), "r": round(r, 2), "reason": reason}
    book["closed"] = [*book["closed"], done][-500:]
    return f"Practice trial, {t['symbol']}: closed {t['side']} ({reason}), {r:+.1f}R."


def check_exits(book: dict, symbol: str, bars: pd.DataFrame, now: pd.Timestamp | None = None) -> list[str]:
    said = []
    for t in [t for t in book["open"] if t["symbol"] == symbol]:
        hit = settle({**t, "time": int(pd.Timestamp(t["time"]).timestamp())}, bars)
        if hit:
            price, reason, when = hit
            said.append(_close(book, t, price, reason, pd.Timestamp(when, unit="s", tz="UTC")))
    return said


def check_entry(
    book: dict, symbol: str, bars: pd.DataFrame, trend: float, price: float, quote, now: pd.Timestamp
) -> list[str]:
    """`bars`: closed candles only. `quote`: () -> {"bid", "ask"} or None, asked for only when there is a trade."""
    if symbol not in MARKETS or not new_candle(book, symbol, bars, now):
        return []
    s = signal(bars, trend)
    if s is None:
        return []
    bid, spread = prices(quote, price)
    said, d = [], s["dir"]
    for t in [t for t in book["open"] if t["symbol"] == symbol]:
        if t["dir"] == d:
            return said
        said.append(_close(book, t, bid + (t["spread"] if t["dir"] < 0 else 0), "opposite signal", now))
    entry = bid + spread if d > 0 else bid
    risk = (entry - s["stop"]) * d
    if risk <= 2 * spread or risk <= 0:
        return said
    said.append(enter(book, symbol, d, entry, s["stop"], entry + d * TARGET_R * risk, spread, now, NAME))
    return said


def new_candle(book: dict, symbol: str, bars: pd.DataFrame, now: pd.Timestamp) -> bool:
    """True once for each closed candle, unless it is an old one (APEX was off when it closed)."""
    if len(bars) < 2 or book["last"].get(symbol) == bars.index[-1].isoformat():
        return False
    book["last"][symbol] = bars.index[-1].isoformat()
    return now - bars.index[-1] <= 2 * (bars.index[-1] - bars.index[-2])


def prices(quote, price: float) -> tuple[float, float]:
    """(bid, spread) now; the candle's price without a spread when there is no quote."""
    q = quote()
    return (q["bid"], max(0.0, q["ask"] - q["bid"])) if q else (price, 0.0)


def enter(book: dict, symbol: str, d: int, entry: float, stop: float, target: float, spread: float,
          now: pd.Timestamp, name: str) -> str:  # fmt: skip
    t = {
        "id": uuid.uuid4().hex[:6], "symbol": symbol, "side": "BUY" if d > 0 else "SELL", "dir": d, "entry": entry,
        "stop": stop, "target": target, "spread": spread, "time": now.isoformat(), "strategy": name,
    }  # fmt: skip
    book["open"].append(t)
    return (f"Practice trial, {symbol}: {t['side']} @ {entry:,.5g}, stop {stop:,.5g}, "
            f"target {target:,.5g} ({name}). Not copied to any account.")  # fmt: skip


def summary(book: dict, prices: dict, name: str = NAME, markets: tuple[str, ...] = MARKETS) -> dict:
    """For the page."""
    rows = []
    for t in book["open"]:
        p = prices.get(t["symbol"]) or t["entry"]
        out = p + (t["spread"] if t["dir"] < 0 else 0)
        rows.append({**t, "r": round((out - t["entry"]) * t["dir"] / abs(t["entry"] - t["stop"]), 2)})
    r = [t["r"] for t in book["closed"]]
    return {"name": name, "markets": list(markets), "open": rows, "trades": len(r), "wins": sum(x > 0 for x in r),
            "total_r": round(sum(r), 1), "closed": book["closed"][-5:][::-1]}  # fmt: skip
