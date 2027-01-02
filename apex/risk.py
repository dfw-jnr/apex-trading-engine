"""Position sizing (fractional Kelly) and loss protection."""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from apex.config import RiskSettings


def kelly_fraction(win_rate: float, win_loss_ratio: float) -> float:
    """Kelly criterion f* = W - (1 - W) / R, floored at 0 (no edge means no bet)."""
    if not 0 <= win_rate <= 1:
        raise ValueError("win_rate must be between 0 and 1")
    if win_loss_ratio <= 0:
        raise ValueError("win_loss_ratio must be positive")
    return max(0.0, win_rate - (1 - win_rate) / win_loss_ratio)


@dataclass
class PositionSizer:
    """Converts a stop distance into a trade volume using fractional Kelly."""

    settings: RiskSettings = field(default_factory=RiskSettings)

    def risk_fraction(self, trade_pnls: list[float]) -> float:
        s = self.settings
        trade_pnls = trade_pnls[-s.kelly_lookback :]
        if len(trade_pnls) >= s.min_trades_for_kelly:
            wins = [p for p in trade_pnls if p > 0]
            losses = [-p for p in trade_pnls if p < 0]
            win_rate = len(wins) / len(trade_pnls)
            if not wins:
                return 0.0
            if not losses:
                return s.max_risk_per_trade
            ratio = (sum(wins) / len(wins)) / (sum(losses) / len(losses))
        else:
            win_rate, ratio = s.prior_win_rate, s.reward_risk_ratio
        fraction = min(s.max_risk_per_trade, kelly_fraction(win_rate, ratio) * s.kelly_multiplier)
        return fraction if fraction >= s.min_risk_per_trade else 0.0

    def volume(
        self,
        equity: float,
        entry: float,
        stop: float,
        trade_pnls: list[float] | None = None,
        contract_size: float = 1.0,
    ) -> float:
        """Units to trade so that hitting the stop loses `risk_fraction * equity`."""
        distance = abs(entry - stop)
        if distance <= 0 or equity <= 0:
            return 0.0
        risk_cash = equity * self.risk_fraction(trade_pnls or [])
        return risk_cash / (distance * contract_size)


@dataclass
class LossProtection:
    """Blocks new trades after a daily loss limit, a max drawdown or a losing streak."""

    settings: RiskSettings = field(default_factory=RiskSettings)
    peak_equity: float = 0.0
    day: object = None
    day_start_equity: float = 0.0
    consecutive_losses: int = 0
    cooldown_left: int = 0
    halted: bool = False
    reason: str | None = None

    def on_bar(self, time: pd.Timestamp, equity: float, new_bar: bool = True) -> None:
        """Call once per bar with the current equity. Called more often (the bot looks every minute), say with
        `new_bar` whether a bar has passed: the pause after a losing streak is counted in bars."""
        if self.day != time.date():
            self.day = time.date()
            self.day_start_equity = equity
        self.peak_equity = max(self.peak_equity, equity)
        if new_bar and self.cooldown_left > 0:
            self.cooldown_left -= 1
        if self.peak_equity and 1 - equity / self.peak_equity >= self.settings.max_drawdown:
            self.halted = True
            self.reason = "max drawdown reached"

    def on_trade_closed(self, pnl: float) -> None:
        if pnl < 0:
            self.consecutive_losses += 1
            if self.consecutive_losses >= self.settings.max_consecutive_losses:
                self.cooldown_left = self.settings.cooldown_bars
                self.consecutive_losses = 0
        else:
            self.consecutive_losses = 0

    def can_trade(self, equity: float) -> tuple[bool, str | None]:
        if self.halted:
            return False, self.reason
        if self.day_start_equity and 1 - equity / self.day_start_equity >= self.settings.daily_loss_limit:
            return False, "daily loss limit reached"
        if self.cooldown_left > 0:
            return False, "cooling down after a losing streak"
        return True, None

    def status(self) -> dict:
        return {
            "halted": self.halted,
            "reason": self.reason,
            "consecutive_losses": self.consecutive_losses,
            "cooldown_bars_left": self.cooldown_left,
            "peak_equity": round(self.peak_equity, 2),
        }
