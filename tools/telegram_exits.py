"""Which way of moving the stop makes the most of a Telegram signal?

    python tools/telegram_exits.py XAUUSD NAS100 BTCUSD                   # MetaTrader's own prices
    python tools/telegram_exits.py XAUUSD:0.2 BTCUSD:15 --folder prices   # prices/XAUUSD.csv and so on
    python tools/telegram_exits.py --sent telegram.json                   # what became of the signals really sent

Signals as Telegram gets them: the rules with each market's profile, 50% or stronger, once per run. A fifth is
closed at each of the five take-profits (0.5 to 2.5 times the stop distance). A signal ends at its stop, at TP5,
at the next signal on that market or after three trading days. Two things
vary: the stop, and whether a new signal the same way replaces the running one (as now) or leaves it running. Inside one candle the stop
counts first, and a stop moved by a candle counts from the next one.

Reads prices only. Results are in R (1R = the first stop distance) after the spread: oldest 60% / newest 40%.
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from strategy_review import day_t  # noqa: E402

from apex import regime  # noqa: E402
from apex.config import RiskSettings  # noqa: E402
from apex.data import load_csv, resample  # noqa: E402
from apex.profiles import filter_signals, risk_for  # noqa: E402
from apex.providers import typical_spread  # noqa: E402
from apex.signals import BUY, SELL, SignalEngine  # noqa: E402
from apex.telegram import TP_STEPS  # noqa: E402

SPLIT = 0.6
LIFE = 3 * 96
N = len(TP_STEPS)
TP = (0.0, *TP_STEPS)
# style -> the stop (in R from the entry) once so many targets are reached; -1 is the first stop
STYLES = {
    "entry after TP1 (now)": [-1, 0, 0, 0, 0],
    "entry after TP2": [-1, -1, 0, 0, 0],
    "entry after TP3": [-1, -1, -1, 0, 0],
    "never moved": [-1, -1, -1, -1, -1],
    "half the risk after TP1, entry after TP2": [-1, -0.5, 0, 0, 0],
    "one target behind": [-1, 0, TP[1], TP[2], TP[3]],
    "two targets behind": [-1, -0.5, 0, TP[1], TP[2]],
    "entry after TP2, then two behind": [-1, -1, 0, TP[1], TP[2]],
}


def follow(h, lo, c, o, d, e, dist, first, last, stops) -> tuple[int, float, int, str]:
    """One signal through candles first..last: (candle it ended on, R, targets reached, how)."""
    hit, r = 0, 0.0
    for k in range(first, last + 1):
        worst = ((lo[k] if d > 0 else h[k]) - e) * d / dist
        best = ((h[k] if d > 0 else lo[k]) - e) * d / dist
        s = stops[hit]
        if worst <= s:
            gap = (o[k] - e) * d / dist
            fill = min(s, gap) if k > first else s
            return k, r + (1 - hit / N) * fill, hit, "stop" if hit == 0 else "moved stop"
        while hit < N and best >= TP_STEPS[hit]:
            r += TP_STEPS[hit] / N
            hit += 1
        if hit == N:
            return k, r, hit, "all targets"
    return last, r + (1 - hit / N) * (c[last] - e) * d / dist, hit, "end"


def reach(h, lo, d, e, dist, first, last) -> int:
    """Targets price reached from candle `first` to `last`, without any stop."""
    if first > last:
        return 0
    best = (h[first : last + 1].max() - e) if d > 0 else (e - lo[first : last + 1].min())
    return int(sum(best / dist >= x for x in TP_STEPS))


def sent_signals(sig: np.ndarray, score: np.ndarray, least: float = 0.5) -> np.ndarray:
    """The candle each run of the same signal is posted on: the first one that is strong enough."""
    run = np.cumsum(sig != np.r_[0, sig[:-1]])
    ok = np.flatnonzero((sig != 0) & (score >= least))
    return ok[np.unique(run[ok], return_index=True)[1]] if len(ok) else ok


def market(job):
    symbol, df, spread = job
    b = resample(df, "15min")
    engine = SignalEngine()
    ev = filter_signals(engine.evaluate(df), symbol, engine.timeframes).reindex(b.index)
    base = ev["signal"].map({BUY: 1, SELL: -1}).fillna(0).to_numpy().astype(int)
    atr, score = ev["atr"].to_numpy(), ev["score"].abs().fillna(0).to_numpy()
    base = np.where(atr > 0, base, 0)
    mood = (regime.classify(b) == regime.TRENDING).to_numpy()
    o, h, lo, c = (b[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    n, cut, day = len(b), int(len(b) * SPLIT), b.index.normalize().asi8
    width = risk_for(RiskSettings(), symbol).stop_atr_multiple
    rows, after = [], []
    for kind, sig in (("rules", base), ("rules + mood", np.where(mood, base, 0))):
        at = sent_signals(sig, score)
        at = at[at + 1 < n]
        # when the next signal ends a running one: any new one (now), or only one the other way (`keep`), in which
        # case a new signal the same way isn't posted while the old one runs
        turn = {
            q: next((at[p] for p in range(q + 1, len(at)) if sig[at[p]] != sig[at[q]]), n - 1)
            for q in range(len(at))
        }
        for (name, stops), keep in itertools.product(STYLES.items(), (False, True)):
            got, r, when, free = [], [], [], -1
            for q, i in enumerate(at):
                if keep and i < free:
                    continue
                d, e, dist = sig[i], o[i + 1], width * atr[i]
                ends = turn[q] if keep else (at[q + 1] if q + 1 < len(at) else n - 1)
                z = max(min(ends, i + LIFE, n - 1), i + 1)
                g = follow(h, lo, c, o, d, e, dist, i + 1, z, stops)
                free = g[0]
                got.append(g)
                r.append(g[1] - spread / dist)
                when.append(i)
                if name.endswith("(now)") and not keep and g[3] in ("stop", "moved stop"):
                    z = min(turn[q], i + LIFE, n - 1)
                    after.append((kind, g[3], g[2], reach(h, lo, d, e, dist, g[0] + 1, z)))
            r, when, hits = np.array(r), np.array(when), np.array([g[2] for g in got])
            old = when < cut
            rows.append({
                "market": symbol, "signals": kind, "stop moves to": name, "same way": "keeps running" if keep else "replaced",
                "n": len(r), "R_old": r[old].sum(), "R_new": r[~old].sum(), "R": r.sum(), "t": day_t(r, day[when]),
                "win": 100 * (r > 0).mean() if len(r) else 0.0, "TP1": 100 * (hits >= 1).mean(),
                "TP3": 100 * (hits >= 3).mean(), "TP5": 100 * (hits == N).mean(),
            })  # fmt: skip
    x = pd.DataFrame(after, columns=["signals", "how", "hit", "later"])
    x["further"] = x["later"] > x["hit"]
    x["all"] = x["later"] == N
    x["how"] = x["how"].map({"stop": "stopped out", "moved stop": "back to entry"})
    x["market"] = symbol
    info = f"{symbol}: {n:,} candles {b.index[0].date()} to {b.index[-1].date()}, newest part from {b.index[cut].date()}, spread {spread:g}"
    return info, pd.DataFrame(rows), x


def really_sent(path: str, history) -> None:
    """The signals in telegram.json's results: what price did after each one ended, up to three trading days."""
    done = json.loads(Path(path).read_text(encoding="utf-8")).get("results", [])
    rows, prices = [], {}
    for s in done:
        if s["symbol"] not in prices:
            prices[s["symbol"]] = resample(history(s["symbol"]), "15min")
        b = prices[s["symbol"]]
        i = b.index.searchsorted(pd.Timestamp(s["sent"]).floor("15min"))
        if i < 20 or i + 1 >= len(b):
            continue
        # the stored results have no entry or stop: rebuilt from the candle and the ATR of that moment
        tr = np.maximum(b["high"], b["close"].shift()) - np.minimum(b["low"], b["close"].shift())
        dist = risk_for(RiskSettings(), s["symbol"]).stop_atr_multiple * float(
            tr.rolling(14).mean().iloc[i - 1]
        )
        d, e = (1 if s["side"] == BUY else -1), float(b["open"].iloc[i + 1])
        o, h, lo, c = (b[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
        z = min(i + LIFE, len(b) - 1)
        end = max(b.index.searchsorted(pd.Timestamp(s["closed"])), i + 1)
        row = {
            "symbol": s["symbol"],
            "side": s["side"],
            "sent": s["sent"][:16],
            "outcome": s["outcome"],
            "tp": s["tp"],
        }
        row["r"] = s.get("r", np.nan)
        row["later_tp"] = reach(h, lo, d, e, dist, end, z)
        for name, stops in STYLES.items():
            row[name] = follow(h, lo, c, o, d, e, dist, i + 1, z, stops)[1]
        rows.append(row)
    x = pd.DataFrame(rows)
    if x.empty:
        return print("no finished signals with prices")
    print(f"{len(x)} signals sent {x['sent'].min()} to {x['sent'].max()}")
    x["further"], x["all"] = x["later_tp"] > x["tp"], x["later_tp"] == N
    print(
        x.groupby("outcome")
        .agg(n=("tp", "size"), further=("further", "sum"), all_tps=("all", "sum"))
        .to_string()
    )
    print(
        "\nGold, one by one\n"
        + x[x["symbol"] == "XAUUSD"][["side", "sent", "outcome", "tp", "r", "later_tp"]].to_string(
            index=False
        )
    )
    print("\nEach style on the same signals (R, before the spread, three days at most)")
    print(x[list(STYLES)].sum().round(1).to_string())


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("markets", nargs="*", help="market or market:spread")
    p.add_argument("--folder")
    p.add_argument("--sent", help="a copy of telegram.json")
    p.add_argument("--bars", type=int, default=99_999)
    p.add_argument("--workers", type=int, default=2)
    a = p.parse_args()

    def history(symbol: str, bars: int = a.bars) -> pd.DataFrame:
        if a.folder:
            return load_csv(Path(a.folder) / f"{symbol}.csv")
        from apex.providers import fetch_mt5

        return fetch_mt5(symbol, bars=bars).iloc[:-1]

    if a.sent:
        really_sent(a.sent, lambda s: history(s, 5000))
    jobs = []
    for m in a.markets:
        symbol, _, spread = m.partition(":")
        df = history(symbol)
        jobs.append((symbol, df, float(spread or typical_spread(symbol, float(df["close"].median())))))
    if not jobs:
        return
    every, later = [], []
    with ProcessPoolExecutor(min(a.workers, len(jobs))) as pool:
        for info, d, x in pool.map(market, jobs):
            print("\n" + info)
            print(
                d[d["signals"] == "rules"]
                .drop(columns=["market", "signals"])
                .round(1)
                .to_string(index=False),
                flush=True,
            )
            every.append(d)
            later.append(x)
    d = pd.concat(every)
    print("\nAll markets together")
    print(
        d.groupby(["signals", "same way", "stop moves to"], sort=False)[["n", "R_old", "R_new", "R"]]
        .sum()
        .round(1)
        .to_string()
    )
    x = pd.concat(later)
    print(
        "\nNow: after the stop or the entry was hit, before a signal the other way or three days (% of those signals)"
    )
    t = (
        x[x["signals"] == "rules"]
        .groupby(["market", "how"], sort=False)
        .agg(n=("hit", "size"), went_further=("further", "mean"), reached_TP5=("all", "mean"))
    )
    t[["went_further", "reached_TP5"]] *= 100
    print(t.round(0).to_string())


if __name__ == "__main__":
    main()
