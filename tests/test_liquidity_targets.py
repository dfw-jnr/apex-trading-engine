import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from liquidity_targets import next_levels  # noqa: E402


def walk(n=3000, seed=4) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    c = 1000 + np.cumsum(rng.normal(0, 1, n))
    o = np.r_[1000, c[:-1]]
    w = np.abs(rng.normal(0, 0.6, (2, n)))
    index = pd.date_range("2026-01-05", periods=n, freq="15min", tz="UTC")
    rows = {"open": o, "high": np.maximum(o, c) + w[0], "low": np.minimum(o, c) - w[1], "close": c}
    return pd.DataFrame(rows, index=index).assign(volume=1.0)


def test_levels_are_untouched_beyond_the_floor_and_known_in_time():
    b = walk()
    i = np.arange(500, 2900, 60)
    d = np.where(np.arange(len(i)) % 2, 1, -1)
    c = b["close"].to_numpy()
    floor = c[i][:, None] + d[:, None] * np.array([1.0, 5.0])
    full = next_levels(b, i, d, floor)
    assert np.isfinite(full).mean() > 0.5
    ok = np.isfinite(full)
    assert (((full - floor) * d[:, None])[ok] >= 0).all()
    assert ((full[:, 1] - full[:, 0]) * d)[ok.all(axis=1)].min() >= 0  # a farther floor, a farther level
    for q in (10, 25, 39):  # later candles change nothing
        cut = next_levels(b.iloc[: i[q] + 1], i[: q + 1], d[: q + 1], floor[: q + 1])
        np.testing.assert_allclose(cut, full[: q + 1])
