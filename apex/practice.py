"""Practice accounts kept on the laptop, one per signed-in person, and watched by the server.

Every 20 seconds the watcher goes through each account:
- each open trade's stop loss and take profit, candle by candle since it was opened, so a stop
  is honoured even while every phone and browser is closed;
- each price alert ("tell me when gold reaches 3,680");
- each pending order (buy limit, sell limit, buy stop, sell stop): filled when the price gets there,
  or dropped when it expires.
Whatever happens is written back (the account's revision goes up, so open pages pick it up)
and sent to the person's phone through ntfy when they have a topic set.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from pathlib import Path

import pandas as pd

from apex import deriv, ntfy
from apex.data import resample
from apex.files import read_json, save_text
from apex.hours import is_synthetic

log = logging.getLogger("apex.practice")
KEYS = ("balance", "open", "closed", "prices", "alerts", "ntfy", "pending")


def account_id(email: str | None) -> str:
    who = (email or "local").strip().lower()
    return hashlib.sha256(who.encode()).hexdigest()[:16]


def notify(topic: str | None, msg: str, title: str = "APEX") -> None:
    ntfy.post(topic, msg, title=title)  # never raises: a failed notification must not stop anything


def same_feed(t: dict, bars: pd.DataFrame, rule_sec: int = 900) -> bool:
    """Were these candles the prices the trade was opened on? If MetaTrader is briefly unavailable
    the data can fall back to another feed (gold futures sit about $20 above spot gold), and
    judging stops on it closes trades on prices that never happened. The entry must lie inside
    the candle it was opened in, give or take a quarter of the stop distance."""
    opened = int(t["time"])
    starts = bars.index.as_unit("s").asi8
    inside = bars[(starts <= opened) & (starts + rule_sec > opened)]
    if inside.empty:
        return True  # no candle for the opening moment: nothing to compare against
    bar = inside.iloc[0]
    slack = 0.25 * abs(t["entry"] - t["stop"]) + 2 * float(t.get("spread") or 0)
    return bar["low"] - slack <= t["entry"] <= bar["high"] + slack


def past_stop(t: dict, stop: float, price: float, start: int, end: int) -> float:
    """The price a buy on Crash 1000 is stopped out at: where the drop landed, not the stop it jumped over.
    `price` is what is known without asking Deriv: the worst this trade can have seen."""
    after = max(start, -(-max(int(t["time"]), int(t.get("stop_at") or 0)) // 60) * 60)
    landed = deriv.FEED.fill(t["symbol"].upper(), stop, after, end)
    return min(stop, price if landed is None else landed)


def settle(t: dict, bars: pd.DataFrame) -> tuple[float, str, int] | None:
    """(exit price, reason, time) if a stop or target was hit in `bars` (bid candles), else None.

    Same rules as the page and the backtest: the candle the trade opened in only counts its close,
    the stop wins when both are inside one candle, and a candle opening beyond the stop fills at its
    open. A short is closed at the ask, so its checks add the spread to the bid candles.

    A stop that was moved (profit protection) counts only from when it moved (`stop_at`): the
    candles before had prices beyond the new stop, and judging them by it closed trades at prices
    that never came after the move (EURUSD and BTCUSD on 2026-12-16).

    Crash 1000 falls past a stop in one tick, so a buy there is closed where the drop landed (past_stop)."""
    rule_sec = int((bars.index[1] - bars.index[0]).total_seconds()) if len(bars) > 1 else 900
    spread = float(t.get("spread") or 0) if t["dir"] < 0 else 0.0
    opened = int(t["time"])
    moved = int(t.get("stop_at") or 0)
    if not same_feed(t, bars, rule_sec):
        return None
    since = bars[bars.index.as_unit("s").asi8 >= opened - rule_sec]
    entry = float(t["entry"])
    if len(since) and (since["low"].min() < entry * 0.75 or since["high"].max() > entry * 1.33):
        return (
            None  # a price 25%+ away from the entry is broken data, not a stop or target (USOIL 2026-12-16)
        )
    for when, bar in bars.iterrows():
        start = int(when.timestamp())
        if start + rule_sec <= opened:
            continue
        fresh = start <= opened
        o, hi, lo = bar["open"] + spread, bar["high"] + spread, bar["low"] + spread
        if fresh:
            hi = lo = bar["close"] + spread
        hit_target = hi >= t["target"] if t["dir"] > 0 else lo <= t["target"]
        if moved and start + rule_sec <= moved:
            hit_stop = False  # judged by the old stop when it happened
        elif moved and start <= moved:  # the candle the stop moved in: only its close counts
            c = bar["close"] + spread
            hit_stop = c <= t["stop"] if t["dir"] > 0 else c >= t["stop"]
            o = c
        else:
            hit_stop = lo <= t["stop"] if t["dir"] > 0 else hi >= t["stop"]
        if hit_stop:
            gapped = not fresh and (o - t["stop"]) * t["dir"] < 0
            fill = float(o) if gapped else t["stop"]
            if not gapped and t["dir"] > 0 and is_synthetic(t.get("symbol") or ""):
                known = bar["close"] if fresh or (moved and start <= moved) else lo
                fill = past_stop(t, float(fill), float(known), start, start + rule_sec)
            return fill, "stop loss", start
        if hit_target:
            return t["target"], "take profit", start
    return None


def fill_order(o: dict, bars: pd.DataFrame) -> tuple[float, int] | None:
    """(fill price, time) if a pending order's price was reached in `bars` (bid candles), else None.

    A buy fills at the ask, so its checks add the spread. A limit fills at its price, or better when a
    candle opens past it; a stop fills at its price, or worse when a candle opens past it. The candle the
    order was placed in only counts its close, like a trade's first candle."""
    rule_sec = int((bars.index[1] - bars.index[0]).total_seconds()) if len(bars) > 1 else 900
    placed, price, limit = int(o["time"]), float(o["price"]), o.get("kind") == "limit"
    spread = float(o.get("spread") or 0) if o["dir"] > 0 else 0.0
    below = (o["dir"] > 0) == limit  # a buy limit and a sell stop wait for the price to come down
    for when, bar in bars.iterrows():
        start = int(when.timestamp())
        if start + rule_sec <= placed:
            continue
        fresh = start <= placed
        op, hi, lo = bar["open"] + spread, bar["high"] + spread, bar["low"] + spread
        if fresh:
            op = hi = lo = bar["close"] + spread
        if (lo <= price) if below else (hi >= price):
            gapped = not fresh and ((op < price) if below else (op > price))
            return (float(op) if gapped else price), max(start, placed)
    return None


def order_trade(o: dict, price: float, when: int) -> dict:
    """The trade a filled order becomes: same id, stop and target kept the same distance from the fill."""
    shift = price - float(o["price"])
    keep = ("id", "symbol", "side", "dir", "volume", "spread", "usd", "strategy")
    return {**{k: o[k] for k in keep if k in o}, "by": "you", "entry": price, "stop": float(o["stop"]) + shift,
            "target": float(o["target"]) + shift, "time": when, "order": o.get("kind")}  # fmt: skip


def close_trade(doc: dict, t: dict, price: float, reason: str, when: int) -> float:
    pnl = (price - t["entry"]) * t["volume"] * t["dir"] * float(t.get("usd") or 1)
    doc["open"] = [p for p in doc["open"] if p["id"] != t["id"]]
    doc["balance"] = float(doc.get("balance") or 10_000) + pnl
    doc.setdefault("closed", []).append({**t, "exit": price, "exitTime": when, "pnl": pnl, "reason": reason})
    return pnl


class PracticeBook:
    def __init__(self, folder: Path, fetch, owner_topic: str | None = None, owner_email: str | None = None,
                 interval: float = 20.0):  # fmt: skip
        self.folder = folder
        self.fetch = fetch  # symbol -> (DataFrame, meta)
        self.owner_topic = owner_topic
        self.owner_tell = None  # (message) -> the owner's private alert (apex.owner_alerts), set by the app
        self.push = None  # (account id, message) -> a guest's own phones (apex.webpush), set by the app
        self.owner_ids = {account_id(None)} | ({account_id(owner_email)} if owner_email else set())
        self.interval = interval
        self.lock = threading.Lock()
        self._stop = threading.Event()
        # account id -> ids of the trades its bot still has open (set by the app). Those are closed
        # here by the bot itself (mirror_bot), at the bot's own exit price, so both P&Ls match.
        self.bot_open = None
        self.active = None  # () -> bool: False while another laptop is the active one (apex.active)

    def path(self, email: str | None) -> Path:
        return self.folder / f"{account_id(email)}.json"

    @staticmethod
    def read_path(path: Path) -> dict:
        doc = read_json(path, None)
        return doc if isinstance(doc, dict) else {"rev": 0}

    def read(self, email: str | None) -> dict:
        with self.lock:
            return self.read_path(self.path(email))

    def _write(self, path: Path, doc: dict) -> None:
        save_text(path, json.dumps(doc))

    def put(self, email: str | None, body: dict) -> tuple[dict, int]:
        path = self.path(email)
        with self.lock:
            current = self.read_path(path)
            rev = body.get("rev", -1)
            if not isinstance(rev, int | float) or int(rev) != current.get("rev", 0):
                return {"conflict": True, **current}, 409
            doc = {k: body.get(k, current.get(k)) for k in KEYS}
            for k in ("open", "closed", "alerts", "pending"):
                doc[k] = doc.get(k) or []
                if not isinstance(doc[k], list) or not all(isinstance(x, dict) for x in doc[k]):
                    raise ValueError("bad account")
            # Trades closed on bad prices and reopened on the laptop: a device that still has the old
            # close must not close them again.
            restored = current.get("restored") or {}
            if restored:
                doc["restored"] = restored
                open_ids = {t.get("id") for t in doc["open"]}
                # Only the bad close itself (same exit price) is undone; a later real close stands.
                bad = [
                    t
                    for t in doc["closed"]
                    if t.get("id") in restored and t.get("exit") == restored[t["id"]]["bad_exit"]
                ]
                for t in bad:
                    doc["closed"].remove(t)
                    doc["balance"] = float(doc.get("balance") or 0) - float(t.get("pnl") or 0)
                    if t["id"] not in open_ids:
                        doc["open"].append(restored[t["id"]]["trade"])
            # The bot's trades are closed only by the bot (its stops, its moves, or "Close" on its own
            # trades through mirror_bot). A page still running older code closed them on its own
            # candles (AUDUSD and gold on 2026-12-16), so such a close from a device is undone.
            keep = {t["id"]: t for t in current.get("open") or [] if t.get("by") == "bot"}
            already = {t.get("id") for t in current.get("closed") or []}
            for t in [t for t in doc["closed"] if t.get("id") in keep and t.get("id") not in already
                      and t.get("reason") != "closed by you"]:  # fmt: skip
                doc["closed"].remove(t)
                doc["balance"] = float(doc.get("balance") or 0) - float(t.get("pnl") or 0)
                if t["id"] not in {o.get("id") for o in doc["open"]}:
                    doc["open"].append(keep[t["id"]])
            doc["closed"] = doc["closed"][-1000:]
            doc["alerts"] = doc["alerts"][-100:]
            taken = {t.get("id") for t in doc["open"] + doc["closed"]}  # filled meanwhile on the laptop
            doc["pending"] = [o for o in doc["pending"] if o.get("id") not in taken][-50:]
            doc["rev"] = current.get("rev", 0) + 1
            self._write(path, doc)
            return doc, 200

    def mirror_bot(self, account: str, event: str, t: dict, price: float | None = None, reason: str = "",
                   when: str | None = None) -> None:  # fmt: skip
        """Copy a bot trade into the person's practice account, so it shows on their chart and Account tab."""
        path = self.folder / f"{account}.json"
        with self.lock:
            doc = self.read_path(path)
            doc.setdefault("open", [])
            doc.setdefault("closed", [])
            doc.setdefault("balance", 10_000.0)
            if event == "open":
                if any(p.get("id") == t["id"] for p in doc["open"] + doc["closed"]):
                    return
                doc["open"].append({**t, "by": "bot", "time": int(pd.Timestamp(t["time"]).timestamp())})
            elif event == "modify":
                mine = next((p for p in doc["open"] if p.get("id") == t["id"]), None)
                if not mine:
                    return
                if t.get("stop0") is not None:  # the first stop: the journal measures R by it
                    mine.setdefault("stop0", t["stop0"])
                mine["stop"] = t["stop"]
                mine["stop_at"] = int(t.get("stop_at") or time.time())
            else:
                mine = next((p for p in doc["open"] if p.get("id") == t["id"]), None)
                if not mine:
                    return  # already closed here (the watcher reached the same stop or target first)
                stamp = int(pd.Timestamp(when).timestamp()) if when else int(time.time())
                close_trade(doc, mine, float(price), reason, stamp)
            doc["rev"] = doc.get("rev", 0) + 1
            self._write(path, doc)

    def topic(self, path: Path, doc: dict) -> str | None:
        if path.stem in self.owner_ids:  # the owner: ntfy only when set in .env (alerts go to Telegram)
            return self.owner_topic
        return doc.get("ntfy")

    # ---------------------------------------------------------------- the watcher

    def step(self) -> None:
        if not self.folder.is_dir() or (self.active and not self.active()):
            return
        cache: dict[str, pd.DataFrame] = {}

        def bars(symbol: str) -> pd.DataFrame:
            if symbol not in cache:
                cache[symbol] = resample(self.fetch(symbol)[0], "15min")
            return cache[symbol]

        for path in self.folder.glob("*.json"):
            messages = []
            with self.lock:
                doc = self.read_path(path)
                changed = False
                try:
                    running = set(self.bot_open(path.stem)) if self.bot_open else set()
                except Exception:  # noqa: BLE001 - then this watcher settles them as before
                    running = set()
                for t in list(doc.get("open") or []):
                    try:
                        if t.get("by") == "bot" and t.get("id") in running:
                            continue  # the bot closes it, at its own price
                        hit = settle(t, bars(t["symbol"]))
                        if hit:
                            price, reason, when = hit
                            pnl = close_trade(doc, t, price, reason, when)
                    except Exception:  # noqa: BLE001 - one market (or one broken trade) must not stop the rest
                        continue
                    if hit:
                        changed = True
                        messages.append(
                            f"{t['symbol']}: {t['side']} closed by {reason}, {'+' if pnl >= 0 else ''}{pnl:,.2f}."
                        )
                now = int(time.time())
                for o in list(doc.get("pending") or []):
                    try:
                        name = f"{o['side']} {o.get('kind', 'limit')}"
                        if o.get("expires") and now >= int(o["expires"]):
                            doc["pending"].remove(o)
                            changed = True
                            messages.append(
                                f"{o['symbol']}: {name} at {o['price']:,} expired without filling."
                            )
                            continue
                        hit = fill_order(o, bars(o["symbol"]))
                        if hit:
                            doc["pending"].remove(o)
                            doc.setdefault("open", []).append(order_trade(o, *hit))
                            changed = True
                            messages.append(f"{o['symbol']}: {name} filled at {hit[0]:,}.")
                    except Exception:  # noqa: BLE001 - one broken order must not stop the rest
                        continue
                for a in doc.get("alerts") or []:
                    try:
                        if a.get("triggered"):
                            continue
                        price, level = float(bars(a["symbol"])["close"].iloc[-1]), float(a["price"])
                    except Exception:  # noqa: BLE001
                        continue
                    if (price >= level) if a.get("dir") == "above" else (price <= level):
                        a["triggered"] = int(time.time())
                        changed = True
                        note = f" ({a['note']})" if a.get("note") else ""
                        messages.append(f"{a['symbol']} reached {level:,}{note}. Now {price:,}.")
                if changed:
                    doc["rev"] = doc.get("rev", 0) + 1
                    self._write(path, doc)
                topic = self.topic(path, doc)
            owner = path.stem in self.owner_ids and self.owner_tell
            for m in messages:
                if owner:
                    try:
                        owner(m)
                    except Exception:  # noqa: BLE001
                        log.warning("owner alert failed", exc_info=True)
                elif self.push:
                    try:
                        self.push(path.stem, m)
                    except Exception:  # noqa: BLE001
                        log.warning("phone push failed", exc_info=True)
                notify(topic, m, "APEX practice")

    def start(self) -> None:
        def run():
            while not self._stop.wait(self.interval):
                try:
                    self.step()
                except Exception:  # noqa: BLE001
                    log.exception("practice watch failed")

        threading.Thread(target=run, name="apex-practice", daemon=True).start()
