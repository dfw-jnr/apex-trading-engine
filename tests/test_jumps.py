"""Crash 1000 falls past a stop in one tick: a stopped buy is closed where the drop landed, everywhere."""

import time

import pandas as pd
import pytest

from apex import deriv
from apex.backtest import Backtester
from apex.broker import PaperBroker, Side
from apex.practice import settle
from apex.telegram import TelegramSignals, format_signal

START = pd.Timestamp("2026-12-30 10:00", tz="UTC")


def at(minutes: float) -> int:
    return int((START + pd.Timedelta(minutes=minutes)).timestamp())


@pytest.fixture
def minutes(monkeypatch):
    """One-minute candles: a slow climb, a drop from 5450 to 5438 at 10:20, and a deeper one at 10:26."""
    rows = [{"epoch": at(m), "low": 5449 + m / 100} for m in range(40)]
    rows[20]["low"], rows[26]["low"] = 5438.0, 5431.0

    class Link:
        down = False

        def ask(self, q):
            if self.down:
                return {"req_id": q["req_id"], "error": {"message": "RateLimit"}}
            end = time.time() if q["end"] == "latest" else int(q["end"])
            return {"req_id": q["req_id"], "candles": [r for r in rows if r["epoch"] <= end][-q["count"] :]}

        def close(self): ...

    link = Link()
    monkeypatch.setattr(deriv, "FEED", deriv.Feed(lambda: link))
    return link


BARS = pd.DataFrame(
    {"open": [5449.0, 5449.2], "high": [5449.5, 5450.0], "low": [5448.8, 5431.0], "close": [5449.2, 5432.0]},
    index=pd.date_range(START, periods=2, freq="15min"),
)


def trade(**more):
    return {"symbol": "CRASH1000", "dir": 1, "entry": 5449.0, "stop": 5444.0, "target": 5470.0,
            "time": at(5), "spread": 0.06, **more}  # fmt: skip


def test_a_stopped_buy_is_closed_where_the_drop_landed(minutes):
    assert settle(trade(), BARS)[:2] == (5438.0, "stop loss")  # the first drop, not the lowest price after it
    assert settle(trade(stop=5434.0), BARS)[0] == 5431.0
    minutes.down = True
    assert settle(trade(), BARS)[0] == 5431.0  # Deriv can't say: the careful assumption


def test_other_markets_and_sells_keep_their_stop_price(minutes):
    assert settle(trade(symbol="NAS100"), BARS)[0] == 5444.0
    up = BARS.assign(high=[5449.5, 5460.0], low=[5448.8, 5449.0], close=[5449.2, 5459.0])
    assert settle(trade(dir=-1, stop=5454.0, target=5400.0), up)[0] == 5454.0


@pytest.mark.parametrize("jumps, price", [(False, 5444.0), (True, 5431.0)])
def test_the_backtest_counts_the_jump_too(jumps, price):
    b = PaperBroker(10_000)
    b.place_order("CRASH1000", Side.BUY, 1, 5449.0, 5444.0, 5470.0, START)
    assert b.on_bar("CRASH1000", BARS.index[1], BARS.iloc[1], jumps)[0].exit_price == price
    assert Backtester().jumps is False


def follow(tmp_path, monkeypatch, symbol, hit):
    tg = TelegramSignals(None, None, None, tmp_path / "t.json")
    said = []
    monkeypatch.setattr(tg, "send", lambda text, reply_to=None: said.append(text) or 5)
    s = {"symbol": symbol, "side": "BUY", "dir": 1, "entry": 5449.0, "stop": 5444.0, "dist": 5.0,
         "at": (START + pd.Timedelta("5min")).isoformat(), "hit": hit, "move_at": 2, "msg": None}  # fmt: skip
    tg.state["live"] = [s]
    bar = BARS.iloc[1]
    assert tg._walk(s, bar["high"], bar["low"], START + pd.Timedelta("30min"), BARS.index[1])
    return tg.state["results"][-1], said[-1]


def test_telegram_results_count_the_jump(tmp_path, monkeypatch, minutes):
    r, text = follow(tmp_path, monkeypatch, "CRASH1000", 0)
    assert r["r"] == -2.2 and "Stop loss hit: -11 points" in text
    r, text = follow(tmp_path, monkeypatch, "CRASH1000", 2)  # stop at the entry, two fifths banked
    assert r["r"] == round(0.3 - 0.6 * 2.2, 2) and "Dropped past the entry after TP2" in text
    assert follow(tmp_path, monkeypatch, "NAS100", 0)[0]["r"] == -1.0


def test_a_crash_1000_buy_says_the_stop_can_be_jumped():
    say = lambda symbol, side: format_signal(symbol, side, 5449.0, 5444.0, 0.6, "r", START)  # noqa: E731
    assert "jump past the SL" in say("CRASH1000", "BUY")
    assert "jump past" not in say("CRASH1000", "SELL") + say("XAUUSD", "BUY")
