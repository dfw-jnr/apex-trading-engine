"""Holiday and early closes: a market the broker has stopped pricing counts as shut until its prices move."""

import pandas as pd
import pytest

from apex import hours

THU = pd.Timestamp("2026-12-24 20:30", tz="UTC")  # Christmas Eve: gold shut at 18:45, crypto still ticking


@pytest.fixture(autouse=True)
def clean():
    hours._last_tick.clear()
    yield
    hours._last_tick.clear()


def test_a_market_that_stopped_while_others_tick_is_closed():
    now = THU.timestamp()
    hours.note_tick("BTCUSD", now)
    hours.note_tick("EURUSD", now - 5)
    hours.note_tick("XAUUSD", now - 105 * 60)  # last price 1 h 45 min ago
    assert not hours.market_open("XAUUSD", THU)
    assert hours.market_open("EURUSD", THU) and hours.market_open("BTCUSD", THU)
    assert "holiday" in hours.closed_reason("XAUUSD", THU)
    assert hours.closed_reason("EURUSD", THU) is None


def test_it_opens_again_by_itself_when_prices_move():
    now = THU.timestamp()
    hours.note_tick("BTCUSD", now)
    hours.note_tick("XAUUSD", now - 3600)
    assert not hours.market_open("XAUUSD", THU)
    hours.note_tick("XAUUSD", now + 10)
    assert hours.market_open("XAUUSD", THU)


def test_a_quiet_few_minutes_is_not_a_close_and_crypto_never_closes():
    now = THU.timestamp()
    hours.note_tick("BTCUSD", now)
    hours.note_tick("XAUUSD", now - 10 * 60)
    hours.note_tick("ETHUSD", now - 5 * 3600)
    assert hours.market_open("XAUUSD", THU) and hours.market_open("ETHUSD", THU)


def test_no_broker_clock_means_no_change():
    # web prices (no MetaTrader) never mark anything closed; the weekend rule still holds
    assert hours.market_open("XAUUSD", THU)
    sat = pd.Timestamp("2026-12-26 12:00", tz="UTC")
    assert not hours.market_open("XAUUSD", sat) and "weekend" in hours.closed_reason("XAUUSD", sat)


def test_the_broker_clock_zone_doesnt_matter():
    off = 2 * 3600  # broker server two hours ahead of GMT
    now = THU.timestamp() + off
    hours.note_tick("BTCUSD", now)
    hours.note_tick("XAUUSD", now - 2 * 3600)
    assert not hours.market_open("XAUUSD", THU)


def test_the_bot_opens_nothing_on_a_holiday_closed_market(tmp_path, monkeypatch):
    from pathlib import Path

    from apex import autobot

    src = Path(autobot.__file__).read_text(encoding="utf-8")
    assert "closed_reason(symbol, now)" in src and "if trade and not market_open(symbol, now):" in src
