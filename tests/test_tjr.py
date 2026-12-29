import numpy as np
import pandas as pd
import pytest

from apex import tjr


def frame(rows, start="2026-03-02 14:00") -> pd.DataFrame:
    index = pd.date_range(start, periods=len(rows), freq="5min", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=index).assign(volume=1.0)


def walk(n=6000, seed=2) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    c = 1000 + np.cumsum(rng.normal(0, 1, n))
    o = np.r_[1000, c[:-1]]
    w = np.abs(rng.normal(0, 0.6, (2, n)))
    return frame(np.c_[o, np.maximum(o, c) + w[0], np.minimum(o, c) - w[1], c], "2026-01-05")


def sells(rows, high=110.0, low=90.0):
    b = frame(rows)
    a = [b[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close")]
    levels = [(0, "day", high, low)]
    return tjr._sells(*a, np.ones(len(b)), levels, np.zeros(len(b), bool), 12)


STORY = [
    (100, 102, 99, 101), (101, 104, 100, 103), (103, 104, 98, 100),  # a swing low at 98
    (100, 106, 99, 105), (105, 109, 104, 108),
    (108, 112, 105.8, 110),  # above 110: the sweep
    (110, 110.5, 103, 104), (104, 104.5, 96, 97),  # a close below 98: structure broken
    (97, 101, 96.5, 100), (100, 105, 99, 104),  # back past the middle of 112 and 96
    (104, 105.5, 100, 100.5),  # and down again, below the gap at 101: the entry
]  # fmt: skip


def test_the_story_step_by_step():
    turn, entry = sells(STORY)
    assert (turn.i, turn.entry_kind, turn.how) == (7, "confirmation", "structure")
    assert (entry.i, entry.entry_kind, entry.level) == (10, "continuation", "day")
    assert entry.sweep_stop > 112 and 105.5 < entry.near_stop < 106
    assert entry.targets == (90,)


def test_no_sweep_no_trade():
    assert sells(STORY, high=115.0) == []


def test_no_entry_on_the_first_touch_of_the_middle():
    assert [s.entry_kind for s in sells(STORY[:-1])] == ["confirmation"]


def test_buys_mirror_sells():
    b = walk()
    f = pd.DataFrame(
        {
            "open": 2000 - b.open,
            "high": 2000 - b.low,
            "low": 2000 - b.high,
            "close": 2000 - b.close,
            "volume": 1.0,
        }
    )
    a, z = tjr.setups(b), tjr.setups(f)
    assert len(a) > 20
    assert sorted((s.i, s.dir, s.entry_kind) for s in a) == sorted((s.i, -s.dir, s.entry_kind) for s in z)


def test_setups_never_change_when_later_candles_arrive():
    b = walk()
    peer = walk(seed=9)
    full = tjr.setups(b, peer)
    for n in (3000, 4321, 5555):
        assert tjr.setups(b.iloc[:n], peer.iloc[:n]) == [s for s in full if s.i < n]


def test_a_third_at_each_target_then_breakeven():
    b = frame([(100, 100, 100, 100), (100, 101, 99, 100), (100, 111, 100, 110), (110, 110, 99, 100)])
    a = [b[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close")]
    s = tjr.Setup(0, 1, "", "", "", 90, 90, (), False)
    assert tjr.result(a, s, 90.0, [110.0, 120.0, 130.0], 0.0, 3) == (3, pytest.approx(1 / 3))
    assert tjr.result(a, s, 99.5, [110.0], 0.1, 3)[1] == pytest.approx(-1.2)
