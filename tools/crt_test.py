"""The "9:45 CRT" reel (novo.legacy): does it make money?

    python tools/crt_test.py NAS100:1.5 XAUUSD:0.2 --folder prices        # prices/NAS100.csv.gz, 1- or 5-minute candles
    python tools/crt_test.py NAS100:1.5 --folder prices --entry 590       # 5-minute candles: enter at 9:50
    python tools/crt_test.py NAS100:1.5 --folder prices --entry 585       # 15-minute candles: enter at 9:45

His rules, New York time (read from the captions; "ours" where he does not say):
1. The range is the high and low of the 4-hour candle from 05:00 to 09:00.
2. From 09:00 on, whichever side price takes first sets the way: low taken = buy, high taken = sell.
3. Enter only after 9:45: at the close of the 2-minute candle that starts at 9:46, so at 9:48.
4. Target the other side of the range. Stop beyond the low (high) made since 09:00. He draws it at the candle
   bodies, inside the wick; both are tested, the wick counts as taught (ours).
5. Out at 16:45 at the latest (ours). No trade when nothing was taken or the target is already behind (ours).

Results are in R with the spread paid. When a candle touches the stop and the target, the stop counts.
Versions are ranked on the oldest 60% and checked on the newest 40%.
"""

from __future__ import annotations

import argparse
import itertools
from pathlib import Path

import numpy as np
import pandas as pd

OPEN, CLOSE = 9 * 60, 16 * 60 + 45
SIDES = ("first", "only one", "last")
CONFIRM = ("none", "candle", "back inside")
STOPS = ("wick", "body")
TARGETS = ("other side", "middle", "2R")
WAIT = ("9:46 only", "until 10:30")


def run(o, h, lo, c, j, end, d, stop, goal, spread):
    """R from the open of candle j to `end` (inclusive)."""
    e = o[j]
    risk = (e - stop) * d
    worst, best = (lo, h) if d > 0 else (h, lo)
    s = np.flatnonzero((worst[j : end + 1] - stop) * d <= 0)
    g = np.flatnonzero((best[j : end + 1] - goal) * d >= 0)
    s, g = (x[0] if len(x) else 10**9 for x in (s, g))
    if s <= g and s < 10**9:
        fill = min(stop * d, o[j + s] * d) * d if s else stop
        return ((fill - e) * d - spread) / risk
    if g < 10**9:
        return ((goal - e) * d - spread) / risk
    return ((c[end] - e) * d - spread) / risk


def days(df: pd.DataFrame, entry: int):
    """One entry per weekday with a full range: positions and what is needed later."""
    t = df.index.tz_convert("America/New_York")
    minute = np.asarray(t.hour * 60 + t.minute)
    date = t.tz_localize(None).normalize()
    step = int(pd.Series(df.index[:500]).diff().median().total_seconds() / 60)
    cut = np.flatnonzero(np.r_[True, np.asarray(date[1:] != date[:-1])])
    out = []
    for a, z in zip(cut, np.r_[cut[1:], len(df)], strict=True):
        if date[a].weekday() > 4:
            continue
        m = minute[a:z]
        r0, r1, k, e = a + np.searchsorted(m, (300, OPEN, entry, CLOSE))
        if r1 - r0 < 200 / step or k - r1 < 0.8 * (entry - OPEN) / step or e - k < 300 / step:
            continue
        out.append((date[a], int(r0), int(r1), int(k), int(e) - 1, a, minute))
    return out, step


def trade(arr, day, step, entry, v, spread):
    o, h, lo, c = arr
    side, confirm, stop_kind, target, wait = v
    _, r0, r1, k, end, a, minute = day
    top, low = h[r0:r1].max(), lo[r0:r1].min()
    last = entry if wait == WAIT[0] else 630
    n = 2 if step == 1 else 1  # the entry candle: 2 minutes, or one candle of slower data
    for j in range(k, min(end - 1, k + (last - entry) // step + 1), n):
        up, dn = np.flatnonzero(h[r1:j] > top), np.flatnonzero(lo[r1:j] < low)
        if not len(up) and not len(dn):
            continue
        if len(up) and len(dn):
            if side == "only one":
                return None
            q = 0 if side == "first" else -1
            d = 1 if (dn[q] < up[q]) == (side == "first") else -1
        else:
            d = 1 if len(dn) else -1
        edge = low if d > 0 else top
        if confirm == "candle" and (c[j - 1] - o[j - n]) * d <= 0:
            continue
        if confirm == "back inside" and (c[j - 1] - edge) * d <= 0:
            continue
        if stop_kind == "wick":
            stop = lo[r1:j].min() if d > 0 else h[r1:j].max()
        else:
            both = np.r_[o[r1:j], c[r1:j]]
            stop = both.min() if d > 0 else both.max()
        e = o[j]
        risk = (e - stop) * d
        if risk <= 3 * spread:
            continue
        goal = {"other side": top if d > 0 else low, "middle": (top + low) / 2, "2R": e + 2 * d * risk}[target]
        if (goal - e) * d <= 3 * spread:
            continue
        return j, d, risk, (goal - e) * d, run(o, h, lo, c, j, end, d, stop, goal, spread), end
    return None


def tstat(r):
    return r.mean() / (r.std(ddof=1) / np.sqrt(len(r))) if len(r) > 9 and r.std() > 0 else 0.0


def twins(arr, used, all_days, entry_pos, spread, draws, rng):
    """Same way, same stop and target in points, same minute, on random days within 60 trading days."""
    o, h, lo, c = arr
    tot = np.zeros(draws)
    for q, (j, d, risk, reward, _, _) in used:
        near = np.arange(max(0, q - 60), min(len(all_days), q + 61))
        shift = j - entry_pos[q]
        for w, x in enumerate(rng.choice(near, draws)):
            jj = entry_pos[x] + shift
            e = o[jj]
            tot[w] += run(o, h, lo, c, jj, all_days[x][4], d, e - d * risk, e + d * reward, spread)
    return tot


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("markets", nargs="+", help="market:spread")
    p.add_argument("--folder", required=True)
    p.add_argument("--entry", type=int, default=588, help="minute of the New York day to enter at")
    p.add_argument("--draws", type=int, default=200)
    p.add_argument("--save")
    a = p.parse_args()
    taught = ("first", "none", "wick", "other side", WAIT[0])
    drawn = ("first", "none", "body", "other side", WAIT[0])
    rng = np.random.default_rng(0)
    table = []
    for m in a.markets:
        name, spread = m.split(":")
        spread = float(spread)
        df = pd.read_csv(next(Path(a.folder).glob(f"{name}.csv*")))
        df.index = pd.to_datetime(df.pop("time"), unit="s", utc=True)
        arr = tuple(df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        dd, step = days(df, a.entry)
        pos = [x[3] for x in dd]
        half = dd[int(len(dd) * 0.6)][0]
        print(f"\n{name}: {len(dd)} days {dd[0][0].date()} to {dd[-1][0].date()}, newest part from {half.date()}, {step}m, spread {spread:g}")
        rows = {}
        for v in itertools.product(SIDES, CONFIRM, STOPS, TARGETS, WAIT):
            used = [(q, x) for q, day in enumerate(dd) if (x := trade(arr, day, step, a.entry, v, spread))]
            r = np.array([x[4] for _, x in used])
            old = np.array([dd[q][0] < half for q, _ in used], bool)
            rows[v] = (used, r, old)
            table.append({"market": name, "version": ", ".join(v), "n": len(r), "old": r[old].sum(), "new": r[~old].sum(),
                          "win": 100 * (r > 0).mean() if len(r) else 0, "t": tstat(r)})  # fmt: skip
        big = [v for v in rows if len(rows[v][1]) >= 40]
        good = sum(rows[v][1][rows[v][2]].sum() > 0 and rows[v][1][~rows[v][2]].sum() > 0 for v in big)
        print(f"  {good} of {len(big)} versions made money in both parts")
        picks = [("as taught", taught), ("stop at the bodies, as drawn", drawn)]
        if big:
            picks.append(("best on the older part", max(big, key=lambda v: tstat(rows[v][1][rows[v][2]]))))
        for label, v in picks:
            used, r, old = rows[v]
            if not len(r):
                print(f"  {label}: no trades")
                continue
            x = twins(arr, used, dd, pos, spread, a.draws, rng)
            gross = r.sum() + sum(spread / u[2] for _, u in used)
            aim = np.median([u[3] / u[2] for _, u in used])
            print(f"  {label}: {len(r)} trades, win {100 * (r > 0).mean():.0f}%, aim {aim:.1f}R, older {r[old].sum():+.1f}R, "
                  f"newer {r[~old].sum():+.1f}R, before spread {gross:+.1f}R, t {tstat(r):.2f}; random days {x.mean():+.1f}R, "
                  f"beats {np.mean(x < r.sum()):.0%} | {', '.join(v)}")  # fmt: skip
    if a.save:
        pd.DataFrame(table).to_csv(a.save, index=False)


if __name__ == "__main__":
    main()
