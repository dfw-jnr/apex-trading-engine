"""Practice trial of the "Asia strategy" from a reel, on 15-minute candles (rules: apex/asia_gap.py).

Between 20:00 and midnight New York, price comes back into a 15-minute gap and a strong candle leaves it
again: trade that way, with the stop beyond the gap's high or low, aiming for the nearest 4-hour gap price has
not been back to. One trade a night, closed at 16:45 New York the next day at the latest. Boss chose practice
only on 2026-12-29, for gold and Bitcoin.

Tested with the spread paid: Exness gold, October 2022 to December 2026, +38R over 68 trades, but a gold token
since September 2020 lost 24R over 91. Bitcoin on Binance since September 2020 made +54R over 115. On the
reel's own 5-minute candles six Exness markets lost 11R together. So it is unproven.

APEX sees the last 5,000 candles (about two months), so a 4-hour gap older than that is no target here. Replayed
that way, the gold token lost 19R over 78 trades and Bitcoin made 39R over 90.

Like apex/trial.py, these trades have their own part of the bot's file and never reach an account.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from apex import asia_gap, trial
from apex.practice import settle

NAME = "Asia session, 15-minute"
MARKETS = ("XAUUSD", "BTCUSD")
MIN_TARGET_R = 0.5  # a target closer than half the risk isn't worth the trade


def _night(when: pd.Timestamp) -> pd.Timestamp:
    """The trading day `when` belongs to; a day runs from 17:00 to 17:00 New York."""
    return (when.tz_convert("America/New_York").tz_localize(None) + pd.Timedelta(hours=7)).normalize()


def last_exit(entered: pd.Timestamp) -> pd.Timestamp:
    return (_night(entered) + pd.Timedelta(hours=16, minutes=45)).tz_localize("America/New_York")


def signal(bars: pd.DataFrame) -> dict | None:
    """The rule's trade on the last of these closed candles, or None."""
    if len(bars) < 200:
        return None
    t = asia_gap.ny(bars.index[-1:])[0]
    if t.hour * 60 + t.minute < asia_gap.START:
        return None
    s = [s for s in asia_gap.setups(bars) if s.i == len(bars) - 1 and s.eq_ok and np.isfinite(s.gap4)]
    return {"dir": s[0].dir, "stop": float(s[0].stop), "target": float(s[0].gap4)} if s else None


def check_exits(book: dict, symbol: str, bars: pd.DataFrame, now: pd.Timestamp) -> list[str]:
    said = []
    for t in [t for t in book["open"] if t["symbol"] == symbol]:
        end = last_exit(pd.Timestamp(t["time"]))
        part = bars[bars.index < end]
        hit = settle({**t, "time": int(pd.Timestamp(t["time"]).timestamp())}, part)
        if hit:
            price, reason, when = hit
            said.append(trial._close(book, t, price, reason, pd.Timestamp(when, unit="s", tz="UTC")))
        elif now >= end and len(part):
            price = float(part["close"].iloc[-1]) + (t["spread"] if t["dir"] < 0 else 0)
            said.append(trial._close(book, t, price, "end of the day", end.tz_convert("UTC")))
    return said


def check_entry(
    book: dict, symbol: str, bars: pd.DataFrame, trend: float, price: float, quote, now: pd.Timestamp
) -> list[str]:
    """`bars`: closed candles only. `trend` is not part of this rule."""
    if symbol not in MARKETS or not trial.new_candle(book, symbol, bars, now):
        return []
    mine = [t for t in book["open"] + book["closed"] if t["symbol"] == symbol]
    if any(_night(pd.Timestamp(t["time"])) == _night(now) for t in mine):
        return []
    s = signal(bars)
    if s is None:
        return []
    bid, spread = trial.prices(quote, price)
    d = s["dir"]
    entry = bid + spread if d > 0 else bid
    risk = (entry - s["stop"]) * d
    if risk <= 3 * spread or risk <= 0 or (s["target"] - entry) * d < MIN_TARGET_R * risk:
        return []
    return [trial.enter(book, symbol, d, entry, s["stop"], s["target"], spread, now, NAME)]


def summary(book: dict, prices: dict) -> dict:
    return trial.summary(book, prices, NAME, MARKETS)
