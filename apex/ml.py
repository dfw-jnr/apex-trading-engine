"""A learning model that weighs the indicators instead of giving each an equal vote.

A gradient-boosted tree model (scikit-learn's HistGradientBoostingClassifier) learns, per market,
which of the 30 indicator votes, timeframe scores and market-mood measurements came before a real
move. It predicts whether price will be more than half an ATR higher or lower 16 bars (4 hours) on.

Honesty rules, so its track record can be trusted:
- It is retrained on a schedule (every Monday, plus every day for the current week) using only
  bars whose outcome was already known at that moment, and only predicts bars after that point.
  Every score it shows, past or present, comes from a model that had not seen that bar.
- Whether it is used at all is decided by the strategy chooser (apex.strategy), which backtests it
  against the plain rules on those unseen bars.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from apex import regime
from apex.data import resample
from apex.signals import SignalEngine, indicator_votes

try:  # optional dependency: pip install scikit-learn
    from sklearn.ensemble import HistGradientBoostingClassifier
except ImportError:  # pragma: no cover - exercised only without scikit-learn
    HistGradientBoostingClassifier = None


def available() -> bool:
    return HistGradientBoostingClassifier is not None


def feature_frame(df: pd.DataFrame, evaluated: pd.DataFrame, base_rule: str) -> pd.DataFrame:
    """Everything the model may look at for each base bar. Backward-looking only."""
    base = resample(df, base_rule)
    votes = indicator_votes(base).add_prefix("vote_")
    reg = regime.features(base)
    atr = evaluated["atr"].replace(0, np.nan)
    close = base["close"]
    moves = pd.DataFrame(
        {f"move_{n}": (close - close.shift(n)) / atr for n in (1, 4, 16, 64)}, index=base.index
    )
    scores = evaluated[[c for c in evaluated.columns if c.startswith("score")]]
    hours = base.index.hour + base.index.minute / 60
    clock = pd.DataFrame(
        {"hour_sin": np.sin(2 * np.pi * hours / 24), "hour_cos": np.cos(2 * np.pi * hours / 24)},
        index=base.index,
    )
    return pd.concat([votes, scores, reg, moves, clock], axis=1)


def labels(base: pd.DataFrame, atr: pd.Series, horizon: int, k: float) -> pd.Series:
    """+1 if price is more than k ATR higher `horizon` bars later, -1 if lower, 0 otherwise."""
    move = (base["close"].shift(-horizon) - base["close"]) / atr.replace(0, np.nan)
    y = pd.Series(np.where(move > k, 1, np.where(move < -k, -1, 0)), index=base.index, dtype=float)
    y[move.isna()] = np.nan
    return y


@dataclass
class Forecaster:
    horizon: int = 16  # bars ahead (16 x 15 min = 4 hours)
    move_atr: float = 0.5  # how far counts as a real move
    min_train: int = 1500  # bars needed before the first model is trusted
    _models: dict = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _boundaries(self, index: pd.DatetimeIndex) -> list[pd.Timestamp]:
        """Retraining moments: every Monday 00:00 UTC, plus today's 00:00 UTC."""
        start, end = index[0].normalize(), index[-1].normalize()
        mondays = pd.date_range(start, end, freq="W-MON", tz=index.tz)
        out = sorted(set(mondays) | {end})
        return [b for b in out if b > index[0]]

    def _fit(self, X: pd.DataFrame, y: pd.Series):
        model = HistGradientBoostingClassifier(
            max_iter=150, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=40,
            l2_regularization=1.0, random_state=0,
        )  # fmt: skip
        model.fit(X, y.astype(int))
        return model

    def scores(self, df: pd.DataFrame, engine: SignalEngine, symbol: str, evaluated=None) -> pd.Series:
        """Out-of-sample model score per base bar, in [-1, 1] (P(up) - P(down)). NaN before the first model."""
        if not available():
            raise RuntimeError("scikit-learn is not installed")
        rule = engine.timeframes[0]
        evaluated = engine.evaluate(df) if evaluated is None else evaluated
        X = feature_frame(df, evaluated, rule)
        base = resample(df, rule)
        y = labels(base, evaluated["atr"], self.horizon, self.move_atr)
        out = pd.Series(np.nan, index=X.index, name="ml_score")
        bounds = self._boundaries(X.index)
        for i, b in enumerate(bounds):
            nxt = bounds[i + 1] if i + 1 < len(bounds) else None
            rows = (X.index >= b) & (X.index < nxt) if nxt is not None else X.index >= b
            if not rows.any():
                continue
            # Train only on bars whose outcome was known before `b`: label at t needs t + horizon < b.
            cut = X.index.searchsorted(b) - self.horizon
            train = y.iloc[: max(cut, 0)].dropna()
            if len(train) < self.min_train or train.nunique() < 2:
                continue
            key = (symbol, rule, b)
            with self._lock:
                model = self._models.get(key)
            if model is None:
                model = self._fit(X.loc[train.index], train)
                with self._lock:
                    self._models[key] = model
            proba = model.predict_proba(X.loc[rows])
            classes = list(model.classes_)
            up = proba[:, classes.index(1)] if 1 in classes else 0.0
            down = proba[:, classes.index(-1)] if -1 in classes else 0.0
            out.loc[rows] = up - down
        self._prune()
        return out

    def _prune(self, keep: int = 400) -> None:
        with self._lock:
            if len(self._models) > keep:
                for k in sorted(self._models, key=lambda k: k[2])[: len(self._models) - keep]:
                    del self._models[k]


FORECASTER = Forecaster()
