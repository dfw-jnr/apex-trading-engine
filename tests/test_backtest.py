from apex.backtest import Backtester
from apex.signals import SignalEngine


def test_backtest_runs_and_reports(sample):
    result = Backtester().run(sample, "TEST")
    m = result.metrics()
    assert m["trades"] == len(result.trades) > 0
    assert len(result.equity_curve) > 0
    assert m["max_drawdown_pct"] <= 0
    assert 0 <= m["win_rate_pct"] <= 100


def test_backtest_profits_in_clean_trend(trending):
    bt = Backtester(engine=SignalEngine(("15min", "1h"), (0.6, 0.4)))
    m = bt.run(trending).metrics()
    assert m["total_return_pct"] > 0


def test_costs_reduce_returns(sample):
    free = Backtester().run(sample).metrics()["final_equity"]
    costly = Backtester(spread=0.0005).run(sample).metrics()["final_equity"]
    assert costly < free


def test_backtest_is_deterministic(sample):
    a = Backtester().run(sample).metrics()
    b = Backtester().run(sample).metrics()
    assert a == b
