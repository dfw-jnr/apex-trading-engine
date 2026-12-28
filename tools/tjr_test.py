"""Does TJR's strategy (apex/tjr.py) make money on each market?

    python tools/tjr_test.py NAS100:SPX500:1.5 XAUUSD::0.2           # MetaTrader's own prices
    python tools/tjr_test.py BTCUSD:ETHUSD:15 --folder prices        # prices/BTCUSD.csv and so on

Each argument is market:sister market (for SMT):spread. Reads prices only. The versions are ranked on the
oldest 60% of the history and checked on the newest 40%. Results are in R, multiples of the amount risked.
"""

from __future__ import annotations

import argparse
import itertools
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from strategy_review import day_t  # noqa: E402

from apex import tjr  # noqa: E402
from apex.data import load_csv, resample  # noqa: E402
from apex.providers import typical_spread  # noqa: E402

SPLIT = 0.6
CLOSE = 16 * 60 + 45
WINDOWS = {"09:30-11:00": (570, 660), "09:30-12:00": (570, 720), "03:00-12:00": (180, 720)}
#          entry, stop, targets
TAUGHT = ("continuation", "sweep", "levels")


def trend_4h(b: pd.DataFrame) -> np.ndarray:
    """+1 while the last closed 4-hour candle is above its 20 average, -1 below."""
    c = b["close"].resample("4h").last().dropna()
    side = np.sign(c - c.ewm(span=20, adjust=False).mean())
    side.index = side.index + pd.Timedelta("4h")
    return side.reindex(b.index, method="ffill").fillna(0).to_numpy()


def random_twins(arr, trades, minute, day, last, spread, draws, rng) -> np.ndarray:
    """The same trades moved to a random other day at the same minute, same way, same size of stop, with the
    target where it paid on average: what the time of day and the direction alone would have made."""
    o = arr[0]
    by_minute = {m: np.flatnonzero(minute == m) for m in np.unique(minute[[t[0] for t in trades]])}
    total = np.zeros(draws)
    for i, d, risk, reward, _ in trades:
        pool = by_minute[minute[i]]
        near = pool[np.abs(pool - i) < 60 * 288]
        near = near[(near + 1 < len(o)) & (last[near] > near)]
        for q, j in enumerate(rng.choice(near, draws)):
            e = o[j + 1]
            s = tjr.Setup(int(j), d, "", "", "", 0, 0, (), False)
            total[q] += tjr.result(arr, s, e - d * risk, [e + d * reward * risk], spread, last[j])[1]
    return total


def market(job):
    symbol, df, peer, spread, base, draws = job
    b = resample(df, base)
    p = resample(peer, base) if peer is not None else None
    t = tjr.ny(b.index)
    minute = np.asarray(t.hour * 60 + t.minute)
    day = t.tz_localize(None).normalize().asi8
    n = len(b)
    # the last candle of each trade's day: 16:45, or the last one there is
    ends = pd.Series(np.where(minute < CLOSE, np.arange(n), -1)).groupby(day).transform("max").to_numpy()
    arr = tuple(b[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    trend, cut = trend_4h(b), int(n * SPLIT)
    found = [s for s in tjr.setups(b, p) if 180 <= minute[s.i] < 720 and s.i + 1 < ends[s.i]]
    rows, kept = [], {}
    memo: dict = {}

    def trade(q: int, stop_kind: str, target: str):
        key = (q, stop_kind, target)
        if key not in memo:
            s = found[q]
            stop = s.sweep_stop if stop_kind == "sweep" else s.near_stop
            e = arr[0][s.i + 1]
            risk = (e - stop) * s.dir
            memo[key] = None
            if risk > 3 * spread:
                if target == "levels":
                    goals = [x for x in s.targets if (x - e) * s.dir >= 0.5 * risk][:3]
                else:
                    goals = [e + s.dir * float(target[0]) * risk]
                if goals:
                    out, r = tjr.result(arr, s, stop, goals, spread, int(ends[s.i]))
                    memo[key] = (out, r, risk, float(np.mean([(g - e) * s.dir / risk for g in goals])))
        return memo[key]

    for kind, stop_kind, target in itertools.product(
        ("continuation", "confirmation"), ("sweep", "pullback"), ("levels", "2R", "3R")
    ):
        if kind == "confirmation" and stop_kind == "pullback":
            continue
        for (w, (a, z)), once, bias, smt in itertools.product(
            WINDOWS.items(), (True, False), ("any", "with"), (False, True)
        ):
            if smt and p is None:
                continue
            at, r, used, free, seen = [], [], [], -1, set()
            for q, s in enumerate(found):
                if s.entry_kind != kind or not a <= minute[s.i] < z or s.i < free:
                    continue
                if (smt and not s.smt) or (bias == "with" and trend[s.i] != s.dir):
                    continue
                if once and day[s.i] in seen:
                    continue
                x = trade(q, stop_kind, target)
                if x is None:
                    continue
                seen.add(day[s.i])
                free = x[0]
                at.append(s.i)
                r.append(x[1])
                used.append((s.i, s.dir, x[2], x[3], x[1]))
            at, r = np.array(at, dtype=int), np.array(r)
            old = at < cut
            taught = (kind, stop_kind, target) == TAUGHT and bias == "any" and not smt
            name = f"{kind}, stop {stop_kind}, target {target}, {w}" + ", one a day" * once
            name += ", with 4h trend" * (bias == "with") + ", SMT" * smt
            kept[name] = used
            rows.append({
                "market": symbol, "version": name, "taught": taught and once and w == "09:30-11:00",
                "n_old": int(old.sum()), "R_old": r[old].sum(), "t_old": day_t(r[old], day[at[old]]),
                "n_new": int((~old).sum()), "R_new": r[~old].sum(), "t_new": day_t(r[~old], day[at[~old]]),
                "win": 100 * (r > 0).mean() if len(r) else 0.0,
                "gross": sum(x[4] + spread / x[2] for x in used),
            })  # fmt: skip
    d = pd.DataFrame(rows)
    rng = np.random.default_rng(0)
    chosen = [d.index[d["taught"]][0]]
    ok = d[(d["n_old"] >= 40) & (d["R_old"] > 0)]
    if len(ok):
        chosen.append(ok["t_old"].idxmax())
    notes = []
    for k, label in zip(chosen, ("as taught", "best on the older part"), strict=False):
        used = kept[d["version"][k]]
        if used:
            x = random_twins(arr, used, minute, day, ends, spread, draws, rng)
            total = d["R_old"][k] + d["R_new"][k]
            notes.append(
                (label, k, f"random twins {x.mean():+.1f}R on average, beats {np.mean(x < total):.0%}")
            )
        else:
            notes.append((label, k, "no trades"))
    info = f"{symbol}: {n:,} {base} candles {b.index[0].date()} to {b.index[-1].date()}, newest part from {b.index[cut].date()}, spread {spread:g}"
    return symbol, d, notes, info


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("markets", nargs="+", help="market:sister:spread")
    p.add_argument("--folder")
    p.add_argument("--base", default="5min", help="candle size: 5min (his) or 15min (more history)")
    p.add_argument("--bars", type=int, default=99_999)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--draws", type=int, default=100)
    p.add_argument("--save")
    a = p.parse_args()

    def history(symbol: str) -> pd.DataFrame:
        if a.folder:
            return load_csv(Path(a.folder) / f"{symbol}.csv")
        from apex.providers import fetch_mt5

        return fetch_mt5(symbol, bars=a.bars, interval=a.base).iloc[:-1]

    jobs = []
    for m in a.markets:
        symbol, sister, spread = (m.split(":") + ["", ""])[:3]
        df = history(symbol)
        cost = float(spread or typical_spread(symbol, float(df["close"].median())))
        jobs.append((symbol, df, history(sister) if sister else None, cost, a.base, a.draws))
    show = ["n_old", "R_old", "t_old", "n_new", "R_new", "t_new", "win", "gross"]
    done = []
    with ProcessPoolExecutor(min(a.workers, len(jobs))) as pool:
        for _, d, notes, info in pool.map(market, jobs):
            done.append(d)
            print("\n" + info)
            enough = d[(d["n_old"] >= 40) & (d["n_new"] >= 20)]
            both = ((enough["R_old"] > 0) & (enough["R_new"] > 0)).mean() if len(enough) else 0
            print(f"  {both:.0%} of {len(enough)} versions made money in both parts")
            for label, k, text in notes:
                print(
                    f"  {label}: " + "  ".join(f"{c} {d[c][k]:.4g}" for c in show) + f" | {d['version'][k]}"
                )
                print(f"      {text}")
    if a.save:
        pd.concat(done).to_csv(a.save, index=False)


if __name__ == "__main__":
    main()
