"""Yesterday's high and low, traded the way Boss described it (2026-12-27).

The levels are the previous day's high and low. When price breaks one of them:

- Failed break: price goes above yesterday's high but a 15-minute candle closes back below it. The break
  failed, so sell, with the stop beyond the highest price of the break and yesterday's low as the target.
- Break and retest: a bullish 15-minute candle closes above yesterday's high. Wait for price to come back to
  the level and hold it (a candle that touches it and closes above it), then buy, with the stop under that
  candle and a target of a few times the risk.
- Close beyond: the same bullish close above yesterday's high, bought straight away without a retest. The
  stop goes under the level or that candle's low, whichever is lower.
- Both ways on the close: at either level, buy a bullish candle that crosses it and closes above, sell a
  bearish one that crosses it and closes below. An opposite signal closes the open trade (`both_ways`).

Below yesterday's low everything is the other way round. A signal is known at the close of its candle
and is traded at the next open.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from apex import indicators as ind

FAILED, RETEST, CLOSE = "failed break", "break and retest", "close beyond"
BOTH = "both ways on the close"


@dataclass(frozen=True)
class Rules:
    day: str = "ny"  # "ny": a day ends at 17:00 New York; "utc": at midnight GMT
    buffer_atr: float = 0.25  # room between the stop and the high (low) it protects
    touch_atr: float = 0.10  # how close to the level counts as a retest
    away_atr: float = 0.5  # how far price must first get beyond the level for a return to be a retest
    retest_target_r: float = 2.0
    close_target_r: float = 2.0
    failed_target: float = 1.0  # share of the way to the other side of yesterday's range
    min_reward_r: float = 1.0  # skip a failed break whose target is nearer than this
    per_side: int = 1  # trades of each kind, per level, per day


def day_of(index: pd.DatetimeIndex, day: str) -> pd.DatetimeIndex:
    if day == "utc":
        return index.tz_convert("UTC").tz_localize(None).normalize()
    return (index.tz_convert("America/New_York") + pd.Timedelta(hours=7)).tz_localize(None).normalize()


def setups(bars: pd.DataFrame, rules: Rules | None = None) -> pd.DataFrame:
    """Every signal: position `i` in `bars`, `dir`, `kind`, `stop`, `target` (NaN: `reward` times the risk)
    and `age`, the candles since the break."""
    r = rules or Rules()
    h, lo, o, c = (bars[k].to_numpy(dtype=float) for k in ("high", "low", "open", "close"))
    atr = ind.atr(bars).to_numpy()
    days = day_of(bars.index, r.day).asi8
    starts = np.flatnonzero(np.r_[True, days[1:] != days[:-1]])
    ends = np.r_[starts[1:], len(bars)]
    rows = []
    usual = np.median(ends - starts) if len(starts) else 0
    prev = None
    for a, b in zip(starts, ends, strict=True):
        if prev is not None:
            for d in (1, -1):
                hi, low, op, cl = (h, lo, o, c) if d > 0 else (-lo, -h, -o, -c)
                level, other = (prev[0], prev[1]) if d > 0 else (-prev[1], -prev[0])
                rows += _one_side(hi, low, op, cl, atr, a, b, level, other, d, r)
        # A stub of a day (a Sunday open, a holiday) has no real range: keep the last full day's levels.
        if b - a >= 0.5 * usual or prev is None:
            prev = (h[a:b].max(), lo[a:b].min())
    out = pd.DataFrame(rows, columns=["i", "dir", "kind", "stop", "target", "reward", "age"])
    return out.sort_values(["i", "dir"], ignore_index=True)


def _one_side(hi, low, op, cl, atr, a, b, level, other, d, r: Rules) -> list[tuple]:
    """One level for one day, in prices where the break is upwards."""
    rows = []
    broken = accepted = False
    top = far = -np.inf
    fails = retests = closes = since = 0
    for i in range(a, b):
        if not atr[i] > 0:
            continue
        if hi[i] > level:
            since = since if broken else i
            broken = True
            top = max(top, hi[i])
        if not broken:
            continue
        if cl[i] < level:  # back inside: the break failed
            stop = top + r.buffer_atr * atr[i]
            target = cl[i] - r.failed_target * (cl[i] - other)
            if fails < r.per_side and cl[i] - target >= r.min_reward_r * (stop - cl[i]):
                rows.append((i, -d, FAILED, d * stop, d * target, np.nan, i - since))
                fails += 1
            broken = accepted = False
            top = far = -np.inf
        elif not accepted:
            accepted = cl[i] > level and cl[i] > op[i]
            far = hi[i]
            if accepted and closes < r.per_side:
                stop = min(low[i], level) - r.buffer_atr * atr[i]
                rows.append((i, d, CLOSE, d * stop, np.nan, r.close_target_r, i - since))
                closes += 1
        else:
            if (
                low[i] <= level + r.touch_atr * atr[i]
                and cl[i] > level
                and far >= level + r.away_atr * atr[i]
                and retests < r.per_side
            ):
                stop = low[i] - r.buffer_atr * atr[i]
                rows.append((i, d, RETEST, d * stop, np.nan, r.retest_target_r, i - since))
                retests += 1
                far = -np.inf
            far = max(far, hi[i])
    return rows


def levels(bars: pd.DataFrame, day: str = "ny") -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The previous full day's high and low at each candle, and a number for each candle's own day."""
    days = day_of(bars.index, day).asi8
    starts = np.flatnonzero(np.r_[True, days[1:] != days[:-1]])
    size = np.diff(np.r_[starts, len(bars)])
    hi = np.maximum.reduceat(bars["high"].to_numpy(dtype=float), starts)
    lo = np.minimum.reduceat(bars["low"].to_numpy(dtype=float), starts)
    full = size >= 0.5 * np.median(size)
    full[0] = True
    known = (
        pd.DataFrame({"hi": np.where(full, hi, np.nan), "lo": np.where(full, lo, np.nan)}).ffill().shift(1)
    )
    return (
        np.repeat(known["hi"].to_numpy(), size),
        np.repeat(known["lo"].to_numpy(), size),
        np.repeat(np.arange(len(starts)), size),
    )


def both_ways(
    bars: pd.DataFrame, buffer_atr: float = 0.25, once: bool = True, day: str = "ny"
) -> pd.DataFrame:
    """Boss's candle-close rule: `i`, `dir`, `stop` and `other`, the far side of yesterday's range for a trade
    back into it (NaN for a trade out of it). `once`: one trade per level and direction each day."""
    h, lo, o, c = (bars[k].to_numpy(dtype=float) for k in ("high", "low", "open", "close"))
    atr = ind.atr(bars).to_numpy()
    top, bottom, own = levels(bars, day)
    before = np.r_[np.nan, c[:-1]]
    parts = []
    for name, level, far in (("high", top, bottom), ("low", bottom, top)):
        for d in (1, -1):
            if d > 0:
                hit = (c > o) & (c > level) & ((lo <= level) | (before <= level))
                stop = np.minimum(lo, level) - buffer_atr * atr
            else:
                hit = (c < o) & (c < level) & ((h >= level) | (before >= level))
                stop = np.maximum(h, level) + buffer_atr * atr
            i = np.flatnonzero(hit & (atr > 0))
            if once:
                i = i[np.unique(own[i], return_index=True)[1]]
            back = (name == "high") == (d < 0)
            parts.append(
                pd.DataFrame({"i": i, "dir": d, "stop": stop[i], "other": far[i] if back else np.nan})
            )
    out = pd.concat(parts).sort_values(["i", "dir"], kind="stable")
    return out.drop_duplicates("i", ignore_index=True)


def results(bars: pd.DataFrame, trades: pd.DataFrame, spread: float, hold: int = 192) -> pd.DataFrame:
    """Each signal traded at the next open, one at a time, out at the stop, the target or after `hold`
    candles. `r` is the result as a multiple of the risk, spread paid. Both touched in a candle: the stop."""
    o, h, lo, c = (bars[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    n, free, rows = len(bars), -1, []
    for t in trades.itertuples():
        j = t.i + 1
        if j >= n or t.i < free:
            continue
        e, d = o[j], t.dir
        risk = (e - t.stop) * d
        target = t.target if np.isfinite(t.target) else e + d * t.reward * risk
        if risk <= 2 * spread or (target - e) * d <= 0:
            continue
        z = min(j + hold, n)
        out = np.flatnonzero((lo[j:z] <= t.stop) if d > 0 else (h[j:z] >= t.stop))
        hit = np.flatnonzero((h[j:z] >= target) if d > 0 else (lo[j:z] <= target))
        s, g = (x[0] if len(x) else z for x in (out, hit))
        if s <= g and s < z:
            k, r = j + s, -1.0
        elif g < z:
            k, r = j + g, (target - e) * d / risk
        else:
            k, r = z - 1, (c[z - 1] - e) * d / risk
        rows.append((t.i, k, d, t.kind, r - spread / risk))
        free = k
    return pd.DataFrame(rows, columns=["i", "out", "dir", "kind", "r"])
