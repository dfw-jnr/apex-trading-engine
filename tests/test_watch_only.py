"""DXY is there to watch: its chart and analysis show, but nothing can trade it."""

import numpy as np
import pandas as pd
import pytest

from apex.api import create_app
from apex.config import Settings
from apex.overview import Watchlist, dollar_and_gold
from apex.providers import CATALOGUE, watch_only
from apex.telegram import TelegramSignals


@pytest.fixture
def app(tmp_path):
    return create_app(Settings(data_dir=str(tmp_path)))


def test_only_dxy_is_watch_only(app):
    assert [s for s in CATALOGUE if watch_only(s)] == ["DXY"] and not watch_only("MYCSV")
    listed = {s["symbol"]: s for s in app.test_client().get("/api/symbols").json["symbols"]}
    assert listed["DXY"]["watch_only"] and "watch_only" not in listed["XAUUSD"]


@pytest.mark.parametrize(
    "path, body",
    [
        ("/api/risk/size", {"equity": 1000, "entry": 100, "stop": 99}),
        ("/api/orders", {"side": "BUY", "volume": 1, "price": 100}),
    ],
)
@pytest.mark.parametrize("name", ["DXY", "dxy"])
def test_the_server_refuses_to_trade_it(app, path, body, name):
    r = app.test_client().post(path, json={"symbol": name, **body})
    assert r.status_code == 400 and "watching only" in r.json["error"]


def test_bots_leave_it_out(app, monkeypatch):
    client = app.test_client()
    before = client.get("/api/bot").json["symbols"]
    assert client.post("/api/bot", json={"symbols": ["XAUUSD", "DXY"]}).status_code == 400
    assert client.get("/api/bot").json["symbols"] == before
    monkeypatch.setenv("APEX_TELEGRAM_SYMBOLS", "XAUUSD,DXY,BTCUSD")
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
