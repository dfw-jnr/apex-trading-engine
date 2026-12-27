import numpy as np
import pandas as pd

from apex import daily_levels as dl

RULES = dl.Rules(day="utc", min_reward_r=0.5)


def bars(day2: list[tuple[float, float, float, float]]) -> pd.DataFrame:
    """A first day ranging from 90 to 110, then the given candles, then quiet ones."""
    one = [(100.0, 101.0, 99.0, 100.0)] * 96
    one[10] = (100.0, 110.0, 99.0, 100.0)
    one[20] = (100.0, 101.0, 90.0, 100.0)
    c = day2[-1][3]
    rows = one + day2 + [(c, c + 0.5, c - 0.5, c)] * (96 - len(day2))
    index = pd.date_range("2026-01-05", periods=len(rows), freq="15min", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=index).assign(volume=1.0)


def flip(b: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "open": 200 - b.open,
            "high": 200 - b.low,
            "low": 200 - b.high,
            "close": 200 - b.close,
            "volume": 1.0,
        }
    )


UP = (100.0, 109.0, 100.0, 108.0)


def test_failed_break_targets_the_other_side_of_yesterday():
    b = bars([UP, (108.0, 112.0, 107.0, 108.0)])
    t = dl.setups(b, RULES).iloc[0]
    assert (t.i, t.dir, t.kind) == (97, -1, dl.FAILED)
    assert t.stop > 112 and t.target == 90


def test_break_and_retest_waits_for_the_level_to_hold():
    b = bars([UP, (108.0, 115.0, 108.0, 114.0), (114.0, 118.0, 113.0, 117.0), (117.0, 117.0, 110.0, 113.0)])
    t = dl.setups(b, RULES)
    t = t[t.kind == dl.RETEST].iloc[0]
    assert (t.i, t.dir) == (99, 1) and t.stop < 110


def test_a_bullish_close_beyond_is_bought_straight_away_and_once():
    b = bars([UP, (108.0, 115.0, 108.0, 114.0), (114.0, 118.0, 113.0, 117.0)])
    t = dl.setups(b, RULES)
    assert list(t.i) == [97] and t.kind[0] == dl.CLOSE and t.dir[0] == 1
    assert t.stop[0] < 108


def test_a_red_close_beyond_is_not_bought():
    b = bars([UP, (114.0, 115.0, 110.5, 111.0), (111.0, 111.2, 110.2, 110.5)])
    assert dl.setups(b, RULES).empty


def test_the_low_mirrors_the_high():
    for day in ([UP, (108.0, 112.0, 107.0, 108.0)],
                [UP, (108.0, 115.0, 108.0, 114.0), (114.0, 118.0, 113.0, 117.0), (117.0, 117.0, 110.0, 113.0)]):  # fmt: skip
        b = bars(day)
        a, z = dl.setups(b, RULES), dl.setups(flip(b), RULES)
        assert list(a.i) == list(z.i) and list(a.dir) == [-d for d in z.dir]
        assert np.allclose(a.stop, 200 - z.stop)


def test_signals_never_change_when_later_candles_arrive():
    rng = np.random.default_rng(3)
    c = 100 + np.cumsum(rng.normal(0, 0.4, 2000))
    o = np.r_[100, c[:-1]]
    index = pd.date_range("2026-01-05", periods=2000, freq="15min", tz="UTC")
    b = pd.DataFrame(
        {"open": o, "high": np.maximum(o, c) + 0.2, "low": np.minimum(o, c) - 0.2, "close": c, "volume": 1.0},
        index=index,
    )
    full = dl.setups(b)
    assert len(full) > 5
    for n in (700, 1111, 1500):
        part = dl.setups(b.iloc[:n])
        pd.testing.assert_frame_equal(part, full[full.i < n].reset_index(drop=True), check_dtype=False)


def test_results_pay_the_spread_and_take_the_stop_first():
    b = bars([UP, (108.0, 112.0, 107.0, 108.0), (108.0, 113.0, 89.0, 100.0)])
    r = dl.results(b, dl.setups(b, RULES), spread=0.5)
    assert r.r[0] < -1


def test_both_ways_buys_the_close_above_and_sells_the_close_back_under():
    b = bars([UP, (108.0, 115.0, 108.0, 114.0), (114.0, 114.5, 107.0, 108.0)])
    t = dl.both_ways(b, day="utc")
    assert list(t.i) == [97, 98] and list(t.dir) == [1, -1]
    assert t.stop[0] < 108 and np.isnan(t.other[0])
    assert t.stop[1] > 114.5 and t.other[1] == 90
    z = dl.both_ways(flip(b), day="utc")
    assert list(z.i) == [97, 98] and list(z.dir) == [-1, 1] and z.other[1] == 110


def test_both_ways_never_changes_when_later_candles_arrive():
    rng = np.random.default_rng(4)
    c = 100 + np.cumsum(rng.normal(0, 0.4, 1500))
    o = np.r_[100, c[:-1]]
    index = pd.date_range("2026-01-05", periods=1500, freq="15min", tz="UTC")
    b = pd.DataFrame({"open": o, "high": np.maximum(o, c) + 0.2, "low": np.minimum(o, c) - 0.2, "close": c, "volume": 1.0}, index=index)  # fmt: skip
    full = dl.both_ways(b)
    assert len(full) > 10
    for n in (700, 1111):
        pd.testing.assert_frame_equal(dl.both_ways(b.iloc[:n]), full[full.i < n].reset_index(drop=True))
