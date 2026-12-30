"""News guard: knows when high-impact economic releases are due and which markets they move.

Data: the free weekly economic calendar feed published by Forex Factory (cached for an hour).
Around a high-impact release (US jobs report, CPI, central-bank decisions...) prices jump in
seconds and stops slip, so the bot opens no new trades from 30 minutes before to 30 minutes after.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from dataclasses import dataclass, field

import pandas as pd

FEED = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

# Which currencies' news moves each market. USD news moves almost everything priced in dollars.
CURRENCIES = {
    "XAUUSD": ("USD",), "XAGUSD": ("USD",), "XPTUSD": ("USD",), "USOIL": ("USD",), "UKOIL": ("USD",),
    "NATGAS": ("USD",), "COPPER": ("USD", "CNY"), "US30": ("USD",), "NAS100": ("USD",), "SPX500": ("USD",),
    "GER40": ("EUR",), "DXY": ("USD",),
}  # fmt: skip


def currencies_for(symbol: str) -> tuple[str, ...]:
    s = symbol.replace("DEMO:", "").upper()
    if s in CURRENCIES:
        return CURRENCIES[s]
    if len(s) == 6 and s.isalpha():  # forex pair: both sides
        return (s[:3], s[3:])
    if s.endswith("USD"):  # crypto quoted in dollars
        return ("USD",)
    return ()


@dataclass
class NewsGuard:
    before_min: int = 30
    after_min: int = 30
    ttl_seconds: float = 3600
    retry_seconds: float = 300  # after a failed read: soon again, since without a calendar nothing is guarded
    failed: bool = False  # the last read failed
    _events: list = field(default_factory=list)
    _at: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def events(self) -> list[dict]:
        with self._lock:
            if time.time() - self._at < self.ttl_seconds:
                return self._events
        try:
            req = urllib.request.Request(FEED, headers={"User-Agent": "apex-trading-engine"})
            with urllib.request.urlopen(req, timeout=15) as res:  # noqa: S310 (fixed https host)
                raw = json.loads(res.read().decode())
            events = [
                {"title": e.get("title", ""), "currency": e.get("country", ""), "impact": e.get("impact", ""),
                 "forecast": e.get("forecast") or "", "previous": e.get("previous") or "",
                 "time": pd.Timestamp(e["date"]).tz_convert("UTC")}
                for e in raw if e.get("date")
            ]  # fmt: skip
            self.failed = False
        except Exception:
            events, self.failed = self._events, True  # keep the last good list on a failed fetch
        wait = self.retry_seconds if self.failed else self.ttl_seconds
        with self._lock:
            self._events, self._at = events, time.time() - self.ttl_seconds + wait
        return events

    def upcoming(self, symbol: str, now: pd.Timestamp | None = None, hours: float = 24) -> list[dict]:
        """High-impact events for this market from an hour ago to `hours` ahead."""
        now = now or pd.Timestamp.now(tz="UTC")
        cur = set(currencies_for(symbol))
        out = [
            e for e in self.events()
            if e["impact"] == "High" and e["currency"] in cur
            and now - pd.Timedelta(hours=1) <= e["time"] <= now + pd.Timedelta(hours=hours)
        ]  # fmt: skip
        return sorted(out, key=lambda e: e["time"])

    def blocked(self, symbol: str, now: pd.Timestamp | None = None) -> dict | None:
        """The release that blocks new trades right now, or None."""
        now = now or pd.Timestamp.now(tz="UTC")
        for e in self.upcoming(symbol, now, hours=1):
            if (
                e["time"] - pd.Timedelta(minutes=self.before_min)
                <= now
                <= e["time"] + pd.Timedelta(minutes=self.after_min)
            ):
                return e
        return None

    @staticmethod
    def to_json(e: dict) -> dict:
        return {**e, "time": e["time"].isoformat()}


GUARD = NewsGuard()
