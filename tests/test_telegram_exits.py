import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from telegram_exits import STYLES, follow, reach, sent_signals  # noqa: E402

NOW = STYLES["entry after TP1 (now)"]


def run(rows, stops, d=1):
    """Candles (low, high, close) in R from an entry at 100 with a stop distance of 10."""
    lo, h, c = (100 + d * 10 * np.array(x, dtype=float) for x in zip(*rows, strict=True))
    if d < 0:
        lo, h = h, lo
    o = np.r_[100.0, c[:-1]]
    return follow(h, lo, c, o, d, 100.0, 10.0, 0, len(rows) - 1, stops)


@pytest.mark.parametrize("d", [1, -1])
def test_back_to_entry_and_then_all_the_way(d):
    rows = [(-0.2, 0.6, 0.5), (-0.1, 0.5, 0.2), (0.1, 2.6, 2.5)]
    k, r, hit, how = run(rows, NOW, d)
    assert (k, hit, how) == (1, 1, "moved stop") and r == pytest.approx(0.1)
    k, r, hit, how = run(rows, STYLES["entry after TP2"], d)
    assert (k, hit, how) == (2, 5, "all targets") and r == pytest.approx(1.5)


def test_the_full_loss_a_later_stop_costs():
    rows = [(-0.2, 0.6, 0.5), (-1.1, 0.5, -1)]
    assert run(rows, NOW)[1] == pytest.approx(0.1)
    assert run(rows, STYLES["never moved"])[1] == pytest.approx(0.1 - 0.8)


def test_the_stop_counts_first_and_what_is_left_closes_at_the_end():
    assert run([(-1, 3, 0)], NOW)[1:] == (-1, 0, "stop")
    assert run([(0.1, 0.6, 0.5), (0.2, 0.7, 0.4)], NOW)[1:] == (pytest.approx(0.1 + 0.8 * 0.4), 1, "end")


def test_reach_and_one_post_per_run():
    h, lo = np.array([101.0, 116, 101]), np.array([99.0, 100, 74])
    assert reach(h, lo, 1, 100, 10, 0, 2) == 3 and reach(h, lo, -1, 100, 10, 0, 2) == 5
    assert reach(h, lo, 1, 100, 10, 3, 2) == 0
    sig = np.array([1, 1, 1, 0, 1, -1, -1])
    assert list(sent_signals(sig, np.array([0.3, 0.6, 0.9, 0, 0.2, 0.5, 0.5]))) == [1, 5]
