"""Market maps: every 4 hours, one short note per market saying where to watch.

Each map gives the price, the side APEX leans to (from whichever approach is in charge of the
market) and the nearest zone in that direction where price turned before:
- sell-side zone: above the price, around a recent swing high (the top of the candle body up
  to its wick), where sellers took over last time. Bearish lean: look for sells there.
- buy-side zone: below the price, around a recent swing low, where buyers took over.
Afterwards each map records whether price reached its zone and what it did next, so the feed
keeps its own score instead of only being remembered when it worked.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from pathlib import Path

import pandas as pd

from apex import indicators as ind
from apex.data import resample
from apex.files import read_json, save_text
from apex.hours import market_open, reopened

log = logging.getLogger("apex.maps")

NAMES = {"XAUUSD": "Gold", "XAGUSD": "Silver", "NAS100": "Nasdaq", "US30": "Dow", "SPX500": "S&P 500",
         "GER40": "DAX", "USOIL": "WTI oil", "UKOIL": "Brent oil", "BTCUSD": "Bitcoin", "ETHUSD": "Ether"}  # fmt: skip
EVERY_HOURS = 4


def _pivots(bars: pd.DataFrame, window: int = 5, lookback: int = 300):
    recent = bars.iloc[-lookback:]
    span = 2 * window + 1
    # A pivot needs `window` closed bars on its right, so it was knowable when the map was made.
    hi = recent[(recent["high"] == recent["high"].rolling(span, center=True).max())]
    lo = recent[(recent["low"] == recent["low"].rolling(span, center=True).min())]
    return hi, lo


def zone_for(bars: pd.DataFrame, lean: str) -> dict | None:
    """The nearest swing zone in the direction of `lean` ("sell" looks above, "buy" below)."""
    hi, lo = _pivots(bars)
    price = float(bars["close"].iloc[-1])
    atr = float(ind.atr(bars).iloc[-1])
    if lean == "sell":
        cands = hi[hi["high"] > price].sort_values("high")
        for t, c in cands.iterrows():
            top = float(c["high"])
            bottom = min(max(float(max(c["open"], c["close"])), top - atr), top - 0.25 * atr)
            return {"low": bottom, "high": top, "side": "sell", "from": t.isoformat()}
    else:
        cands = lo[lo["low"] < price].sort_values("low", ascending=False)
        for t, c in cands.iterrows():
            bottom = float(c["low"])
            top = max(min(float(min(c["open"], c["close"])), bottom + atr), bottom + 0.25 * atr)
            return {"low": bottom, "high": top, "side": "buy", "from": t.isoformat()}
    return None


def make_map(
    symbol: str, df: pd.DataFrame, sigs: pd.DataFrame, strategy: str, rule: str = "15min"
) -> dict | None:
    bars = resample(df, rule)
    if len(bars) < 100:
        return None
    last = sigs.iloc[-1]
    score = float(last["score"]) if not pd.isna(last["score"]) else 0.0
    lean = "sell" if score < 0 else "buy"
    zone = zone_for(bars, lean)
    if zone is None:  # nothing above (or below): fall back to the other side
        lean = "buy" if lean == "sell" else "sell"
        zone = zone_for(bars, lean)
    if zone is None:
        return None
    price = float(bars["close"].iloc[-1])
    atr = float(ind.atr(bars).iloc[-1])
    d = 2 if price >= 100 else 5
    sell = zone["side"] == "sell"
    entry = (zone["low"] + zone["high"]) / 2
    # The idea is wrong once price holds beyond the far edge of the zone.
    invalidation = zone["high"] + 0.5 * atr if sell else zone["low"] - 0.5 * atr
    risk = abs(invalidation - entry)
    # Targets: liquidity resting at earlier swing lows (for a sell) or highs (for a buy) on the 1-hour chart.
    hourly = resample(df, "1h")
    hi1, lo1 = _pivots(hourly, window=3, lookback=200)
    pool = (
        sorted((float(v) for v in lo1["low"] if v < entry), reverse=True)
        if sell
        else sorted(float(v) for v in hi1["high"] if v > entry)
    )
    targets: list[dict] = []
    for level in pool:
        r = abs(level - entry) / risk if risk else 0
        if r >= 1.0 and all(abs(level - t["price"]) > 0.5 * atr for t in targets):
            targets.append({"price": level, "r": round(r, 1)})
        if len(targets) == 2:
            break
    if not targets:
        targets.append({"price": entry - 2 * risk if sell else entry + 2 * risk, "r": 2.0})
    name = NAMES.get(symbol.replace("DEMO:", ""), symbol.replace("DEMO:", ""))
    side = "Sell-side" if sell else "Buy-side"
    where = "above" if sell else "below"
    who = "sellers" if sell else "buyers"
    text = (
        f"{name} {price:,.{d}f}. {side} zone {where}: {zone['low']:,.{d}f}–{zone['high']:,.{d}f}, "
        f"where {who} took over last time."
    )
    snap = bars.iloc[-72:]
    return {
        "id": uuid.uuid4().hex[:8], "symbol": symbol, "name": name, "time": bars.index[-1].isoformat(),
        "price": price, "lean": lean, "score": round(score, 3), "strategy": strategy, "zone": zone,
        "entry": entry, "invalidation": invalidation, "targets": targets, "atr": atr, "digits": d,
        "timeframes": "15m zone · 1h targets", "text": text, "outcome": None,
        "bars": [[int(t.timestamp()), round(r.open, d), round(r.high, d), round(r.low, d), round(r.close, d)]
                 for t, r in snap.iterrows()],
    }  # fmt: skip


def grade(m: dict, bars: pd.DataFrame) -> dict | None:
    """Did price reach the zone within 24 hours, and did it then turn the expected way by one zone's width + ATR?"""
    start = pd.Timestamp(m["time"])
    after = bars[bars.index > start]
    if after.empty:
        return None
    z = m["zone"]
    horizon = start + pd.Timedelta(hours=24)
    window = after[after.index <= horizon]
    touched = window[(window["high"] >= z["low"]) & (window["low"] <= z["high"])]
    done = bars.index[-1] >= horizon
    if touched.empty:
        return {"status": "not reached"} if done else None
    t0 = touched.index[0]
    if "invalidation" in m:  # the trade plan: first target before invalidation, within a day of the touch
        rest = after[(after.index >= t0) & (after.index <= t0 + pd.Timedelta(hours=24))]
        sell = z["side"] == "sell"
        tgt, inv = m["targets"][0]["price"], m["invalidation"]
        hit_t = rest["low"] <= tgt if sell else rest["high"] >= tgt
        hit_i = rest["high"] >= inv if sell else rest["low"] <= inv
        ti = hit_t.idxmax() if hit_t.any() else None
        ii = hit_i.idxmax() if hit_i.any() else None
        if ti is not None and (ii is None or ti < ii):
            return {"status": "held", "at": t0.isoformat(), "target_at": ti.isoformat()}
        if ii is not None:
            return {"status": "broke", "at": t0.isoformat()}
        return (
            {"status": "reached", "at": t0.isoformat()}
            if bars.index[-1] >= t0 + pd.Timedelta(hours=24)
            else None
        )
    atr = float(ind.atr(bars).loc[:t0].iloc[-1])
    rest = after[after.index >= t0].iloc[:32]  # the next 8 hours
    if z["side"] == "sell":
        worked = (rest["low"] <= z["low"] - atr).idxmax() if (rest["low"] <= z["low"] - atr).any() else None
        broke = (
            (rest["close"] > z["high"] + 0.25 * atr).idxmax()
            if (rest["close"] > z["high"] + 0.25 * atr).any()
            else None
        )
    else:
        worked = (
            (rest["high"] >= z["high"] + atr).idxmax() if (rest["high"] >= z["high"] + atr).any() else None
        )
        broke = (
            (rest["close"] < z["low"] - 0.25 * atr).idxmax()
            if (rest["close"] < z["low"] - 0.25 * atr).any()
            else None
        )
    if worked is not None and (broke is None or worked <= broke):
        return {"status": "held", "at": t0.isoformat()}
    if broke is not None:
        return {"status": "broke", "at": t0.isoformat()}
    return {"status": "reached", "at": t0.isoformat()} if len(rest) >= 32 else None


class MapBook:
    def __init__(self, fetch, analyse, path: Path, symbols, notify=None, interval: float = 60.0):
        self.fetch = fetch  # symbol -> (df, meta)
        self.analyse = analyse  # (symbol, df) -> (sigs, strategy name)
        self.path = path
        self.symbols = symbols  # callable returning the markets to map
        self.notify = notify
        self.interval = interval
        self.lock = threading.Lock()
        self.maps: list[dict] = self._load()
        self._stop = threading.Event()
        self.active = None  # () -> bool: False while another laptop is the active one (apex.active)

    def _load(self) -> list[dict]:
        doc = read_json(self.path, [])
        return doc if isinstance(doc, list) else []

    def reload(self) -> None:
        with self.lock:
            self.maps = self._load()

    def _save(self) -> None:
        save_text(self.path, json.dumps(self.maps[-600:]))

    def latest(self, symbol: str | None = None, n: int = 40) -> list[dict]:
        with self.lock:
            out = [m for m in self.maps if symbol is None or m["symbol"] == symbol]
        return out[-n:][::-1]

    def record(self, symbol: str) -> list[dict]:
        df, _ = self.fetch(symbol)
        bars = resample(df, "15min")
        with self.lock:
            for m in self.maps:
                if m["symbol"] == symbol and m.get("outcome") is None:
                    m["outcome"] = grade(m, bars)
                    if m["outcome"] is not None:
                        self._dirty = True
        return df

    def make(self, symbol: str, now: pd.Timestamp | None = None) -> dict | None:
        df = self.record(symbol)
        sigs, strategy = self.analyse(symbol, df)
        m = make_map(symbol, df, sigs, strategy)
        if m:
            m["made"] = (now or pd.Timestamp.now(tz="UTC")).isoformat()
            with self.lock:
                self.maps.append(m)
                self._save()
            if self.notify:
                self.notify(m["text"])
        return m

    def due(self, symbol: str, now: pd.Timestamp) -> bool:
        slot = now.floor(f"{EVERY_HOURS}h")
        with self.lock:
            last = next((m for m in reversed(self.maps) if m["symbol"] == symbol), None)
        # When it was made, not its last candle: just after a slot begins that candle is still the one before it,
        # and a new map was made every minute until the next candle.
        return last is None or pd.Timestamp(last.get("made") or last["time"]) < slot

    def step(self, now: pd.Timestamp | None = None) -> None:
        if self.active and not self.active():
            return
        now = now or pd.Timestamp.now(tz="UTC")
        for symbol in self.symbols():
            if not market_open(symbol, now) and not reopened(symbol, now, self.fetch):  # shut for the weekend
                continue
            try:
                if self.due(symbol, now):
                    self.make(symbol, now)
                else:
                    self.record(symbol)
                    with self.lock:
                        # Only write when a map's outcome changed: this file is 2.5 MB and sits in OneDrive,
                        # so saving it every 5 seconds per market cost CPU, disk and upload all day.
                        if getattr(self, "_dirty", False):
                            self._save()
                            self._dirty = False
            except Exception:  # noqa: BLE001 - one market failing must not stop the others
                log.warning("map for %s failed", symbol, exc_info=True)

    def start(self) -> None:
        def run():
            while not self._stop.wait(5):
                try:
                    self.step()
                except Exception:  # noqa: BLE001 - one bad round must not end the maps
                    log.exception("maps round failed")
                self._stop.wait(self.interval)

        threading.Thread(target=run, name="apex-maps", daemon=True).start()
