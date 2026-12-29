import numpy as np
import pandas as pd
import pytest

from apex import asia_gap as ag


def walk(n=9000, seed=2) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    c = 1000 + np.cumsum(rng.standard_t(3, n))
    o = np.r_[1000, c[:-1]]
    w = np.abs(rng.normal(0, 0.3, (2, n)))
    index = pd.date_range("2026-02-02", periods=n, freq="5min", tz="UTC")  # over the clock change
    rows = {"open": o, "high": np.maximum(o, c) + w[0], "low": np.minimum(o, c) - w[1], "close": c}
    return pd.DataFrame(rows, index=index).assign(volume=1.0)


# (open, high, low, close) with a gap marked from 100 to 102, and a 4-hour gap below that starts at 90
CANDLES = [
    (97, 98, 96, 97), (97, 98, 96, 97),
    (97, 99, 96, 98),  # the session starts
    (98, 101, 98, 100.5),  # up into the gap
    (100.5, 101.5, 99, 99.8),  # closes out, but it is a small candle
    (99.8, 100, 97, 97.5),  # displacement: the entry
    (97.5, 98, 96, 97),
]  # fmt: skip


def sells(rows=CANDLES, known=1, start=2, **changes):
    a = np.array(rows, dtype=float).T
    n = len(rows)
    k = {"top": 110.0, "bottom": 88.0, "body": 1.0} | changes
    return ag._sells(
        *a, np.ones(n), np.arange(n) >= start, [(known, -1, 100.0, 102.0)], [(0, 1, 91.0, 93.0)],
        [(0, 1, 89.0, 90.0)], np.full(n, k["top"]), np.full(n, k["bottom"]), k["body"], 1440,
    )  # fmt: skip


def test_the_trade_in_the_video():
    (s,) = sells()
    assert (s.i, s.dir, s.stop) == (5, -1, pytest.approx(101.6))
    assert (s.gap4, s.gap1, s.day) == (90, 93, 88)
    assert s.eq_ok  # 97.5 is just under the middle, 99: close enough
    assert not sells(top=120.0)[0].eq_ok  # the middle is 104 now


def test_a_small_candle_counts_only_when_displacement_is_not_asked_for():
    assert [s.i for s in sells(body=0.0)] == [4]


def test_no_trade_without_the_gap_on_the_chart_at_the_start():
    assert sells(known=3) == []  # left after the session began
    assert sells(start=4) == []  # price was already in it before the session


def test_a_close_through_the_gap_kills_it():
    rows = list(CANDLES)
    rows[4] = (100.5, 103, 100, 102.5)
    rows[5] = (102.5, 103, 97, 97.5)
    assert sells(rows) == []


def test_big_candles_start_at_18_new_york_in_winter_and_summer():
    b = walk()
    first = ag.ny(b.index)[ag.big_candles(b, 240)["known"].to_numpy()[:-1]]
    assert set(first.hour) <= {2, 6, 10, 14, 18, 22}


def test_buys_mirror_sells():
    b = walk()
    f = pd.DataFrame(
        {"open": 2000 - b.open, "high": 2000 - b.low, "low": 2000 - b.high, "close": 2000 - b.close}
    ).assign(volume=1.0)
    a, z = ag.setups(b, 29 * 60, 0.5), ag.setups(f, 29 * 60, 0.5)
    assert len(a) > 10 and {s.dir for s in a} == {1, -1}
    assert sorted((s.i, s.dir) for s in a) == sorted((s.i, -s.dir) for s in z)


def test_setups_never_change_when_later_candles_arrive():
    b = walk()
    full = ag.setups(b, 29 * 60, 0.5)
    for n in (4000, 5433, 7777):
        got = ag.setups(b.iloc[:n], 29 * 60, 0.5)
        assert repr(got) == repr([s for s in full if s.i < n]) and got
