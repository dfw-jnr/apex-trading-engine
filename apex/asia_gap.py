"""The "Asia strategy" from a trading reel, as exact rules, for testing.

The rules come from the reel's captions and chart. Where it gives no number the choice is marked "ours".
All times are New York. For a sell (a buy is the mirror image):

1. At 20:00, mark the 15-minute fair value gaps left on the way down that price has not been back to.
2. During the session (20:00 to midnight, or on through London to 05:00) price comes up into one of them.
3. Entry: a 5-minute displacement candle, one that closes back below the gap with a body of at least one
   average candle range (ours). The trade opens on the next candle.
4. Stop just above the high made in the gap.
5. Target: the nearest 4-hour gap below that price has not been back to. Also measured: the nearest 4-hour
   or 1-hour gap, and yesterday's low.
6. "Hidden rule": sells are better above the middle of yesterday's range (EQ), or very close to it: within a
   tenth of the range (ours).

A gap dies when price closes through it, or after five days (ours). Everything is known at the close of the
candle it is dated to.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from apex import indicators as ind

START = 20 * 60
KEEP_DAYS = 5
NEAR_EQ = 0.1


@dataclass
class Setup:
    i: int  # the displacement candle; the trade opens on the next one
    dir: int
    stop: float
    gap4: float  # targets: nan where there is none
    gap1: float  # the nearest 4-hour or 1-hour gap
    day: float  # yesterday's low for a sell, high for a buy
    eq_ok: bool


def ny(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    return index.tz_convert("America/New_York")


def big_candles(bars: pd.DataFrame, minutes: int) -> pd.DataFrame:
    """Candles that start at 18:00 New York, like the futures chart. `known` is the first position in `bars`
    after the candle has closed."""
    t = ny(bars.index).tz_localize(None) + pd.Timedelta(hours=6)
    key = t.floor(f"{minutes}min").asi8
    at = np.arange(len(bars))
    g = pd.DataFrame({"high": bars["high"].to_numpy(), "low": bars["low"].to_numpy(), "at": at}).groupby(key)
    out = g.agg(high=("high", "max"), low=("low", "min"), known=("at", "max"))
    out["known"] += 1
    return out


def gaps(bars: pd.DataFrame, minutes: int) -> list[tuple[int, int, float, float]]:
    """(known from, +1 left on the way up or -1 on the way down, bottom, top)."""
    b = big_candles(bars, minutes)
    h, lo, known = b["high"].to_numpy(float), b["low"].to_numpy(float), b["known"].to_numpy()
    out = []
    for k in range(2, len(b)):
        if lo[k] > h[k - 2]:
            out.append((int(known[k]), 1, h[k - 2], lo[k]))
        elif h[k] < lo[k - 2]:
            out.append((int(known[k]), -1, h[k], lo[k - 2]))
    return sorted(out)


def yesterday(bars: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    b = big_candles(bars, 24 * 60)
    size = np.diff(np.r_[0, b["known"].to_numpy()])
    b = b[size * (bars.index[1] - bars.index[0]).total_seconds() >= 6 * 3600]  # not a stub of a day
    s = b.set_index("known")[["high", "low"]].reindex(range(len(bars))).ffill()
    return s["high"].to_numpy(), s["low"].to_numpy()


def setups(bars: pd.DataFrame, end: int = 24 * 60, body: float = 1.0) -> list[Setup]:
    t = ny(bars.index)
    minute = np.asarray(t.hour * 60 + t.minute)
    late = np.where(minute < START, minute + 24 * 60, minute)
    inside = late < end
    o, h, lo, c = (bars[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    atr = ind.atr(bars).to_numpy()
    top, bottom = yesterday(bars)
    small, one, four = (gaps(bars, m) for m in (15, 60, 240))
    keep = int(pd.Timedelta(days=KEEP_DAYS) / (bars.index[1:200] - bars.index[:199]).min())

    def turn(g):
        return [(k, -d, -z, -a) for k, d, a, z in g]

    out = _sells(o, h, lo, c, atr, inside, small, one, four, top, bottom, body, keep)
    up = _sells(-o, -lo, -h, -c, atr, inside, turn(small), turn(one), turn(four), -bottom, -top, body, keep)
    for s in up:
        s.dir, s.stop, s.gap4, s.gap1, s.day = 1, -s.stop, -s.gap4, -s.gap1, -s.day
    return sorted(out + up, key=lambda s: (s.i, s.dir))


def _sells(o, h, lo, c, atr, inside, small, one, four, top, bottom, body, keep) -> list[Setup]:
    above = [g for g in small if g[1] < 0]
    below = sorted([(k, z, 4) for k, d, _, z in four if d > 0] + [(k, z, 1) for k, d, _, z in one if d > 0])
    fresh: list[tuple[int, float, float]] = []  # untouched gaps above: (known from, near edge, far edge)
    marked: list[tuple[int, float, float]] = []  # the ones on the chart at the start of this session
    live: list[list[float]] = []  # price is in it: near edge, far edge, high so far
    goals: list[tuple[int, float, int]] = []
    out, a, b = [], 0, 0
    for i in range(1, len(o)):
        if not inside[i]:
            marked, live = [], []
        while a < len(above) and above[a][0] <= i:
            fresh.append((above[a][0], above[a][2], above[a][3]))
            a += 1
        while b < len(below) and below[b][0] <= i:
            goals.append(below[b])
            b += 1
        if inside[i] and not inside[i - 1]:
            marked = [g for g in fresh if i - g[0] <= keep]
        hit = [g for g in marked if h[i] >= g[1]]
        if hit:
            live += [[g[1], g[2], h[i]] for g in hit]
            marked = [g for g in marked if h[i] < g[1]]
        fresh = [g for g in fresh if h[i] < g[1] and i - g[0] <= keep]
        goals = [g for g in goals if lo[i] > g[1]]
        for g in live:
            g[2] = max(g[2], h[i])
        live = [g for g in live if c[i] <= g[1]]
        if not live or not o[i] - c[i] >= body * atr[i - 1]:
            continue
        done = [g for g in live if c[i] < g[0]]
        if done:
            live = [g for g in live if c[i] >= g[0]]
            size = top[i] - bottom[i]
            out.append(
                Setup(
                    i,
                    -1,
                    max(g[2] for g in done) + 0.1 * atr[i],
                    max((g[1] for g in goals if g[2] == 4), default=np.nan),
                    max((g[1] for g in goals), default=np.nan),
                    bottom[i],
                    bool(c[i] >= (top[i] + bottom[i]) / 2 - NEAR_EQ * size),
                )
            )
    return out
