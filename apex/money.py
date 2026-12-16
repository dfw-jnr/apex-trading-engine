"""Turning price moves into dollars, and sizes into lots a broker would accept.

- Profit on a market is earned in its quote currency: yen on USDJPY, euros on GER40. It is
  converted to US dollars at the current rate, so a 1% risk is 1% on every market.
- Sizes are rounded down to 0.01 lot (the usual minimum and step). A trade whose risk is too
  small for even 0.01 lot is refused instead of being opened at a size no broker allows.
"""

from __future__ import annotations

import math
import threading
import time

# Units per lot at Exness (MT5 contract sizes).
CONTRACT = {"XAUUSD": 100, "XAGUSD": 5000, "XPTUSD": 100, "USOIL": 1000, "UKOIL": 1000, "NATGAS": 10000,
            "COPPER": 1, "US30": 1, "NAS100": 1, "SPX500": 1, "GER40": 1, "BTCUSD": 1, "ETHUSD": 1,
            "SOLUSD": 10, "XRPUSD": 1, "BNBUSD": 10, "DOGEUSD": 5000, "ADAUSD": 1000, "LTCUSD": 1}  # fmt: skip
LOT_STEP = 0.01
MIN_LOT = 0.01
INDEX_CURRENCY = {"GER40": "EUR", "UK100": "GBP", "JP225": "JPY"}
# Where to read each currency's dollar value: (market, True if quoted as XXXUSD).
FX_SOURCE = {"EUR": ("EURUSD", True), "GBP": ("GBPUSD", True), "AUD": ("AUDUSD", True), "NZD": ("NZDUSD", True),
             "JPY": ("USDJPY", False), "CHF": ("USDCHF", False), "CAD": ("USDCAD", False)}  # fmt: skip


def plain(symbol: str) -> str:
    return symbol.replace("DEMO:", "").upper()


def contract_size(symbol: str) -> float:
    s = plain(symbol)
    if s in CONTRACT:
        return CONTRACT[s]
    return (
        100_000
        if len(s) == 6
        and s.isalpha()
        and s[:3] != s[3:]
        and not s.endswith("USD")
        or s in {"EURUSD", "GBPUSD", "AUDUSD", "NZDUSD"}
        else 1
    )


def is_forex(symbol: str) -> bool:
    s = plain(symbol)
    return len(s) == 6 and s.isalpha() and s not in CONTRACT and contract_size(s) == 100_000


def quote_currency(symbol: str) -> str:
    s = plain(symbol)
    if s in INDEX_CURRENCY:
        return INDEX_CURRENCY[s]
    if is_forex(s):
        return s[3:]
    return "USD"


def round_lots(volume: float, symbol: str) -> float:
    """Units rounded down to whole 0.01 lots (0 if below the minimum)."""
    size = contract_size(symbol)
    lots = math.floor(volume / size / LOT_STEP + 1e-9) * LOT_STEP
    return round(lots, 2) * size if lots >= MIN_LOT - 1e-9 else 0.0


class Fx:
    """Dollar value of one unit of each currency, read from the forex markets and kept for a minute."""

    def __init__(self, fetch, ttl: float = 60.0):
        self.fetch = fetch  # symbol -> (DataFrame, meta)
        self.ttl = ttl
        self._rates: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def usd_per(self, currency: str) -> float:
        if currency == "USD" or currency not in FX_SOURCE:
            return 1.0
        with self._lock:
            hit = self._rates.get(currency)
        if hit and time.time() - hit[1] < self.ttl:
            return hit[0]
        market, direct = FX_SOURCE[currency]
        try:
            price = float(self.fetch(market)[0]["close"].iloc[-1])
            rate = price if direct else 1 / price
        except Exception:  # noqa: BLE001 - keep the last rate (or 1) when a feed fails
            return hit[0] if hit else 1.0
        with self._lock:
            self._rates[currency] = (rate, time.time())
        return rate

    def usd_per_unit(self, symbol: str) -> float:
        """Dollars made by one unit of the market moving one price unit."""
        return self.usd_per(quote_currency(symbol))


def size(
    equity: float, risk_pct: float, entry: float, stop: float, symbol: str, usd_per_unit: float = 1.0
) -> dict:
    """Units for a trade risking `risk_pct` of equity between entry and stop, in whole 0.01 lots."""
    dist = abs(entry - stop)
    want = equity * risk_pct / 100
    raw = want / (dist * usd_per_unit) if dist > 0 and usd_per_unit > 0 else 0.0
    volume = round_lots(raw, symbol)
    lots = volume / contract_size(symbol)
    min_risk = MIN_LOT * contract_size(symbol) * dist * usd_per_unit
    return {
        "volume": volume, "lots": round(lots, 2), "risk_cash": round(volume * dist * usd_per_unit, 2),
        "wanted_risk": round(want, 2), "min_risk": round(min_risk, 2), "usd_per_unit": usd_per_unit,
        "too_small": volume == 0,
    }  # fmt: skip
