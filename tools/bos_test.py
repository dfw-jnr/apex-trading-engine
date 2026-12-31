"""Valid against invalid breaks of structure ("Valid BOS vs Invalid BOS", @thesuitedtrader). Testing only.

    python tools/bos_test.py US30:1.3 XAUUSD:0.17 --folder m5      # reads m5/US30.csv.gz: time,open,high,low,close

A break down is valid when the high it fell from had first run above the high before it (the sweep); that high is
then "protected". Otherwise it is invalid. Buys are the mirror image. Three trades are tested:

  valid     sell the pull-back into the supply under the protected high, stop above it
  invalid   the same trade after an invalid break, which the video says not to take
  above     after an invalid break inside a valid move, sell the next supply above the high left behind

Results are in R, multiples of the amount risked, with the spread paid. When one candle touches both the stop and
the target, the stop counts. Older 60% of the history and newest 40% are shown apart.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

SPLIT = 0.6
ZONES, TARGETS = ("candle", "half"), ("low", "2R", "3R")
HOURS = {"all day": (0, 1440), "NY 08:00-12:00": (480, 720)}


def swing_highs(h, k):
    return [p for p in range(k, len(h) - k) if h[p] == h[p - k : p + k + 1].max()]


def breaks(o, h, lo, c, atr, k):
    """Every close below the last swing low: (i, valid, top candle, low broken, kept high before it)."""
    out, highs, low_at, done = [], [], -1, True
    for i in range(2 * k, len(c)):
        p = i - k
        if h[p] == h[p - k : i + 1].max():
            highs.append(p)
        if lo[p] == lo[p - k : i + 1].min():
            low_at, done = p, False
        if done or low_at < 0 or c[i] >= lo[low_at]:
            continue
        done = True
        top = low_at + 1 + int(np.argmax(h[low_at + 1 : i + 1]))
        before = next((x for x in reversed(highs) if x < low_at), None)
        if before is None or h[top] - lo[low_at] < atr[i]:
            continue
        out.append((i, bool(h[top] > h[before]), top, low_at))
    return out


def orders(o, h, lo, c, atr, life, swing):
    """(candle known at, kind, zone, entry, stop) for sells."""
    out = []
    small = np.array(swing_highs(h, 2))
    protected = None
    for i, valid, top, low_at in breaks(o, h, lo, c, atr, swing):
        room = 0.1 * atr[i]
        up = next((x for x in range(top, low_at - 1, -1) if c[x] > o[x]), top)
        zone = {"candle": o[up], "half": (h[top] + lo[top : i + 1].min()) / 2}
        for z, e in zone.items():
            out.append((i, "valid" if valid else "invalid", z, e, h[top] + room))
        if valid:
            protected = (i, top, zone["candle"])
        elif protected and i - protected[0] <= life and h[protected[1] : i + 1].max() <= h[protected[1]]:
            between = small[np.searchsorted(small, protected[1], "right") : np.searchsorted(small, top)]
            near = [x for x in between if h[x] > h[top] and x + 2 <= i]
            if near:
                x = min(near, key=lambda q: h[q])
                e, s = max(o[x], c[x], h[top]), h[x] + room
            else:
                e, s = max(protected[2], h[top]), h[protected[1]] + room
            out.append((i, "above", "candle", e, s))
    return out


JUMPS = {"CRASH1000"}  # falls in one tick, straight past a buy's stop


def play(o, h, lo, c, j, e, stop, goal, last, jump=False):
    """Result in R before the spread of a sell filled in candle j, and the candle it ended in. With `jump`, a stop
    fills at the far end of its candle."""
    risk = stop - e
    if h[j] >= stop:
        return (e - (h[j] if jump else stop)) / risk, j
    a, size = j + 1, 16
    while a <= last:
        b = min(a + size, last + 1)
        hit = (h[a:b] >= stop) | (lo[a:b] <= goal)
        q = int(hit.argmax())
        if hit[q]:
            q += a
            return (e - (h[q] if jump else max(stop, o[q])) if h[q] >= stop else (e - goal)) / risk, q
        a, size = b, size * 4
    return (e - c[last]) / risk, last


def market(job):
    name, folder, spread, draws, swing, fine = job
    df = pd.read_csv(Path(folder) / f"{name}.csv.gz")
    t = pd.to_datetime(df["time"], unit="s", utc=True).dt.tz_convert("America/New_York")
    minute = (t.dt.hour * 60 + t.dt.minute).to_numpy()
    step = int(np.median(np.diff(df["time"])) // 60)
    day, n = 1440 // step, len(df)
    raw = [df[x].to_numpy(float) for x in ("open", "high", "low", "close")]
    trades = []
    flip = {-1: lambda x: x, 1: lambda x: [-x[0], -x[2], -x[1], -x[3]]}
    sides = {d: f(raw) for d, f in flip.items()}
    clock = df["time"].to_numpy()
    if fine:  # the same setups, filled and closed on smaller candles
        f = pd.read_csv(Path(fine) / f"{name}.csv.gz")
        tick, small = f["time"].to_numpy(), [f[x].to_numpy(float) for x in ("open", "high", "low", "close")]
        sides2, day2 = {d: g(small) for d, g in flip.items()}, 1440 // int(np.median(np.diff(tick)) // 60)
    for d, (o, h, lo, c) in sides.items():
        tr = np.maximum(h - lo, np.maximum(abs(h - np.roll(c, 1)), abs(lo - np.roll(c, 1))))
        atr = pd.Series(tr).ewm(alpha=1 / 14, adjust=False).mean().to_numpy()
        for i, kind, zone, e, stop in orders(o, h, lo, c, atr, day, swing):
            risk = stop - e
            if i < 100 or i + 1 >= n or risk < 3 * spread or c[i] >= e:
                continue
            if fine:
                a = int(np.searchsorted(tick, clock[i] + step * 60))
                if clock[i] < tick[0] or a >= len(tick):
                    continue
                o2, h2, l2, c2 = sides2[d]
                hit = np.flatnonzero(h2[a : a + day2] >= e)
                if not len(hit):
                    continue
                j2 = a + int(hit[0])
                j = int(np.searchsorted(clock, tick[j2], "right")) - 1
                fill = max(e, o2[j2])
                low = min(lo[i - 20 : j].min() if kind == "above" else lo[i:j].min(), l2[a : j2 + 1].min())
                for target in TARGETS:
                    goal = low if target == "low" else fill - float(target[0]) * (stop - fill)
                    if fill >= stop or fill - goal < 0.5 * (stop - fill):
                        continue
                    r, end = play(o2, h2, l2, c2, j2, fill, stop, goal, min(j2 + day2, len(tick) - 1))
                    end = int(np.searchsorted(clock, tick[end], "right")) - 1
                    trades.append((name, d, kind, zone, target, i, j, end, minute[j], stop - fill, fill - goal,
                                   r - spread / (stop - fill)))  # fmt: skip
                continue
            hit = np.flatnonzero(h[i + 1 : i + 1 + day] >= e)
            if not len(hit):
                continue
            j = i + 1 + int(hit[0])
            fill = max(e, o[j])
            if fill >= stop:
                continue
            low = lo[i - 20 : j].min() if kind == "above" else lo[i:j].min()
            for target in TARGETS:
                goal = low if target == "low" else fill - float(target[0]) * (stop - fill)
                if fill - goal < 0.5 * (stop - fill):
                    continue
                r, end = play(o, h, lo, c, j, fill, stop, goal, min(j + day, n - 1), d > 0 and name in JUMPS)
                trades.append((name, d, kind, zone, target, i, j, end, minute[j], stop - fill, fill - goal,
                               r - spread / (stop - fill)))  # fmt: skip
    cols = ["market", "dir", "kind", "zone", "target", "i", "j", "end", "minute", "risk", "reward", "r"]
    tdf = pd.DataFrame(trades, columns=cols).sort_values(["j", "i"], kind="stable")
    tdf["new"] = tdf["j"] >= n * SPLIT
    tdf["time"] = t.to_numpy()[tdf["j"]]
    rng, kept = np.random.default_rng(1), []
    for _, g in tdf.groupby(["kind", "zone", "target"], sort=False):
        for hours, (a, b) in HOURS.items():
            free, rows = -1, []
            for x in g[(g["minute"] >= a) & (g["minute"] < b)].itertuples():
                if x.j > free:  # one trade at a time
                    rows.append(x.Index)
                    free = x.end
            s = tdf.loc[rows].assign(hours=hours)
            luck = np.full((len(s), max(draws, 1)), np.nan)
            for q, x in enumerate(s.itertuples()):  # same way, size and time of day, on another day near it
                o, h, lo, c = sides[x.dir]
                for w in range(draws):
                    j = x.j + day * int(rng.integers(-40, 41))
                    j = min(max(j, 1), n - 2)
                    r, _ = play(
                        o,
                        h,
                        lo,
                        c,
                        j,
                        o[j],
                        o[j] + x.risk,
                        o[j] - x.reward,
                        min(j + day, n - 1),
                        x.dir > 0 and name in JUMPS,
                    )
                    luck[q, w] = r - spread / x.risk
            s["luck"] = luck.mean(axis=1)
            kept.append(s.assign(draws=list(luck)))
    return pd.concat(kept)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("markets", nargs="+", help="NAME:spread")
    ap.add_argument("--folder", required=True)
    ap.add_argument("--draws", type=int, default=10)
    ap.add_argument("--swing", type=int, default=3, help="candles each side of a swing high or low")
    ap.add_argument("--fine", help="folder of smaller candles to fill and close the trades on")
    ap.add_argument("--save")
    a = ap.parse_args()
    jobs = [
        (m.split(":")[0], a.folder, float(m.split(":")[1]), 0 if a.fine else a.draws, a.swing, a.fine)
        for m in a.markets
    ]
    with ProcessPoolExecutor() as ex:
        d = pd.concat(ex.map(market, jobs))
    if a.save:
        d.drop(columns="draws").to_csv(a.save, index=False)

    def table(keys):
        g = d.groupby(keys, sort=False)
        out = pd.DataFrame({"trades": g.size(), "win%": g["r"].apply(lambda r: 100 * (r > 0).mean()), "R": g["r"].sum(),
                            "older": g.apply(lambda x: x.loc[~x["new"], "r"].sum(), include_groups=False),
                            "newest": g.apply(lambda x: x.loc[x["new"], "r"].sum(), include_groups=False),
                            "per trade": g["r"].mean(), "luck": g["luck"].mean()})  # fmt: skip
        return out.round({"win%": 0, "R": 1, "older": 1, "newest": 1, "per trade": 3, "luck": 3}).to_string()

    print(table(["hours", "kind", "zone", "target"]))
    print(table(["hours", "kind", "zone", "target", "market"]))


if __name__ == "__main__":
    main()
