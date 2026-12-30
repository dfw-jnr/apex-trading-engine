"""What the Home screen and the watchlist show. Read only: nothing here opens, changes or closes a trade.

The watchlist is prepared by a background thread that runs only while somebody is looking at it. A
request gets the rows as they are, at once, and never waits for prices or for the signal engine.
"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

import pandas as pd

from apex.hours import NEW_YORK, is_stock, is_synthetic, market_open

log = logging.getLogger("apex.overview")

SPARK_POINTS = 32
OPEN_EVERY, CLOSED_EVERY, FAILED_EVERY = 30.0, 600.0, 60.0  # seconds between looks at one market's prices
STOCK_EVERY = 60.0  # their prices can come from the web, which mustn't be asked too often
SIGNAL_EVERY = 900.0  # a signal is worked out from 15-minute candles
WATCHED_FOR = 60.0  # seconds after the last request during which the thread keeps going


def row_for(df: pd.DataFrame, stock: bool = False) -> dict:
    """The last price, its move over 24 hours and a small line of closes, from 15-minute candles.
    A stock's move is counted from the previous day's close, the way stock prices are always quoted."""
    close = df["close"]
    last = float(close.iloc[-1])
    if stock:
        days = close.index.tz_convert(NEW_YORK).normalize()
        today = days == days[-1]
    else:
        today = close.index > close.index[-1] - pd.Timedelta(hours=24)
    before, day = close[~today], close[today]
    step = max(1, len(day) // SPARK_POINTS)
    spark = [float(x) for x in day.iloc[::-1].iloc[::step].iloc[::-1]]
    change = (last / float(before.iloc[-1]) - 1) * 100 if len(before) and before.iloc[-1] else None
    return {"price": last, "change_pct": None if change is None else round(change, 3), "spark": spark}


class Watchlist:
    def __init__(self, symbols: Callable[[], list[dict]], candles: Callable[[str], pd.DataFrame],
                 work_out: Callable[[str, pd.DataFrame], Any]):  # fmt: skip
        self.symbols = symbols
        self.candles = candles
        self.work_out = work_out  # works out a market's signal; its answer comes back through note()
        self.rows: dict[str, dict] = {}
        self.signals: dict[str, dict] = {}
        self._due: dict[str, float] = {}
        self._tried: dict[str, float] = {}
        self._asked = 0.0
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def note(self, symbol: str, signal: str, score: float | None) -> None:
        """A signal somebody has just worked out (the page, the start-up round or this watchlist)."""
        self.signals[symbol] = {"signal": signal, "score": score, "at": time.time()}

    def get(self) -> dict:
        """The rows as they are now; starts the background thread if it isn't running."""
        with self._lock:
            self._asked = time.monotonic()
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="apex-watchlist", daemon=True)
                self._thread.start()
        out = []
        for i in self.symbols():
            s = i["symbol"]
            sig = self.signals.get(s) or {}
            out.append({"symbol": s, "name": i["name"], "category": i["category"], "open": market_open(s),
                        "watch_only": bool(i.get("watch_only")),
                        "price": None, "change_pct": None, "spark": [], "error": None, **self.rows.get(s, {}),
                        "signal": sig.get("signal"), "score": sig.get("score"), "signal_at": sig.get("at")})  # fmt: skip
        return {"markets": out}

    def step(self, now: float | None = None) -> None:
        """Refresh the prices that are due, then at most one old signal."""
        now = time.monotonic() if now is None else now
        frames = {}
        for i in self.symbols():
            s = i["symbol"]
            if now < self._due.get(s, 0):
                continue
            try:
                frames[s] = self.candles(s)
                self.rows[s] = {**row_for(frames[s], is_stock(s)), "error": None}
                self._due[s] = now + (
                    CLOSED_EVERY if not market_open(s) else STOCK_EVERY if is_stock(s) else OPEN_EVERY
                )
            except Exception:  # noqa: BLE001 - one market without prices must not stop the others
                self.rows[s] = {**self.rows.get(s, {}), "error": "no price right now"}
                self._due[s] = now + FAILED_EVERY
        for s, df in frames.items():
            if is_stock(s) or is_synthetic(
                s
            ):  # only the price is shown; a signal is worked out when its chart is opened
                continue
            sig = self.signals.get(s)
            # A closed market's signal can't change, so the one it has is kept until it opens again.
            old = sig is None or (market_open(s) and time.time() - sig["at"] > SIGNAL_EVERY)
            if old and now - self._tried.get(s, -SIGNAL_EVERY) >= SIGNAL_EVERY:
                self._tried[s] = now
                with contextlib.suppress(Exception):
                    self.work_out(s, df)
                break

    def _run(self) -> None:
        while True:
            try:
                self.step()
            except Exception:  # noqa: BLE001 - the watchlist thread must outlive a bad round
                log.exception("watchlist round failed")
            with self._lock:
                if time.monotonic() - self._asked > WATCHED_FOR:
                    self._thread = None
                    return
            time.sleep(3)


def results(deals: list, magic: int, day0: float) -> dict:
    """A broker account's closed trades as a running total, without deposits and withdrawals."""

    def money(d: Any) -> float:
        return float(d.profit) + float(d.commission) + float(d.swap) + float(getattr(d, "fee", 0) or 0)

    total = paid_in = today = peak = worst = 0.0
    points: list[list[float]] = []
    trades: dict[int, dict] = {}
    for d in sorted(deals, key=lambda d: d.time):
        if int(d.type) == 2:  # money paid in or taken out
            paid_in += float(d.profit)
            continue
        if int(d.type) not in (0, 1):
            continue
        t = trades.setdefault(int(d.position_id), {"pnl": 0.0, "closed": False, "apex": False})
        t["pnl"] += money(d)
        t["closed"] |= int(d.entry) != 0
        t["apex"] |= int(d.magic) == magic
        total += money(d)
        if d.time >= day0:
            today += money(d)
        peak = max(peak, total)
        worst = max(worst, peak - total)
        if int(d.entry) != 0:
            at = int(d.time)
            if points and points[-1][0] == at:
                points[-1][1] = round(total, 2)
            else:
                points.append([at, round(total, 2)])
    closed = [t for t in trades.values() if t["closed"]]
    wins = sum(t["pnl"] > 0 for t in closed)
    step = -(-len(points) // 400) or 1  # the chart doesn't need more than 400 points
    return {
        "points": points[::-1][::step][::-1], "result": round(total, 2), "today_closed": round(today, 2),
        "paid_in": round(paid_in, 2), "trades": len(closed), "wins": wins,
        "win_rate_pct": round(100 * wins / len(closed)) if closed else None, "worst_drop": round(worst, 2),
        "apex_trades": sum(t["apex"] for t in closed),
        "apex_result": round(sum(t["pnl"] for t in closed if t["apex"]), 2),
    }  # fmt: skip


def dollar_and_gold(gold: pd.DataFrame, dxy: pd.DataFrame, bars: int = 100) -> dict:
    """The correlation of gold's and the dollar index's hourly moves over the last `bars` hours, the dollar's
    move over the last 24 hours, and one plain sentence about both. Information, not a signal."""
    g = gold["close"].resample("1h").last().dropna()
    d = dxy["close"].resample("1h").last().dropna()
    both = pd.concat({"gold": g, "dxy": d}, axis=1, join="inner").dropna().iloc[-(bars + 1) :]
    moves = both.pct_change().dropna()
    if len(moves) < 20:
        return {
            "corr": None,
            "hours": len(moves),
            "dxy_24h_pct": None,
            "text": "Not enough shared hours of gold and DXY prices yet.",
        }
    corr = float(moves["gold"].corr(moves["dxy"]))
    last, day_ago = d.iloc[-1], d[d.index <= d.index[-1] - pd.Timedelta(hours=24)]
    move = float((last / day_ago.iloc[-1] - 1) * 100) if len(day_ago) else None
    link = ("moving opposite each other" if corr <= -0.3 else "moving together" if corr >= 0.3
            else "not clearly linked")  # fmt: skip
    text = f"Over the last {len(moves)} hours gold and the dollar index were {link} ({corr:+.2f})."
    if move is not None:
        way = "up" if move > 0 else "down"
        text += f" The dollar is {way} {abs(move):.2f}% in 24 hours"
        if corr <= -0.3:
            text += ", which has tended to go with gold " + ("falling." if move > 0 else "rising.")
        else:
            text += "."
    return {"corr": round(corr, 2), "hours": len(moves), "dxy_24h_pct": None if move is None else round(move, 2),
            "text": text}  # fmt: skip
