"""When a market can be traded: crypto around the clock, everything else (currencies, metals, oil,
indices) Monday to Friday only.

Brokers shut those markets for the weekend from Friday about 21:00-22:00 GMT (21:00 in the US summer,
22:00 in winter) to Sunday about 21:00-22:00 GMT. APEX treats them as shut from Friday 21:00 to
Sunday 22:00 GMT, the wider of the two, so the bot never tries to trade into a closed market and
starts again on its own once it opens.
"""

from __future__ import annotations

import pandas as pd

CRYPTO = {"BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "ADA", "LTC"}
FRIDAY_CLOSE_HOUR = 21  # GMT
SUNDAY_OPEN_HOUR = 22  # GMT


def is_crypto(symbol: str) -> bool:
    s = symbol.removeprefix("DEMO:").upper()
    return s.endswith("USD") and s[:-3] in CRYPTO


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


def market_open(symbol: str, now: pd.Timestamp | None = None) -> bool:
    if is_crypto(symbol) or symbol.startswith("DEMO:"):  # synthetic demo markets never close
        return True
    return not weekend(pd.Timestamp.now(tz="UTC") if now is None else now)
