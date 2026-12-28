import pandas as pd

from apex.telegram import TelegramSignals, traded_time

XMAS_EVE = pd.Timestamp("2026-12-24 14:18", tz="UTC")  # a Thursday


def quarter_hours(start: str, end: str) -> pd.DatetimeIndex:
    return pd.date_range(start, end, freq="15min", tz="UTC", inclusive="left")


def candles(until: pd.Timestamp) -> pd.DataFrame:
    """USDCHF over Christmas 2026: shut from Thursday 18:00 to Sunday 22:00, prices steady."""
    index = quarter_hours("2026-12-23", "2026-12-24 18:00").append(
        quarter_hours("2026-12-27 22:00", "2027-01-01")
    )
    b = pd.DataFrame({"open": 0.86267, "high": 0.8628, "low": 0.8626, "close": 0.86267}, index=index)
    return b[b.index < until]


def follower(tmp_path):
    tg = TelegramSignals(None, None, None, tmp_path / "t.json")
    s = {"symbol": "USDCHF", "side": "SELL", "dir": -1, "entry": 0.86351, "stop": 0.86446, "dist": 0.00095,
         "at": XMAS_EVE.isoformat(), "msg": 1, "hit": 4}  # fmt: skip
    tg.state = {"sent": {}, "chat": None, "live": [s]}
    said = []
    tg._say = lambda s, text: said.append(text)

    def look(now: str) -> list[str]:
        at = pd.Timestamp(now, tz="UTC")
        tg.fetch = lambda sym: (candles(at), {})
        tg.follow(at)
        return said

    return tg, look


def test_a_holiday_and_a_weekend_do_not_count(tmp_path):
    tg, look = follower(tmp_path)
    assert look("2026-12-27 14:19") == []  # three days on the clock, under four hours of trading
    assert look("2026-12-28 12:00") == [] and look("2026-12-30 17:00") == []
    assert len(tg.state["live"]) == 1
    assert len(look("2026-12-30 19:00")) == 1 and tg.state["live"] == []


def test_the_message_tells_the_price_and_the_best_target_apart(tmp_path):
    tg, look = follower(tmp_path)
    (text,) = look("2026-12-31 12:00")
    assert "at 0.86267: +8.4 pips" in text
    assert "Best target reached: TP4." in text
    # A fifth closed at each of TP1..TP4 (0.2 x (0.5+1+1.5+2) = 1R = 9.5 pips) and the last fifth at the
    # price (0.2 x 8.4 pips): what a follower really got, not the 19 pips of TP4 alone.
    assert tg.state["results"][0]["pips"] == 11.2
    assert tg.state["results"][0]["r"] == 1.18


def test_crypto_ends_after_three_days_whatever_the_weekday():
    index = quarter_hours("2026-12-20", "2026-12-29")
    assert traded_time(index, XMAS_EVE, XMAS_EVE + pd.Timedelta(days=3)) == pd.Timedelta(days=3)


def test_the_stop_still_works_as_soon_as_prices_return(tmp_path):
    tg, look = follower(tmp_path)
    tg.state["live"][0].update(hit=0, stop=0.8627)
    assert "Stop loss hit" in look("2026-12-24 15:00")[0]


def test_a_wide_spread_while_the_market_is_shut_closes_nothing(tmp_path):
    tg, look = follower(tmp_path)
    tg.quote = lambda sym: {"bid": 0.86267, "ask": 0.8640}  # beyond the stop at the entry
    assert look("2026-12-27 12:00") == [] and len(tg.state["live"]) == 1
