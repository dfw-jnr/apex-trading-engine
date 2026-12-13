import pandas as pd
import pytest

from apex.signals import BUY, HOLD, SELL, VOTES, SignalEngine, indicator_votes


def test_at_least_27_indicators():
    assert len(VOTES) >= 27


def test_votes_are_minus_one_zero_or_one(sample):
    votes = indicator_votes(sample)
    assert set(pd.unique(votes.to_numpy().ravel())) <= {-1, 0, 1}


def test_uptrend_produces_buy(trending):
    out = SignalEngine(("15min", "1h"), (0.6, 0.4)).evaluate(trending)
    assert out["signal"].iloc[-1] == BUY


def test_downtrend_produces_sell(trending):
    falling = trending.iloc[::-1].copy()
    falling.index = trending.index
    out = SignalEngine(("15min", "1h"), (0.6, 0.4)).evaluate(falling)
    assert out["signal"].iloc[-1] == SELL


def test_signals_have_no_lookahead(sample):
    """The signal at bar i must be the same whether or not later bars exist."""
    engine = SignalEngine()
    full = engine.evaluate(sample)
    cut = engine.evaluate(sample.iloc[:2000])
    common = cut.index[-300:]
    pd.testing.assert_series_equal(full.loc[common, "signal"], cut.loc[common, "signal"])
    pd.testing.assert_series_equal(full.loc[common, "score"], cut.loc[common, "score"])


def test_latest_is_json_friendly(sample):
    latest = SignalEngine().latest(sample)
    assert latest["signal"] in (BUY, SELL, HOLD)
    assert len(latest["votes"]) == len(VOTES)
    assert -1 <= latest["score"] <= 1


def test_invalid_config():
    with pytest.raises(ValueError):
        SignalEngine(("15min",), (0.5, 0.5))
    with pytest.raises(ValueError):
        SignalEngine(threshold=0)
