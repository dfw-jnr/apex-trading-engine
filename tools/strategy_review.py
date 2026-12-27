"""Which strategies, with which settings, really make money on each market?

    python tools/strategy_review.py XAUUSD NAS100 BTCUSD                   # MetaTrader's own prices
    python tools/strategy_review.py XAUUSD:0.2 BTCUSD:15 --folder prices   # prices/XAUUSD.csv and so on

Each argument is market or market:spread. It only reads prices: it never trades and never touches
the bot. Every strategy is traded the way the bot trades: at the next open after a new signal, one
trade at a time, out at the stop, the target or the opposite signal, the spread paid. Results are in
R, multiples of the amount risked.

Settings are picked on the oldest 70% of the history only. The newest 30% then shows what they were
worth on prices that played no part in the choice.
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

from apex import daily_levels, regime, setups, smart_money  # noqa: E402
from apex.config import RiskSettings  # noqa: E402
from apex.data import load_csv, resample  # noqa: E402
from apex.profiles import profile, risk_for  # noqa: E402
from apex.providers import typical_spread  # noqa: E402
from apex.signals import BUY, SELL, SignalEngine  # noqa: E402

SPLIT = 0.7
LONGEST = 1500  # candles a trade is followed for (about 15 days)
STOPS, TARGETS = (1.5, 2.0, 3.0), (2.0, 3.0, 4.0)
MIN_TRADES = 60


def outcomes(b: pd.DataFrame, i, d, stop, target, atr, trail: bool) -> tuple[np.ndarray, np.ndarray]:
    """For signals at candles `i` in directions `d`: the candle each trade ends on and its result in R,
    if no opposite signal comes first. Trail: from 1.5R up, the stop follows 1.5 ATR behind the best price."""
    o, h, lo, c = (b[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    n = len(b)
    end, res = np.full(len(i), n - 1), np.full(len(i), np.nan)
    live = np.flatnonzero((i + 1 < n) & (np.abs(stop) > 0))
    e = o[np.minimum(i + 1, n - 1)]
    risk = (e - stop) * d
    live = live[(risk[live] > 0) & ((target[live] - e[live]) * d[live] > 0)]
    s, best = stop.copy(), e.copy()
    for k in range(1, LONGEST + 1):
        live = live[i[live] + k < n]
        if not len(live):
            break
        j, dd = i[live] + k, d[live]
        hi, low = np.where(dd > 0, h[j], lo[j]), np.where(dd > 0, lo[j], h[j])
        out = (low - s[live]) * dd <= 0
        won = ~out & ((hi - target[live]) * dd >= 0)
        # A stop already passed at the open (a gap) fills at the open, not at the stop.
        fill = np.where(dd > 0, np.minimum(s[live], o[j]), np.maximum(s[live], o[j]))
        res[live[out]] = ((fill - e[live]) * dd / risk[live])[out]
        res[live[won]] = ((target[live] - e[live]) * dd / risk[live])[won]
        end[live[out | won]] = j[out | won]
        if trail:
            best[live] = np.where(dd > 0, np.maximum(best[live], hi), np.minimum(best[live], hi))
            new = best[live] - dd * 1.5 * atr[j]
            up = ((best[live] - e[live]) * dd >= 1.5 * risk[live]) & ((new - s[live]) * dd > 0)
            up &= (c[j] - new) * dd > 0
            s[live[up]] = new[up]
        live = live[~(out | won)]
    if len(live):
        z = np.minimum(i[live] + LONGEST, n - 1)
        end[live], res[live] = z, (c[z] - e[live]) * d[live] / risk[live]
    return end, res


def walk(o, sig, risk, cost, end, res) -> tuple[np.ndarray, np.ndarray]:
    """The bot's order of events over one column of signals (+1, -1, 0): a trade starts on a new signal
    only, and an opposite signal closes it at the next open. Gives each trade's candle and result."""
    new = np.flatnonzero((sig != 0) & (sig != np.r_[0, sig[:-1]]))
    at, r, free, n = [], [], -1, len(sig)
    turns = {1: new[sig[new] == -1], -1: new[sig[new] == 1]}
    for i in new:
        if i < free or not np.isfinite(res[i]):
            continue
        t = turns[sig[i]]
        p = np.searchsorted(t, i, side="right")
        z, x = end[i], res[i]
        if p < len(t) and t[p] + 1 <= z and t[p] + 1 < n:
            z = t[p]
            x = (o[z + 1] - o[i + 1]) * sig[i] / risk[i]
        at.append(i)
        r.append(x - cost / risk[i])
        free = z
    return np.array(at, dtype=int), np.array(r)


def flips(o, i, d, dist, end, res, cost) -> tuple[np.ndarray, np.ndarray]:
    """One trade at a time from signals at candles `i`; the next opposite signal closes it at the next open."""
    at, r, q, m = [], [], 0, len(i)
    while q < m:
        z, x, k = end[q], res[q], q + 1
        while k < m and i[k] < z:
            if d[k] == -d[q]:
                x = (o[i[k] + 1] - o[i[q] + 1]) * d[q] / dist[q]
                break
            k += 1
        at.append(i[q])
        r.append(x - cost / dist[q])
        q = k
    return np.array(at, dtype=int), np.array(r)


def day_t(r: np.ndarray, days: np.ndarray) -> float:
    if len(r) < 20:
        return 0.0
    s = np.bincount(np.unique(days, return_inverse=True)[1], weights=r - r.mean())
    se = np.sqrt((s**2).sum()) / len(r)
    return float(r.mean() / se) if se > 0 else 0.0


def signal_sets(b, df, ev, tfs, model=None) -> dict[str, np.ndarray]:
    def num(x) -> np.ndarray:
        return x["signal"].map({BUY: 1, SELL: -1}).fillna(0).to_numpy().astype(int)

    out = {"rules": num(ev), "checklist": num(smart_money.smart_signals(ev, smart_money.checklist(b)))}
    for k in (setups.SWEEP, setups.BREAKOUT, setups.PULLBACK):
        out[setups.NAMES[k].lower()] = num(setups.setup_signals(k, df, ev, tfs))
    if model is not None:
        s = model.reindex(b.index).to_numpy()
        out["learning model"] = np.where(s >= 0.2, 1, np.where(s <= -0.2, -1, 0))
    return out


def market(job) -> tuple[str, list[dict], str]:
    symbol, df, spread, with_model, levels_only = job
    b = resample(df, "15min")
    engine = SignalEngine()
    ev = engine.evaluate(df).reindex(b.index)
    atr, o = ev["atr"].to_numpy(), b["open"].to_numpy(dtype=float)
    n, cut = len(b), int(len(b) * SPLIT)
    days, hour = b.index.normalize().asi8, b.index.hour.to_numpy()
    mood = (regime.classify(b) == regime.TRENDING).to_numpy()
    s1, s4 = (np.sign(ev[f"score_{t}"].fillna(0).to_numpy()) for t in engine.timeframes[1:])
    score = ev["score"].abs().fillna(0).to_numpy()
    model = None
    if with_model:
        from apex import ml

        model = ml.FORECASTER.scores(df, engine, symbol, ev)
    rows = []

    def add(name, settings, now, at, r):
        old, new = at < cut, at >= cut
        half = at < cut // 2
        g = lambda x: float(x.sum())  # noqa: E731
        loss = lambda x: -g(x[x < 0]) or np.nan  # noqa: E731
        rows.append({
            "market": symbol, "strategy": name, "settings": settings, "now": now,
            "n_old": int(old.sum()), "R_old": g(r[old]), "R_old1": g(r[half]), "R_old2": g(r[old & ~half]),
            "t_old": day_t(r[old], days[at[old]]), "n_new": int(new.sum()), "R_new": g(r[new]),
            "pf_new": g(r[new][r[new] > 0]) / loss(r[new]), "t_new": day_t(r[new], days[at[new]]),
        })  # fmt: skip

    p, risk0 = profile(symbol), risk_for(RiskSettings(), symbol)
    sets = {} if levels_only else signal_sets(b, df, ev, engine.timeframes, model)
    for name, sig in sets.items():
        usable = (sig != 0) & (atr > 0)
        i = np.flatnonzero(usable)
        masks = {}
        cuts = (0.25, 0.5, 0.6) if name == "rules" else (0.0,)
        for m, a, hh, sc in itertools.product((0, 1), (0, 1), (0, 1), cuts):
            keep = np.ones(n, bool)
            if m:
                keep &= mood
            if a:
                keep &= (s1 == sig) & (s4 == sig)
            if hh:
                keep &= (hour >= 7) & (hour < 20)
            if sc:
                keep &= score >= sc
            masks[(m, a, hh, sc)] = np.where(keep & usable, sig, 0)
        for st, tg, tr in itertools.product(STOPS, TARGETS, (True, False)):
            d, e = sig[i], o[np.minimum(i + 1, n - 1)]
            dist = st * atr[i]
            end, res, rk = np.full(n, n - 1), np.full(n, np.nan), np.full(n, np.nan)
            end[i], res[i] = outcomes(b, i, d, e - d * dist, e + d * tg * dist, atr, tr)
            rk[i] = dist
            for (m, a, hh, sc), x in masks.items():
                now = (
                    tr and st == risk0.stop_atr_multiple and tg == risk0.reward_risk_ratio
                    and a == int(p.get("agree", False)) and hh == int("hours" in p)
                    and (name != "rules" or sc == max(0.25, p.get("min_score", 0)))
                )  # fmt: skip
                text = f"stop {st} ATR, target {tg:g}R" + ", trail" * tr + ", trending only" * m
                text += ", 1h+4h agree" * a + ", 07-20 GMT" * hh + (f", {sc:.0%}+" if sc else "")
                add(name, text, now and (name == "rules" or not m), *walk(o, x, rk, spread, end, res))

    found: dict = {}
    plans = [(daily_levels.FAILED, x) for x in (0.5, 1.0)] + [(daily_levels.RETEST, x) for x in (2.0, 3.0)]
    plans += [(daily_levels.CLOSE, x) for x in (1.0, 2.0, 3.0, 4.0)]
    for bu, (kind, tg), tr in itertools.product((0.25, 0.5, 1.0, 2.0), plans, (True, False)):
        share = tg if kind == daily_levels.FAILED else 1.0
        if (bu, share) not in found:
            found[bu, share] = daily_levels.setups(b, daily_levels.Rules(buffer_atr=bu, failed_target=share))
        t = found[bu, share]
        t = t[(t["kind"] == kind) & (t["i"] + 1 < n)]
        i, d, stop = t["i"].to_numpy(), t["dir"].to_numpy(), t["stop"].to_numpy(dtype=float)
        e = o[i + 1]
        dist = (e - stop) * d
        target = np.where(t["target"].notna(), t["target"], e + d * tg * dist).astype(float)
        end, res = outcomes(b, i, d, stop, target, atr, tr)
        good = (dist > 2 * spread) & np.isfinite(res)
        for how, hh in itertools.product(("any", "with", "against"), (0, 1)):
            ok = good & (~np.bool_(hh) | ((hour[i] >= 7) & (hour[i] < 20)))
            if how != "any":
                ok &= s4[i] == (d if how == "with" else -d)
            at, r, free = [], [], -1
            for q in np.flatnonzero(ok):
                if i[q] >= free:
                    at.append(i[q])
                    r.append(res[q] - spread / dist[q])
                    free = end[q]
            text = f"stop {bu} ATR beyond, target " + (
                f"{tg:.0%} of the way" if kind == daily_levels.FAILED else f"{tg:g}R"
            )
            text += ", trail" * tr + (f", {how} the 4h trend" if how != "any" else "") + ", 07-20 GMT" * hh
            add(f"yesterday's high/low: {kind}", text, how == "any" and not hh and tr and bu == 0.25 and tg == (1 if kind == daily_levels.FAILED else 2),
                np.array(at, dtype=int), np.array(r))  # fmt: skip
    for bu, once, tg, tr in itertools.product(
        (0.25, 0.5, 1.0, 2.0), (True, False), (1.0, 2.0, 3.0, 4.0, "range"), (True, False)
    ):
        if ("both", bu, once) not in found:
            found["both", bu, once] = daily_levels.both_ways(b, bu, once)
        t = found["both", bu, once]
        t = t[t["i"] + 1 < n]
        i, d, stop = t["i"].to_numpy(), t["dir"].to_numpy(), t["stop"].to_numpy(dtype=float)
        e = o[i + 1]
        dist = (e - stop) * d
        target = e + d * (2.0 if tg == "range" else tg) * dist
        if tg == "range":  # back into yesterday's range: aim for its other side
            target = np.where(t["other"].notna(), t["other"], target)
        end, res = outcomes(b, i, d, stop, target.astype(float), atr, tr)
        good = (dist > 2 * spread) & np.isfinite(res)
        for how, hh in itertools.product(("any", "with", "against"), (0, 1)):
            ok = good & (~np.bool_(hh) | ((hour[i] >= 7) & (hour[i] < 20)))
            if how != "any":
                ok &= s4[i] == (d if how == "with" else -d)
            q = np.flatnonzero(ok)
            at, r = flips(o, i[q], d[q], dist[q], end[q], res[q], spread)
            text = f"stop {bu} ATR beyond, target " + ("other side" if tg == "range" else f"{tg:g}R")
            text += ", trail" * tr + (f", {how} the 4h trend" if how != "any" else "") + ", 07-20 GMT" * hh
            text += "" if once else ", every close"
            add(f"yesterday's high/low: {daily_levels.BOTH}", text,
                how == "any" and not hh and tr and once and bu == 0.25 and tg in (2.0, "range"), at, r)  # fmt: skip
    info = f"{symbol}: {n:,} candles {b.index[0].date()} to {b.index[-1].date()}, newest part from {b.index[cut].date()}, spread {spread:g}"
    return symbol, rows, info


def pick(x: pd.DataFrame) -> pd.Series | None:
    """The best settings on the oldest part alone: enough trades, both of its halves positive."""
    ok = x[(x["n_old"] >= MIN_TRADES) & (x["R_old1"] > 0) & (x["R_old2"] > 0)]
    return ok.loc[ok["t_old"].idxmax()] if len(ok) else None


def report(rows: pd.DataFrame) -> None:
    show = ["n_old", "R_old", "t_old", "n_new", "R_new", "pf_new", "t_new"]
    for symbol, x in rows.groupby("market", sort=False):
        print(f"\n===== {symbol}")
        for name, y in x.groupby("strategy", sort=False):
            enough = y[y["n_old"] >= MIN_TRADES]
            both = ((enough["R_old"] > 0) & (enough["R_new"] > 0)).mean() if len(enough) else 0
            print(f"-- {name}: {both:.0%} of {len(enough)} settings positive in both parts")
            for label, rs in (("now  ", [r for _, r in y[y["now"]].iterrows()]), ("tuned", [pick(y)])):
                for r in rs:
                    if r is not None:
                        print(
                            f"   {label} "
                            + "  ".join(f"{k} {r[k]:.4g}" for k in show)
                            + f"  | {r['settings']}"
                        )


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("markets", nargs="+", help="market or market:spread")
    p.add_argument("--folder", help="read <market>.csv files from here instead of MetaTrader")
    p.add_argument("--bars", type=int, default=60_000)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument(
        "--model", action="store_true", help="include the learning model (slow: it is trained week by week)"
    )
    p.add_argument("--levels", action="store_true", help="only yesterday's high/low")
    p.add_argument("--save", help="write every result to this CSV file")
    a = p.parse_args()
    jobs = []
    for m in a.markets:
        symbol, _, spread = m.partition(":")
        if a.folder:
            df = load_csv(Path(a.folder) / f"{symbol}.csv")
        else:
            from apex.providers import fetch_mt5

            df = fetch_mt5(symbol, bars=a.bars).iloc[:-1]  # without the candle still forming
        jobs.append(
            (
                symbol,
                df,
                float(spread or typical_spread(symbol, float(df["close"].median()))),
                a.model,
                a.levels,
            )
        )
    rows = []
    with ProcessPoolExecutor(min(a.workers, len(jobs))) as pool:
        for _, found, info in pool.map(market, jobs):
            print(info, flush=True)
            rows += found
    out = pd.DataFrame(rows)
    if a.save:
        out.to_csv(a.save, index=False)
    report(out)


if __name__ == "__main__":
    main()
