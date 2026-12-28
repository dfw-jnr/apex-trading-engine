"""TJR's strategy (tjrtrades on YouTube) as exact rules, for testing.

TJR trades by judgement and has not published an exact rulebook. These rules follow his videos "Path to
Profitability: TJR's Strategy Explained" and "Boot Camp Day 30: Execution"; where he gives no number, the
choice is marked "ours". All times are New York. For a sell (a buy is the mirror image):

1. Liquidity: yesterday's high, the Asia and London session highs, and 1-hour and 4-hour swing highs. A level
   counts until price first trades through it.
2. Sweep: price trades above one of them.
3. Confirmation, within an hour (ours): a candle closes below the last swing low (break of structure), or
   back down through a gap left on the way up (inverse fair value gap).
4. Continuation: price comes back up to the middle of the new move (equilibrium) or into a gap it left, and
   then a candle closes down again. No entry on the first touch.
5. Entry at the next open, from the 9:30 stock market open on. Stop above the high of the sweep.
6. Targets: the next lows below that still hold liquidity, a third of the trade at each, with the stop moved
   to the entry after the first. What is left is closed at 16:45 (ours).

Everything is known at the close of the candle it is dated to.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from apex import indicators as ind

SWING = 2  # candles on each side of a swing high or low
KEEP_DAYS = 5  # how long an untouched level stays on the chart


@dataclass
class Setup:
    i: int  # the signal candle; the trade opens on the next one
    dir: int
    entry_kind: str  # "confirmation" or "continuation"
    level: str
    how: str  # "structure" or "gap"
    sweep_stop: float
    near_stop: float  # beyond the pullback only
    targets: tuple[float, ...]
    smt: bool


def ny(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    return index.tz_convert("America/New_York")


def _session_levels(bars: pd.DataFrame) -> list[tuple[int, str, float, float]]:
    """(candle from which it is known, name, high, low) for each day and session."""
    t = ny(bars.index)
    minute = t.hour * 60 + t.minute
    day = (t + pd.Timedelta(hours=7)).tz_localize(None).normalize().asi8  # a day ends at 17:00
    h, lo = bars["high"].to_numpy(dtype=float), bars["low"].to_numpy(dtype=float)
    masks = {
        "day": np.ones(len(bars), bool),
        "Asia": np.asarray(minute >= 20 * 60),
        "London": np.asarray((minute >= 2 * 60) & (minute < 5 * 60)),
    }
    out = []
    for name, m in masks.items():
        i = np.flatnonzero(m)
        if not len(i):
            continue
        cut = np.flatnonzero(np.r_[True, day[i][1:] != day[i][:-1]])
        for a, z in zip(cut, np.r_[cut[1:], len(i)], strict=True):
            part = i[a:z]
            if part[-1] + 1 < len(bars) and len(part) >= 6:
                out.append((int(part[-1]) + 1, name, h[part].max(), lo[part].min()))
    return out


def _swing_levels(bars: pd.DataFrame, rule: str) -> list[tuple[int, str, float, float]]:
    big = bars.resample(rule).agg({"high": "max", "low": "min"}).dropna()
    h, lo = big["high"], big["low"]
    n = 2 * SWING + 1
    top = h.rolling(n).max().shift(-SWING) == h
    low = lo.rolling(n).min().shift(-SWING) == lo
    known = big.index + pd.Timedelta(rule) * (SWING + 1)
    at = bars.index.searchsorted(known)
    return [
        (int(at[k]), rule, h.iloc[k] if top.iloc[k] else np.nan, lo.iloc[k] if low.iloc[k] else np.nan)
        for k in np.flatnonzero((top | low).to_numpy())
        if at[k] < len(bars)
    ]


def _smt(own: np.ndarray, peer: np.ndarray, near: int, far: int) -> np.ndarray:
    """True where `own` made a new high in the last `near` candles and `peer` did not."""

    def new(x: np.ndarray) -> np.ndarray:
        s = pd.Series(x)
        return (s.rolling(near).max() > s.shift(near).rolling(far).max()).to_numpy()

    return new(own) & ~new(peer) & np.isfinite(peer)


def setups(bars: pd.DataFrame, peer: pd.DataFrame | None = None) -> list[Setup]:
    step = pd.Series(bars.index[:200]).diff().min()
    hour = int(pd.Timedelta("1h") / step)
    levels = sorted(_session_levels(bars) + _swing_levels(bars, "1h") + _swing_levels(bars, "4h"))
    o, h, lo, c = (bars[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    atr = ind.atr(bars).to_numpy()
    if peer is not None:
        p = peer.reindex(bars.index)
        ph, pl = p["high"].to_numpy(dtype=float), p["low"].to_numpy(dtype=float)
    else:
        ph = pl = np.full(len(bars), np.nan)
    out = []
    for d in (1, -1):  # prices are turned over for buys, so each pass only looks for sells
        if d < 0:
            up = [(i, n, a, b) for i, n, a, b in levels]
            found = _sells(o, h, lo, c, atr, up, _smt(h, ph, hour, 5 * hour), hour)
        else:
            up = [(i, n, -b, -a) for i, n, a, b in levels]
            found = _sells(-o, -lo, -h, -c, atr, up, _smt(-lo, -pl, hour, 5 * hour), hour)
        for s in found:
            s.dir = d
            if d > 0:
                s.sweep_stop, s.near_stop = -s.sweep_stop, -s.near_stop
                s.targets = tuple(-x for x in s.targets)
        out += found
    return sorted(out, key=lambda s: (s.i, s.dir))


def _sells(o, h, lo, c, atr, levels, smt, hour) -> list[Setup]:
    n = len(o)
    highs: list[tuple[float, str, int]] = []  # untouched levels above and below
    lows: list[tuple[float, str, int]] = []
    out: list[Setup] = []
    q, keep = 0, KEEP_DAYS * 24 * hour
    swing_low = np.nan
    top, top_at, name, diverged = np.nan, -1, "", False  # the running sweep
    gaps: list[tuple[int, float, float]] = []  # gaps left on the way up: (candle, bottom, top)
    turned, bottom, how, touched, pull = -1, np.nan, "", False, np.nan
    zone = np.nan
    for i in range(2, n):
        while q < len(levels) and levels[q][0] <= i:
            _, nm, hi, low = levels[q]
            q += 1
            if np.isfinite(hi):
                highs.append((hi, nm, i))
            if np.isfinite(low):
                lows.append((low, nm, i))
        k = i - SWING
        if k >= SWING and lo[k] == lo[k - SWING : i + 1].min():
            swing_low = lo[k]
        if lo[i] > h[i - 2]:
            gaps.append((i, h[i - 2], lo[i]))
        gaps = [g for g in gaps if i - g[0] <= hour]

        hit = [x for x in highs if h[i] > x[0]]
        if hit:
            highs = [x for x in highs if h[i] <= x[0]]
            if any(i - x[2] <= keep for x in hit):
                name = max(hit)[1]
                top, top_at, diverged = h[i], i, bool(smt[i])
                turned = -1
        lows = [x for x in lows if lo[i] >= x[0] and i - x[2] <= keep]
        if top_at < 0:
            continue
        if h[i] > top:  # still running up: the sweep goes on, any turn is off
            top, turned = h[i], -1
            if i - top_at <= hour:
                top_at = i
        if turned < 0:
            if i - top_at > hour:
                top_at = -1
                continue
            broke = np.isfinite(swing_low) and c[i] < swing_low <= c[i - 1]
            through = any(c[i] < g[1] and g[0] < i for g in gaps)
            if not (broke or through) or c[i] >= o[i]:
                continue
            turned, how, touched = i, "structure" if broke else "gap", False
            bottom, pull = lo[top_at : i + 1].min(), -np.inf
            out.append(_setup(i, "confirmation", name, how, top, top, atr[i], lows, diverged))
        else:
            if i - turned > hour:
                top_at = -1
                continue
            if not touched:
                bottom = min(bottom, lo[i])
                zone = (top + bottom) / 2
                for g in range(max(top_at, 2), i):  # a gap left on the way down, below the middle
                    if h[g] < lo[g - 2]:
                        zone = min(zone, h[g]) if h[g] > c[i - 1] else zone
            if h[i] >= zone:
                touched = True
            if touched:
                pull = max(pull, h[i])
                if c[i] < o[i] and c[i] < zone:
                    out.append(_setup(i, "continuation", name, how, top, pull, atr[i], lows, diverged))
                    top_at = -1
    return out


def _setup(i, kind, name, how, top, near, atr, lows, diverged) -> Setup:
    room = 0.1 * atr  # a little space beyond the high (ours)
    below = tuple(sorted((x[0] for x in lows), reverse=True))
    return Setup(i, -1, kind, name, how, top + room, near + room, below, diverged)


def result(bars, s: Setup, stop: float, targets, spread: float, last: int, breakeven: bool = True):
    """(candle it ended on, result in R with the spread paid). Equal parts at each target; when a candle
    touches the stop and a target, the stop counts."""
    o, h, lo, c = bars
    j, d = s.i + 1, s.dir
    e = o[j]
    risk = (e - stop) * d
    left, r = list(targets), 0.0
    size, part = 1.0, 1.0 / len(left)
    for k in range(j, last + 1):
        worst, best = (lo[k], h[k]) if d > 0 else (h[k], lo[k])
        if (worst - stop) * d <= 0:
            fill = min(stop * d, o[k] * d) * d if k > j else stop
            return k, r + size * (fill - e) * d / risk - spread / risk
        while left and (best - left[0]) * d >= 0:
            r += part * (left.pop(0) - e) * d / risk
            size -= part
            if not left:
                return k, r - spread / risk
            if breakeven:
                stop = e
    return last, r + size * (c[last] - e) * d / risk - spread / risk
