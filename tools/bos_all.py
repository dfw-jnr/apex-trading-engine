"""Which markets, if any, suit the two @thesuitedtrader strategies (bos_test.py, external_test.py)? Testing only.

    python tools/bos_all.py FOLDER            # FOLDER/m5, FOLDER/m15 and FOLDER/info.csv (market, category, spread)

With this many markets and versions some will look good by luck, so the same number of random trades (same way, size
and time of day, on another day) goes through the same sieve and shows how many to expect. Results are in R.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import bos_test
import external_test
import numpy as np
import pandas as pd

KEYS = ["tf", "tool", "setting", "market", "hours", "kind", "target"]
LEAST = 30  # trades in each part of the history


def cells(job):
    """One line per version: trades and results in the older and the newest part, and those of the random trades."""
    tool, folder, tf, name, spread, setting, draws = job
    try:
        if tool == "bos":
            d = bos_test.market((name, folder / tf, spread, draws, setting, None))
            d["kind"] = d["kind"] + "/" + d["zone"]
        else:
            d = external_test.market((name, folder / tf, None, spread, draws, 3, setting))
    except Exception as e:  # noqa: BLE001 - a market without enough prices is only left out
        print("left out:", tool, tf, name, setting, repr(e), flush=True)
        return pd.DataFrame()
    rows = []
    for (hours, kind, target), g in d.groupby(["hours", "kind", "target"]):
        new = g["new"].to_numpy()
        r, luck = g["r"].to_numpy(), np.stack(g["draws"].to_numpy())
        row = {
            "tf": tf,
            "tool": tool,
            "setting": setting,
            "market": name,
            "hours": hours,
            "kind": kind,
            "target": target,
        }
        row |= {
            "n_old": (~new).sum(),
            "n_new": new.sum(),
            "old": r[~new].sum(),
            "newest": r[new].sum(),
            "sd": r.std(),
            "win": (r > 0).mean(),
        }
        rows.append(row | {"luck_old": luck[~new].sum(axis=0), "luck_new": luck[new].sum(axis=0)})
    return pd.DataFrame(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("--draws", type=int, default=6)
    ap.add_argument("--workers", type=int, default=2)
    a = ap.parse_args()
    info = pd.read_csv(a.folder / "info.csv")
    jobs = []
    for x in info.itertuples():
        for tf in ("m5", "m15"):
            if x.spread > 0 and (a.folder / tf / f"{x.market}.csv.gz").exists():
                jobs += [
                    ("bos", a.folder, tf, x.market, x.spread, s, a.draws if s == 3 else 0) for s in (2, 3, 5)
                ]
                jobs += [
                    ("ext", a.folder, tf, x.market, x.spread, s, a.draws if s == 20 else 0)
                    for s in (10, 20, 40)
                ]
    with ProcessPoolExecutor(a.workers) as ex:
        d = pd.concat(ex.map(cells, jobs), ignore_index=True)
    d.drop(columns=["luck_old", "luck_new"]).to_csv(a.folder / "cells.csv", index=False)
    pd.set_option("display.width", 200)
    base = d[d["setting"].isin([3, 20])].copy()
    base["n"], base["R"] = base["n_old"] + base["n_new"], base["old"] + base["newest"]
    print("markets:", base["market"].nunique(), "versions:", len(base))

    g = base[base["hours"] == "all day"].groupby(["tf", "tool", "kind", "target"])
    t = g[["n", "old", "newest", "R"]].sum()
    t["per trade"] = t["R"] / t["n"]
    t["markets up"] = g["R"].apply(lambda r: (r > 0).sum())
    print("\nALL MARKETS TOGETHER\n" + t.round(3).to_string())

    ok = base[(base["n_old"] >= LEAST) & (base["n_new"] >= LEAST)].copy()
    lo, ln = np.stack(ok["luck_old"].to_numpy()), np.stack(ok["luck_new"].to_numpy())
    good = (ok["old"] > 0) & (ok["newest"] > 0)
    luck = ((lo > 0) & (ln > 0)).sum(axis=0)
    print(
        f"\nUP IN BOTH PARTS: {good.sum()} of {len(ok)}; random trades: {luck.mean():.0f} (from {luck.min()} to {luck.max()})"
    )
    # the same, asking for a result well above zero
    se = ok["sd"] * np.sqrt(ok["n"])
    strong = good & (ok["R"] > 2 * se)
    luck = ((lo > 0) & (ln > 0) & (lo + ln > 2 * se.to_numpy()[:, None])).sum(axis=0)
    print(
        f"AND WELL ABOVE ZERO: {strong.sum()}; random trades: {luck.mean():.1f} (from {luck.min()} to {luck.max()})"
    )

    ok["score"] = ok["old"] / (ok["sd"] * np.sqrt(ok["n_old"]))
    for top in (10, 30, 100):
        p = ok.nlargest(top, "score")
        print(
            f"best {top} on the older part: older {p['old'].sum():+.0f}R, then newest {p['newest'].sum():+.0f}R over {p['n_new'].sum()} trades, {(p['newest'] > 0).sum()} of {top} up"
        )

    # how the winners do with nearby settings and on the other candle size
    d["R"] = d["old"] + d["newest"]
    near = d.groupby(["market", "tool", "hours", "kind", "target", "tf"])["R"].agg(
        ["sum", lambda r: (r > 0).sum()]
    )
    near = near.set_axis(["near R", "near up"], axis=1).unstack("tf")
    near.columns = [f"{x} {tf}" for x, tf in near.columns]
    show = ok[good].join(near, on=["market", "tool", "hours", "kind", "target"])
    show["z"] = show["R"] / (show["sd"] * np.sqrt(show["n"]))
    cols = [
        "market",
        "tf",
        "tool",
        "hours",
        "kind",
        "target",
        "n",
        "win",
        "old",
        "newest",
        "R",
        "z",
        *near.columns,
    ]
    print(
        "\nBEST 40 (near = the three settings, by candle size)\n"
        + show.nlargest(40, "z")[cols].round(2).to_string(index=False)
    )

    m = ok[ok["hours"] == "all day"].groupby("market")
    t = pd.DataFrame(
        {
            "versions": m.size(),
            "up both": m.apply(lambda x: ((x["old"] > 0) & (x["newest"] > 0)).sum(), include_groups=False),
            "per trade": m["R"].sum() / m["n"].sum(),
        }
    )
    t["luck"] = m.apply(
        lambda x: (np.stack(x["luck_old"]) + np.stack(x["luck_new"])).mean(axis=1).sum() / x["n"].sum(),
        include_groups=False,
    )
    print("\nBY MARKET, all versions\n" + t.sort_values("per trade", ascending=False).round(3).to_string())


if __name__ == "__main__":
    main()
