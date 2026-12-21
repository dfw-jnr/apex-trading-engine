"""The live brake: real money sits out a strategy that is losing on a market.

Once the bot's last 15 closed trades of one strategy on one market add up to -8R or worse (1R is
what a trade risks at its stop), new trades of that pair are not copied to real accounts for 30
days. The practice bot keeps taking them. After the 30 days the count starts again from zero.

Tested 2026-12-21 on June 2024 to November 2026 (gold token, BTC, ETH, SOL, XRP; the rules, the
rules with the mood filter and the smart-money checklist; after spread; sum of the 15 pairs):

                     first 70%: result  average worst drop    last 30%: result  average worst drop
  no brake                       +287R                 65R               -210R                 50R
  brake                          +459R                 40R                -68R                 33R
  random 30-day pauses           +196R                 54R                -67R                 35R

It made drops about a third smaller. On the newest part that came from trading less: pauses at random moments did
as well. It also cost gold's rules some profit (+29R became +19R there). So it is protection
against long losing runs, not a way to earn more. The pause is worked out from the closed trades every
time, so there is nothing to save.
"""

from __future__ import annotations

import pandas as pd

TRADES = 15
LIMIT_R = 8.0
DAYS = 30


def result_r(t: dict) -> float | None:
    """A closed trade's result in R, or None when its risk isn't known."""
    risk = abs(t["entry"] - t.get("stop0", t["stop"])) * t["volume"] * float(t.get("usd") or 1)
    return t["pnl"] / risk if risk > 0 else None


def paused_until(closed: list[dict], symbol: str, strategy: str, now: pd.Timestamp) -> pd.Timestamp | None:
    """When the pause of `strategy` on `symbol` ends, or None when it isn't paused at `now`."""
    mine = [t for t in closed
            if t["symbol"] == symbol and t.get("strategy") == strategy and not t.get("voided")]  # fmt: skip
    until, recent = None, []
    for t in sorted(mine, key=lambda t: pd.Timestamp(t["exit_time"])):
        if until is not None and pd.Timestamp(t["time"]) < until:
            continue  # a practice trade opened during the pause, or one already running when it began
        r = result_r(t)
        if r is None:
            continue
        recent = [*recent, r][-TRADES:]
        if len(recent) == TRADES and sum(recent) <= -LIMIT_R:
            until, recent = pd.Timestamp(t["exit_time"]) + pd.Timedelta(days=DAYS), []
    return until if until is not None and now < until else None


def paused(closed: list[dict], now: pd.Timestamp) -> list[dict]:
    """Every pair that is paused now, for the page."""
    out = []
    for symbol, strategy in sorted({(t["symbol"], t.get("strategy") or "") for t in closed}):
        until = paused_until(closed, symbol, strategy, now)
        if until is not None:
            out.append({"symbol": symbol, "strategy": strategy, "until": until.isoformat()})
    return out
