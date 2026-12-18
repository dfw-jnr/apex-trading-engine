"""Small shared checks: stale signals and pip sizes."""

from __future__ import annotations

CRYPTO = {"BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD", "BNBUSD", "DOGEUSD", "ADAUSD", "LTCUSD"}
# A spread that eats this share of the stop distance makes the trade a coin toss: skip it.
MAX_SPREAD_SHARE = 0.5


def stale_reason(dirn: int, ref: float, stop_dist: float, bid: float | None, ask: float | None) -> str | None:
    """Why a signal is no longer worth taking, or None when it still is.

    `ref` is the close of the candle that gave the signal, `stop_dist` the distance to its stop.
    - the spread is wider than half the stop distance (the trade would start most of the way to its stop);
    - the price has already gone through the stop the signal would have had;
    - the price has already run a whole stop distance the right way (the move is gone, entering now chases it).
    """
    if not (bid and ask and stop_dist > 0 and ref > 0):
        return None
    spread = max(0.0, ask - bid)
    if spread >= MAX_SPREAD_SHARE * stop_dist:
        return f"the spread ({spread:.5g}) is more than half the stop distance ({stop_dist:.5g})"
    exit_side = bid if dirn > 0 else ask  # a buy is stopped out at the bid, a sell at the ask
    entry_side = ask if dirn > 0 else bid
    if (exit_side - (ref - dirn * stop_dist)) * dirn <= 0:
        return "the price has already gone through the stop"
    if (entry_side - ref) * dirn >= stop_dist:
        return "the price has already run a full stop distance, the move is gone"
    return None


def pip_size(symbol: str, price: float) -> float:
    """The size of one pip as signal groups count them: 0.0001 on most currency pairs, 0.01 on yen pairs,
    0.1 on gold, 0.01 on silver and oil, one point on indices and large-priced coins."""
    s = symbol.upper()
    if s == "XAUUSD":
        return 0.1
    if s in ("XAGUSD", "USOIL", "UKOIL"):
        return 0.01
    if s in CRYPTO:
        return 1.0 if price >= 1000 else 0.01 if price >= 10 else 0.0001
    if len(s) == 6 and s.isalpha():
        return 0.01 if "JPY" in s else 0.0001
    return 1.0


def unit(symbol: str, price: float | None = None) -> str:
    """ "points" where one pip is a whole point (indices, Bitcoin, Ether), else "pips"."""
    return "points" if pip_size(symbol, price if price is not None else 1e6) == 1.0 else "pips"


def pips(symbol: str, distance: float, price: float) -> float:
    return round(distance / pip_size(symbol, price), 1)
