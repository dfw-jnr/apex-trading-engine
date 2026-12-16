"""Runtime settings, read from environment variables with safe defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env_list(name: str, default: str) -> tuple[str, ...]:
    raw = os.getenv(name, default)
    return tuple(part.strip() for part in raw.split(",") if part.strip())


@dataclass(frozen=True)
class RiskSettings:
    """Limits used by the position sizer and the loss protection guard."""

    max_risk_per_trade: float = 0.02  # never risk more than 2% of equity on one trade
    kelly_multiplier: float = 0.5  # "half Kelly" to reduce variance
    min_risk_per_trade: float = 0.0025  # below this the edge is too thin to bother trading
    min_trades_for_kelly: int = 20  # until then, use the prior below
    kelly_lookback: int = 50  # estimate the edge from the most recent trades only
    prior_win_rate: float = 0.5
    # 2 ATR stop, 3R target: tested 2026-12-15 on 2.5 years of 15-minute MetaTrader data for gold, BTC,
    # NAS100, silver, S&P 500, EURUSD and oil. It beat the old 1.5 ATR / 2R on every one of them, on
    # the period used for picking and on the last 9 months kept back to check (see apex/profiles.py).
    stop_atr_multiple: float = 2.0
    reward_risk_ratio: float = 3.0
    daily_loss_limit: float = 0.05  # halt for the day after losing 5%
    max_drawdown: float = 0.20  # halt completely after a 20% drawdown from peak
    max_consecutive_losses: int = 5
    cooldown_bars: int = 16  # bars to wait after hitting the consecutive loss limit


@dataclass(frozen=True)
class Settings:
    broker: str = "paper"
    data_dir: str = "data"
    starting_balance: float = 10_000.0
    timeframes: tuple[str, ...] = ("15min", "1h", "4h")
    timeframe_weights: tuple[float, ...] = (0.5, 0.3, 0.2)
    signal_threshold: float = 0.25
    risk: RiskSettings = field(default_factory=RiskSettings)

    @classmethod
    def from_env(cls) -> Settings:
        timeframes = _env_list("APEX_TIMEFRAMES", "15min,1h,4h")
        default_weights = cls.timeframe_weights if len(timeframes) == 3 else (1.0,) * len(timeframes)
        weights = tuple(
            float(w) for w in _env_list("APEX_TIMEFRAME_WEIGHTS", ",".join(map(str, default_weights)))
        )
        if len(weights) != len(timeframes):
            raise ValueError("APEX_TIMEFRAME_WEIGHTS must have one weight per timeframe")
        return cls(
            broker=os.getenv("APEX_BROKER", "paper").lower(),
            data_dir=os.getenv("APEX_DATA_DIR", "data"),
            starting_balance=float(os.getenv("APEX_STARTING_BALANCE", "10000")),
            timeframes=timeframes,
            timeframe_weights=weights,
            signal_threshold=float(os.getenv("APEX_SIGNAL_THRESHOLD", "0.25")),
        )
