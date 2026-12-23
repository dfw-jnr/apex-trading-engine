"""Honest odds from past prices: what happened before when the chart looked like it does now.

This is information for the person reading the chart, never a trading signal: nothing here places,
filters or sizes a trade, and the bot and the real-account copier never read it.

For one market it works out, from up to ~40,000 past 15-minute candles of the broker's own prices:
- Similar setups: the last times the 1h and 4h structure, the position against yesterday's high and
  low, the session and the volatility looked like now, how often a BUY and a SELL reached +2R before
  the stop (1R = the bot's usual stop, real spread counted) within 8 hours. With the sample size.
- Yesterday's high and low: how often price got there before 21:00 GMT from about this far away with
  about this much time left.
- Expected range for the next 4 hours and the next day, from how far this market usually travels.
- A learning model (gradient-boosted trees) over all the technical analysis, its chances calibrated on
  candles it never trained on, and checked on a later stretch it saw neither for training nor for
  calibration. Its record on that stretch is shown next to it ("when it said 30%+, it came true 28%"),
  so its numbers can be judged instead of trusted.
- A "big move likely" flag from a second model that predicts the size of the next 4 hours' range.

The offline test on 2026-12-23 (gold, Nasdaq, EURUSD, Bitcoin, Ethereum) found such a model is far
better at telling *when* a market will move a lot than *which way*: it did not beat APEX's rules as a
way to trade, so it is shown as odds only.
"""

from __future__ import annotations

import logging
import threading
import time

import numpy as np
import pandas as pd

from apex import ml
from apex.data import resample
from apex.signals import SignalEngine

log = logging.getLogger(__name__)

HORIZON = 32  # 8 hours of 15-minute candles
TARGET_R = 2.0
SESSION_END = 21  # GMT: New York's close, the end of the trading day for "before the session ends"
MIN_SIMILAR = 30  # fewer past cases than this: shown, but marked low confidence


def _atr(h, lo_, c, n=14):
    tr = np.maximum(h[1:] - lo_[1:], np.maximum(abs(h[1:] - c[:-1]), abs(lo_[1:] - c[:-1])))
    return pd.Series(np.r_[h[0] - lo_[0], tr]).rolling(n).mean().to_numpy()


def _swings(h, lo_, k=3):
    """Swing highs and lows, each known k candles after it (no look-ahead)."""
    n = len(h)
    sh, sl = np.full(n, np.nan), np.full(n, np.nan)
    if n <= 2 * k:
        return sh, sl
    hw = np.lib.stride_tricks.sliding_window_view(h, 2 * k + 1).max(axis=1)
    lw = np.lib.stride_tricks.sliding_window_view(lo_, 2 * k + 1).min(axis=1)
    mid = np.arange(k, n - k)
    top, bot = h[mid] == hw, lo_[mid] == lw
    sh[mid[top] + k], sl[mid[bot] + k] = h[mid[top]], lo_[mid[bot]]
    return sh, sl


def structure(df: pd.DataFrame, rule: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Market structure on a higher timeframe, aligned to df's candles once that candle has closed:
    +1 after a close above the last swing high (a break of structure up), -1 after a close below the
    last swing low, and the low and high of the move since then (for the fib position)."""
    H = df.resample(rule).agg({"high": "max", "low": "min", "close": "last"}).dropna()
    h, lo_, c = H.high.to_numpy(), H.low.to_numpy(), H.close.to_numpy()
    sh, sl = _swings(h, lo_)
    n = len(H)
    tr, lo_a, hi_a = np.zeros(n), np.full(n, np.nan), np.full(n, np.nan)
    last_h = last_l = np.nan
    ih = il = 0
    t, lo, hi = 0, np.nan, np.nan
    for i in range(n):
        if not np.isnan(sh[i]):
            last_h, ih = sh[i], i - 3
        if not np.isnan(sl[i]):
            last_l, il = sl[i], i - 3
        if t != 1 and not np.isnan(last_h) and c[i] > last_h:
            t, lo, hi = 1, lo_[il : i + 1].min(), h[i]
        elif t != -1 and not np.isnan(last_l) and c[i] < last_l:
            t, lo, hi = -1, lo_[i], h[ih : i + 1].max()
        if t == 1:
            hi = max(hi, h[i])
        elif t == -1:
            lo = min(lo, lo_[i])
        tr[i], lo_a[i], hi_a[i] = t, lo, hi
    idx = H.index + pd.Timedelta(rule)
    step = df.index[1] - df.index[0] if len(df) > 1 else pd.Timedelta("15min")
    at = df.index + step  # a candle is known at its close

    def align(a):
        return pd.Series(a, index=idx).reindex(at, method="ffill").to_numpy()

    return align(tr), align(lo_a), align(hi_a)


def outcomes(o, h, lo_, c, risk, spread, d, horizon=HORIZON, target=TARGET_R):
    """For every candle: enter at the next open, stop 1R away, target `target` R, out after `horizon`
    candles. 1.0 if the target came first, 0.0 if not, NaN where the future isn't known yet.
    A buy pays the spread on entry; a sell is closed at the ask. A candle touching both counts as stopped."""
    n = len(o)
    y = np.full(n, np.nan)
    m = n - horizon - 1
    if m <= 0:
        return y
    i = np.arange(m)
    e = o[i + 1] + (spread if d > 0 else 0.0)
    st, tp = e - d * risk[i], e + d * target * risk[i]
    done = ~(risk[i] > 0)
    res = np.zeros(m)
    for k in range(1, horizon + 1):
        j = i + k
        a = spread if d < 0 else 0.0
        stop = (lo_[j] + a <= st) if d > 0 else (h[j] + a >= st)
        hit = (h[j] + a >= tp) if d > 0 else (lo_[j] + a <= tp)
        res[~done & ~stop & hit] = 1.0
        done |= stop | hit
    y[:m] = res
    y[:m][~(risk[i] > 0)] = np.nan
    return y


def features(df: pd.DataFrame, evaluated: pd.DataFrame, extra: pd.DataFrame | None = None) -> pd.DataFrame:
    """Every piece of technical analysis APEX has for each candle, backward-looking only."""
    o, h, lo_, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    atr = _atr(h, lo_, c)
    A = np.where(atr > 0, atr, np.nan)
    t1, lo1, hi1 = structure(df, "1h")
    t4, _, _ = structure(df, "4h")
    day = df.index.normalize()
    D = df.resample("1D").agg({"high": "max", "low": "min"}).dropna()
    D.index = D.index + pd.Timedelta("1D")
    pdh = D.high.reindex(day, method="ffill").to_numpy()
    pdl = D.low.reindex(day, method="ffill").to_numpy()
    early = df.index.hour < 7
    asia = df[early].groupby(day[early]).agg({"high": "max", "low": "min"})
    ah, al = asia.high.reindex(day).to_numpy().copy(), asia.low.reindex(day).to_numpy().copy()
    ah[early], al[early] = np.nan, np.nan
    sh, sl = _swings(h, lo_)
    last_sh = pd.Series(sh).ffill().to_numpy()
    last_sl = pd.Series(sl).ffill().to_numpy()
    span = hi1 - lo1
    F = pd.DataFrame(
        {
            "trend_1h": t1,
            "trend_4h": t4,
            "fib_pos": (c - lo1) / np.where(span > 0, span, np.nan),
            "to_pdh": (pdh - c) / A,
            "to_pdl": (c - pdl) / A,
            "to_swing_high": (last_sh - c) / A,
            "to_swing_low": (c - last_sl) / A,
            "asia_pos": (c - al) / np.where(ah - al > 0, ah - al, np.nan),
            "asia_width": (ah - al) / A,
            "atr_regime": pd.Series(atr).div(pd.Series(atr).rolling(400, min_periods=50).mean()).to_numpy(),
            "hour": df.index.hour + df.index.minute / 60,
            "weekday": df.index.day_of_week,
        },
        index=df.index,
    )
    X = ml.feature_frame(df, evaluated, "15min").join(F)
    if extra is not None:
        X = X.join(extra.reindex(X.index, method="ffill"))
    return X.replace([np.inf, -np.inf], np.nan)


def dollar_features(df: pd.DataFrame, dxy: pd.DataFrame) -> pd.DataFrame:
    """For gold: the dollar index's recent moves and how closely gold has been moving against it."""
    d = dxy["close"].reindex(df.index, method="ffill")
    g = df["close"]
    return pd.DataFrame(
        {
            "dxy_1h": d.pct_change(4),
            "dxy_4h": d.pct_change(16),
            "dxy_day": d.pct_change(96),
            "gold_dxy_corr": g.pct_change(4).rolling(100).corr(d.pct_change(4)),
        },
        index=df.index,
    )


def _setup_key(X: pd.DataFrame) -> pd.DataFrame:
    """The handful of things a trader would call 'the same setup', in coarse buckets."""
    pos = np.select(
        [X["to_pdh"] < 0, X["to_pdl"] < 0, X["to_pdh"] < X["to_pdl"]],
        ["above yesterday's high", "below yesterday's low", "upper half of yesterday's range"],
        "lower half of yesterday's range",
    )
    hr = X["hour"]
    session = np.select([hr < 7, hr < 12, hr < 17], ["Asia", "London", "New York"], "late New York")
    vol = pd.cut(X["atr_regime"], [-np.inf, 0.85, 1.2, np.inf], labels=["quiet", "normal", "busy"]).astype(
        str
    )
    return pd.DataFrame(
        {
            "trend_1h": X["trend_1h"],
            "trend_4h": X["trend_4h"],
            "where": pos,
            "session": session,
            "volatility": vol,
        },
        index=X.index,
    )


def _rate(y):
    y = y[~np.isnan(y)]
    return (round(float(y.mean()) * 100), int(len(y))) if len(y) else (None, 0)


def similar_setups(X: pd.DataFrame, yL: np.ndarray, yS: np.ndarray) -> dict:
    key = _setup_key(X)
    now = key.iloc[-1]
    same = (key.iloc[:-1] == now).all(axis=1).to_numpy()
    same = np.r_[same, False]
    buy, n = _rate(yL[same])
    sell, _ = _rate(yS[same])
    base_buy, _ = _rate(yL)
    base_sell, _ = _rate(yS)
    trend = {1: "up", -1: "down", 0: "unclear"}
    return {
        "buy_pct": buy,
        "sell_pct": sell,
        "n": n,
        "low_confidence": n < MIN_SIMILAR,
        "usual_buy_pct": base_buy,
        "usual_sell_pct": base_sell,
        "setup": f"1h trend {trend[int(now.trend_1h)]}, 4h trend {trend[int(now.trend_4h)]}, {now['where']}, "
        f"{now.session} session, {now.volatility} market",
    }


def reach_levels(df: pd.DataFrame, X: pd.DataFrame) -> dict:
    """How often price reached yesterday's high (and low) before 21:00 GMT, from a similar distance
    (in ATRs) with a similar amount of time left in the day."""
    h, lo_ = df["high"], df["low"]
    hr = df.index.hour
    day = df.index.normalize()
    open_ = hr < SESSION_END
    fut_hi = h[open_].iloc[::-1].groupby(day[open_][::-1]).cummax().iloc[::-1]
    fut_lo = lo_[open_].iloc[::-1].groupby(day[open_][::-1]).cummin().iloc[::-1]
    nxt_hi = fut_hi.groupby(day[open_]).shift(-1).reindex(df.index)  # from the next candle on
    nxt_lo = fut_lo.groupby(day[open_]).shift(-1).reindex(df.index)
    c = df["close"]
    atr = pd.Series(_atr(h.to_numpy(), lo_.to_numpy(), c.to_numpy()), index=df.index)
    pdh = c + X["to_pdh"] * atr
    pdl = c - X["to_pdl"] * atr
    left = SESSION_END - (hr + df.index.minute / 60)
    out = {"hours_left": round(float(left[-1]), 1) if left[-1] > 0 else 0}
    if left[-1] <= 0.25:
        out["text"] = "The trading day has ended (21:00 GMT): odds start again tomorrow."
        return out
    bins_d = [0, 0.5, 1, 2, 3, 5, np.inf]
    bins_t = [0, 3, 6, 10, 24]
    known = nxt_hi.notna() & (left > 0.25)
    for name, dist, hit in (
        ("pdh", X["to_pdh"], nxt_hi >= pdh),
        ("pdl", X["to_pdl"], nxt_lo <= pdl),
    ):
        now = float(dist.iloc[-1])
        if not np.isfinite(now):
            continue
        if now <= 0:
            out[name] = {"pct": None, "n": 0, "already": True}
            continue
        db = np.digitize(dist, bins_d)
        tb = np.digitize(left, bins_t)
        same = known & (db == db[-1]) & (tb == tb[-1]) & (dist > 0)
        same.iloc[-1] = False
        pct, n = _rate(hit[same].astype(float).to_numpy())
        out[name] = {"pct": pct, "n": n, "low_confidence": n < MIN_SIMILAR, "atr_away": round(now, 1)}
    return out


def expected_range(df: pd.DataFrame) -> dict:
    h, lo_, c = (df[k].to_numpy() for k in ("high", "low", "close"))
    atr = _atr(h, lo_, c)
    out = {}
    for name, n in (("4h", 16), ("day", 96)):
        hi = pd.Series(h[::-1]).rolling(n, min_periods=n).max().to_numpy()[::-1]
        lo = pd.Series(lo_[::-1]).rolling(n, min_periods=n).min().to_numpy()[::-1]
        rng = (np.r_[hi[1:], np.nan] - np.r_[lo[1:], np.nan]) / np.where(atr > 0, atr, np.nan)
        rng = rng[np.isfinite(rng)]
        if len(rng) < 200 or not atr[-1] > 0:
            continue
        mid, high = np.percentile(rng, [50, 80])
        out[name] = {"usual": float(mid * atr[-1]), "high": float(high * atr[-1])}
    return out


def _calibrated(X, y, rows_fit, rows_cal):
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.isotonic import IsotonicRegression

    m = HistGradientBoostingClassifier(
        max_iter=200,
        learning_rate=0.05,
        max_leaf_nodes=31,
        min_samples_leaf=80,
        l2_regularization=1.0,
        random_state=0,
    )
    m.fit(X[rows_fit], y[rows_fit])
    iso = IsotonicRegression(out_of_bounds="clip").fit(m.predict_proba(X[rows_cal])[:, 1], y[rows_cal])
    return lambda Z: iso.predict(m.predict_proba(Z)[:, 1])


def _record(p, y, cut):
    """On the checking stretch: when the model said at least `cut`, how often it came true."""
    sel = p >= cut
    return {
        "said": round(cut * 100),
        "n": int(sel.sum()),
        "came_true": round(float(y[sel].mean()) * 100) if sel.sum() else None,
    }


def model_odds(X: pd.DataFrame, yL, yS, big) -> dict:
    """Train on the oldest 70% of known candles, calibrate on the next 15%, check on the newest 15%."""
    if not ml.available():
        return {"available": False}
    Z = X.to_numpy(dtype=float)
    known = np.where(~np.isnan(yL) & ~np.isnan(yS) & ~np.isnan(big))[0]
    if len(known) < 3000:
        return {"available": False, "why": "not enough history yet"}
    a, b = int(len(known) * 0.70), int(len(known) * 0.85)
    fit, cal, chk = known[:a], known[a:b], known[b:]
    out = {"available": True, "checked_on": int(len(chk))}
    for name, y in (("buy", yL), ("sell", yS), ("big_move", big)):
        f = _calibrated(Z, y, fit, cal)
        p_chk, now = f(Z[chk]), float(f(Z[-1:])[0])
        base = float(y[chk].mean())
        cuts = [0.5] if name == "big_move" else [round(base + 0.05, 2), round(base + 0.10, 2)]
        out[name] = {
            "pct": round(now * 100),
            "usual_pct": round(base * 100),
            "record": [_record(p_chk, y[chk], c) for c in cuts],
        }
    rec = out["big_move"]["record"][0]
    out["big_move"]["flag"] = out["big_move"]["pct"] >= 50 and (rec["came_true"] or 0) >= 50
    return out


def analyse(df: pd.DataFrame, spread: float, stop_atr: float = 2.0, dxy: pd.DataFrame | None = None) -> dict:
    """All the odds for the newest candle of df."""
    # On the 15-minute grid the learning features use, so every row lines up (a stray or doubled candle
    # from the feed would otherwise shift them by one).
    df = resample(df[~df.index.duplicated()].sort_index(), "15min")
    if len(df) < 2000:
        return {"error": "Not enough price history for odds yet."}
    o, h, lo_, c = (df[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    risk = stop_atr * _atr(h, lo_, c)
    ev = SignalEngine().evaluate(df)
    X = features(df, ev, dollar_features(df, dxy) if dxy is not None and len(dxy) else None)
    yL = outcomes(o, h, lo_, c, risk, spread, 1)
    yS = outcomes(o, h, lo_, c, risk, spread, -1)
    atr = _atr(h, lo_, c)
    hi = pd.Series(h[::-1]).rolling(16, min_periods=16).max().to_numpy()[::-1]
    lo = pd.Series(lo_[::-1]).rolling(16, min_periods=16).min().to_numpy()[::-1]
    rng = (np.r_[hi[1:], np.nan] - np.r_[lo[1:], np.nan]) / np.where(atr > 0, atr, np.nan)
    big = np.full(len(df), np.nan)
    ok = np.isfinite(rng)
    if ok.sum() > 100:
        big[ok] = (rng[ok] > np.nanpercentile(rng[ok], 75)).astype(float)
    return {
        "candles": int(len(df)),
        "since": df.index[0].strftime("%Y-%m-%d"),
        "time": int(df.index[-1].timestamp()),
        "similar": similar_setups(X, yL, yS),
        "levels": reach_levels(df, X),
        "range": expected_range(df),
        "model": model_odds(X, yL, yS, big),
        "risk_note": f"1R = {stop_atr:g} ATR (the bot's usual stop), target +{TARGET_R:g}R within 8 hours, spread counted.",
    }


class Odds:
    """Works the odds out in the background and keeps the latest answer per market, so asking never
    waits: the first ask starts the work and says so; later asks get the newest finished answer."""

    def __init__(self, history, spread, stop_atr, dxy=None, max_age: float = 900.0):
        self._history, self._spread, self._stop, self._dxy = history, spread, stop_atr, dxy
        self.max_age = max_age
        self._done: dict[str, tuple[float, dict]] = {}
        self._busy: set[str] = set()
        self._lock = threading.Lock()
        self._one = threading.Lock()  # one market at a time: this is heavy work beside a live bot
        self._asked: dict[str, float] = {}  # when each market was last asked for
        self.stale_after = 20.0  # a queued market nobody has asked about for this long is skipped

    def get(self, symbol: str) -> dict:
        with self._lock:
            self._asked[symbol] = time.time()
            hit = self._done.get(symbol)
            fresh = hit and time.time() - hit[0] < self.max_age
            if not fresh and symbol not in self._busy:
                self._busy.add(symbol)
                threading.Thread(
                    target=self._work, args=(symbol,), daemon=True, name=f"odds-{symbol}"
                ).start()
        if hit:
            return {**hit[1], "updating": not fresh, "age_s": round(time.time() - hit[0])}
        return {"working": True}

    def _work(self, symbol: str) -> None:
        try:
            with self._one:
                # Flicking through markets queues one job each; only work on the ones still being looked at,
                # so a queue of old markets can't keep the PC busy (and the page slow) for minutes.
                with self._lock:
                    newest = max(self._asked.values(), default=0.0)
                    seen = self._asked.get(symbol, 0.0)
                if seen < newest and time.time() - seen > self.stale_after:
                    with self._lock:
                        self._busy.discard(symbol)
                    return
                df = self._history(symbol)
                dxy = self._dxy() if self._dxy and symbol == "XAUUSD" else None
                price = float(df["close"].iloc[-1])
                res = analyse(df, self._spread(symbol, price), self._stop(symbol), dxy)
        except Exception as exc:  # never let one market's failure stop the page
            log.exception("odds for %s failed", symbol)
            res = {"error": f"Couldn't work out the odds right now ({type(exc).__name__}: {exc})"}
        with self._lock:
            self._done[symbol] = (time.time(), res)
            self._busy.discard(symbol)
