"""The live brake: real money sits out a strategy that is losing on a market."""

import pandas as pd

from apex import brake
from apex.autobot import AutoBot
from apex.config import RiskSettings
from apex.live import LiveAccount
from apex.signals import SignalEngine

T0 = pd.Timestamp("2026-06-01", tz="UTC")


def _trades(results, symbol="BTCUSD", strategy="Indicator rules", start=T0):
    """One trade a day, each risking 10 (stop 5 away, volume 2)."""
    return [
        {"symbol": symbol, "strategy": strategy, "entry": 100.0, "stop": 99.0, "stop0": 95.0, "volume": 2.0,
         "usd": 1.0, "pnl": 10.0 * r, "time": (start + pd.Timedelta(days=i)).isoformat(),
         "exit_time": (start + pd.Timedelta(days=i, hours=5)).isoformat()}
        for i, r in enumerate(results)
    ]  # fmt: skip


LOSING = [-1] * 11 + [3] + [-1] * 2 + [1]  # 15 trades, -9R


def _until(closed, now, symbol="BTCUSD", strategy="Indicator rules"):
    return brake.paused_until(closed, symbol, strategy, now)


def test_it_pauses_for_30_days_after_a_losing_run():
    closed = _trades(LOSING)
    end = pd.Timestamp(closed[-1]["exit_time"])
    assert _until(closed, end) == end + pd.Timedelta(days=30)
    assert _until(closed, end + pd.Timedelta(days=30)) is None
    assert [p["symbol"] for p in brake.paused(closed, end)] == ["BTCUSD"]


def test_it_needs_enough_trades_and_a_big_enough_loss():
    now = T0 + pd.Timedelta(days=20)
    assert _until(_trades([-1] * 14), now) is None
    assert _until(_trades([-1] * 10 + [1, 1, 1, 0, 0]), now) is None  # -7R


def test_other_markets_strategies_and_voided_trades_do_not_count():
    closed = _trades(LOSING)
    now = pd.Timestamp(closed[-1]["exit_time"])
    assert _until(closed, now, symbol="XAUUSD") is None
    assert _until(closed, now, strategy="Learning model") is None
    assert _until([*closed[:-1], {**closed[-1], "voided": True}], now) is None


def test_practice_losses_during_the_pause_do_not_extend_it():
    closed = _trades(LOSING)
    end = pd.Timestamp(closed[-1]["exit_time"])
    during = _trades([-1] * 20, start=end + pd.Timedelta(hours=1))
    assert _until(closed + during, end + pd.Timedelta(days=25)) == end + pd.Timedelta(days=30)
    assert _until(closed + during, end + pd.Timedelta(days=31)) is None


def test_the_bot_keeps_practising_but_real_money_does_not_copy(tmp_path, trending, monkeypatch):
    bot = AutoBot(
        fetch=lambda s: (trending, {}), engine=SignalEngine(), risk=RiskSettings(), path=tmp_path / "b"
    )
    bot.configure(enabled=True, symbols=["TREND"])
    until = trending.index[-1] + pd.Timedelta(days=9)
    monkeypatch.setattr(brake, "paused_until", lambda *a: until)
    bot.step(trending.index[-1] + pd.Timedelta("16min"))
    t = bot.state["open"][0]
    assert t["paused_until"] == until.isoformat()

    acc = LiveAccount(tmp_path / "live.json")
    a = {"copy": True, "kind": "real", "allow_real": True, "top_only": True}
    gold = {"symbol": "XAUUSD", "score": 0.7}
    assert acc.wants(a, gold)
    assert not acc.wants(a, {**gold, "paused_until": t["paused_until"]})
    assert acc.wants({**a, "kind": "demo"}, {**gold, "paused_until": t["paused_until"]})
