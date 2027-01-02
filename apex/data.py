"""Loading, validating, resampling and generating OHLCV price data."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

OHLCV = ["open", "high", "low", "close", "volume"]


def validate_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    """Return a clean, time-indexed OHLCV frame or raise ValueError."""
    missing = [col for col in OHLCV if col not in df.columns]
    if missing:
        raise ValueError(f"missing columns: {', '.join(missing)}")
    if not isinstance(df.index, pd.DatetimeIndex):
        raise ValueError("index must be a DatetimeIndex")
    out = df[OHLCV].astype(float).sort_index()
    out = out[~out.index.duplicated(keep="last")].dropna()
    if (out["high"] < out["low"]).any():
        raise ValueError("found candles where high < low")
    return out


def load_csv(path: str | Path) -> pd.DataFrame:
    """Load a CSV with a `time` column plus open, high, low, close, volume."""
    df = pd.read_csv(path)
    df.columns = [c.strip().lower() for c in df.columns]
    if "time" not in df.columns:
        raise ValueError("CSV needs a 'time' column")
    df["time"] = pd.to_datetime(df["time"], utc=True)
    return validate_ohlcv(df.set_index("time"))


def from_records(records: list[dict]) -> pd.DataFrame:
    """Build a frame from JSON candles such as {"time": ..., "open": ..., ...}."""
    if not records:
        raise ValueError("no candles supplied")
    df = pd.DataFrame.from_records(records)
    df.columns = [c.strip().lower() for c in df.columns]
    if "time" not in df.columns:
        raise ValueError("each candle needs a 'time' field")
    if pd.api.types.is_numeric_dtype(
        df["time"]
    ):  # seconds, as APEX's own candles have them (or milliseconds)
        unit = "ms" if df["time"].max() > 1e11 else "s"
        df["time"] = pd.to_datetime(df["time"], unit=unit, utc=True)
    else:
        df["time"] = pd.to_datetime(df["time"], utc=True)
    return validate_ohlcv(df.set_index("time"))


def resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Aggregate candles into a higher timeframe (e.g. 15min -> 1h)."""
    agg = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    return df.resample(rule).agg(agg).dropna()


def generate_sample(
    bars: int = 6000,
    freq: str = "15min",
    start: str = "2025-01-06",
    start_price: float = 1.10,
    seed: int = 42,
) -> pd.DataFrame:
    """Synthetic, FX-like random-walk data with trending regimes.

    This is for demos and tests only. It is not real market data.
    """
    rng = np.random.default_rng(seed)
    index = pd.date_range(start=start, periods=bars, freq=freq, tz="UTC")
    regime = np.repeat(rng.normal(0, 0.00004, size=bars // 200 + 1), 200)[:bars]
    returns = regime + rng.normal(0, 0.0006, size=bars)
    close = start_price * np.exp(np.cumsum(returns))
    open_ = np.concatenate([[start_price], close[:-1]])
    spread = np.abs(rng.normal(0, 0.0004, size=bars)) * close
    high = np.maximum(open_, close) + spread
    low = np.minimum(open_, close) - spread
    volume = rng.integers(200, 2000, size=bars).astype(float)
    return pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": volume}, index=index
    ).rename_axis("time")
