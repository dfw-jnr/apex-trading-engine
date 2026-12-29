import pandas as pd
import pytest

from apex import providers
from apex.providers import CATALOGUE, MarketData, ProviderError

YAHOO = {
    "chart": {
        "result": [
            {
                "timestamp": [1700000000, 1700000900, 1700001800],
                "indicators": {
                    "quote": [
                        {
                            "open": [1.0, None, 1.2],
                            "high": [1.1, None, 1.3],
                            "low": [0.9, None, 1.1],
                            "close": [1.05, None, 1.25],
                            "volume": [0, None, 0],
                        }
                    ]
                },
            }
        ],
        "error": None,
    }
}
BINANCE = [[1700000000000, "100", "110", "90", "105", "12.5", 0, 0, 0, 0, 0, 0]]
TWELVE = {
    "status": "ok",
    "values": [
        {"datetime": "2025-01-01 10:15:00", "open": "2", "high": "3", "low": "1", "close": "2.5"},
        {"datetime": "2025-01-01 10:00:00", "open": "1", "high": "2", "low": "0.5", "close": "1.5"},
    ],
}


@pytest.fixture
def fake_http(monkeypatch):
    calls = []

    def fake(url, timeout=15.0):
        calls.append(url)
        if "yahoo" in url:
            return YAHOO
        if "binance" in url:
            return BINANCE
        if "twelvedata" in url:
            return TWELVE
        raise AssertionError(url)

    monkeypatch.setattr(providers, "_get_json", fake)
    return calls


def test_catalogue_covers_all_asset_classes():
    cats = {i.category for i in CATALOGUE.values()}
    assert cats == {"Forex", "Commodities", "Indices", "Crypto", "Stocks"}
    for sym in ("XAUUSD", "BTCUSD", "EURUSD", "USOIL", "NAS100"):
        assert sym in CATALOGUE


def test_yahoo_drops_null_bars_and_fills_volume(fake_http):
    df = providers.fetch_yahoo("EURUSD=X")
    assert len(df) == 2  # the null bar is gone
    assert (df["volume"] == 1.0).all()  # forex has no volume -> neutral constant


def test_binance_parsing(fake_http):
    df = providers.fetch_binance("BTCUSDT")
    assert df.iloc[0]["close"] == 105 and df.iloc[0]["volume"] == 12.5


def test_twelvedata_is_sorted_oldest_first(fake_http):
    df = providers.fetch_twelvedata("XAU/USD", "key")
    assert df.index.is_monotonic_increasing and df["close"].tolist() == [1.5, 2.5]


def test_crypto_prefers_binance_and_gold_uses_yahoo(fake_http):
    md = MarketData(data_source="auto", twelvedata_key=None)
    _, meta = md.fetch("BTCUSD")
    assert meta["source"] == "binance" and meta["realtime"]
    _, meta = md.fetch("XAUUSD")
    assert meta["source"] == "yahoo" and "futures" in meta["note"]


def test_twelvedata_used_when_key_present(fake_http):
    md = MarketData(data_source="auto", twelvedata_key="k")
    _, meta = md.fetch("XAUUSD")
    assert meta["source"] == "twelvedata"
    assert "apikey=k" in fake_http[-1]


def test_fallback_to_next_source(monkeypatch):
    def flaky(url, timeout=15.0):
        if "binance" in url:
            raise ProviderError("blocked")
        return YAHOO

    monkeypatch.setattr(providers, "_get_json", flaky)
    _, meta = MarketData(twelvedata_key=None).fetch("ETHUSD")
    assert meta["source"] == "yahoo"


def test_cache_avoids_refetch(fake_http):
    md = MarketData(twelvedata_key=None)
    md.fetch("EURUSD")
    md.fetch("EURUSD")
    assert len(fake_http) == 1


def test_all_sources_failing_raises(monkeypatch):
    def down(url, timeout=15.0):
        raise ProviderError("down")

    monkeypatch.setattr(providers, "_get_json", down)
    with pytest.raises(ProviderError):
        MarketData(twelvedata_key=None).fetch("XAUUSD")
    with pytest.raises(KeyError):
        MarketData().fetch("NOPE")


def test_mt5_source(monkeypatch):
    class FakeMT5:
        TIMEFRAME_M15 = 15

        def symbol_select(self, s, on):
            return True

        def copy_rates_from_pos(self, s, tf, start, n):
            return [
                {"time": 1700000000, "open": 1.5, "high": 1.6, "low": 1.4, "close": 1.55, "tick_volume": 7}
            ]

        def last_error(self):
            return (0, "")

    df = providers.fetch_mt5("XAUUSD", mt5=FakeMT5())
    assert df.iloc[0]["volume"] == 7


@pytest.mark.parametrize(
    ("ticker", "names", "expected"),
    [
        ("EURUSD", ["EURUSD", "EURUSDm"], "EURUSD"),
        ("BTCUSD", ["btcusd", "ethusd"], "btcusd"),
        ("XAUUSD", ["XAUUSDm", "XAGUSDm"], "XAUUSDm"),
        ("XAUUSD", ["XAUUSD.pro"], "XAUUSD.pro"),
        ("NAS100", ["USTECm", "US30m"], "USTECm"),
        ("GER40", ["EURUSD"], None),
    ],
)
def test_resolve_mt5_symbol_handles_broker_names(ticker, names, expected):
    assert providers.resolve_mt5_symbol(ticker, names) == expected


def test_mt5_uses_broker_symbol_and_interval():
    providers._mt5_names.clear()
    seen = {}

    class Sym:
        def __init__(self, name):
            self.name = name

    class FakeMT5:
        TIMEFRAME_M5 = 5

        def symbols_get(self):
            return [Sym("xauusdm"), Sym("eurusdm")]

        def symbol_select(self, s, on):
            return True

        def copy_rates_from_pos(self, s, tf, start, n):
            seen.update(symbol=s, tf=tf)
            return [
                {"time": 1700000000, "open": 1.5, "high": 1.6, "low": 1.4, "close": 1.55, "tick_volume": 7}
            ]

        def last_error(self):
            return (0, "")

    providers.fetch_mt5("XAUUSD", mt5=FakeMT5(), interval="5min")
    assert seen == {"symbol": "xauusdm", "tf": 5}
    providers._mt5_names.clear()


@pytest.mark.parametrize(
    ("tfs", "base"),
    [(("15min", "1h", "4h"), "15min"), (("5min", "15min", "1h", "4h"), "5min"), (("1min", "5min"), "1min")],
)
def test_base_interval_is_the_smallest_buildable_candle(tfs, base):
    assert providers.base_interval(tfs) == base


def test_api_symbols_and_live_candles(fake_http, tmp_path):
    from apex.api import create_app
    from apex.config import Settings

    client = create_app(Settings(data_dir=str(tmp_path))).test_client()
    syms = client.get("/api/symbols").json["symbols"]
    assert {"symbol": "XAUUSD", "name": "Gold", "category": "Commodities"} in syms
    res = client.get("/api/candles?symbol=BTCUSD").json
    assert res["meta"]["source"] == "binance" and len(res["candles"]) == 1


def test_api_upstream_failure_is_502(monkeypatch, tmp_path):
    from apex.api import create_app
    from apex.config import Settings

    monkeypatch.setattr(
        providers, "_get_json", lambda url, timeout=15.0: (_ for _ in ()).throw(ProviderError("x"))
    )
    client = create_app(Settings(data_dir=str(tmp_path))).test_client()
    assert client.get("/api/candles?symbol=XAUUSD").status_code == 502


def test_mt5_server_time_is_shifted_to_utc():
    now = pd.Timestamp("2026-01-05 12:07", tz="UTC")
    idx = pd.date_range("2026-01-05 13:30", periods=3, freq="15min", tz="UTC")  # broker at UTC+2
    df = pd.DataFrame({"open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}, index=idx)
    out = providers._to_utc(df, now)
    assert out.index[-1] == pd.Timestamp("2026-01-05 12:00", tz="UTC")
    utc = providers._to_utc(out, now)  # already UTC: unchanged
    assert utc.index.equals(out.index)
