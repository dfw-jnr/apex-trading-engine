"""The trade diary: every closed trade, won or lost, kept for good in one file.

The bot's file keeps its last 500 trades, the practice account its last 1,000, Telegram its last 500 and a
broker account only what MetaTrader still shows while it is linked. This reads all of them every few minutes
and adds what it hasn't seen yet to data/trade_diary.jsonl, one trade a line. It only reads: nothing here
opens, changes or closes a trade.

A bot trade also carries what the market looked like when it opened (`seen`, from apex.lessons.look).
"""

from __future__ import annotations

import json
import logging
import math
from pathlib import Path

import pandas as pd

from apex.brake import result_r
from apex.mytrades import trades_from_deals

log = logging.getLogger("apex.diary")
KEEP = (
    "entry", "exit", "stop", "stop0", "target", "volume", "spread", "reason", "strategy", "score", "seen", "mood", "lesson",
)  # fmt: skip


def iso(when) -> str:
    """Any of APEX's times (text, seconds, or milliseconds from older pages) as UTC text."""
    if isinstance(when, int | float):
        when = when / 1000 if when > 1e11 else when
        return pd.Timestamp(when, unit="s", tz="UTC").isoformat()
    t = pd.Timestamp(when)
    return (t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")).isoformat()


def _r(t: dict) -> float | None:
    try:
        r = result_r(t)
    except (KeyError, TypeError, ValueError):  # a hand trade without a stop has no R
        return None
    return round(r, 3) if r is not None and math.isfinite(r) else None


def _row(source: str, key: str, t: dict, opened, closed, r: float | None, **more) -> dict:
    return {
        "key": f"{source}:{key}", "source": source, "symbol": t["symbol"],
        "side": t.get("side") or ("BUY" if float(t.get("dir", 1)) > 0 else "SELL"),
        "open": iso(opened), "close": iso(closed), "pnl": t.get("pnl"), "r": r,
        **{k: t[k] for k in KEEP if t.get(k) is not None}, **more,
    }  # fmt: skip


def bot_rows(state: dict, trials: tuple[str, ...] = ()) -> list[dict]:
    rows = [
        _row("bot", t["id"], t, t["time"], t["exit_time"], _r(t))
        for t in state.get("closed", []) if not t.get("voided")
    ]  # fmt: skip
    for name in trials:
        rows += [
            _row("trial", f"{name}:{t['id']}", t, t["time"], t["exit_time"], t.get("r"))
            for t in (state.get(name) or {}).get("closed", [])
        ]
    return rows


def practice_rows(doc: dict, running: set[str]) -> list[dict]:
    """The practice account's trades. The bot's own are in there too: they count as the bot's, once, and not
    while the bot still has them open (`running`)."""
    rows = []
    for t in doc.get("closed") or []:
        if t.get("by") == "bot" and t.get("id") in running:
            continue
        try:
            source = "bot" if t.get("by") == "bot" else "you"
            rows.append(_row(source, t["id"], t, t["time"], t.get("exitTime") or t["time"], _r(t)))
        except (KeyError, TypeError, ValueError):
            continue  # an odd record is left out, not a reason to fail
    return rows


def telegram_rows(state: dict) -> list[dict]:
    return [
        _row("telegram", f"{t['symbol']}:{t['sent']}", {**t, "reason": t.get("outcome")}, t["sent"], t["closed"],
             t.get("r"), pips=t.get("pips"), unit=t.get("unit"), tp=t.get("tp"))
        for t in state.get("results", [])
    ]  # fmt: skip


def broker_rows(history: list[dict], magic: int) -> list[dict]:
    """Every linked broker account's closed trades: APEX's copies (with the bot trade they copy) and your own."""
    rows = []
    for acc in history:
        still = {int(getattr(p, "identifier", 0) or p.ticket) for p in acc["positions"]}
        for t in trades_from_deals(acc["deals"], magic):
            if t["id"] in still or not t["open"]:
                continue  # only partly closed so far
            rows.append(_row("broker", f"{acc['login']}:{t['id']}", t, t["open"], t["close"], None,
                             account=acc["login"], kind=acc.get("kind"), by=t["by"], copy_of=t.get("copy_of")))  # fmt: skip
    return rows


class Diary:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.rows: list[dict] = []
        self.keys: set[str] = set()
        self._stamp: tuple | None = None

    def load(self) -> None:
        """Read the file, if it changed since the last look (another laptop can have written it)."""
        try:
            s = self.path.stat()
        except FileNotFoundError:
            self.rows, self.keys, self._stamp = [], set(), None
            return
        stamp = (s.st_size, s.st_mtime_ns)
        if stamp == self._stamp:
            return
        rows, keys = [], set()
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                key = row["key"]
            except (ValueError, KeyError, TypeError):
                continue  # a line cut off by a crash: its trade is simply added again
            if key not in keys:
                keys.add(key)
                rows.append(row)
        self.rows, self.keys, self._stamp = rows, keys, stamp

    def add(self, rows: list[dict]) -> int:
        """Write down the trades that aren't in the diary yet. Returns how many were new."""
        self.load()
        new, seen = [], set()
        for row in rows:
            if row["key"] not in self.keys and row["key"] not in seen:
                seen.add(row["key"])
                new.append(row)
        if not new:
            return 0
        new.sort(key=lambda r: r["close"])
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Starts on a fresh line, in case a crash cut the last one short. If the file is locked this raises
        # before anything is remembered, so the same trades are tried again next time.
        text = "".join(json.dumps(r, default=str) + "\n" for r in new)
        with self.path.open("a", encoding="utf-8", newline="\n") as f:
            f.write("\n" + text if self.rows else text)
        self.load()
        return len(new)
