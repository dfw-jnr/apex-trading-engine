"""Turn indicator readings into votes, and votes into multi-timeframe signals.

Each indicator casts a vote of +1 (bullish), -1 (bearish) or 0 (neutral) on every
bar. A timeframe's score is the average vote, between -1 and +1. Scores from
several timeframes are blended with weights, and the blend becomes BUY, SELL or HOLD.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from apex import indicators as ind
from apex.data import resample

BUY, SELL, HOLD = "BUY", "SELL", "HOLD"

Vote = Callable[[pd.DataFrame], pd.Series]


def _sign(cond_up: pd.Series, cond_down: pd.Series) -> pd.Series:
    up = cond_up.fillna(False).astype(bool)
    down = cond_down.fillna(False).astype(bool)
    return pd.Series(np.where(up, 1, np.where(down, -1, 0)), index=cond_up.index, dtype=int)


def _above(a: pd.Series, b: pd.Series) -> pd.Series:
    return _sign(a > b, a < b)


def _slope(s: pd.Series) -> pd.Series:
    d = s.diff()
    return _sign(d > 0, d < 0)


def _zones(s: pd.Series, low: float, high: float) -> pd.Series:
    """Mean-reversion vote: oversold (below `low`) is bullish, overbought is bearish."""
    return _sign(s < low, s > high)


def _vote_adx(df: pd.DataFrame) -> pd.Series:
    a = ind.adx(df)
    trending = a["adx"] > 20
    return _sign(trending & (a["plus_di"] > a["minus_di"]), trending & (a["plus_di"] < a["minus_di"]))


def _vote_ichimoku_cloud(df: pd.DataFrame) -> pd.Series:
    ichi = ind.ichimoku(df)
    top = ichi[["span_a", "span_b"]].max(axis=1)
    bottom = ichi[["span_a", "span_b"]].min(axis=1)
    return _sign(df["close"] > top, df["close"] < bottom)


def _vote_stochastic(df: pd.DataFrame) -> pd.Series:
    st = ind.stochastic(df)
    return _sign((st["k"] > st["d"]) & (st["k"] < 20), (st["k"] < st["d"]) & (st["k"] > 80))


def _vote_bollinger(df: pd.DataFrame) -> pd.Series:
    return _zones(ind.bollinger(df["close"])["pct_b"], 0.0, 1.0)


def _vote_keltner(df: pd.DataFrame) -> pd.Series:
    k = ind.keltner(df)
    return _sign(df["close"] > k["upper"], df["close"] < k["lower"])


def _vote_donchian(df: pd.DataFrame) -> pd.Series:
    d = ind.donchian(df)
    return _sign(df["close"] > d["upper"], df["close"] < d["lower"])


def _vote_cmf(df: pd.DataFrame) -> pd.Series:
    c = ind.cmf(df)
    return _sign(c > 0.05, c < -0.05)


# name -> function returning a vote Series. Order is the order shown in API output.
VOTES: dict[str, Vote] = {
    "sma_20_50_cross": lambda df: _above(ind.sma(df["close"], 20), ind.sma(df["close"], 50)),
    "ema_9_21_cross": lambda df: _above(ind.ema(df["close"], 9), ind.ema(df["close"], 21)),
    "price_vs_ema_200": lambda df: _above(df["close"], ind.ema(df["close"], 200)),
    "price_vs_wma_20": lambda df: _above(df["close"], ind.wma(df["close"], 20)),
    "hma_21_slope": lambda df: _slope(ind.hma(df["close"], 21)),
    "dema_21_slope": lambda df: _slope(ind.dema(df["close"], 21)),
    "tema_21_slope": lambda df: _slope(ind.tema(df["close"], 21)),
    "macd_signal_cross": lambda df: _above(ind.macd(df["close"])["macd"], ind.macd(df["close"])["signal"]),
    "macd_zero_line": lambda df: _sign(ind.macd(df["close"])["macd"] > 0, ind.macd(df["close"])["macd"] < 0),
    "rsi_14": lambda df: _zones(ind.rsi(df["close"]), 30, 70),
    "stochastic_14_3": _vote_stochastic,
    "stoch_rsi_14": lambda df: _zones(ind.stoch_rsi(df["close"]), 20, 80),
    "cci_20": lambda df: _sign(ind.cci(df) > 100, ind.cci(df) < -100),
    "williams_r_14": lambda df: _zones(ind.williams_r(df), -80, -20),
    "roc_12": lambda df: _sign(ind.roc(df["close"]) > 0, ind.roc(df["close"]) < 0),
    "momentum_10": lambda df: _sign(ind.momentum(df["close"]) > 0, ind.momentum(df["close"]) < 0),
    "awesome_oscillator": lambda df: _sign(ind.awesome_oscillator(df) > 0, ind.awesome_oscillator(df) < 0),
    "adx_di_14": _vote_adx,
    "aroon_25": lambda df: _above(ind.aroon(df)["up"], ind.aroon(df)["down"]),
    "ichimoku_cloud": _vote_ichimoku_cloud,
    "ichimoku_tk_cross": lambda df: _above(ind.ichimoku(df)["tenkan"], ind.ichimoku(df)["kijun"]),
    "parabolic_sar": lambda df: _above(df["close"], ind.parabolic_sar(df)),
    "supertrend_10_3": lambda df: _sign(ind.supertrend(df) > 0, ind.supertrend(df) < 0),
    "bollinger_20_2": _vote_bollinger,
    "keltner_20_2": _vote_keltner,
    "donchian_20_breakout": _vote_donchian,
    "obv_vs_ema_20": lambda df: _above(ind.obv(df), ind.ema(ind.obv(df), 20)),
    "mfi_14": lambda df: _zones(ind.mfi(df), 20, 80),
    "cmf_20": _vote_cmf,
    "price_vs_vwap": lambda df: _above(df["close"], ind.vwap(df)),
}


LABELS: dict[str, str] = {
    "sma_20_50_cross": "SMA 20/50 cross",
    "ema_9_21_cross": "EMA 9/21 cross",
    "price_vs_ema_200": "Price vs EMA 200",
    "price_vs_wma_20": "Price vs WMA 20",
    "hma_21_slope": "Hull MA slope",
    "dema_21_slope": "DEMA slope",
    "tema_21_slope": "TEMA slope",
    "macd_signal_cross": "MACD signal cross",
    "macd_zero_line": "MACD zero line",
    "rsi_14": "RSI 14",
    "stochastic_14_3": "Stochastic",
    "stoch_rsi_14": "Stoch RSI",
    "cci_20": "CCI 20",
    "williams_r_14": "Williams %R",
    "roc_12": "Rate of change",
    "momentum_10": "Momentum",
    "awesome_oscillator": "Awesome Oscillator",
    "adx_di_14": "ADX / DI",
    "aroon_25": "Aroon",
    "ichimoku_cloud": "Ichimoku cloud",
    "ichimoku_tk_cross": "Ichimoku TK cross",
    "parabolic_sar": "Parabolic SAR",
    "supertrend_10_3": "Supertrend",
    "bollinger_20_2": "Bollinger Bands",
    "keltner_20_2": "Keltner breakout",
    "donchian_20_breakout": "Donchian breakout",
    "obv_vs_ema_20": "On-balance volume",
    "mfi_14": "Money Flow Index",
    "cmf_20": "Chaikin Money Flow",
    "price_vs_vwap": "Price vs VWAP",
}


def indicator_votes(df: pd.DataFrame) -> pd.DataFrame:
    """One column per indicator, values in {-1, 0, 1}."""
    return pd.DataFrame({name: fn(df) for name, fn in VOTES.items()}, index=df.index)


def timeframe_score(df: pd.DataFrame) -> pd.Series:
    return indicator_votes(df).mean(axis=1)


def _align_higher_timeframe(score: pd.Series, rule: str, base_index: pd.DatetimeIndex) -> pd.Series:
    """Map a higher-timeframe score onto base bars without look-ahead.

    pandas labels a resampled bar by its *start*, but its value is only known once
    the bar *closes*, so the labels are moved forward by one bar before filling.
    """
    shifted = score.copy()
    shifted.index = shifted.index + pd.Timedelta(rule)
    return shifted.reindex(base_index, method="ffill")


@dataclass
class SignalEngine:
    timeframes: tuple[str, ...] = ("15min", "1h", "4h")
    weights: tuple[float, ...] = (0.5, 0.3, 0.2)
    threshold: float = 0.25

    def __post_init__(self) -> None:
        if len(self.timeframes) != len(self.weights):
            raise ValueError("need one weight per timeframe")
        if not 0 < self.threshold <= 1:
            raise ValueError("threshold must be in (0, 1]")

    def evaluate(self, df: pd.DataFrame) -> pd.DataFrame:
        """Return per-timeframe scores, the blended score, the signal and ATR per base bar."""
        base_rule = self.timeframes[0]
        base = resample(df, base_rule)
        out = pd.DataFrame(index=base.index)
        for i, rule in enumerate(self.timeframes):
            if i == 0:
                out[f"score_{rule}"] = timeframe_score(base)
            else:
                htf_score = timeframe_score(resample(df, rule))
                out[f"score_{rule}"] = _align_higher_timeframe(htf_score, rule, base.index)
        score_cols = [f"score_{r}" for r in self.timeframes]
        w = np.array(self.weights) / np.sum(self.weights)
        out["score"] = out[score_cols].fillna(0).to_numpy() @ w

        top = out[score_cols[-1]].fillna(0)
        buy = (out["score"] >= self.threshold) & (top >= 0)
        sell = (out["score"] <= -self.threshold) & (top <= 0)
        out["signal"] = np.where(buy, BUY, np.where(sell, SELL, HOLD))
        out["atr"] = ind.atr(base)
        return out

    def latest(self, df: pd.DataFrame) -> dict:
        """A JSON-friendly breakdown of the most recent bar."""
        evaluated = self.evaluate(df)
        last = evaluated.iloc[-1]
        votes = indicator_votes(resample(df, self.timeframes[0])).iloc[-1]
        return {
            "time": evaluated.index[-1].isoformat(),
            "signal": last["signal"],
            "score": round(float(last["score"]), 4),
            "timeframe_scores": {
                rule: None if pd.isna(last[f"score_{rule}"]) else round(float(last[f"score_{rule}"]), 4)
                for rule in self.timeframes
            },
            "atr": None if pd.isna(last["atr"]) else float(last["atr"]),
            "votes": {name: int(v) for name, v in votes.items()},
        }
