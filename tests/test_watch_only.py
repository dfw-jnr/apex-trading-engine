"""DXY is there to watch: its chart and analysis show, but nothing can trade it."""

import numpy as np
import pandas as pd
import pytest

from apex.api import create_app
from apex.config import Settings
from apex.hours import STOCKS, market_open
from apex.live import LiveAccount
from apex.overview import Watchlist, dollar_and_gold, row_for
from apex.providers import CATALOGUE, watch_only
from apex.telegram import TelegramSignals


@pytest.fixture
def app(tmp_path):
    return create_app(Settings(data_dir=str(tmp_path)))


def test_only_dxy_and_stocks_are_watch_only(app):
    assert [s for s in CATALOGUE if watch_only(s)] == ["DXY", *STOCKS] and not watch_only("MYCSV")
    listed = {s["symbol"]: s for s in app.test_client().get("/api/symbols").json["symbols"]}
    assert listed["DXY"]["watch_only"] and "watch_only" not in listed["XAUUSD"]


@pytest.mark.parametrize(
    "path, body",
    [
        ("/api/risk/size", {"equity": 1000, "entry": 100, "stop": 99}),
        ("/api/orders", {"side": "BUY", "volume": 1, "price": 100}),
    ],
)
@pytest.mark.parametrize("name", ["DXY", "dxy", "AAPL"])
def test_the_server_refuses_to_trade_it(app, path, body, name):
    r = app.test_client().post(path, json={"symbol": name, **body})
    assert r.status_code == 400 and "watching only" in r.json["error"]


def test_crash_1000_is_for_the_bot_and_telegram_but_never_a_broker(app, monkeypatch):
    client = app.test_client()
    size = {"symbol": "CRASH1000", "equity": 10000, "entry": 5450, "stop": 5440, "risk_pct": 1}
    assert client.post("/api/risk/size", json=size).json["lots"] == 10
    for name in ("CRASH1000", "crash1000"):
        r = client.post("/api/orders", json={"symbol": name, "side": "BUY", "volume": 1, "price": 5450})
        assert r.status_code == 400 and "practice only" in r.json["error"]
    bot = client.post("/api/bot", json={"symbols": ["XAUUSD", "CRASH1000"]}).json
    assert bot["symbols"] == ["XAUUSD", "CRASH1000"]
    monkeypatch.setenv("APEX_TELEGRAM_SYMBOLS", "XAUUSD,CRASH1000")
    assert TelegramSignals.symbols.fget(None) == ["XAUUSD", "CRASH1000"]


@pytest.mark.parametrize("kind", ["real", "demo"])
def test_no_connected_account_ever_copies_crash_1000(tmp_path, kind):
    live = LiveAccount.__new__(LiveAccount)
    a = {"login": 1, "copy": True, "kind": kind, "allow_real": True, "top_only": False, "tickets": {}}
    t = {"id": "x", "symbol": "XAUUSD", "side": "BUY", "score": 0.9}
    assert live.wants(a, t) and not live.wants(a, {**t, "symbol": "CRASH1000"})
    with pytest.raises(ValueError, match="practice only"):
        live._open(a, {**t, "symbol": "CRASH1000"}, object())


def test_bots_leave_it_out(app, monkeypatch):
    client = app.test_client()
    before = client.get("/api/bot").json["symbols"]
    assert client.post("/api/bot", json={"symbols": ["XAUUSD", "DXY"]}).status_code == 400
    assert client.get("/api/bot").json["symbols"] == before
    monkeypatch.setenv("APEX_TELEGRAM_SYMBOLS", "XAUUSD,DXY,TSLA,BTCUSD")
    assert TelegramSignals.symbols.fget(None) == ["XAUUSD", "BTCUSD"]


def test_the_watchlist_works_out_its_signal(trending: pd.DataFrame):
    worked = []
    w = Watchlist(
        lambda: [{"symbol": "DXY", "name": "US Dollar Index", "category": "Indices", "watch_only": True}],
        lambda s: trending,
        lambda s, df: worked.append(s),
    )
    w.step(1000.0)
    assert worked == ["DXY"] and w.rows["DXY"]["price"] == trending["close"].iloc[-1]


def _hours(values):
    idx = pd.date_range("2026-12-01", periods=len(values), freq="1h", tz="UTC")
    return pd.DataFrame({"close": values}, index=idx)


def test_gold_and_the_dollar_moving_opposite():
    rng = np.random.default_rng(1)
    steps = rng.normal(0, 0.002, 150)
    dxy = 100 * np.cumprod(1 + steps)
    gold = 3600 * np.cumprod(1 - steps + rng.normal(0, 0.0005, 150))
    out = dollar_and_gold(_hours(gold), _hours(dxy))
    assert out["corr"] < -0.8 and out["hours"] == 100 and "opposite" in out["text"]
    assert ("rising" in out["text"]) == (out["dxy_24h_pct"] < 0)


def test_too_little_history_says_so():
    assert dollar_and_gold(_hours([1.0] * 5), _hours([2.0] * 5))["corr"] is None


def test_stocks_follow_the_new_york_session():
    at = lambda t: market_open("AAPL", pd.Timestamp(t, tz="UTC"))  # noqa: E731
    assert at("2026-12-29 14:30") and at("2026-12-29 20:59")
    assert not at("2026-12-29 14:29") and not at("2026-12-29 21:00") and not at("2026-12-27 16:00")
    assert at("2026-07-01 13:30")  # summer time


def test_a_stock_moves_from_the_previous_close():
    idx = pd.DatetimeIndex(["2026-12-24 17:45", "2026-12-28 14:30", "2026-12-28 20:45"], tz="UTC")
    row = row_for(pd.DataFrame({"close": [100.0, 104.0, 98.0]}, index=idx), stock=True)
    assert row["change_pct"] == -2.0 and row["spark"] == [104.0, 98.0]


def test_stocks_show_a_price_without_working_out_a_signal(trending):
    worked = []
    w = Watchlist(
        lambda: [{"symbol": "AAPL", "name": "Apple", "category": "Stocks", "watch_only": True}],
        lambda s: trending,
        lambda s, df: worked.append(s),
    )
    w.step(1000.0)
    assert not worked and w.rows["AAPL"]["price"] == trending["close"].iloc[-1]
