"""The 25 smart-money ideas as numbers (apex.ict): used for testing and learning, never for trading."""

import numpy as np
import pandas as pd
import pytest

from apex import ict
from apex.data import generate_sample


def _bars(rows, start="2026-01-05 15:00"):
    idx = pd.date_range(start, periods=len(rows), freq="15min", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx, dtype=float).assign(
        volume=1.0
    )


def _flat(n, price=100.0):
    return [(price, price + 0.5, price - 0.5, price + (0.1 if i % 2 else -0.1)) for i in range(n)]


def test_past_candles_never_change(sample):
    peer = generate_sample(bars=3000, seed=9)
    full = ict.features(sample, peer)
    for cut in (900, 2111):
        part = ict.features(sample.iloc[:cut], peer.iloc[:cut])
        pd.testing.assert_frame_equal(full.iloc[:cut], part)


def test_every_idea_points_up_down_or_nowhere(sample):
    s = ict.signals(sample, generate_sample(bars=3000, seed=9))
    assert list(s) == list(ict.NAMES)
    assert set(np.unique(s.to_numpy())) <= {-1, 0, 1}
    assert all(
        (s[k] == 1).any() and (s[k] == -1).any()
        for k in ("fvg", "ifvg", "ob", "breaker", "bos", "cisd", "smt")
    )
    assert (s["bsl"] <= 0).all() and (s["ssl"] >= 0).all()


def test_the_ideas_mirror(sample):
    """Upside-down prices must give upside-down signals: neither side is favoured."""
    top = 2 * sample["high"].max()
    flipped = pd.DataFrame(
        {"open": top - sample["open"], "high": top - sample["low"], "low": top - sample["high"],
         "close": top - sample["close"], "volume": sample["volume"]}
    )  # fmt: skip
    a, b = ict.signals(sample), ict.signals(flipped)
    for k in ict.NAMES:
        other = {"bsl": "ssl", "ssl": "bsl"}.get(k, k)
        assert (a[k] == -b[other]).mean() > 0.995, k


def test_displacement_and_gap_then_retest():
    rows = [*_flat(30), (100, 104, 99.9, 103.9), (103.9, 105, 103, 104.5), (104.5, 104.6, 102, 103.2)]
    s = ict.signals(_bars(rows))
    assert s["displacement"].iloc[30] == 1
    assert s["fvg"].iloc[31] == 0  # the gap (100.5 to 103) is only born here
    assert s["fvg"].iloc[32] == 1  # price came back into it and held


def test_smt_needs_the_sister_market_to_hold():
    rows = [*_flat(30), (100, 100.2, 98, 99)]
    quiet, same = _bars(_flat(31)), _bars(rows)
    assert ict.signals(_bars(rows), quiet)["smt"].iloc[-1] == 1
    assert ict.signals(_bars(rows), same)["smt"].iloc[-1] == 0


@pytest.mark.parametrize("gap_hours, name", [(1, "ndog"), (49, "nwog")])
def test_opening_gaps_pull_until_filled(gap_hours, name):
    before = _bars(_flat(30), start="2026-01-09 14:30")  # ends at 22:00 GMT, 17:00 in New York
    open_ = before.index[-1] + pd.Timedelta(minutes=15) + pd.Timedelta(hours=gap_hours)
    after = _bars([*_flat(5, 97.0), (97, 100.2, 96.9, 100)], start=open_)
    s = ict.signals(pd.concat([before, after]))[name]
    assert (s.iloc[30:35] == 1).all()  # opened lower: the gap above draws price up
    assert s.iloc[35] == 0  # filled
