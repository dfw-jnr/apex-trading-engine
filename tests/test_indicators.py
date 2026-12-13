import numpy as np
import pandas as pd
import pytest

from apex import indicators as ind


def test_sma_and_ema_basic():
    s = pd.Series([1, 2, 3, 4, 5], dtype=float)
    assert ind.sma(s, 3).tolist()[2:] == [2.0, 3.0, 4.0]
    assert np.isnan(ind.sma(s, 3).iloc[1])
    assert ind.ema(s, 2).iloc[-1] == pytest.approx(4.5062, rel=1e-3)


def test_wma_weights_recent_bars_more():
    s = pd.Series([1, 2, 3], dtype=float)
    assert ind.wma(s, 3).iloc[-1] == pytest.approx((1 * 1 + 2 * 2 + 3 * 3) / 6)


def test_rsi_bounds_and_extremes(sample):
    r = ind.rsi(sample["close"]).dropna()
    assert r.between(0, 100).all()
    rising = pd.Series(np.arange(1, 50, dtype=float))
    assert ind.rsi(rising).iloc[-1] == 100.0


def test_atr_is_positive(sample):
    assert (ind.atr(sample).dropna() > 0).all()


def test_bollinger_contains_mid(sample):
    bb = ind.bollinger(sample["close"]).dropna()
    assert (bb["upper"] >= bb["mid"]).all() and (bb["mid"] >= bb["lower"]).all()


def test_trend_indicators_agree_on_uptrend(trending):
    assert ind.supertrend(trending).iloc[-1] == 1
    assert ind.parabolic_sar(trending).iloc[-1] < trending["close"].iloc[-1]
    a = ind.adx(trending).iloc[-1]
    assert a["plus_di"] > a["minus_di"]


def test_ichimoku_spans_have_no_lookahead(sample):
    """Changing a future bar must not change today's cloud."""
    base = ind.ichimoku(sample)
    altered = sample.copy()
    altered.iloc[-1, altered.columns.get_loc("high")] *= 2
    after = ind.ichimoku(altered)
    pd.testing.assert_series_equal(base["span_a"].iloc[:-1], after["span_a"].iloc[:-1])


def test_mfi_and_cmf_ranges(sample):
    assert ind.mfi(sample).dropna().between(0, 100).all()
    assert ind.cmf(sample).dropna().between(-1, 1).all()
