import pandas as pd
import pytest

from apex.config import RiskSettings
from apex.risk import LossProtection, PositionSizer, kelly_fraction


def test_kelly_formula():
    assert kelly_fraction(0.6, 1.0) == pytest.approx(0.2)
    assert kelly_fraction(0.5, 2.0) == pytest.approx(0.25)
    assert kelly_fraction(0.3, 1.0) == 0.0  # negative edge -> no bet


@pytest.mark.parametrize("w, r", [(-0.1, 1), (1.1, 1), (0.5, 0)])
def test_kelly_rejects_bad_input(w, r):
    with pytest.raises(ValueError):
        kelly_fraction(w, r)


def test_sizer_caps_risk():
    sizer = PositionSizer(RiskSettings(max_risk_per_trade=0.01))
    vol = sizer.volume(equity=10_000, entry=100, stop=99)
    assert vol * 1 == pytest.approx(100)  # risking 1% = 100 cash over a 1.0 stop


def test_sizer_stops_trading_without_edge():
    sizer = PositionSizer(RiskSettings(min_trades_for_kelly=10))
    losing_history = [-100.0] * 8 + [50.0] * 2
    assert sizer.risk_fraction(losing_history) == 0.0
    assert sizer.volume(10_000, 100, 99, losing_history) == 0.0


def test_sizer_zero_stop_distance():
    assert PositionSizer().volume(10_000, 100, 100) == 0.0


def test_daily_loss_limit():
    guard = LossProtection(RiskSettings(daily_loss_limit=0.05))
    t = pd.Timestamp("2025-01-01 09:00", tz="UTC")
    guard.on_bar(t, 10_000)
    assert guard.can_trade(9_600)[0]
    assert not guard.can_trade(9_400)[0]
    guard.on_bar(t + pd.Timedelta(days=1), 9_400)  # new day resets the limit
    assert guard.can_trade(9_400)[0]


def test_max_drawdown_halts():
    guard = LossProtection(RiskSettings(max_drawdown=0.1, daily_loss_limit=1))
    t = pd.Timestamp("2025-01-01", tz="UTC")
    guard.on_bar(t, 10_000)
    guard.on_bar(t + pd.Timedelta(days=2), 8_900)
    ok, reason = guard.can_trade(8_900)
    assert not ok and "drawdown" in reason


def test_losing_streak_cooldown():
    guard = LossProtection(RiskSettings(max_consecutive_losses=3, cooldown_bars=2))
    t = pd.Timestamp("2025-01-01", tz="UTC")
    guard.on_bar(t, 10_000)
    for _ in range(3):
        guard.on_trade_closed(-10)
    assert not guard.can_trade(10_000)[0]
    guard.on_bar(t, 10_000)
    guard.on_bar(t, 10_000)
    assert guard.can_trade(10_000)[0]
