"""Practice trials of @thesuitedtrader's two break-of-structure videos, on 15-minute candles (apex/structure.py).

VALID, "Valid BOS vs Invalid BOS": when price breaks a swing low after its top had swept an older high, sell the
pull-back into the supply under that top. Stop above the top, target the lowest price since the break, and out
after a day at the latest.

EXTERNAL, "External vs Internal liquidity": while the bigger trend points down, sell when price takes an internal
high near the external high and closes back under it. Stop above that spike, target the external low, and out
after three days at the latest. Buys mirror sells in both.

Boss chose practice only on 2026-12-31. The tests with the spread paid say to expect losses: about 0.14R a trade
on VALID and 0.04R on EXTERNAL over eight Exness markets, about what random trades lost.

Like apex/trial.py, these trades have their own part of the bot's file and never reach an account. They also run
on markets the bot itself doesn't trade.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from apex import structure, trial
from apex.practice import settle

MARKETS = ("XAUUSD", "NAS100", "US30", "SPX500", "EURUSD", "GBPUSD", "BTCUSD", "ETHUSD", "CRASH1000")
SWING, BIG = 3, 20  # candles each side of an internal and of an external swing
DAY = 96  # 15-minute candles; an order waits this long
MIN_TARGET_R = 0.5
LOOKBACK = 5000


def _sides(bars: pd.DataFrame):
    """(direction, open, high, low, close, ATR), with the prices of the buy side negated so that it reads as a sell."""
    o, h, lo, c = (bars[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    before = np.r_[c[0], c[:-1]]
    gap = np.maximum(h - lo, np.maximum(abs(h - before), abs(lo - before)))
    atr = pd.Series(gap).ewm(alpha=1 / 14, adjust=False).mean().to_numpy()
    return (-1, o, h, lo, c, atr), (1, -o, -lo, -h, -c, atr)


def valid_order(bars: pd.DataFrame) -> dict | None:
    """The order a valid break on the last of these closed candles leaves behind, or None."""
    last = len(bars) - 1
    for d, o, h, lo, c, atr in _sides(bars):
        for i, valid, peak, start in structure.breaks(o, h, lo, c, atr, SWING):
            entry = o[structure.supply(o, c, peak, start)]
            if i == last and valid and c[i] < entry:
                return {"dir": d, "entry": float(-d * entry), "stop": float(-d * (h[peak] + 0.1 * atr[i]))}
    return None


def external_signal(bars: pd.DataFrame) -> dict | None:
    """The sweep on the last of these closed candles, or None."""
    last = len(bars) - 1
    for d, _, h, lo, c, atr in _sides(bars):
        found = structure.sweeps(h, lo, c, atr, *structure.external(h, lo, c, BIG), SWING)
        if found and found[-1][0] == last:
            return {"dir": d, "stop": float(-d * found[-1][1]), "target": float(-d * found[-1][2])}
    return None


class StructureTrial:
    markets = MARKETS

    def __init__(self, name: str, hold: int):
        self.name, self.hold = name, hold

    def check_exits(self, book: dict, symbol: str, bars: pd.DataFrame, now: pd.Timestamp) -> list[str]:
        said = []
        for t in [t for t in book["open"] if t["symbol"] == symbol]:
            opened = pd.Timestamp(t["time"])
            after = np.flatnonzero(bars.index > opened)
            end = int(after[self.hold - 1]) if len(after) > self.hold else None
            hit = settle(
                {**t, "time": int(opened.timestamp())}, bars if end is None else bars.iloc[: end + 1]
            )
            if hit:
                price, reason, when = hit
                said.append(trial._close(book, t, price, reason, pd.Timestamp(when, unit="s", tz="UTC")))
            elif end is not None:
                price = float(bars["close"].iloc[end]) + (t["spread"] if t["dir"] < 0 else 0)
                said.append(trial._close(book, t, price, "time is up", bars.index[end + 1]))
        return said

    def check_entry(
        self,
        book: dict,
        symbol: str,
        bars: pd.DataFrame,
        trend: float,
        price: float,
        quote,
        now: pd.Timestamp,
    ) -> list[str]:
        """`bars`: closed candles only. `trend` is not part of these rules."""
        if symbol not in self.markets or len(bars) < 200:
            return []
        said = self._fill(book, symbol, bars, price, quote)
        if trial.new_candle(book, symbol, bars, now):
            said += self._look(book, symbol, bars.iloc[-LOOKBACK:], price, quote, now)
        return said

    def _fill(self, book, symbol, bars, price, quote) -> list[str]:
        return []

    def _look(self, book, symbol, bars, price, quote, now) -> list[str]:
        raise NotImplementedError

    def _enter(self, book, symbol, d, entry, stop, target, spread, when) -> list[str]:
        risk = (entry - stop) * d
        if any(t["symbol"] == symbol for t in book["open"]):
            return []  # one trade at a time on a market
        if risk < 3 * spread or risk <= 0 or (target - entry) * d < MIN_TARGET_R * risk:
            return []
        return [trial.enter(book, symbol, d, entry, stop, target, spread, when, self.name)]

    def summary(self, book: dict, prices: dict) -> dict:
        by: dict[str, list[float]] = {}
        for t in book["closed"]:
            by.setdefault(t["symbol"], []).append(t["r"])
        rows = [{"symbol": k, "trades": len(r), "total_r": round(sum(r), 1)} for k, r in by.items()]
        rows.sort(key=lambda x: -x["total_r"])
        return {**trial.summary(book, prices, self.name, self.markets), "by_market": rows}


class Valid(StructureTrial):
    def _look(self, book, symbol, bars, price, quote, now) -> list[str]:
        order = valid_order(bars)
        if order:
            at = bars.index[-1].isoformat()
            book["waiting"] = [*book.get("waiting", []), {**order, "symbol": symbol, "made": at, "seen": at}]
        return []

    def _fill(self, book, symbol, bars, price, quote) -> list[str]:
        """Orders are filled from closed candles, as in the test, so a trade can show up to 15 minutes late."""
        said, keep, spread = [], [], None
        for w in book.get("waiting", []):
            if w["symbol"] != symbol:
                keep.append(w)
                continue
            made = pd.Timestamp(w["made"])
            fresh = bars[bars.index > pd.Timestamp(w["seen"])]
            if len(fresh) and spread is None:
                _, spread = trial.prices(quote, price)
            d, done = w["dir"], False
            for when, bar in fresh.iterrows():
                since = bars[(bars.index >= made) & (bars.index < when)]
                if len(since) > DAY:
                    done = True
                    break
                # a sell fills at the bid, a buy at the ask
                touched = bar["high"] >= w["entry"] if d < 0 else bar["low"] + spread <= w["entry"]
                if not touched:
                    continue
                done = True
                opened = bar["open"] + (spread if d > 0 else 0)
                entry = float(max(w["entry"], opened) if d < 0 else min(w["entry"], opened))
                target = float(since["low"].min() if d < 0 else since["high"].max())
                new = self._enter(
                    book, symbol, d, entry, w["stop"], target, spread, when + pd.Timedelta("1s")
                )
                said += new
                beyond = bar["high"] + spread >= w["stop"] if d < 0 else bar["low"] <= w["stop"]
                if new and beyond:  # through the stop in the candle it was filled in
                    out = float(bar["low"]) if d > 0 and symbol.startswith("CRASH") else w["stop"]
                    said.append(trial._close(book, book["open"][-1], out, "stop loss", when))
                break
            if not done:
                keep.append({**w, "seen": bars.index[-1].isoformat()} if len(fresh) else w)
        if "waiting" in book:
            book["waiting"] = keep
        return said


class External(StructureTrial):
    def _look(self, book, symbol, bars, price, quote, now) -> list[str]:
        s = external_signal(bars)
        if s is None:
            return []
        bid, spread = trial.prices(quote, price)
        entry = bid + spread if s["dir"] > 0 else bid
        return self._enter(book, symbol, s["dir"], entry, s["stop"], s["target"], spread, now)


VALID = Valid("Valid break of structure", DAY)
EXTERNAL = External("External structure sweep", 3 * DAY)
