"""Does the reel's Asia strategy (apex/asia_gap.py) make money on each market?

    python tools/asia_test.py NAS100:1.5 XAUUSD                 # MetaTrader's own prices
    python tools/asia_test.py BTCUSD:15 --folder prices         # prices/BTCUSD.csv and so on

Each argument is market:spread. Reads prices only. The versions are ranked on the oldest 60% of the history
and checked on the newest 40%. Results are in R, multiples of the amount risked.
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
from tjr_test import CLOSE, SPLIT, random_twins  # noqa: E402

from apex import asia_gap, tjr  # noqa: E402
from apex.data import load_csv, resample  # noqa: E402
from apex.providers import typical_spread  # noqa: E402

WINDOWS = {"Asia": 24 * 60, "Asia+London": 29 * 60}
TARGETS = ("4h gap", "4h/1h gap", "yesterday", "2R", "3R")


def goal(s, e: float, risk: float, target: str) -> float:
    if target[1] == "R":
        return e + s.dir * float(target[0]) * risk
    x = {"4h gap": s.gap4, "4h/1h gap": s.gap1, "yesterday": s.day}[target]
    return x if (x - e) * s.dir >= 0.5 * risk else np.nan  # nan when there is no target


def market(job):
    symbol, df, spread, base, draws = job
    b = resample(df, base)
    t = tjr.ny(b.index)
    minute = np.asarray(t.hour * 60 + t.minute)
    day = (t + pd.Timedelta(hours=7)).tz_localize(None).normalize().asi8  # 17:00 to 17:00
    n, cut = len(b), int(len(b) * SPLIT)
    open_ = (minute < CLOSE) | (minute >= 17 * 60)
    ends = pd.Series(np.where(open_, np.arange(n), -1)).groupby(day).transform("max").to_numpy()
    arr = tuple(b[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    rows, kept = [], {}
    for (w, end), body in itertools.product(WINDOWS.items(), (1.0, 0.0)):
        found = [s for s in asia_gap.setups(b, end, body) if s.i + 1 < ends[s.i]]
        for target, eq, once in itertools.product(TARGETS, (True, False), (True, False)):
            used, free, seen = [], -1, set()
            for s in found:
                if s.i < free or (eq and not s.eq_ok) or (once and day[s.i] in seen):
                    continue
                e = arr[0][s.i + 1]
                risk = (e - s.stop) * s.dir
                if not risk > 3 * spread:
                    continue
                x = goal(s, e, risk, target)
                if not np.isfinite(x):
                    continue
                move = tjr.Setup(s.i, s.dir, "", "", "", 0, 0, (), False)
                free, r = tjr.result(arr, move, s.stop, [x], spread, int(ends[s.i]))
                seen.add(day[s.i])
                used.append((s.i, s.dir, risk, (x - e) * s.dir / risk, r))
            name = f"{w}, {'displacement' if body else 'any close out'}, target {target}"
            name += ", EQ rule" * eq + ", one a night" * once
            kept[name] = used
            at = np.array([x[0] for x in used], dtype=int)
            r = np.array([x[4] for x in used])
            old = at < cut
            rows.append({
                "market": symbol, "version": name,
                "taught": w == "Asia" and body > 0 and target == "4h gap" and eq and once,
                "n_old": int(old.sum()), "R_old": r[old].sum(), "t_old": day_t(r[old], day[at[old]]),
                "n_new": int((~old).sum()), "R_new": r[~old].sum(), "t_new": day_t(r[~old], day[at[~old]]),
                "win": 100 * (r > 0).mean() if len(r) else 0.0,
                "aim": float(np.median([x[3] for x in used])) if used else 0.0,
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
        used, text = kept[d["version"][k]], "no trades"
        if used:
            x = random_twins(arr, used, minute, day, ends, spread, draws, rng)
            total = d["R_old"][k] + d["R_new"][k]
            text = f"random twins {x.mean():+.1f}R on average, beats {np.mean(x < total):.0%}"
        notes.append((label, k, text))
    info = f"{symbol}: {n:,} {base} candles {b.index[0].date()} to {b.index[-1].date()}, newest part from {b.index[cut].date()}, spread {spread:g}"
    return d, notes, info


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("markets", nargs="+", help="market:spread")
    p.add_argument("--folder")
    p.add_argument("--base", default="5min", help="entry candle: 5min (his) or 15min (more history)")
    p.add_argument("--bars", type=int, default=99_999)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--draws", type=int, default=100)
    p.add_argument("--save")
    a = p.parse_args()
    jobs = []
    for m in a.markets:
        symbol, spread = (m.split(":") + [""])[:2]
        if a.folder:
            df = load_csv(Path(a.folder) / f"{symbol}.csv")
        else:
            from apex.providers import fetch_mt5

            df = fetch_mt5(symbol, bars=a.bars, interval=a.base).iloc[:-1]
        cost = float(spread or typical_spread(symbol, float(df["close"].median())))
        jobs.append((symbol, df, cost, a.base, a.draws))
    show = ["n_old", "R_old", "t_old", "n_new", "R_new", "t_new", "win", "aim", "gross"]
    done = []
    with ProcessPoolExecutor(min(a.workers, len(jobs))) as pool:
        for d, notes, info in pool.map(market, jobs):
            done.append(d)
            print("\n" + info)
            enough = d[(d["n_old"] >= 40) & (d["n_new"] >= 20)]
            both = ((enough["R_old"] > 0) & (enough["R_new"] > 0)).mean() if len(enough) else 0
            print(f"  {both:.0%} of {len(enough)} versions made money in both parts")
            print(f"  best win rate with 60+ trades: {d['win'][d['n_old'] + d['n_new'] >= 60].max():.0f}%")
            for label, k, text in notes:
                line = "  ".join(f"{c} {d[c][k]:.4g}" for c in show)
                print(f"  {label}: {line} | {d['version'][k]}\n      {text}")
    if a.save:
        pd.concat(done).to_csv(a.save, index=False)


if __name__ == "__main__":
    main()
