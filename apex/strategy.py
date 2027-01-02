"""Picks, per market, which way of trading actually holds up on bars it has not seen.

Five candidates:
- Rules: the equal-vote indicator score (the original APEX signal)
- Rules + mood filter: the same, but sitting out sideways and very volatile bars
- Learning model: the gradient-boosted model's out-of-sample score (apex.ml)
- Learning model + mood filter
- Smart-money checklist: BOS, liquidity sweep, FVG and OTE retracement all ticked (apex.smart_money).
  It is tested and shown next to the others, but may only take charge with APEX_SMART_MONEY_TRADES=1:
  its signals count as 100%, so they would also be copied to real broker accounts.

Each is backtested on the same unseen bars, with the same costs, stops and fixed risk per trade.
The plain rules stay in charge unless another candidate clearly does better, so the extra models
can only be switched on by evidence. Results are cached for a few hours per market.
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from apex import ml, profiles, regime, smart_money
from apex.backtest import Backtester
from apex.config import RiskSettings
from apex.data import resample
from apex.hours import is_synthetic
from apex.providers import typical_spread
from apex.signals import BUY, HOLD, SELL, SignalEngine

RULES, RULES_FILTERED, MODEL, MODEL_FILTERED = "rules", "rules+mood", "model", "model+mood"
SMART = "smart"
NAMES = {
    RULES: "Indicator rules",
    RULES_FILTERED: "Indicator rules + market-mood filter",
    MODEL: "Learning model",
    MODEL_FILTERED: "Learning model + market-mood filter",
    SMART: smart_money.NAME,
}
MODEL_THRESHOLD = 0.2  # P(up) - P(down) needed for a BUY (or below minus this for a SELL)
MIN_TRADES = 20


def smart_money_may_trade() -> bool:
    return os.getenv("APEX_SMART_MONEY_TRADES", "0").strip().lower() in ("1", "true", "yes", "on")


def signals_for(
    variant: str,
    evaluated: pd.DataFrame,
    regimes: pd.Series,
    ml_score: pd.Series | None,
    checks: pd.DataFrame | None = None,
):
    """A copy of SignalEngine.evaluate's output whose score/signal follow `variant`."""
    if variant == SMART:
        out = smart_money.smart_signals(evaluated, checks)
        out["regime"] = regimes.reindex(out.index)
        return out
    out = evaluated.copy()
    out["rules_score"] = evaluated["score"]
    if variant in (MODEL, MODEL_FILTERED):
        s = ml_score.reindex(out.index) if ml_score is not None else pd.Series(np.nan, index=out.index)
        out["score"] = s
        out["signal"] = np.where(s >= MODEL_THRESHOLD, BUY, np.where(s <= -MODEL_THRESHOLD, SELL, HOLD))
    if variant in (RULES_FILTERED, MODEL_FILTERED):
        out.loc[regimes.reindex(out.index) != regime.TRENDING, "signal"] = HOLD
    out["regime"] = regimes.reindex(out.index)
    return out


@dataclass
class Choice:
    variant: str
    reason: str
    table: list[dict]
    tested_from: str | None
    at: float


@dataclass
class StrategyChooser:
    risk: RiskSettings = field(default_factory=RiskSettings)
    ttl_seconds: float = 6 * 3600
    _cache: dict = field(default_factory=dict)
    _recent: dict = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _busy: dict = field(default_factory=dict)  # one lock per market, so it is worked out once at a time

    def _bt(self, engine: SignalEngine) -> Backtester:
        fixed = replace(
            self.risk, min_trades_for_kelly=10**9, max_drawdown=1.0, daily_loss_limit=1.0,
            max_consecutive_losses=10**9,
        )  # fmt: skip
        return Backtester(engine, fixed)

    def analyse(
        self, df: pd.DataFrame, engine: SignalEngine, symbol: str
    ) -> tuple[pd.DataFrame, Choice, dict]:
        """Signals of the chosen variant for every base bar, the choice, and the parts for display."""
        # The page, the bot and the maps all ask about the same markets: answer repeats from memory
        # until a new price arrives.
        # Same candle and less than a minute old counts as the same answer.
        if df.attrs.get("own"):  # candles sent along with a request: never mixed up with the market's own
            return self._analyse(df, engine, symbol)
        key = (symbol, engine.timeframes, engine.weights, engine.threshold, len(df), df.index[-1])
        with self._lock:
            busy = self._busy.setdefault(symbol, threading.Lock())
        # The first look at a market takes minutes after a start. A second request for it (the page
        # retrying, the warm-up, another device) waits for that answer instead of starting the same
        # work again alongside it, which would slow both down.
        with busy:
            with self._lock:
                hit = self._recent.get(symbol)
            if hit and hit[0] == key and time.time() - hit[2] < 60:
                return hit[1]
            out = self._analyse(df, engine, symbol)
            with self._lock:
                self._recent[symbol] = (key, out, time.time())
            return out

    def _analyse(
        self, df: pd.DataFrame, engine: SignalEngine, symbol: str
    ) -> tuple[pd.DataFrame, Choice, dict]:
        evaluated = engine.evaluate(df)
        base = resample(df, engine.timeframes[0])
        regimes = regime.classify(base)
        ml_score = None
        if ml.available() and not df.attrs.get("own"):  # its models are kept under the market's name
            try:
                ml_score = ml.FORECASTER.scores(df, engine, symbol, evaluated)
            except Exception:  # a model failure must never take the signals down
                ml_score = None
        checks = smart_money.checklist(base)
        choice = self.choose(df, engine, symbol, evaluated, regimes, ml_score, checks)
        sigs = profiles.filter_signals(
            signals_for(choice.variant, evaluated, regimes, ml_score, checks), symbol, engine.timeframes
        )
        sigs["ml_score"] = ml_score.reindex(sigs.index) if ml_score is not None else np.nan
        return (
            sigs,
            choice,
            {"evaluated": evaluated, "regimes": regimes, "ml_score": ml_score, "checks": checks},
        )

    def choose(self, df, engine, symbol, evaluated, regimes, ml_score, checks=None) -> Choice:
        key = (symbol, engine.timeframes, engine.weights, engine.threshold, smart_money_may_trade())
        if df.attrs.get("own"):
            return self._run(df, engine, evaluated, regimes, ml_score, checks, symbol)
        with self._lock:
            hit = self._cache.get(key)
        if hit and time.time() - hit.at < self.ttl_seconds:
            return hit
        choice = self._run(df, engine, evaluated, regimes, ml_score, checks, symbol)
        with self._lock:
            self._cache[key] = choice
        return choice

    def _run(self, df, engine, evaluated, regimes, ml_score, checks=None, symbol="") -> Choice:
        variants = [RULES, RULES_FILTERED]
        if ml_score is not None and ml_score.notna().sum() >= 200:
            variants += [MODEL, MODEL_FILTERED]
            start = ml_score.first_valid_index()
        else:
            warm = min(200, len(evaluated) // 10)
            start = evaluated.index[warm] if len(evaluated) else None
        if checks is not None:
            variants.append(SMART)
        if start is None:
            return Choice(
                RULES, "Not enough history to compare, using the indicator rules.", [], None, time.time()
            )
        part = df[df.index >= start]
        bt = self._bt(engine)
        bt.jumps = is_synthetic(symbol)
        table = []
        for v in variants:
            sigs = signals_for(v, evaluated, regimes, ml_score, checks)
            sigs = sigs[sigs.index >= start]
            if v == SMART:  # it trades often and can reach real accounts: it must win after the spread
                bt.spread = typical_spread(symbol, float(part["close"].iloc[-1]))
            m = bt.run(part, "X", sigs).metrics()
            bt.spread = 0.0
            table.append({
                "variant": v, "name": NAMES[v], "trades": m["trades"], "return_pct": m["total_return_pct"],
                "profit_factor": m["profit_factor"], "win_rate_pct": m["win_rate_pct"],
                "max_drawdown_pct": m["max_drawdown_pct"],
            })  # fmt: skip
        base_row = table[0]
        base_pf = base_row["profit_factor"] or 0.0

        def good(r: dict) -> bool:
            return r["trades"] >= MIN_TRADES and (r["profit_factor"] or 0) > 1.05 and r["return_pct"] > 0

        # Another variant takes over only with a clearly better profit factor and a better return.
        better = [
            r for r in table[1:]
            if (r["variant"] != SMART or smart_money_may_trade())
            and good(r) and (r["profit_factor"] or 0) >= base_pf * 1.1 and r["return_pct"] > base_row["return_pct"]
        ]  # fmt: skip
        if better:
            best = max(better, key=lambda r: (r["profit_factor"], r["return_pct"]))
            reason = (
                f"{best['name']} did best on {len(part):,} unseen candles: profit factor "
                f"{best['profit_factor']} vs {base_row['profit_factor']} for the plain rules."
            )
            variant = best["variant"]
        else:
            variant = RULES
            reason = "Nothing beat the plain indicator rules clearly enough on unseen candles, so they stay in charge."
        return Choice(variant, reason, table, str(start), time.time())


CHOOSER = StrategyChooser()
