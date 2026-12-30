"""Event-driven backtester that reuses the live components: SignalEngine, PositionSizer,
LossProtection and PaperBroker. What you test is what would run."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from apex.broker import PaperBroker, Side, Trade
from apex.config import RiskSettings
from apex.data import resample
from apex.risk import LossProtection, PositionSizer
from apex.signals import BUY, SELL, SignalEngine


@dataclass
class BacktestResult:
    symbol: str
    starting_balance: float
    equity_curve: pd.Series
    trades: list[Trade]
    halted_reason: str | None = None

    def metrics(self) -> dict:
        eq = self.equity_curve
        pnls = np.array([t.pnl for t in self.trades])
        wins, losses = pnls[pnls > 0], pnls[pnls < 0]
        drawdown = (eq / eq.cummax() - 1).min() if len(eq) else 0.0
        returns = eq.pct_change().dropna()
        # Annualise per-bar returns using the median bar spacing.
        if len(returns) > 1 and returns.std() > 0:
            bar_seconds = pd.Series(eq.index).diff().dt.total_seconds().median()
            bars_per_year = 365 * 24 * 3600 / bar_seconds
            sharpe = float(returns.mean() / returns.std() * np.sqrt(bars_per_year))
        else:
            sharpe = 0.0
        return {
            "symbol": self.symbol,
            "starting_balance": round(self.starting_balance, 2),
            "final_equity": round(float(eq.iloc[-1]), 2) if len(eq) else self.starting_balance,
            "total_return_pct": round(100 * (float(eq.iloc[-1]) / self.starting_balance - 1), 2)
            if len(eq)
            else 0.0,
            "trades": int(len(pnls)),
            "win_rate_pct": round(100 * len(wins) / len(pnls), 2) if len(pnls) else 0.0,
            "profit_factor": round(float(wins.sum() / -losses.sum()), 3) if len(losses) else None,
            "avg_win": round(float(wins.mean()), 2) if len(wins) else 0.0,
            "avg_loss": round(float(losses.mean()), 2) if len(losses) else 0.0,
            "max_drawdown_pct": round(100 * float(drawdown), 2),
            "sharpe": round(sharpe, 3),
            "halted_reason": self.halted_reason,
        }


@dataclass
class Backtester:
    engine: SignalEngine = field(default_factory=SignalEngine)
    risk: RiskSettings = field(default_factory=RiskSettings)
    starting_balance: float = 10_000.0
    spread: float = 0.0
    commission: float = 0.0
    exit_on_opposite_signal: bool = True
    jumps: bool = False  # a falling price skips past stops (Crash 1000): a buy is stopped at the candle's low

    def run(
        self, df: pd.DataFrame, symbol: str = "SYMBOL", signals: pd.DataFrame | None = None
    ) -> BacktestResult:
        """Backtest over df. Optional `signals`: precomputed SignalEngine.evaluate output to reuse."""
        signals = self.engine.evaluate(df) if signals is None else signals
        bars = resample(df, self.engine.timeframes[0])  # base timeframe candles

        broker = PaperBroker(self.starting_balance, spread=self.spread, commission=self.commission)
        sizer = PositionSizer(self.risk)
        guard = LossProtection(self.risk)
        pnls: list[float] = []
        equity = []
        pending: str | None = None  # signal from the previous close, executed at this open

        for time, bar in bars.iterrows():
            # 1) act on the previous bar's signal at this bar's open (no look-ahead)
            if pending is not None:
                self._execute(pending, time, bar, signals, broker, sizer, guard, pnls, symbol)
                pending = None
            # 2) let stops and targets trigger inside this bar
            for trade in broker.on_bar(symbol, time, bar, self.jumps):
                pnls.append(trade.pnl)
                guard.on_trade_closed(trade.pnl)
            current = broker.equity()
            guard.on_bar(time, current)
            equity.append((time, current))
            # 3) read this bar's closing signal
            sig = signals.at[time, "signal"]
            if sig in (BUY, SELL):
                pending = sig

        # close anything still open at the last close
        last_time, last_bar = bars.index[-1], bars.iloc[-1]
        for p in broker.positions():
            trade = broker.close_position(p.id, float(last_bar["close"]), last_time, "end_of_data")
            pnls.append(trade.pnl)
        if equity:
            equity[-1] = (last_time, broker.equity())

        curve = pd.Series([e for _, e in equity], index=[t for t, _ in equity], name="equity")
        return BacktestResult(symbol, self.starting_balance, curve, broker.trades, guard.reason)

    def _execute(self, sig, time, bar, signals, broker, sizer, guard, pnls, symbol) -> None:
        side = Side.BUY if sig == BUY else Side.SELL
        open_ = [p for p in broker.positions() if p.symbol == symbol]
        if open_:
            if open_[0].side is side or not self.exit_on_opposite_signal:
                return
            trade = broker.close_position(open_[0].id, float(bar["open"]), time, "opposite_signal")
            pnls.append(trade.pnl)
            guard.on_trade_closed(trade.pnl)

        ok, _ = guard.can_trade(broker.equity())
        prev_atr = signals["atr"].shift().get(time)
        if not ok or prev_atr is None or pd.isna(prev_atr) or prev_atr <= 0:
            return
        entry = float(bar["open"])
        stop_dist = prev_atr * self.risk.stop_atr_multiple
        stop = entry - side.direction * stop_dist
        target = entry + side.direction * stop_dist * self.risk.reward_risk_ratio
        volume = sizer.volume(broker.equity(), entry, stop, pnls)
        if volume > 0:
            broker.place_order(symbol, side, volume, entry, stop, target, time)
