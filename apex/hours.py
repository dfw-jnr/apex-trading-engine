"""When a market can be traded: crypto around the clock, everything else (currencies, metals, oil,
indices) Monday to Friday only. US stocks, which are only there to watch, follow the New York session.

Brokers shut those markets for the weekend from Friday about 21:00-22:00 GMT (21:00 in the US summer,
22:00 in winter) to Sunday about 21:00-22:00 GMT. APEX treats them as shut from Friday 21:00 to
Sunday 22:00 GMT, the wider of the two, so the bot never tries to trade into a closed market and
starts again on its own once it opens.

Holidays (Christmas, New Year, US holidays) shut some markets early or for whole days on dates that change
each year. APEX spots those from MetaTrader itself: when a market's last price is more than STALL_MINUTES
older than the newest price from any market on the same broker (crypto keeps ticking all the time), that
market is treated as shut. It counts as open again as soon as its prices move.
"""

from __future__ import annotations

import pandas as pd

CRYPTO = {"BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "ADA", "LTC"}
# Shown on the Home screen and the watchlist, never traded (see _stock in apex/providers.py).
STOCKS = {
    "AAPL": "Apple",
    "MSFT": "Microsoft",
    "NVDA": "Nvidia",
    "TSLA": "Tesla",
    "AMZN": "Amazon",
    "GOOGL": "Alphabet (Google)",
    "META": "Meta",
    "NFLX": "Netflix",
    "AMD": "AMD",
    "INTC": "Intel",
    "JPM": "JPMorgan Chase",
    "DIS": "Disney",
}
# Indices a computer makes at Deriv: they run day and night, every day. There to watch, never traded.
SYNTHETIC = {"CRASH1000"}
NEW_YORK = "America/New_York"
FRIDAY_CLOSE_HOUR = 21  # GMT
SUNDAY_OPEN_HOUR = 22  # GMT
STALL_MINUTES = 30  # no new price for this long, while other markets tick, means the broker shut it

# symbol -> the broker's time of its last price (seconds), filled in by the MetaTrader price feed
_last_tick: dict[str, float] = {}


def is_crypto(symbol: str) -> bool:
    s = symbol.removeprefix("DEMO:").upper()
    return s.endswith("USD") and s[:-3] in CRYPTO


def is_stock(symbol: str) -> bool:
    return symbol.upper() in STOCKS


def is_synthetic(symbol: str) -> bool:
    return symbol.upper() in SYNTHETIC


def never_closes(symbol: str) -> bool:
    """Crypto, Deriv's computer-made indices and the demo markets."""
    return is_crypto(symbol) or is_synthetic(symbol) or symbol.startswith("DEMO:")


def _stock_session(now: pd.Timestamp) -> bool:
    """True during the regular New York session, Monday to Friday 9:30 to 16:00."""
    ny = now.tz_convert(NEW_YORK)
    return ny.day_of_week < 5 and 9 * 60 + 30 <= ny.hour * 60 + ny.minute < 16 * 60


def weekend(now: pd.Timestamp) -> bool:
    """True from Friday 21:00 to Sunday 22:00 GMT."""
    now = pd.Timestamp(now)
    now = now.tz_localize("UTC") if now.tzinfo is None else now.tz_convert("UTC")
    day = now.day_of_week  # Monday 0 ... Sunday 6
    return (
        (day == 4 and now.hour >= FRIDAY_CLOSE_HOUR) or day == 5 or (day == 6 and now.hour < SUNDAY_OPEN_HOUR)
    )


def next_open(now: pd.Timestamp | None = None) -> pd.Timestamp | None:
    """When the weekend pause ends, or None while the weekday markets are open."""
    now = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
    if not weekend(now):
        return None
    days = (6 - now.day_of_week) % 7
    return now.normalize() + pd.Timedelta(days=days, hours=SUNDAY_OPEN_HOUR)


def note_tick(symbol: str, broker_time: float | None) -> None:
    """Remember when the broker last had a price for this market (its own clock, any time zone)."""
    try:
        t = float(broker_time or 0)
    except (TypeError, ValueError):  # never let a strange clock value stop the prices
        return
    if t > 0:
        _last_tick[symbol.removeprefix("DEMO:").upper()] = t


def holiday_closed(symbol: str) -> bool:
    """True when the broker has stopped pricing this market while others still tick: a holiday or early close."""
    if never_closes(symbol):
        return False
    t = _last_tick.get(symbol.upper())
    if not t:
        return False
    newest = max(_last_tick.values())
    return newest - t > STALL_MINUTES * 60


def closed_reason(symbol: str, now: pd.Timestamp | None = None) -> str | None:
    """Why a market can't be traded right now, in plain words, or None when it's open."""
    if never_closes(symbol):
        return None
    now = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
    if weekend(now):
        return "Closed for the weekend, opens Sunday 22:00 GMT"
    if is_stock(symbol) and not _stock_session(now):
        return "Closed until the next New York session"
    if holiday_closed(symbol):
        # The broker's holiday hours aren't readable from MetaTrader, so say what APEX knows for sure.
        return "Closed by the broker (holiday). APEX starts again by itself when its prices move"
    return None


def reopened(symbol: str, now: pd.Timestamp, fetch) -> bool:
    """Ask a market that looks shut by the broker for a fresh price: is it open after all? Without that, a market
    nobody else reads would keep its old last price and stay "closed" after the holiday."""
    if weekend(now) or not holiday_closed(symbol):
        return False
    try:
        fetch(symbol)
    except Exception:  # noqa: BLE001 - no price: still shut
        return False
    return market_open(symbol, now)


def market_open(symbol: str, now: pd.Timestamp | None = None) -> bool:
    if never_closes(symbol):
        return True
    now = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
    if is_stock(symbol) and not _stock_session(now):
        return False
    return not weekend(now) and not holiday_closed(symbol)
