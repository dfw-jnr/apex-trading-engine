"""Do the 25 smart-money (ICT) ideas in apex/ict.py make APEX's predictions better?

    python tools/ict_test.py XAUUSD:XAGUSD:0.2 NAS100:SPX500:1.5        # MetaTrader's own prices
    python tools/ict_test.py BTCUSD:ETHUSD:15 --folder prices           # prices/BTCUSD.csv and so on

Each argument is market:sister market (for SMT):spread. It only reads prices: it never trades and
never touches the bot. Three questions, each answered on an earlier and a newer part of history:

1. On its own: when an idea points up or down, does a trade that way do better than the same kind of
   trade at any other time? (Stop 2 ATR, target 2R, out after 8 hours, spread paid.)
2. With the bot: do the rules' trades that agree with an idea do better than the ones that don't?
3. In the learning model: does it predict better with the ideas than without? It is always trained on
   the past and tested on what came next, in four steps over the newest half.
"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from apex import ict, regime  # noqa: E402
from apex.config import RiskSettings  # noqa: E402
from apex.data import load_csv, resample  # noqa: E402
from apex.odds import features as odds_features  # noqa: E402
from apex.profiles import filter_signals, risk_for  # noqa: E402
from apex.signals import BUY, SELL, SignalEngine  # noqa: E402

HOLD_BARS = 32  # 8 hours
STOP_ATR, TARGET_R = 2.0, 2.0
STEPS = 4
MODEL = dict(max_iter=200, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=80, l2_regularization=1.0)


def net_r(b: pd.DataFrame, atr: np.ndarray, spread: float, d: int) -> np.ndarray:
    """Result in R of a trade in direction d entered at the open after each candle (NaN near the end)."""
    o, h, lo, c = (b[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    n, m = len(o), len(o) - HOLD_BARS - 1
    out = np.full(n, np.nan)
    i = np.arange(m)
    risk = STOP_ATR * atr[:m]
    e = o[i + 1]
    r = np.zeros(m)
    done = ~(risk > 0)
    for k in range(1, HOLD_BARS + 1):
        j = i + k
        stop = (lo[j] <= e - risk) if d > 0 else (h[j] >= e + risk)
        hit = (h[j] >= e + TARGET_R * risk) if d > 0 else (lo[j] <= e - TARGET_R * risk)
        r[~done & stop] = -1.0
        r[~done & ~stop & hit] = TARGET_R
        done |= stop | hit
    late = ~done
    r[late] = (c[i + HOLD_BARS] - e)[late] * d / risk[late]
    out[:m] = np.where(risk > 0, r - spread / np.where(risk > 0, risk, 1), np.nan)
    return out


def day_t(x: np.ndarray, days: np.ndarray) -> float:
    """t-value of the mean of x, counting each day once (trades on one day are not independent)."""
    if len(x) < 30:
        return 0.0
    s = pd.Series(x - x.mean()).groupby(days).sum()
    se = np.sqrt((s**2).sum()) / len(x)
    return float(x.mean() / se) if se > 0 else 0.0


def rule_trades(b, signal, atr, stop, reward, spread) -> pd.DataFrame:
    """The bot's way of trading: next open, one at a time, out on stop, target or the opposite signal."""
    o, h, lo = (b[k].to_numpy(dtype=float) for k in ("open", "high", "low"))
    s = signal.map({BUY: 1, SELL: -1}).fillna(0).to_numpy()
    rows, pos = [], 0
    at, e, d = 0, 0.0, 0.0  # signal candle, entry and stop distance of the open trade
    for i in range(1, len(b)):
        p = s[i - 1]
        if pos and p == -pos:
            rows.append((at, pos, ((o[i] - e) * pos - spread) / d))
            pos = 0
        if not pos and p and atr[i - 1] > 0:
            pos, e, d, at = p, o[i], atr[i - 1] * stop, i - 1
        if pos:
            if (lo[i] <= e - d) if pos > 0 else (h[i] >= e + d):
                rows.append((at, pos, -1 - spread / d))
                pos = 0
            elif (h[i] >= e + reward * d) if pos > 0 else (lo[i] <= e - reward * d):
                rows.append((at, pos, reward - spread / d))
                pos = 0
    return pd.DataFrame(rows, columns=["i", "dir", "r"])


def alone(F: pd.DataFrame, R: dict[int, np.ndarray], days, cut: int) -> list[dict]:
    rows = []
    for k, name in ict.NAMES.items():
        s = F[k].to_numpy()
        fresh = (s != 0) & (s != np.r_[0, s[:-1]])  # when the idea starts pointing somewhere
        row = {"idea": name}
        for part, sel in (("old", slice(0, cut)), ("new", slice(cut, None))):
            x, g = [], []
            for d in (1, -1):
                usual = np.nanmean(R[d][sel])
                hit = fresh[sel] & (s[sel] == d) & np.isfinite(R[d][sel])
                x.append(R[d][sel][hit] - usual)
                g.append(days[sel][hit])
            x, g = np.concatenate(x), np.concatenate(g)
            row |= {
                f"n_{part}": len(x),
                f"edge_{part}": x.mean() if len(x) else np.nan,
                f"t_{part}": day_t(x, g),
            }
        rows.append(row)
    return rows


def with_bot(F: pd.DataFrame, T: pd.DataFrame, days, cut: int) -> list[dict]:
    rows = []
    i, d, r = T["i"].to_numpy(), T["dir"].to_numpy(), T["r"].to_numpy()
    for k, name in ict.NAMES.items():
        s = F[k].to_numpy()[i] * d
        row = {"idea": name}
        for part, sel in (("old", i < cut), ("new", i >= cut)):
            yes, no = r[sel & (s > 0)], r[sel & (s <= 0)]
            row |= {f"n_{part}": len(yes), f"agree_{part}": yes.mean() if len(yes) else np.nan,
                    f"other_{part}": no.mean() if len(no) else np.nan,
                    f"sum_agree_{part}": yes.sum(), f"sum_all_{part}": r[sel].sum()}  # fmt: skip
        rows.append(row)
    return rows


def _trade(score_buy, score_sell, cut_buy, cut_sell, R, idx) -> list[float]:
    """Trades from the model's scores, one at a time, each held up to 8 hours."""
    out, free = [], -1
    for n, i in enumerate(idx):
        if i <= free:
            continue
        b, s = score_buy[n] - cut_buy, score_sell[n] - cut_sell
        if max(b, s) <= 0:
            continue
        r = R[1 if b >= s else -1][i]
        if np.isfinite(r):
            out.append(r)
            free = i + HOLD_BARS
    return out


def in_model(X: pd.DataFrame, F: pd.DataFrame, R, days) -> list[dict]:
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.metrics import log_loss, roc_auc_score

    n = len(X)
    base = X.to_numpy(dtype=float)
    more = np.column_stack([base, F.to_numpy(dtype=float)])
    ok = np.isfinite(R[1]) & np.isfinite(R[-1])
    y = {d: (R[d] > 1.0).astype(int) for d in (1, -1)}
    edges = np.linspace(n // 2, n, STEPS + 1).astype(int)
    rows = []
    rng = np.random.default_rng(0)
    for a, z in zip(edges[:-1], edges[1:], strict=True):
        train = np.where(ok[: a - HOLD_BARS - 1])[0]
        fit, tail = train[: int(len(train) * 0.85) - HOLD_BARS], train[int(len(train) * 0.85) :]
        test = np.arange(a, z)[ok[a:z]]
        row = {"from": str(X.index[a].date())}
        P = {}
        for label, Z in (("without", base), ("with", more)):
            p, cuts = {}, {}
            for d in (1, -1):
                m = HistGradientBoostingClassifier(random_state=0, **MODEL).fit(Z[fit], y[d][fit])
                p[d] = m.predict_proba(Z[test])[:, 1]
                cuts[d] = np.quantile(m.predict_proba(Z[tail])[:, 1], 0.95)
            P[label] = p
            t = _trade(p[1], p[-1], cuts[1], cuts[-1], R, test)
            row |= {
                f"auc_{label}": np.mean([roc_auc_score(y[d][test], p[d]) for d in (1, -1)]),
                f"loss_{label}": np.mean([log_loss(y[d][test], p[d]) for d in (1, -1)]),
                f"way_{label}": roc_auc_score((R[1] > R[-1])[test], p[1] - p[-1]),  # which way, not when
                f"trades_{label}": len(t), f"r_{label}": float(np.sum(t)),
            }  # fmt: skip
        # Is the change in "which way" bigger than luck? Redraw whole days.
        g = pd.factorize(days[test])[0]
        way = (R[1] > R[-1])[test]
        s0, s1 = (P[k][1] - P[k][-1] for k in ("without", "with"))
        where = [np.where(g == q)[0] for q in range(g.max() + 1)]
        diff = []
        for _ in range(100):
            pick = np.concatenate([where[q] for q in rng.integers(0, len(where), len(where))])
            diff.append(roc_auc_score(way[pick], s1[pick]) - roc_auc_score(way[pick], s0[pick]))
        row |= {"way_low": np.quantile(diff, 0.025), "way_high": np.quantile(diff, 0.975)}
        rows.append(row)
    return rows


def market(job) -> tuple[str, list, list, list, dict]:
    symbol, df, peer, spread, model = job
    b = resample(df, "15min")
    e = SignalEngine()
    ev = e.evaluate(df)
    atr = ev["atr"].to_numpy()
    F = ict.features(b, resample(peer, "15min") if peer is not None else None)
    R = {d: net_r(b, atr, spread, d) for d in (1, -1)}
    days = b.index.normalize().asi8
    cut = int(len(b) * 0.7)
    risk = risk_for(RiskSettings(), symbol)
    rules = filter_signals(ev, symbol, e.timeframes)
    if symbol == "XAUUSD":  # gold trades the rules only when the market trends
        rules = rules.copy()
        rules.loc[regime.classify(b) != regime.TRENDING, "signal"] = "HOLD"
    T = rule_trades(b, rules["signal"], atr, risk.stop_atr_multiple, risk.reward_risk_ratio, spread)
    info = {
        "candles": len(b),
        "from": str(b.index[0].date()),
        "to": str(b.index[-1].date()),
        "newer part from": str(b.index[cut].date()),
    }
    M = in_model(odds_features(b, ev), F, R, days) if model else []
    return symbol, alone(F, R, days, cut), with_bot(F, T, days, cut), M, info


def history(symbol: str, folder: str | None, bars: int) -> pd.DataFrame:
    if folder:
        return load_csv(Path(folder) / f"{symbol}.csv")
    from apex.providers import fetch_mt5

    return fetch_mt5(symbol, bars=bars).iloc[:-1]  # without the candle still forming


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("markets", nargs="+", help="market:sister:spread")
    p.add_argument("--folder", help="read <market>.csv files from here instead of MetaTrader")
    p.add_argument("--bars", type=int, default=60_000)
    p.add_argument("--no-model", action="store_true", help="skip question 3 (the slow one)")
    p.add_argument("--workers", type=int, default=2)
    a = p.parse_args()
    jobs = []
    for m in a.markets:
        symbol, sister, spread = m.split(":")
        jobs.append((symbol, history(symbol, a.folder, a.bars),
                     history(sister, a.folder, a.bars) if sister else None, float(spread), not a.no_model))  # fmt: skip
    pd.set_option("display.width", 220)
    pd.set_option("display.max_columns", 40)
    with ProcessPoolExecutor(min(a.workers, len(jobs))) as pool:
        for symbol, A, B, M, info in pool.map(market, jobs):
            print(f"\n===== {symbol} {info}")
            print("\n1. On its own (edge in R per trade over the usual trade that way, t-value by day)")
            print(pd.DataFrame(A).round(3).to_string(index=False))
            print("\n2. The rules' trades that agree with the idea, against the others (average R)")
            print(pd.DataFrame(B).round(3).to_string(index=False))
            if M:
                print("\n3. The learning model without and with the ideas (way: 0.5 is a coin toss)")
                print(pd.DataFrame(M).round(4).to_string(index=False))


if __name__ == "__main__":
    main()
