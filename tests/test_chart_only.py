"""DXY is there to look at: it has a chart, no signal, and nothing can trade it."""

import pandas as pd
import pytest

from apex.api import create_app
from apex.config import Settings
from apex.overview import Watchlist
from apex.providers import CATALOGUE, chart_only
from apex.telegram import TelegramSignals


@pytest.fixture
def app(tmp_path):
    return create_app(Settings(data_dir=str(tmp_path)))


def test_only_dxy_is_chart_only(app):
    assert [s for s in CATALOGUE if chart_only(s)] == ["DXY"] and not chart_only("MYCSV")
    listed = {s["symbol"]: s for s in app.test_client().get("/api/symbols").json["symbols"]}
    assert listed["DXY"]["chart_only"] and "chart_only" not in listed["XAUUSD"]


@pytest.mark.parametrize(
    "path, body",
    [
        ("/api/analyze", {}),
        ("/api/desk", {}),
        ("/api/maps/now", {}),
        ("/api/risk/size", {"equity": 1000, "entry": 100, "stop": 99}),
        ("/api/orders", {"side": "BUY", "volume": 1, "price": 100}),
    ],
)
@pytest.mark.parametrize("name", ["DXY", "dxy"])
def test_the_server_refuses_it(app, path, body, name):
    r = app.test_client().post(path, json={"symbol": name, **body})
    assert r.status_code == 400 and "chart only" in r.json["error"]


def test_bots_leave_it_out(app, monkeypatch, tmp_path):
    client = app.test_client()
    before = client.get("/api/bot").json["symbols"]
    assert client.post("/api/bot", json={"symbols": ["XAUUSD", "DXY"]}).status_code == 400
    assert client.get("/api/bot").json["symbols"] == before
    monkeypatch.setenv("APEX_TELEGRAM_SYMBOLS", "XAUUSD,DXY,BTCUSD")
    assert TelegramSignals.symbols.fget(None) == ["XAUUSD", "BTCUSD"]


def test_the_watchlist_shows_its_price_without_a_signal(trending: pd.DataFrame):
    worked = []
    w = Watchlist(
        lambda: [{"symbol": "DXY", "name": "US Dollar Index", "category": "Indices", "chart_only": True}],
        lambda s: trending,
        lambda s, df: worked.append(s),
    )
    w.step(1000.0)
    assert worked == [] and w.rows["DXY"]["price"] == trending["close"].iloc[-1]
