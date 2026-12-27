"""Per-market trading settings, kept only where testing showed they help.

XAUUSD (tested 2026-12-15 on 60,000 15-minute MetaTrader candles, June 2024 to December 2026,
0.20 spread). The settings were picked on the first 70% of that history. The last 30%
(March to December 2026) was never used to pick anything and served as the check:

                                      unseen 30%: return  profit factor  worst drop  trades
  default (1.5 ATR stop, 2R target)              +12.4%       1.01         -64.5%      904
  this profile                                    +92.0%       1.10         -35.7%      391

- agree: trade only when the 1h and 4h scores both point the way of the signal.
- stop 2 ATR, target 3R: gold's 15-minute noise kept hitting a 1.5 ATR stop.

The edge is still thin (profit factor 1.10), so this makes gold better, not safe.

2026-12-16, same data, with the bot's trailing stop, first 70% / unseen 30% (sum of R, profit factor):
- XAUUSD min_score 0.6 (only signals of 60%+): +58.7R PF 1.22 / +33.4R PF 1.32,
  against +74.4R PF 1.18 / +4.3R PF 1.02 for all signals. Better on both halves.
- BTCUSD hours 07-20 GMT: -4.5R PF 0.99 / +18.9R PF 1.11, against -26.6R / +10.9R. Better on both,
  still close to break-even.
- 2026-12-18: Boss lowered gold's cutoff to 0.5 for more signals (0.6 gave about 2 a week). Tested:
  0.6 PF 1.32 on the unseen part against about 1.02 for all signals, so this trades some edge for frequency.
- Tried and not used: the same filters on NAS100 (better on one half, worse on the other) and
  EURUSD (losing whatever the filter).

2026-12-27, Exness 15-minute candles from late 2022, spread and trailing stop included (tools/strategy_review.py),
oldest 70% / newest 30%, sum of R with a 3R target and then a 4R target:
- XAUUSD +55.9 / +39.7 and +54.7 / +57.9; signals of 60%+ alone +19.2 / +74.2 and +24.4 / +87.8.
- NAS100 +30.4 / +48.0 and +49.9 / +42.9; signals of 60%+ alone +57.2 / -8.9 and +66.1 / -7.8.
"""

from __future__ import annotations

from dataclasses import replace

import pandas as pd

from apex.signals import BUY, HOLD, SELL

PROFILES = {
    "XAUUSD": {"agree": True, "stop_atr_multiple": 2.0, "reward_risk_ratio": 4.0, "min_score": 0.5},
    "NAS100": {"reward_risk_ratio": 4.0},
    "BTCUSD": {"hours": (7, 20)},
}


def _plain(symbol: str | None) -> str:
    return (symbol or "").replace("DEMO:", "").upper()


def profile(symbol: str | None) -> dict:
    return PROFILES.get(_plain(symbol), {})


def risk_for(risk, symbol: str | None):
    """The risk settings with this market's stop and target sizes."""
    p = profile(symbol)
    keys = {k: p[k] for k in ("stop_atr_multiple", "reward_risk_ratio") if k in p}
    return replace(risk, **keys) if keys else risk


def filter_signals(sigs: pd.DataFrame, symbol: str | None, timeframes) -> pd.DataFrame:
    """Drop BUYs and SELLs that this market's profile does not allow."""
    p = profile(symbol)
    if not p:
        return sigs
    out = sigs.copy()
    trade = out["signal"].isin([BUY, SELL])
    if "min_score" in p and "score" in out:
        out.loc[trade & (out["score"].abs() < p["min_score"]), "signal"] = HOLD
    if "hours" in p:
        start, end = p["hours"]
        hour = pd.DatetimeIndex(out.index).hour
        out.loc[trade & ~((hour >= start) & (hour < end)), "signal"] = HOLD
    if not p.get("agree"):
        return out
    sigs = out
    cols = [f"score_{tf}" for tf in list(timeframes)[1:] if f"score_{tf}" in sigs]  # the higher timeframes
    if not cols:
        return sigs
    out = sigs.copy()
    scores = out[cols].fillna(0)
    up, down = (scores > 0).all(axis=1), (scores < 0).all(axis=1)
    out.loc[(out["signal"] == BUY) & ~up, "signal"] = HOLD
    out.loc[(out["signal"] == SELL) & ~down, "signal"] = HOLD
    return out
