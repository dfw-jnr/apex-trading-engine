"""The break-of-structure test tool tells a valid break from an invalid one."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import bos_test  # noqa: E402

from apex import structure  # noqa: E402


def candles(points, steps=5):
    c = np.concatenate(
        [np.linspace(a, b, steps, endpoint=False) for a, b in zip(points, points[1:], strict=False)]
    )
    o = np.concatenate([[points[0]], c[:-1]])
    return o, np.maximum(o, c) + 0.1, np.minimum(o, c) - 0.1, c


def test_break_after_a_sweep_is_valid_and_the_next_one_is_not():
    # high 110, low 104, higher high 114 (the sweep), break; lower high 106, break again
    o, h, lo, c = candles([100, 110, 104, 114, 98, 106, 90, 91])
    found = structure.breaks(o, h, lo, c, np.full(len(c), 1.0), 3)
    assert [f[1] for f in found] == [True, False]
    assert h[found[0][2]] > 113


def test_stop_counts_when_a_candle_touches_both():
    o, h, lo, c = (np.array(x, float) for x in ([10, 10], [10, 12], [10, 5], [10, 9]))
    assert bos_test.play(o, h, lo, c, 0, 10, 11, 8, 1) == (-1.0, 1)


def test_external_high_and_low_hold_until_price_closes_through():

    o, h, lo, c = candles([100, 110, 104, 114, 98, 106, 100, 108, 90])
    trend, top, low = structure.external(h, lo, c, 4)
    drop = 5 * 4  # the candle at 98
    assert trend[drop] == -1 and h[top[drop]] > 113 and lo[low[drop]] < 98.5
    assert set(trend[drop:]) == {-1}  # the swings between 98 and 108 are internal
    assert lo[low[-1]] < 98
