"""Market mood: is the market trending, going sideways, or unusually volatile?

Trend-following signals make money in trends and bleed in sideways chop, and stops get skipped
when volatility spikes. Labelling each bar lets the engine sit out the bars where its signals
historically do badly. Everything here uses past bars only.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from apex import indicators as ind

TRENDING, RANGING, VOLATILE = "trending", "ranging", "volatile"


def features(df: pd.DataFrame) -> pd.DataFrame:
    """Per-bar regime measurements (all backward-looking)."""
    a = ind.adx(df)
    atr = ind.atr(df)
    close = df["close"]
    # Efficiency ratio: net move over the path travelled. 1 = straight line, 0 = pure noise.
    n = 20
    path = close.diff().abs().rolling(n).sum()
    er = (close - close.shift(n)).abs() / path.replace(0, np.nan)
    # Where today's volatility sits among the last ~2 weeks of 15m bars (0..1).
    atr_rank = atr.rolling(1000, min_periods=200).rank(pct=True)
    return pd.DataFrame(
        {"adx": a["adx"], "efficiency": er, "atr_rank": atr_rank, "atr_pct": atr / close}, index=df.index
    )


def classify(
    df: pd.DataFrame, adx_trend: float = 25.0, er_trend: float = 0.3, vol_cut: float = 0.95
) -> pd.Series:
    f = features(df)
    trending = (f["adx"] >= adx_trend) | (f["efficiency"] >= er_trend)
    volatile = f["atr_rank"] >= vol_cut
    out = np.where(volatile, VOLATILE, np.where(trending, TRENDING, RANGING))
    return pd.Series(out, index=df.index, name="regime")


def describe(regime: str) -> str:
    return {
        TRENDING: "Trending: trend signals usually work best here.",
        RANGING: "Sideways: price is chopping around, trend signals often fail. The filter sits these out.",
        VOLATILE: "Very volatile: moves are unusually large and stops can be skipped. The filter sits these out.",
    }.get(regime, "")
