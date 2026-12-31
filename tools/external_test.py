"""External against internal structure ("Market Structure EXTERNAL vs INTERNAL", @thesuitedtrader). Testing only.

    python tools/external_test.py US30:1.3 XAUUSD:0.17 --folder m15 --fine m5

The external trend turns down when a candle closes under the external low. The external low is then the lowest price
since, and the external high is the top the last fall to a new low came from. Every break between the two is internal. Buys mirror
sells. The trades, all described for an external trend that points down:

  against   buy the pull-back after an internal break up (the trade the video crosses out)
  with      sell the pull-back after an internal break down
  zone      sell as soon as price is 70% of the way back to the external high, stop above that high
  sweep     sell after price takes an internal high in the top 38% of the range and closes back under it
  turn      after such a sweep, wait for an internal break down and sell the pull-back

Targets are the external low ("low"; for "against", the external high), 2R and 3R. Results are in R with the
spread paid, and the stop counts when one candle touches both.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from bos_test import HOURS, JUMPS, SPLIT, TARGETS, breaks, play, swing_highs

KINDS = ("against", "with", "zone", "sweep", "turn")


def external(h, lo, c, big):
    """For every candle: trend (-1, 0, +1), external high, external low and where each was made."""
    n = len(c)
    trend, top, low = np.zeros(n, int), np.zeros(n, int), np.zeros(n, int)
    highs, lows = set(swing_highs(h, big)), set(swing_highs(-lo, big))
    side, t, b, last_high, last_low = 0, 0, 0, None, None  # last_*: the newest big swings
    for i in range(n):
        last_high = i - big if i - big in highs else last_high
        last_low = i - big if i - big in lows else last_low
        if side == 0:
            if last_low is not None and c[i] < lo[last_low]:
                side, t = -1, last_low + int(np.argmax(h[last_low : i + 1]))
                b = t + int(np.argmin(lo[t : i + 1]))
            elif last_high is not None and c[i] > h[last_high]:
                side, b = 1, last_high + int(np.argmin(lo[last_high : i + 1]))
                t = b + int(np.argmax(h[b : i + 1]))
        elif side < 0:
            if c[i] > h[t]:  # through the external high: the trend turns up from the external low
                side, t = 1, i
            elif lo[i] < lo[b]:
                if last_low == b:  # a new low after a real pull-back: its top is the new external high
                    t = b + int(np.argmax(h[b : i + 1]))
                b = i
        else:
            if c[i] < lo[b]:
                side, b = -1, i
            elif h[i] > h[t]:
                if last_high == t:
                    b = t + int(np.argmin(lo[t : i + 1]))
                t = i
        trend[i], top[i], low[i] = side, t, b
    return trend, top, low


def orders(o, h, lo, c, atr, swing, big):
    """(candle known at, kind, entry or None for the next open, stop, goal, candles it stays open for) for sells."""
    out = []
    trend, top, low = external(h, lo, c, big)
    day = 0  # an order without its own life waits one day
    for i, valid, peak, start in breaks(o, h, lo, c, atr, swing):
        up = next((x for x in range(peak, start - 1, -1) if c[x] > o[x]), peak)
        e, stop = o[up], h[peak] + 0.1 * atr[i]
        if trend[i] > 0:
            out.append((i, "against", e, stop, lo[low[i]], day))
        elif trend[i] < 0:
            hi, bottom = h[top[i]], lo[low[i]]
            out.append((i, "with", e, stop, bottom, day))
            if valid and low[i] < peak and h[peak] <= hi and h[peak] >= bottom + 0.62 * (hi - bottom):
                out.append((i, "turn", e, stop, bottom, day))
    small = np.array(swing_highs(h, swing))
    used, leg, inside, taken = None, None, [], {}
    for i in range(100, len(c) - 1):
        if trend[i] >= 0:
            continue
        t, b = top[i], low[i]
        hi, bottom = h[t], lo[b]
        if hi - bottom < 4 * atr[i]:
            continue
        level = bottom + 0.7 * (hi - bottom)
        if used != (t, b) and h[i + 1] >= level and c[i] < level and b < i:
            used = (t, b)
            out.append((i, "zone", level, hi + 0.1 * atr[i], bottom, 1))
        if leg != (t, b):
            leg, taken = (t, b), {}
            between = small[np.searchsorted(small, t, "right") : np.searchsorted(small, b)]
            inside = [x for x in between if h[x] >= bottom + 0.62 * (hi - bottom)]
        for x in list(inside):
            if x not in taken and h[i] > h[x]:
                taken[x] = i
            if x in taken:
                if i - taken[x] > 6 or h[i] > hi:
                    inside.remove(x)
                elif c[i] < h[x]:
                    out.append((i, "sweep", None, h[taken[x] : i + 1].max() + 0.1 * atr[i], bottom, 1))
                    inside = []
                    break
    return out


def market(job):
    name, folder, fine, spread, draws, swing, big = job
    df = pd.read_csv(Path(folder) / f"{name}.csv.gz")
    f = pd.read_csv(Path(fine or folder) / f"{name}.csv.gz")
    clock, tick = df["time"].to_numpy(), f["time"].to_numpy()
    step, small = int(np.median(np.diff(clock))), int(np.median(np.diff(tick)))
    day, n = 86400 // small, len(tick)
    t = pd.to_datetime(f["time"], unit="s", utc=True).dt.tz_convert("America/New_York")
    minute = (t.dt.hour * 60 + t.dt.minute).to_numpy()
    raw, sub = ([x[k].to_numpy(float) for k in ("open", "high", "low", "close")] for x in (df, f))
    flip = {-1: lambda x: x, 1: lambda x: [-x[0], -x[2], -x[1], -x[3]]}
    trades = []
    for d, turn in flip.items():
        o, h, lo, c = turn(raw)
        o2, h2, l2, c2 = turn(sub)
        gap = np.maximum(h - lo, np.maximum(abs(h - np.roll(c, 1)), abs(lo - np.roll(c, 1))))
        atr = pd.Series(gap).ewm(alpha=1 / 14, adjust=False).mean().to_numpy()
        for i, kind, e, stop, bottom, life in orders(o, h, lo, c, atr, swing, big):
            a = int(np.searchsorted(tick, clock[i] + step))
            if i < 100 or clock[i] < tick[0] or a >= n - 1 or (e is not None and c[i] >= e):
                continue
            if e is None:
                j = a
            else:
                hit = np.flatnonzero(h2[a : a + (life * step // small or day)] >= e)
                if not len(hit):
                    continue
                j = a + int(hit[0])
            fill = o2[j] if e is None else max(e, o2[j])
            risk = stop - fill
            if risk < 3 * spread:
                continue
            for target in TARGETS:
                goal = min(bottom, l2[a : j + 1].min()) if target == "low" else fill - float(target[0]) * risk
                if fill - goal < 0.5 * risk:
                    continue
                r, end = play(
                    o2, h2, l2, c2, j, fill, stop, goal, min(j + 3 * day, n - 1), d > 0 and name in JUMPS
                )
                trades.append(
                    (name, d, kind, target, j, end, minute[j], risk, fill - goal, r - spread / risk)
                )
    cols = ["market", "dir", "kind", "target", "j", "end", "minute", "risk", "reward", "r"]
    tdf = pd.DataFrame(trades, columns=cols).sort_values("j", kind="stable", ignore_index=True)
    tdf["new"], tdf["time"] = tdf["j"] >= n * SPLIT, t.to_numpy()[tdf["j"]]
    rng, kept, sides = np.random.default_rng(1), [], {d: g(sub) for d, g in flip.items()}
    for _, g in tdf.groupby(["kind", "target"], sort=False):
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
                    j = min(max(x.j + day * int(rng.integers(-40, 41)), 1), n - 2)
                    r, _ = play(
                        o,
                        h,
                        lo,
                        c,
                        j,
                        o[j],
                        o[j] + x.risk,
                        o[j] - x.reward,
                        min(j + 3 * day, n - 1),
                        x.dir > 0 and name in JUMPS,
                    )
                    luck[q, w] = r - spread / x.risk
            kept.append(s.assign(luck=luck.mean(axis=1), cost=spread / s["risk"], draws=list(luck)))
    return pd.concat(kept)


def summary(d, keys):
    g, old, new = d.groupby(keys), d[~d["new"]].groupby(keys)["r"], d[d["new"]].groupby(keys)["r"]
    out = {
        "trades": g.size(),
        "win%": g["r"].apply(lambda r: 100 * (r > 0).mean()),
        "R": g["r"].sum(),
        "older": old.sum(),
        "newest": new.sum(),
    }
    out |= {
        "per trade": g["r"].mean(),
        "before spread": (d["r"] + d["cost"]).groupby([d[k] for k in keys]).mean(),
        "luck": g["luck"].mean(),
    }
    return pd.DataFrame(out).round(
        {"win%": 0, "R": 1, "older": 1, "newest": 1, "per trade": 3, "before spread": 3, "luck": 3}
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("markets", nargs="+", help="NAME:spread")
    ap.add_argument("--folder", required=True)
    ap.add_argument("--fine", help="folder of smaller candles to fill and close the trades on")
    ap.add_argument("--draws", type=int, default=5)
    ap.add_argument("--swing", type=int, default=3, help="candles each side of an internal swing")
    ap.add_argument("--big", type=int, default=20, help="candles each side of an external swing")
    ap.add_argument("--save")
    a = ap.parse_args()
    jobs = [
        (m.split(":")[0], a.folder, a.fine, float(m.split(":")[1]), a.draws, a.swing, a.big)
        for m in a.markets
    ]
    with ProcessPoolExecutor() as ex:
        d = pd.concat(ex.map(market, jobs))
    if a.save:
        d.drop(columns="draws").to_csv(a.save, index=False)
    print(summary(d, ["hours", "kind", "target"]).to_string())
    print(summary(d, ["hours", "kind", "target", "market"]).to_string())


if __name__ == "__main__":
    main()
