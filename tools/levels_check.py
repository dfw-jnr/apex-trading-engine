"""Is the gold result at yesterday's high and low real, or luck and gold's own trend?

    python tools/levels_check.py XAUUSD --bars 99999            # MetaTrader's own prices
    python tools/levels_check.py XAUUSD --folder prices         # prices/XAUUSD.csv

Takes the settings picked by tools/strategy_review.py (with the 4h trend, 07-20 GMT, stop 2 ATR beyond
the level, target 3R) and compares them with random trades: the same number, the same way, within 20
days, with the 4h trend, in the same hours and with the same size of stop. Reads prices only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from strategy_review import SPLIT, day_t, flips, outcomes  # noqa: E402

from apex import daily_levels  # noqa: E402
from apex.data import load_csv, resample  # noqa: E402
from apex.providers import typical_spread  # noqa: E402
from apex.signals import SignalEngine  # noqa: E402

DRAWS = 200


def trades(b, atr, trend, kind, buffer, reward, spread, hours=(7, 20), day="ny") -> pd.DataFrame:
    if kind == daily_levels.BOTH:
        t = daily_levels.both_ways(b, buffer, day=day)
    else:
        t = daily_levels.setups(b, daily_levels.Rules(day=day, buffer_atr=buffer))
        t = t[t["kind"] == kind]
    t = t[t["i"] + 1 < len(b)]
    hour, i = b.index.hour.to_numpy(), t["i"].to_numpy()
    t = t[(trend[i] == t["dir"].to_numpy()) & (hour[i] >= hours[0]) & (hour[i] < hours[1])]
    o = b["open"].to_numpy(dtype=float)
    i, d, stop = t["i"].to_numpy(), t["dir"].to_numpy(), t["stop"].to_numpy(dtype=float)
    e = o[i + 1]
    dist = (e - stop) * d
    end, res = outcomes(b, i, d, stop, e + d * reward * dist, atr, False)
    ok = (dist > 2 * spread) & np.isfinite(res)
    i, d, dist = i[ok], d[ok], dist[ok]
    at, r = flips(o, i, d, dist, end[ok], res[ok], spread)
    k = np.searchsorted(i, at)
    return pd.DataFrame({"i": at, "dir": d[k], "size": dist[k] / atr[at], "r": r})


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("market")
    p.add_argument("--folder")
    p.add_argument("--bars", type=int, default=60_000)
    a = p.parse_args()
    if a.folder:
        df = load_csv(Path(a.folder) / f"{a.market}.csv")
    else:
        from apex.providers import fetch_mt5

        df = fetch_mt5(a.market, bars=a.bars).iloc[:-1]
    b = resample(df, "15min")
    ev = SignalEngine().evaluate(df).reindex(b.index)
    atr, trend = ev["atr"].to_numpy(), np.sign(ev["score_4h"].fillna(0).to_numpy())
    spread = typical_spread(a.market, float(b["close"].median()))
    o, hour, cut = b["open"].to_numpy(dtype=float), b.index.hour.to_numpy(), int(len(b) * SPLIT)
    rng = np.random.default_rng(0)
    print(f"{a.market}: {len(b):,} candles {b.index[0].date()} to {b.index[-1].date()}, spread {spread:g}")
    for kind in (daily_levels.CLOSE, daily_levels.BOTH):
        t = trades(b, atr, trend, kind, 2.0, 3.0, spread)
        r, at = t["r"].to_numpy(), t["i"].to_numpy()
        new = at >= cut
        print(
            f"\n== {kind}: {len(t)} trades, {r.sum():+.1f}R, newest 30%: {new.sum()} trades {r[new].sum():+.1f}R"
        )
        print("   by year:", t.groupby(b.index[at].year)["r"].agg(["size", "sum"]).round(1).to_dict("index"))
        print("   by way:", t.groupby("dir")["r"].agg(["size", "sum"]).round(1).to_dict("index"))
        print(
            f"   t-value {day_t(r, b.index.normalize().asi8[at]):.2f}, without the best 5: {np.sort(r)[:-5].sum():+.1f}R"
        )
        allowed = {d: np.flatnonzero((trend == d) & (hour >= 7) & (hour < 20) & (atr > 0)) for d in (1, -1)}
        pick = np.empty((len(t), DRAWS), dtype=int)
        for q, (i, d) in enumerate(zip(at, t["dir"], strict=True)):
            pool = allowed[d]
            lo, hi = np.searchsorted(pool, [i - 20 * 96, i + 20 * 96])
            pick[q] = pool[rng.integers(lo, hi, DRAWS)]
        i = np.minimum(pick.ravel(), len(b) - 2)
        d = np.repeat(t["dir"].to_numpy(), DRAWS)
        dist = np.repeat(t["size"].to_numpy(), DRAWS) * atr[i]
        e = o[i + 1]
        _, res = outcomes(b, i, d, e - d * dist, e + d * 3.0 * dist, atr, False)
        x = (res - spread / dist).reshape(len(t), DRAWS)
        for label, sel in (("all", np.ones(len(t), bool)), ("older", ~new), ("newest", new)):
            s = np.nansum(x[sel], axis=0)
            print(f"   random trades, {label}: average {s.mean():+.1f}R, 95% of them below {np.quantile(s, 0.95):+.1f}R, "
                  f"the rule {r[sel].sum():+.1f}R beats {np.mean(s < r[sel].sum()):.0%}")  # fmt: skip
        print("   nearby settings, older / newest:")
        for bu in (1.0, 1.5, 2.0, 2.5, 3.0):
            row = []
            for tg in (2.0, 3.0, 4.0):
                u = trades(b, atr, trend, kind, bu, tg, spread)
                n = u["i"].to_numpy() >= cut
                row.append(f"{tg:g}R {u['r'][~n].sum():+.0f} / {u['r'][n].sum():+.0f}")
            print(f"     stop {bu} ATR: " + "   ".join(row))
        for label, kw in (("all hours", {"hours": (0, 24)}), ("day from midnight GMT", {"day": "utc"})):
            u = trades(b, atr, trend, kind, 2.0, 3.0, spread, **kw)
            n = u["i"].to_numpy() >= cut
            print(f"     {label}: {u['r'][~n].sum():+.0f} / {u['r'][n].sum():+.0f}")


if __name__ == "__main__":
    main()
