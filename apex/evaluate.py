"""Honest accuracy report: how well does APEX really do on data it has not seen?

Three independent checks, all net of the spread you give it:

1. Walk-forward. History is cut into consecutive windows. Each window is traded on its own, and in
   the tuned variant the signal threshold is picked on the *previous* window only, then used on the
   next one. Consistent results across windows matter more than one good total.
2. Direction hit rate. After each new BUY or SELL, did price actually move that way N bars later?
   Compared with how often price moves that way anyway, with a 95% confidence interval.
3. Random baseline. The same number of trades, same directions, same stops and sizing, but entered
   at random times. If APEX does not beat most random runs, its results are luck, not skill.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from apex.backtest import Backtester
from apex.config import RiskSettings
from apex.data import resample
from apex.profiles import filter_signals, risk_for
from apex.signals import BUY, HOLD, SELL, SignalEngine

THRESHOLD_GRID = (0.15, 0.2, 0.25, 0.3, 0.35, 0.45, 0.55)
MIN_TRADES = 30


def wilson_interval(hits: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval for a proportion (works for small samples, unlike the normal one)."""
    if n == 0:
        return 0.0, 1.0
    p = hits / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def with_threshold(signals: pd.DataFrame, threshold: float, top_col: str) -> pd.DataFrame:
    """Same scores, new BUY/SELL cut-off (mirrors SignalEngine.evaluate)."""
    out = signals.copy()
    top = out[top_col].fillna(0)
    buy = (out["score"] >= threshold) & (top >= 0)
    sell = (out["score"] <= -threshold) & (top <= 0)
    out["signal"] = np.where(buy, BUY, np.where(sell, SELL, HOLD))
    return out


def _entries(signals: pd.DataFrame) -> pd.Series:
    """Bars where a new BUY or SELL appears (a run of identical signals counts once)."""
    sig = signals["signal"]
    return sig[(sig != HOLD) & (sig != sig.shift())]


@dataclass
class Evaluator:
    engine: SignalEngine = field(default_factory=SignalEngine)
    risk: RiskSettings = field(default_factory=RiskSettings)
    starting_balance: float = 10_000.0
    spread: float = 0.0
    commission: float = 0.0
    folds: int = 5
    horizons: tuple[int, ...] = (4, 16)
    random_runs: int = 20
    seed: int = 7

    def _bt(self) -> Backtester:
        # Fixed-fraction sizing: Kelly stops betting once it sees no edge, which would hide how the
        # signals do afterwards; loss limits would do the same. The report is about the signals, so every
        # trade risks the same share and nothing is switched off.
        fixed = replace(
            self.risk,
            min_trades_for_kelly=10**9,
            max_drawdown=1.0,
            daily_loss_limit=1.0,
            max_consecutive_losses=10**9,
        )
        return Backtester(self.engine, fixed, self.starting_balance, self.spread, self.commission)

    def _trade(self, df: pd.DataFrame, signals: pd.DataFrame, start, end, symbol: str) -> dict:
        part_df = df[(df.index >= start) & (df.index < end)]
        part_sig = signals[(signals.index >= start) & (signals.index < end)]
        if len(part_sig) < 10:
            return {
                "trades": 0,
                "total_return_pct": 0.0,
                "profit_factor": None,
                "win_rate_pct": 0.0,
                "max_drawdown_pct": 0.0,
            }
        return self._bt().run(part_df, symbol, part_sig).metrics()

    def run(self, df: pd.DataFrame, symbol: str = "SYMBOL") -> dict:
        # Scores only ever use past bars (tests/test_signals.py proves it), so computing them once on the
        # full history is the same as computing them live, bar by bar.
        signals = filter_signals(self.engine.evaluate(df), symbol, self.engine.timeframes)
        self.risk = risk_for(self.risk, symbol)  # this market's stop and target sizes
        bars = resample(df, self.engine.timeframes[0])
        top_col = f"score_{self.engine.timeframes[-1]}"
        warmup = min(200, len(bars) // 10)  # let the slow indicators settle before judging anything
        signals, bars = signals.iloc[warmup:], bars.iloc[warmup:]
        times = signals.index
        edges = (
            [times[0]]
            + [times[int(len(times) * k / self.folds)] for k in range(1, self.folds)]
            + [times[-1] + pd.Timedelta(1, "s")]
        )

        overall = self._bt().run(df[df.index >= times[0]], symbol, signals).metrics()

        windows = []
        for k in range(self.folds):
            fixed = self._trade(df, signals, edges[k], edges[k + 1], symbol)
            row = {
                "window": k + 1,
                "from": str(edges[k].date()),
                "to": str((edges[k + 1] - pd.Timedelta(1, "s")).date()),
                "fixed": fixed,
            }
            if k > 0:  # tune on the previous window only, then trade this one
                best, best_key = self.engine.threshold, None
                for thr in THRESHOLD_GRID:
                    m = self._trade(df, with_threshold(signals, thr, top_col), edges[k - 1], edges[k], symbol)
                    if m["trades"] < 5:
                        continue
                    key = (m["profit_factor"] or 0.0, m["total_return_pct"])
                    if best_key is None or key > best_key:
                        best, best_key = thr, key
                row["tuned_threshold"] = best
                row["tuned"] = self._trade(
                    df, with_threshold(signals, best, top_col), edges[k], edges[k + 1], symbol
                )
            windows.append(row)

        hit_rates = self._hit_rates(signals, bars)
        random_baseline = self._random_baseline(
            df[df.index >= times[0]], signals, symbol, overall["total_return_pct"]
        )
        buy_hold = round(100 * (float(bars["close"].iloc[-1]) / float(bars["open"].iloc[0]) - 1), 2)

        report = {
            "symbol": symbol,
            "period": {
                "from": str(times[0]),
                "to": str(times[-1]),
                "bars": len(bars),
                "base_timeframe": self.engine.timeframes[0],
            },
            "costs": {"spread": self.spread, "commission": self.commission},
            "threshold": self.engine.threshold,
            "sizing": "fixed risk per trade, Kelly and loss limits off, so every signal is judged",
            "overall": overall,
            "buy_and_hold_pct": buy_hold,
            "walk_forward": windows,
            "hit_rates": hit_rates,
            "random_baseline": random_baseline,
        }
        report["verdict"] = self._verdict(report)
        return report

    def _hit_rates(self, signals: pd.DataFrame, bars: pd.DataFrame) -> list[dict]:
        entries = _entries(signals)
        close = bars["close"]
        out = []
        for h in self.horizons:
            move = close.shift(-h) / close - 1
            valid = entries[move.reindex(entries.index).notna()]
            m = move.reindex(valid.index)
            hits = int(((valid == BUY) & (m > 0)).sum() + ((valid == SELL) & (m < 0)).sum())
            n = len(valid)
            p_up = float((move > 0).mean())
            p_down = float((move < 0).mean())
            n_buy = int((valid == BUY).sum())
            base = (n_buy * p_up + (n - n_buy) * p_down) / n if n else 0.0
            lo, hi = wilson_interval(hits, n)
            out.append({
                "horizon_bars": h,
                "signals": n,
                "hit_rate_pct": round(100 * hits / n, 1) if n else None,
                "ci95_pct": [round(100 * lo, 1), round(100 * hi, 1)],
                "chance_pct": round(100 * base, 1),
                "significant": bool(n >= MIN_TRADES and lo > base),
            })  # fmt: skip
        return out

    def _random_baseline(
        self, df: pd.DataFrame, signals: pd.DataFrame, symbol: str, strategy_return: float
    ) -> dict:
        entries = _entries(signals)
        if len(entries) == 0 or self.random_runs <= 0:
            return {"runs": 0, "beats_pct": None, "median_return_pct": None}
        rng = np.random.default_rng(self.seed)
        returns = []
        n_bars = len(signals)
        for _ in range(self.random_runs):
            fake = signals.copy()
            fake["signal"] = HOLD
            spots = rng.choice(n_bars - 1, size=min(len(entries), n_bars - 1), replace=False)
            sides = rng.permutation(entries.to_numpy())
            fake.iloc[np.sort(spots), fake.columns.get_loc("signal")] = sides[: len(spots)]
            returns.append(self._bt().run(df, symbol, fake).metrics()["total_return_pct"])
        arr = np.array(returns)
        return {
            "runs": self.random_runs,
            "beats_pct": round(100 * float((strategy_return > arr).mean()), 1),
            "median_return_pct": round(float(np.median(arr)), 2),
        }

    @staticmethod
    def _verdict(r: dict) -> dict:
        trades = r["overall"]["trades"]
        if trades < MIN_TRADES:
            detail = f"Only {trades} trades. Load more history before judging this market."
            return {"label": "Not enough trades", "level": "unknown", "detail": detail}
        folds = [w["fixed"] for w in r["walk_forward"] if w["fixed"]["trades"] > 0]
        profitable = sum(1 for f in folds if f["total_return_pct"] > 0)
        consistent = len(folds) > 0 and profitable / len(folds) >= 0.6
        beats = (r["random_baseline"]["beats_pct"] or 0) >= 80
        pf = r["overall"]["profit_factor"] or 0
        hit = any(h["significant"] for h in r["hit_rates"])
        reasons = [
            f"profitable in {profitable} of {len(folds)} windows",
            f"beat {r['random_baseline']['beats_pct']}% of random-entry runs",
            f"profit factor {pf}",
            "direction calls better than chance" if hit else "direction calls not clearly better than chance",
        ]
        dd = r["overall"]["max_drawdown_pct"]
        if dd <= -30:
            reasons.append(f"worst drop {dd}%, too deep to live with")
        detail = "; ".join(reasons) + "."
        if consistent and beats and pf > 1.1 and dd > -30:
            advice = " Keep it on demo for a few weeks to confirm before risking money."
            return {"label": "Possible edge", "level": "good", "detail": detail + advice}
        if consistent or beats or hit:
            return {
                "label": "Mixed results",
                "level": "mixed",
                "detail": detail + " Not reliable enough for real money.",
            }
        return {
            "label": "No reliable edge",
            "level": "bad",
            "detail": detail + " Don't trade this market with APEX.",
        }
