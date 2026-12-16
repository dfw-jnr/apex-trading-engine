"""Price-action setups, as extra candidates for the strategy chooser.

Each one fires on single 15-minute candles (a BUY or SELL on the candle the setup completes, HOLD
otherwise) and uses only candles that have already closed:

- Liquidity sweep: price pokes beyond a level where stops rest (yesterday's high or low, the Asian
  session's range, the last swing high or low) and closes back inside. The stops were taken and
  the move failed, so trade back the other way.
- London breakout: the first 15-minute close outside the Asian range (00:00-07:00 GMT) between
  07:00 and 10:00 GMT, in the direction of the 4-hour trend.
- Trend pullback: the 1-hour and 4-hour scores agree, price dips to the 20 EMA and closes back on
  the trend's side of it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from apex.data import resample
from apex.signals import BUY, HOLD, SELL

SWEEP, BREAKOUT, PULLBACK = "sweep", "breakout", "pullback"
NAMES = {SWEEP: "Liquidity sweep", BREAKOUT: "London breakout", PULLBACK: "Trend pullback"}
STRENGTH = 0.6  # the score shown for a setup's signal (setups are yes/no, not graded)


def _levels(bars: pd.DataFrame) -> pd.DataFrame:
    """Yesterday's high/low and today's Asian range, as known at each candle (NaN when not yet known)."""
    day = bars.index.normalize()
    daily = bars.groupby(day).agg(high=("high", "max"), low=("low", "min"))
    prev = daily.shift(1).reindex(day)
    hour = bars.index.hour
    asia = (
        bars[hour < 7].groupby(bars[hour < 7].index.normalize()).agg(high=("high", "max"), low=("low", "min"))
    )
    asia = asia.reindex(day)
    known = hour >= 7  # the Asian range is only complete at 07:00
    return pd.DataFrame({
        "pdh": prev["high"].to_numpy(), "pdl": prev["low"].to_numpy(),
        "ah": np.where(known, asia["high"].to_numpy(), np.nan), "al": np.where(known, asia["low"].to_numpy(), np.nan),
    }, index=bars.index)  # fmt: skip


def setup_signals(kind: str, df: pd.DataFrame, evaluated: pd.DataFrame, timeframes) -> pd.DataFrame:
    """A copy of SignalEngine.evaluate's output whose signal/score come from the setup `kind`."""
    bars = resample(df, timeframes[0]).reindex(evaluated.index)
    out = evaluated.copy()
    o, h, l, c = bars["open"], bars["high"], bars["low"], bars["close"]  # noqa: E741
    buy = pd.Series(False, index=bars.index)
    sell = pd.Series(False, index=bars.index)
    htf = [f"score_{tf}" for tf in list(timeframes)[1:] if f"score_{tf}" in evaluated]
    top = evaluated[htf[-1]].fillna(0) if htf else pd.Series(0.0, index=bars.index)

    if kind == SWEEP:
        lv = _levels(bars)
        swing_hi = h.shift(1).rolling(20).max()
        swing_lo = l.shift(1).rolling(20).min()
        for hi_col in (lv["pdh"], lv["ah"], swing_hi):
            sell |= (
                (h > hi_col) & (c < hi_col) & (c < o)
            )  # took the stops above, closed back below, red candle
        for lo_col in (lv["pdl"], lv["al"], swing_lo):
            buy |= (l < lo_col) & (c > lo_col) & (c > o)
    elif kind == BREAKOUT:
        lv = _levels(bars)
        hour = bars.index.hour
        window = (hour >= 7) & (hour < 10)
        up = window & (c > lv["ah"]) & (top > 0)
        down = window & (c < lv["al"]) & (top < 0)
        day = bars.index.normalize()
        # only the first break each day
        buy = up & (up.groupby(day).cumsum() == 1)
        sell = down & (down.groupby(day).cumsum() == 1)
    elif kind == PULLBACK:
        ema = c.ewm(span=20, adjust=False).mean()
        agree_up = (evaluated[htf] > 0).all(axis=1) if htf else top > 0
        agree_dn = (evaluated[htf] < 0).all(axis=1) if htf else top < 0
        buy = agree_up & (l <= ema) & (c > ema) & (c.shift(1) > ema.shift(1))
        sell = agree_dn & (h >= ema) & (c < ema) & (c.shift(1) < ema.shift(1))
    else:
        raise ValueError(kind)

    both = buy & sell
    buy, sell = buy & ~both, sell & ~both
    out["rules_score"] = evaluated["score"]
    out["signal"] = np.where(buy, BUY, np.where(sell, SELL, HOLD))
    out["score"] = np.where(buy, STRENGTH, np.where(sell, -STRENGTH, 0.0))
    return out
