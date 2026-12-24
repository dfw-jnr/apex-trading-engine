"""Technical indicators written with pandas and numpy only.

Every function takes an OHLCV DataFrame (or a Series) and returns a Series or a
DataFrame aligned to the same index, so results can be joined without reindexing.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

# ---------------------------------------------------------------- moving averages


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def _windows(s: pd.Series, n: int) -> np.ndarray | None:
    """The last-n windows of a series as one array (no copy), or None when it's too short."""
    v = s.to_numpy(dtype=float)
    return np.lib.stride_tricks.sliding_window_view(v, n) if n >= 1 and len(v) >= n else None


def wma(s: pd.Series, n: int) -> pd.Series:
    # Same as rolling(n).apply(dot(x, weights) / sum(weights)), done in one go instead of a Python call
    # per candle: this ran for every market every few seconds and was most of APEX's CPU use.
    weights = np.arange(1, n + 1, dtype=float)
    out = np.full(len(s), np.nan)
    w = _windows(s, n)
    if w is not None:
        out[n - 1 :] = w @ weights / weights.sum()  # a window with a gap gives NaN, as before
    return pd.Series(out, index=s.index)


def hma(s: pd.Series, n: int) -> pd.Series:
    """Hull moving average: faster and smoother than an EMA of the same length."""
    return wma(2 * wma(s, n // 2) - wma(s, n), int(np.sqrt(n)))


def dema(s: pd.Series, n: int) -> pd.Series:
    e = ema(s, n)
    return 2 * e - ema(e, n)


def tema(s: pd.Series, n: int) -> pd.Series:
    e1 = ema(s, n)
    e2 = ema(e1, n)
    return 3 * e1 - 3 * e2 + ema(e2, n)


def _wilder(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


# ---------------------------------------------------------------- momentum


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    delta = close.diff()
    gain = _wilder(delta.clip(lower=0), n)
    loss = _wilder(-delta.clip(upper=0), n)
    rs = gain / loss.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100.0).where(gain.notna())


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return pd.DataFrame({"macd": line, "signal": sig, "hist": line - sig})


def stochastic(df: pd.DataFrame, n: int = 14, d: int = 3) -> pd.DataFrame:
    low_n = df["low"].rolling(n).min()
    high_n = df["high"].rolling(n).max()
    k = 100 * (df["close"] - low_n) / (high_n - low_n).replace(0, np.nan)
    return pd.DataFrame({"k": k, "d": k.rolling(d).mean()})


def stoch_rsi(close: pd.Series, n: int = 14) -> pd.Series:
    r = rsi(close, n)
    low_n, high_n = r.rolling(n).min(), r.rolling(n).max()
    return 100 * (r - low_n) / (high_n - low_n).replace(0, np.nan)


def cci(df: pd.DataFrame, n: int = 20) -> pd.Series:
    tp = (df["high"] + df["low"] + df["close"]) / 3
    mean_dev = pd.Series(np.full(len(tp), np.nan), index=tp.index)
    w = _windows(tp, n)
    if w is not None:  # mean absolute deviation of each window, without a Python call per candle
        mean_dev.iloc[n - 1 :] = np.abs(w - w.mean(axis=1, keepdims=True)).mean(axis=1)
    return (tp - sma(tp, n)) / (0.015 * mean_dev.replace(0, np.nan))


def williams_r(df: pd.DataFrame, n: int = 14) -> pd.Series:
    high_n = df["high"].rolling(n).max()
    low_n = df["low"].rolling(n).min()
    return -100 * (high_n - df["close"]) / (high_n - low_n).replace(0, np.nan)


def roc(close: pd.Series, n: int = 12) -> pd.Series:
    return 100 * close.pct_change(n)


def momentum(close: pd.Series, n: int = 10) -> pd.Series:
    return close.diff(n)


def awesome_oscillator(df: pd.DataFrame) -> pd.Series:
    median = (df["high"] + df["low"]) / 2
    return sma(median, 5) - sma(median, 34)


# ---------------------------------------------------------------- trend


def true_range(df: pd.DataFrame) -> pd.Series:
    prev_close = df["close"].shift()
    ranges = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()],
        axis=1,
    )
    return ranges.max(axis=1)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    return _wilder(true_range(df), n)


def adx(df: pd.DataFrame, n: int = 14) -> pd.DataFrame:
    up = df["high"].diff()
    down = -df["low"].diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)
    tr = _wilder(true_range(df), n).replace(0, np.nan)
    plus_di = 100 * _wilder(plus_dm, n) / tr
    minus_di = 100 * _wilder(minus_dm, n) / tr
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return pd.DataFrame({"adx": _wilder(dx, n), "plus_di": plus_di, "minus_di": minus_di})


def aroon(df: pd.DataFrame, n: int = 25) -> pd.DataFrame:
    def where(s: pd.Series, pick) -> pd.Series:  # position of the high/low in each window, one pass
        out = np.full(len(s), np.nan)
        w = _windows(s, n + 1)
        if w is not None:
            bad = np.isnan(w).any(axis=1)
            res = 100 * pick(np.where(np.isnan(w), 0.0, w), axis=1) / n
            out[n:] = np.where(bad, np.nan, res)
        return pd.Series(out, index=s.index)

    return pd.DataFrame({"up": where(df["high"], np.argmax), "down": where(df["low"], np.argmin)})


def ichimoku(df: pd.DataFrame, tenkan: int = 9, kijun: int = 26, senkou: int = 52) -> pd.DataFrame:
    def mid(n: int) -> pd.Series:
        return (df["high"].rolling(n).max() + df["low"].rolling(n).min()) / 2

    t, k = mid(tenkan), mid(kijun)
    # Spans are shifted forward by `kijun`, so the cloud at bar i only uses past data.
    span_a = ((t + k) / 2).shift(kijun)
    span_b = mid(senkou).shift(kijun)
    return pd.DataFrame({"tenkan": t, "kijun": k, "span_a": span_a, "span_b": span_b})


def parabolic_sar(df: pd.DataFrame, step: float = 0.02, max_step: float = 0.2) -> pd.Series:
    high, low = df["high"].to_numpy(), df["low"].to_numpy()
    sar = np.full(len(df), np.nan)
    if len(df) < 2:
        return pd.Series(sar, index=df.index)
    uptrend = high[1] >= high[0]
    ep = high[0] if uptrend else low[0]
    af = step
    sar[0] = low[0] if uptrend else high[0]
    for i in range(1, len(df)):
        prev = sar[i - 1] + af * (ep - sar[i - 1])
        if uptrend:
            prev = min(prev, low[i - 1], low[i - 2] if i > 1 else low[i - 1])
            if low[i] < prev:
                uptrend, prev, ep, af = False, ep, low[i], step
            elif high[i] > ep:
                ep, af = high[i], min(af + step, max_step)
        else:
            prev = max(prev, high[i - 1], high[i - 2] if i > 1 else high[i - 1])
            if high[i] > prev:
                uptrend, prev, ep, af = True, ep, high[i], step
            elif low[i] < ep:
                ep, af = low[i], min(af + step, max_step)
        sar[i] = prev
    return pd.Series(sar, index=df.index)


def supertrend(df: pd.DataFrame, n: int = 10, mult: float = 3.0) -> pd.Series:
    """Returns +1 while the Supertrend is bullish and -1 while bearish."""
    a = atr(df, n).to_numpy()
    hl2 = ((df["high"] + df["low"]) / 2).to_numpy()
    upper_a, lower_a = hl2 + mult * a, hl2 - mult * a
    # Plain Python numbers in the loop: the same steps, several times faster than numpy scalars.
    a, close = a.tolist(), df["close"].to_numpy(dtype=float).tolist()
    upper, lower = upper_a.tolist(), lower_a.tolist()
    direction = [math.nan] * len(close)
    isnan = math.isnan
    for i in range(1, len(close)):
        if isnan(a[i]) or isnan(a[i - 1]):
            continue
        if close[i - 1] <= upper[i - 1]:
            upper[i] = min(upper[i], upper[i - 1])
        if close[i - 1] >= lower[i - 1]:
            lower[i] = max(lower[i], lower[i - 1])
        prev = direction[i - 1] if not isnan(direction[i - 1]) else 1.0
        if close[i] > upper[i - 1]:
            direction[i] = 1.0
        elif close[i] < lower[i - 1]:
            direction[i] = -1.0
        else:
            direction[i] = prev
    return pd.Series(direction, index=df.index)


# ---------------------------------------------------------------- volatility / channels


def bollinger(close: pd.Series, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    mid = sma(close, n)
    std = close.rolling(n).std(ddof=0)
    upper, lower = mid + k * std, mid - k * std
    pct_b = (close - lower) / (upper - lower).replace(0, np.nan)
    return pd.DataFrame(
        {"upper": upper, "mid": mid, "lower": lower, "pct_b": pct_b, "width": (upper - lower) / mid}
    )


def keltner(df: pd.DataFrame, n: int = 20, mult: float = 2.0) -> pd.DataFrame:
    mid = ema(df["close"], n)
    a = atr(df, n)
    return pd.DataFrame({"upper": mid + mult * a, "mid": mid, "lower": mid - mult * a})


def donchian(df: pd.DataFrame, n: int = 20) -> pd.DataFrame:
    # Shifted by one bar so a breakout compares the close against *previous* extremes.
    upper = df["high"].rolling(n).max().shift()
    lower = df["low"].rolling(n).min().shift()
    return pd.DataFrame({"upper": upper, "lower": lower, "mid": (upper + lower) / 2})


# ---------------------------------------------------------------- volume


def obv(df: pd.DataFrame) -> pd.Series:
    direction = np.sign(df["close"].diff()).fillna(0)
    return (direction * df["volume"]).cumsum()


def mfi(df: pd.DataFrame, n: int = 14) -> pd.Series:
    tp = (df["high"] + df["low"] + df["close"]) / 3
    flow = tp * df["volume"]
    pos = flow.where(tp.diff() > 0, 0.0).rolling(n).sum()
    neg = flow.where(tp.diff() < 0, 0.0).rolling(n).sum()
    return 100 - 100 / (1 + pos / neg.replace(0, np.nan))


def cmf(df: pd.DataFrame, n: int = 20) -> pd.Series:
    rng = (df["high"] - df["low"]).replace(0, np.nan)
    mfm = ((df["close"] - df["low"]) - (df["high"] - df["close"])) / rng
    return (mfm * df["volume"]).rolling(n).sum() / df["volume"].rolling(n).sum()


def vwap(df: pd.DataFrame, n: int = 96) -> pd.Series:
    """Rolling VWAP over `n` bars (96 x 15min = one trading day)."""
    tp = (df["high"] + df["low"] + df["close"]) / 3
    return (tp * df["volume"]).rolling(n).sum() / df["volume"].rolling(n).sum()
