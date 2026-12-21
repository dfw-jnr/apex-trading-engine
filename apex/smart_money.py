"""Smart-money checklist: four price-action checks on the base candles, scored as a percentage.

- BOS (break of structure): a candle closes beyond the last confirmed swing high (up) or low (down).
  The newest break sets the direction, and the move that made it is the "leg".
- Liquidity sweep: shortly before the break, or in its leg, price poked beyond an earlier swing on the other
  side and closed back inside. The stops resting there were taken before the move started.
- FVG (fair value gap): the leg left a gap between the first and third of three candles, and no
  candle has closed through it since.
- OTE retracement (optimal trade entry): price has pulled back 61.8% to 79% of the leg.

Each check is a tick worth 25%. All four together (100%) is a BUY or SELL; fewer is HOLD. The leg
ends when price closes beyond its start, when structure breaks the other way, or after a day
without a new extreme. Only closed swings and past candles are used, so nothing repaints.
"""

from __future__ import annotations

from collections import deque

import numpy as np
import pandas as pd

from apex import indicators as ind
from apex.signals import BUY, HOLD, SELL

NAME = "Smart-money checklist (4/4)"
CHECKS = ("bos", "sweep", "fvg", "ote")
LABELS = {"bos": "BOS", "sweep": "Liquidity Sweep", "fvg": "FVG", "ote": "OTE Retracement"}

SWING = 3  # candles on each side that make a swing high or low
SWEEP_MEMORY = 40  # a sweep counts for a break of structure up to this many candles later
LEG_LIFE = 96  # candles without a new extreme before a leg is dropped
OTE_FROM, OTE_TO = 0.618, 0.79
MIN_GAP_ATR = 0.1  # smaller gaps are noise


def checklist(bars: pd.DataFrame) -> pd.DataFrame:
    """Per candle: `dir` (1 up, -1 down, 0 no structure), one boolean per check, and `ticks` (0 to 4)."""
    h, l, c = (bars[k].to_numpy(dtype=float) for k in ("high", "low", "close"))  # noqa: E741
    atr = ind.atr(bars).to_numpy()
    n = len(bars)
    direction = np.zeros(n, dtype=int)
    ticks = {k: np.zeros(n, dtype=bool) for k in CHECKS}

    # Sell-side is handled as buy-side on mirrored prices: index 0 looks up, 1 looks down.
    highs, lows, closes = (h, -l), (l, -h), (c, -c)
    top: list[tuple[int, float] | None] = [None, None]  # the last swing high not broken yet
    floors: tuple[deque, deque] = (deque(maxlen=5), deque(maxlen=5))  # recent swing lows, to be swept
    swept = [-(10**9), -(10**9)]  # candle of the last sweep
    leg: dict | None = None

    for i in range(n):
        p = i - SWING  # the candle that can be confirmed as a swing now
        broke = None
        for s in (0, 1):
            hi, lo, cl = highs[s], lows[s], closes[s]
            if p >= SWING:
                window = slice(p - SWING, i + 1)
                if hi[p] == hi[window].max():
                    top[s] = (p, hi[p])
                if lo[p] == lo[window].min():
                    floors[s].append(lo[p])
            # Levels closed through are gone; levels only poked through were swept.
            for level in list(floors[s]):
                if cl[i] < level:
                    floors[s].remove(level)
                elif lo[i] < level:
                    floors[s].remove(level)
                    swept[s] = i
            if top[s] and cl[i] > top[s][1]:
                broke = s

        if broke is not None:
            s = broke
            since = top[s][0]
            start = since + int(np.argmin(lows[s][since : i + 1]))
            top[s] = None
            if (
                leg and leg["s"] == s
            ):  # the same move carries on: keep its start unless a deeper pullback made one
                leg.update(start=start, low=lows[s][start])
            else:
                leg = {"s": s, "start": start, "low": lows[s][start], "high": -np.inf, "at": i, "gaps": []}
            leg["sweep"] = start - SWEEP_MEMORY <= swept[s] <= i
            leg["high"], leg["at"] = highs[s][start : i + 1].max(), i
            leg["gaps"] = [
                g for j in range(max(start + 2, 2), i + 1)
                if (g := _gap(highs[s], lows[s], atr, j)) and closes[s][j : i + 1].min() >= g
            ]  # fmt: skip
        elif leg:
            s = leg["s"]
            if highs[s][i] > leg["high"]:
                leg["high"], leg["at"] = highs[s][i], i
            leg["gaps"] = [g for g in leg["gaps"] if closes[s][i] >= g]
            if i >= 2 and (g := _gap(highs[s], lows[s], atr, i)):
                leg["gaps"].append(g)
            if closes[s][i] < leg["low"] or i - leg["at"] > LEG_LIFE:
                leg = None

        if not leg:
            continue
        s = leg["s"]
        size = leg["high"] - leg["low"]
        direction[i] = 1 if s == 0 else -1
        ticks["bos"][i] = True
        ticks["sweep"][i] = leg["sweep"]
        ticks["fvg"][i] = bool(leg["gaps"])
        ticks["ote"][i] = (
            size > 0
            and lows[s][i] <= leg["high"] - OTE_FROM * size
            and closes[s][i] >= leg["high"] - OTE_TO * size
        )

    out = pd.DataFrame({"dir": direction, **ticks}, index=bars.index)
    out["ticks"] = out[list(CHECKS)].sum(axis=1)
    return out


def _gap(high: np.ndarray, low: np.ndarray, atr: np.ndarray, i: int) -> float | None:
    """The far edge of the gap candle `i` completes (first candle's high), or None."""
    size = low[i] - high[i - 2]
    return high[i - 2] if size > 0 and size >= MIN_GAP_ATR * np.nan_to_num(atr[i]) else None


def smart_signals(evaluated: pd.DataFrame, checks: pd.DataFrame, need: int = 4) -> pd.DataFrame:
    """A copy of SignalEngine.evaluate's output whose score and signal come from the checklist."""
    out = evaluated.copy()
    k = checks.reindex(out.index)
    ticks, way = k["ticks"].fillna(0), k["dir"].fillna(0)
    out["rules_score"] = evaluated["score"]
    out["score"] = way * ticks / len(CHECKS)
    full = ticks >= need
    out["signal"] = np.where(full & (way > 0), BUY, np.where(full & (way < 0), SELL, HOLD))
    return out


def card(checks: pd.DataFrame) -> dict | None:
    """The newest candle's checklist, ready for the page."""
    if checks.empty:
        return None
    last = checks.iloc[-1]
    way, met = int(last["dir"]), int(last["ticks"])
    return {
        "side": BUY if way > 0 else SELL if way < 0 else None,
        "signal": (BUY if way > 0 else SELL) if met == len(CHECKS) else HOLD,
        "met": met,
        "total": len(CHECKS),
        "pct": round(100 * met / len(CHECKS)),
        "checks": [{"key": k, "name": LABELS[k], "ok": bool(last[k])} for k in CHECKS],
    }
