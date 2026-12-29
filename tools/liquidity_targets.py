"""Is a target at the next liquidity better than the bot's fixed 3R or 4R?

    python tools/liquidity_targets.py XAUUSD NAS100 BTCUSD                   # MetaTrader's own prices
    python tools/liquidity_targets.py XAUUSD:0.2 BTCUSD:15 --folder prices   # prices/XAUUSD.csv and so on

The bot's own signals (the rules with each market's profile), its stop and its trailing stop, traded the way it
trades. Only the target changes:

- fixed: a multiple of the risk, as now;
- next liquidity: the nearest level price has not been through yet that is at least so many R away. Levels:
  yesterday's high and low, the Asia and London session highs and lows, 1-hour and 4-hour swings. When no
  level is left (a new high, say) the bot's fixed target stays.

Reads prices only. Results are in R after the spread: oldest 60% / newest 40%.
"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from strategy_review import day_t, outcomes, walk  # noqa: E402

from apex import tjr  # noqa: E402
from apex.config import RiskSettings  # noqa: E402
from apex.data import load_csv, resample  # noqa: E402
from apex.profiles import filter_signals, risk_for  # noqa: E402
from apex.providers import typical_spread  # noqa: E402
from apex.signals import BUY, SELL, SignalEngine  # noqa: E402

SPLIT = 0.6
FIXED = (2.0, 3.0, 4.0)
LEAST = (0.5, 1.0, 1.5, 2.0, 3.0)
KEEP = pd.Timedelta(days=10)  # how long an untouched level stays on the chart


def next_levels(b: pd.DataFrame, i: np.ndarray, d: np.ndarray, floor: np.ndarray) -> np.ndarray:
    """For signals at candles `i`: per column of `floor` (prices), the nearest untouched level at or beyond it,
    or nan. Uses only what is known at the close of candle `i`."""
    levels = tjr._session_levels(b) + tjr._swing_levels(b, "1h") + tjr._swing_levels(b, "4h")
    levels.sort()
    h, lo = b["high"].to_numpy(dtype=float), b["low"].to_numpy(dtype=float)
    keep = int(KEEP / pd.Timedelta("15min"))
    out = np.full(floor.shape, np.nan)
    want = {int(k): q for q, k in enumerate(i)}
    ups: list[tuple[int, float]] = []
    downs: list[tuple[int, float]] = []
    p = 0
    for k in range(len(b)):
        while p < len(levels) and levels[p][0] <= k:
            at, _, hi, low = levels[p]
            p += 1
            if np.isfinite(hi):
                ups.append((at, hi))
            if np.isfinite(low):
                downs.append((at, low))
        ups = [x for x in ups if x[1] > h[k] and k - x[0] <= keep]
        downs = [x for x in downs if x[1] < lo[k] and k - x[0] <= keep]
        q = want.get(k)
        if q is None:
            continue
        for m, f in enumerate(floor[q]):
            if d[q] > 0:
                out[q, m] = min((x[1] for x in ups if x[1] >= f), default=np.nan)
            else:
                out[q, m] = max((x[1] for x in downs if x[1] <= f), default=np.nan)
    return out


def market(job):
    symbol, df, spread = job
    b = resample(df, "15min")
    engine = SignalEngine()
    ev = filter_signals(engine.evaluate(df), symbol, engine.timeframes).reindex(b.index)
    sig = ev["signal"].map({BUY: 1, SELL: -1}).fillna(0).to_numpy().astype(int)
    atr, o = ev["atr"].to_numpy(), b["open"].to_numpy(dtype=float)
    n, cut, day = len(b), int(len(b) * SPLIT), b.index.normalize().asi8
    risk = risk_for(RiskSettings(), symbol)
    sig = np.where(atr > 0, sig, 0)
    # only the first candle of a run of signals can open a trade
    i = np.flatnonzero((sig != 0) & (sig != np.r_[0, sig[:-1]]) & (np.arange(n) + 1 < n))
    d, e, dist = sig[i], o[i + 1], risk.stop_atr_multiple * atr[i]
    usual = risk.reward_risk_ratio
    found = next_levels(b, i, d, e[:, None] + d[:, None] * dist[:, None] * np.array(LEAST))
    plans = {f"fixed {k:g}R" + " (now)" * (k == usual): np.full(len(i), k) for k in FIXED}
    for m, k in enumerate(LEAST):
        r = (found[:, m] - e) * d / dist
        plans[f"next liquidity, {k:g}R or more"] = np.where(np.isfinite(r), r, usual)
        plans[f"next liquidity, {k:g}R to {max(4, usual):g}R"] = np.clip(
            np.where(np.isfinite(r), r, usual), k, max(4, usual)
        )
    rows = []
    for name, tg in plans.items():
        end, res, rk = np.full(n, n - 1), np.full(n, np.nan), np.full(n, np.nan)
        end[i], res[i] = outcomes(b, i, d, e - d * dist, e + d * tg * dist, atr, True)
        rk[i] = dist
        at, r = walk(o, sig, rk, spread, end, res)
        old = at < cut
        aim = np.full(n, np.nan)
        aim[i] = tg
        rows.append({
            "market": symbol, "target": name, "n": len(r), "R_old": r[old].sum(), "R_new": r[~old].sum(),
            "R": r.sum(), "t_new": day_t(r[~old], day[at[~old]]), "win": 100 * (r > 0).mean() if len(r) else 0.0,
            "aim": np.median(aim[at]) if len(at) else 0.0,
            "drop": (np.maximum.accumulate(np.r_[0, r.cumsum()]) - np.r_[0, r.cumsum()]).max(),
        })  # fmt: skip
    info = f"{symbol}: {n:,} candles {b.index[0].date()} to {b.index[-1].date()}, newest part from {b.index[cut].date()}, spread {spread:g}"
    return info, pd.DataFrame(rows)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("markets", nargs="+", help="market or market:spread")
    p.add_argument("--folder")
    p.add_argument("--bars", type=int, default=99_999)
    p.add_argument("--workers", type=int, default=2)
    a = p.parse_args()
    jobs = []
    for m in a.markets:
        symbol, _, spread = m.partition(":")
        if a.folder:
            df = load_csv(Path(a.folder) / f"{symbol}.csv")
        else:
            from apex.providers import fetch_mt5

            df = fetch_mt5(symbol, bars=a.bars).iloc[:-1]
        jobs.append((symbol, df, float(spread or typical_spread(symbol, float(df["close"].median())))))
    every = []
    with ProcessPoolExecutor(min(a.workers, len(jobs))) as pool:
        for info, d in pool.map(market, jobs):
            print("\n" + info)
            print(d.drop(columns="market").round(1).to_string(index=False), flush=True)
            every.append(d)
    d = pd.concat(every)
    d["target"] = d["target"].str.replace(r" \(now\)$", "", regex=True)
    print(
        "\nAll markets together\n"
        + d.groupby("target", sort=False)[["n", "R_old", "R_new", "R"]].sum().round(1).to_string()
    )


if __name__ == "__main__":
    main()
