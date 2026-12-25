"""The 25 "smart money" (ICT) ideas as numbers, one row per candle, for testing and for learning.

Everything is known at the close of its candle: a swing counts 3 candles after it, a day once it has
ended. `signals` gives each idea that has a direction as +1 (bullish), -1 (bearish) or 0. `features`
adds the measurements behind them (distances in ATRs, candles since an event) for a model.

Days and sessions follow New York time, as these ideas do: a trading day runs from 18:00 to 17:00.

 1 liquidity     the nearer untaken pool draws price: highs above (+1) or lows below (-1)
 2 bsl           buy-side liquidity just swept (a wick above old highs that closed back): -1
 3 ssl           sell-side liquidity just swept: +1
 4 fvg           price came back into an open fair value gap and held
 5 ifvg          the same for a gap that was closed through, which then works the other way
 6-8 pd_zone     premium (upper part of the last 5 days' range, -1), discount (+1), equilibrium (0)
 9 ote           price is 61.8% to 79% back into the last leg
10 ob            price came back into an order block and held
11 breaker       the same for an order block that failed, which then works the other way
12 pd_array      at least two of 4, 5, 10 and 11 agree at this price
13 mss           market structure shift: structure flips with displacement
14 bos           break of structure in the direction it already had
15 cisd          change in state of delivery: a close through the open of the last opposite run of candles
16 smt           this market took a high (low) that its sister market did not
17 displacement  one candle with a body of at least 1.5 ATR
18 judas         the London open runs one side of the Asia range and comes back inside
19-20 po3        accumulation, manipulation, distribution: after a run on one side of the Asia range,
                 price is beyond the midnight open on the other side
21 daily_bias    yesterday closed beyond the day before (goes on), or swept it and failed (turns)
22 eq            equal highs (+1) or equal lows (-1) are the nearest untaken pair, a magnet
23 lrl           low resistance liquidity: clearly more untaken swings stacked on one side
24 nwog          the new week opening gap is still open: towards it
25 ndog          the new day opening gap is still open: towards it
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from apex import indicators as ind
from apex.smart_money import checklist

NAMES = {
    "liquidity": "Liquidity", "bsl": "BSL", "ssl": "SSL", "fvg": "FVG", "ifvg": "IFVG",
    "pd_zone": "Premium / Discount / Equilibrium", "ote": "OTE", "ob": "Order block", "breaker": "Breaker",
    "pd_array": "PD array", "mss": "MSS", "bos": "BOS", "cisd": "CISD", "smt": "SMT",
    "displacement": "Displacement", "judas": "Judas swing", "po3": "AMD / PO3", "daily_bias": "Daily bias",
    "eq": "EQH / EQL", "lrl": "LRL", "nwog": "NWOG", "ndog": "NDOG",
}  # fmt: skip

SWING = 3
MAX_SWINGS = 40  # untaken swings remembered on each side
MAX_ZONES = 12  # gaps and order blocks remembered
MIN_GAP_ATR = 0.15
DISPLACEMENT_ATR = 1.5
RECENT = 8  # candles for which an event still counts as fresh
STALE = 500  # "candles since" is capped here


def _gap_draw(o: np.ndarray, h, lo, c, starts: np.ndarray, atr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For the opening gap at each `starts` candle: +1/-1 towards it until price has crossed it, and the
    distance to its middle in ATRs. Gaps under 0.1 ATR don't count."""
    n = len(o)
    way, dist = np.zeros(n), np.zeros(n)
    a = b = None
    for i in range(1, n):
        if starts[i]:
            a, b = sorted((c[i - 1], o[i]))
            if b - a < 0.1 * atr[i - 1]:
                a = b = None
            else:
                side = 1 if o[i] < c[i - 1] else -1  # opened lower: the gap is above
        if a is None:
            continue
        if (side > 0 and h[i] >= b) or (side < 0 and lo[i] <= a):
            a = b = None
            continue
        way[i], dist[i] = side, ((a + b) / 2 - c[i]) / atr[i]
    return way, dist


def _structure(o, h, lo, c, atr) -> dict[str, np.ndarray]:
    """Swings, structure, gaps, order blocks and runs in one pass over the candles."""
    n = len(c)
    out = {k: np.zeros(n) for k in ("liquidity", "bsl", "ssl", "fvg", "ifvg", "ob", "breaker", "mss", "bos",
                                    "cisd", "eq", "lrl", "to_bsl", "to_ssl", "to_eqh", "to_eql",
                                    "to_bull_zone", "to_bear_zone", "structure")}  # fmt: skip
    since = {k: np.full(n, float(STALE)) for k in ("bsl", "ssl", "mss", "bos", "cisd")}
    last = {k: (-STALE, 0) for k in since}  # (candle, direction)
    highs: list[float] = []  # untaken swing highs, oldest first
    lows: list[float] = []
    top = bot = None  # newest unbroken swing: (candle, price)
    trend = 0
    gaps: list[list] = []  # [low, high, direction, inverted, born]
    blocks: list[list] = []
    run_dir, run_open = 0, o[0]  # the current run of same-coloured candles and where it opened
    prev_run = {1: None, -1: None}  # open of the last finished-or-running up and down run

    for i in range(n):
        a = atr[i]
        if not a > 0:
            continue
        j = i - SWING
        # Taken first, then add the swing this candle confirms (it is older than this candle).
        if highs and h[i] > min(highs):
            if any(c[i] < p < h[i] for p in highs):
                last["bsl"] = (i, -1)
            highs = [p for p in highs if p >= h[i]]
        if lows and lo[i] < max(lows):
            if any(lo[i] < p < c[i] for p in lows):
                last["ssl"] = (i, 1)
            lows = [p for p in lows if p <= lo[i]]
        if j >= SWING:
            w = slice(j - SWING, i + 1)
            if h[j] == h[w].max():
                highs = [*highs, h[j]][-MAX_SWINGS:]
                top = (j, h[j])
            if lo[j] == lo[w].min():
                lows = [*lows, lo[j]][-MAX_SWINGS:]
                bot = (j, lo[j])

        # Structure
        for d in (1, -1):
            s = top if d > 0 else bot
            if s is None or (c[i] - s[1]) * d <= 0:
                continue
            k0 = s[0]
            start = k0 + int(np.argmin(lo[k0 : i + 1]) if d > 0 else np.argmax(h[k0 : i + 1]))
            moved = np.max((c[start : i + 1] - o[start : i + 1]) * d) >= DISPLACEMENT_ATR * a
            if trend == -d:
                if moved:
                    last["mss"] = (i, d)
            else:
                last["bos"] = (i, d)
            trend = d
            if d > 0:
                top = None
            else:
                bot = None
            for k in range(start, max(-1, start - 10), -1):  # the last opposite candle before the move
                if (c[k] - o[k]) * d < 0:
                    blocks = [*blocks, [lo[k], h[k], d, False, i]][-MAX_ZONES:]
                    break

        # Gaps
        if i >= 2:
            if lo[i] - h[i - 2] >= MIN_GAP_ATR * a:
                gaps = [*gaps, [h[i - 2], lo[i], 1, False, i]][-MAX_ZONES:]
            elif lo[i - 2] - h[i] >= MIN_GAP_ATR * a:
                gaps = [*gaps, [h[i], lo[i - 2], -1, False, i]][-MAX_ZONES:]
        below, above = np.inf, np.inf
        for zones, fresh, flipped in ((gaps, "fvg", "ifvg"), (blocks, "ob", "breaker")):
            gone = []
            for z in zones:
                low, high, d, inverted, born = z
                if born == i:
                    continue
                if (c[i] < low) if d > 0 else (c[i] > high):  # closed through
                    if inverted:
                        gone.append(z)
                    else:
                        z[2], z[3], z[4] = -d, True, i
                    continue
                if lo[i] <= high and h[i] >= low and (c[i] - (low + high) / 2) * d > 0:
                    out[flipped if inverted else fresh][i] = d
                if d > 0:
                    below = min(below, max(c[i] - high, 0.0))
                else:
                    above = min(above, max(low - c[i], 0.0))
            for z in gone:
                zones.remove(z)
        out["to_bull_zone"][i] = min(below / a, 50)
        out["to_bear_zone"][i] = min(above / a, 50)

        # Runs of candles: a close through the open of the last opposite run
        d = int(np.sign(c[i] - o[i]))
        if d and d != run_dir:
            run_dir, run_open = d, o[i]
            prev_run[d] = run_open
        for d in (1, -1):
            level = prev_run[-d]
            if level is not None and run_dir == d and (c[i] - level) * d > 0:
                last["cisd"] = (i, d)
                prev_run[-d] = None

        # Where liquidity rests
        up = (min(highs) - c[i]) / a if highs else 50.0
        dn = (c[i] - max(lows)) / a if lows else 50.0
        out["to_bsl"][i], out["to_ssl"][i] = min(up, 50), min(dn, 50)
        out["liquidity"][i] = 0 if abs(up - dn) < 0.5 else (1 if up < dn else -1)
        eqh = _equal(sorted(highs), 0.1 * a)
        eql = _equal(sorted(lows, reverse=True), 0.1 * a)
        eh = (eqh - c[i]) / a if eqh is not None else 50.0
        el = (c[i] - eql) / a if eql is not None else 50.0
        out["to_eqh"][i], out["to_eql"][i] = min(eh, 50), min(el, 50)
        out["eq"][i] = 0 if min(eh, el) > 5 or eh == el else (1 if eh < el else -1)
        stacked = sum(p < c[i] + 5 * a for p in highs) - sum(p > c[i] - 5 * a for p in lows)
        out["lrl"][i] = np.sign(stacked) if abs(stacked) >= 2 else 0
        out["structure"][i] = trend
        for k, (at, d) in last.items():
            since[k][i] = min(i - at, STALE) * (d or 1)
            if i == at:
                out[k][i] = d
    return {**out, **{f"since_{k}": v for k, v in since.items()}}


def _equal(prices: list[float], tol: float) -> float | None:
    """The nearest price that two untaken swings share (prices sorted from nearest to furthest)."""
    for p, q in zip(prices, prices[1:], strict=False):
        if abs(p - q) <= tol:
            return p
    return None


def _smt(h, lo, atr, ph, plo, n: int = 20) -> np.ndarray:
    """This market made a new `n`-candle low that its sister did not (+1), or a new high (-1)."""
    H, L, PH, PL = (pd.Series(x) for x in (h, lo, ph, plo))
    new_h, new_l = H.shift(1).rolling(n).max() < H, L.shift(1).rolling(n).min() > L
    peer_h, peer_l = PH.shift(1).rolling(n).max() < PH, PL.shift(1).rolling(n).min() > PL
    # The sister gets the two candles before as well, so a small delay isn't called a divergence.
    peer_h, peer_l = (x.rolling(3, min_periods=1).max().astype(bool) for x in (peer_h, peer_l))
    known = (PH.notna() & PL.notna()).to_numpy()
    return np.where(known & (new_l & ~peer_l).to_numpy(), 1, 0) - np.where(
        known & (new_h & ~peer_h).to_numpy(), 1, 0
    )


def _sessions(bars: pd.DataFrame, atr: np.ndarray) -> dict[str, np.ndarray]:
    """Everything that follows the New York clock."""
    o, h, lo, c = (bars[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    ny = bars.index.tz_convert("America/New_York")
    day = (ny + pd.Timedelta(hours=6)).tz_localize(None).normalize()  # the 18:00 candle starts the next day
    hour = ny.hour
    n = len(bars)
    asia = hour >= 20
    g = pd.DataFrame({"h": h, "l": lo})[asia].groupby(day[asia]).agg({"h": "max", "l": "min"})
    known = hour < 17  # after midnight New York the Asia range is complete
    ah = np.where(known, g["h"].reindex(day).to_numpy(), np.nan)
    al = np.where(known, g["l"].reindex(day).to_numpy(), np.nan)
    midnight = pd.Series(np.where((hour == 0) & (ny.minute == 0), o, np.nan)).groupby(day.asi8).ffill()
    midnight = midnight.to_numpy()

    after = known & np.isfinite(ah)
    ran_up = pd.Series(after & (h > ah)).groupby(day.asi8).cummax().to_numpy(dtype=bool)
    ran_dn = pd.Series(after & (lo < al)).groupby(day.asi8).cummax().to_numpy(dtype=bool)
    london = after & (hour >= 2) & (hour < 5)
    inside = (c < ah) & (c > al)
    judas = np.where(
        london & inside & ran_up & ~ran_dn, -1, np.where(london & inside & ran_dn & ~ran_up, 1, 0)
    )
    po3 = np.where(after & ran_dn & ~ran_up & (c > midnight), 1, 0) - np.where(
        after & ran_up & ~ran_dn & (c < midnight), 1, 0
    )

    D = bars.groupby(day).agg(high=("high", "max"), low=("low", "min"), close=("close", "last"))
    p = D.shift(1)
    bias = np.where(D["close"] > p["high"], 1, np.where(D["close"] < p["low"], -1, 0))
    swept_h = (D["high"] > p["high"]) & (D["close"] <= p["high"])
    swept_l = (D["low"] < p["low"]) & (D["close"] >= p["low"])
    bias = np.where(bias != 0, bias, np.where(swept_l & ~swept_h, 1, np.where(swept_h & ~swept_l, -1, 0)))
    bias = pd.Series(bias, index=D.index).shift(1).reindex(day).fillna(0).to_numpy()
    r_hi = D["high"].rolling(5).max().shift(1).reindex(day).to_numpy()
    r_lo = D["low"].rolling(5).min().shift(1).reindex(day).to_numpy()
    r_hi = np.fmax(r_hi, pd.Series(h).groupby(day.asi8).cummax().to_numpy())
    r_lo = np.fmin(r_lo, pd.Series(lo).groupby(day.asi8).cummin().to_numpy())
    pos = (c - r_lo) / np.where(r_hi > r_lo, r_hi - r_lo, np.nan)

    new_day = np.r_[False, day[1:] != day[:-1]]
    hours_shut = np.r_[0.0, np.diff(bars.index.to_numpy()) / np.timedelta64(1, "h")]
    week = new_day & (hours_shut > 24)
    a = np.where(atr > 0, atr, np.inf)
    nwog, to_nwog = _gap_draw(o, h, lo, c, week, a)
    ndog, to_ndog = _gap_draw(o, h, lo, c, new_day & ~week, a)
    return {
        "judas": judas, "po3": po3, "daily_bias": bias, "nwog": nwog, "ndog": ndog, "to_nwog": to_nwog,
        "to_ndog": to_ndog, "pd_zone": np.where(pos < 0.45, 1, np.where(pos > 0.55, -1, 0)), "range_pos": pos,
        "asia_width": (ah - al) / a, "to_midnight": (c - midnight) / a, "ny_hour": hour + ny.minute / 60 + np.zeros(n),
    }  # fmt: skip


def features(bars: pd.DataFrame, peer: pd.DataFrame | None = None) -> pd.DataFrame:
    """Every idea's direction (columns named as in NAMES) and measurements for each candle of `bars`.
    `peer` is the sister market for SMT (gold and silver, Nasdaq and S&P 500, Bitcoin and Ether)."""
    o, h, lo, c = (bars[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    atr = ind.atr(bars).to_numpy()
    out = _structure(o, h, lo, c, atr)
    out.update(_sessions(bars, atr))
    body = (c - o) / np.where(atr > 0, atr, np.nan)
    out["displacement"] = np.where(body >= DISPLACEMENT_ATR, 1, np.where(body <= -DISPLACEMENT_ATR, -1, 0))
    out["body"] = body
    strongest = pd.Series(body).rolling(RECENT)
    out["recent_push"] = (strongest.max() + strongest.min()).to_numpy()
    k = checklist(bars)
    out["ote"] = np.where(k["ote"], k["dir"], 0)
    if peer is not None:
        p = peer.reindex(bars.index)
        out["smt"] = _smt(h, lo, atr, p["high"].to_numpy(), p["low"].to_numpy())
        out["peer_move"] = (np.log(c) - np.log(np.roll(c, 16))) - (
            np.log(p["close"]) - np.log(p["close"].shift(16))
        ).to_numpy()
        out["peer_move"][:16] = np.nan
    else:
        out["smt"] = np.zeros(len(bars))
    zones = out["fvg"] + out["ifvg"] + out["ob"] + out["breaker"]
    out["pd_array"] = np.where(np.abs(zones) >= 2, np.sign(zones), 0)
    out["zones"] = zones
    return pd.DataFrame(out, index=bars.index)


def signals(bars: pd.DataFrame, peer: pd.DataFrame | None = None) -> pd.DataFrame:
    return features(bars, peer)[list(NAMES)].astype(int)
