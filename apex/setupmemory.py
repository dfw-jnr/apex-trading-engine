"""Remember this setup: save the look of the market at one candle, and hear when it comes back.

A setup is the market's fingerprint at that candle: the indicators' votes, the timeframes' scores, the
regime and the recent moves in ATRs (the same features the learning model sees). Every few minutes the
newest candle of that market is compared with each saved fingerprint; a close match sends one alert.
Similar is not the same: an alert is a reason to look, not a signal to trade.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from apex.ml import feature_frame

MATCH_PCT = 85.0  # how alike the newest candle must be to send an alert


def fingerprint(df: pd.DataFrame, engine, at: pd.Timestamp | None = None) -> tuple[pd.Timestamp, dict, dict]:
    """(the candle used, its features, each feature's typical size) at `at` (the newest candle without it)."""
    evaluated = engine.evaluate(df)
    frame = feature_frame(df, evaluated, engine.timeframes[0]).replace([np.inf, -np.inf], np.nan)
    frame = frame.drop(
        columns=[c for c in ("hour_sin", "hour_cos") if c in frame]
    )  # the clock isn't the setup
    frame = frame.dropna(how="all")
    if frame.empty:
        raise ValueError("not enough candles to read the market")
    if at is not None:
        frame_at = frame.loc[: pd.Timestamp(at)]
        if frame_at.empty:
            raise ValueError("that candle is older than the prices APEX has")
        row = frame_at.iloc[-1]
    else:
        row = frame.iloc[-1]
    scale = frame.tail(2000).std().replace(0, np.nan)
    feats = {k: float(v) for k, v in row.items() if pd.notna(v)}
    return row.name, feats, {k: float(v) for k, v in scale.items() if pd.notna(v)}


def likeness(a: dict, b: dict, scale: dict) -> float:
    """How alike two fingerprints are, 0-100. Each feature's gap is measured in its own typical size."""
    keys = [k for k in a if k in b and k in scale and scale[k] > 0]
    if len(keys) < 5:
        return 0.0
    gaps = np.array([abs(a[k] - b[k]) / scale[k] for k in keys])
    # Direction matters most: a setup read the other way round (scores flipped) is not the same setup.
    sa = np.sign([a[k] for k in keys if k.startswith("score")])
    sb = np.sign([b[k] for k in keys if k.startswith("score")])
    if len(sa) and (sa != sb).mean() > 0.5:
        return 0.0
    return round(float(max(0.0, 100.0 * (1 - np.clip(gaps, 0, 3).mean() / 1.5))), 1)
