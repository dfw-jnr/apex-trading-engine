import pytest

from apex.api import create_app
from apex.config import Settings
from apex.data import generate_sample


@pytest.fixture
def client(tmp_path):
    generate_sample(bars=1500, seed=3).to_csv(tmp_path / "MYCSV.csv")
    return create_app(Settings(data_dir=str(tmp_path))).test_client()


def test_health_and_index(client):
    assert client.get("/api/health").json["status"] == "ok"
    assert b"APEX" in client.get("/").data


def test_symbols_include_demo_and_csv(client):
    syms = [s["symbol"] for s in client.get("/api/symbols").json["symbols"]]
    assert "DEMO:EURUSD" in syms and "MYCSV" in syms and "XAUUSD" in syms


def test_candles(client):
    res = client.get("/api/candles?symbol=MYCSV&timeframe=1h&limit=10").json
    assert len(res["candles"]) == 10 and res["timeframe"] == "1h"


def test_unknown_symbol_is_404(client):
    assert client.get("/api/candles?symbol=NOPE").status_code == 404


def test_analyze_with_posted_candles(client):
    candles = [
        {"time": t.isoformat(), **row}
        for t, row in generate_sample(bars=800, seed=9).to_dict("index").items()
    ]
    res = client.post("/api/analyze", json={"candles": candles})
    assert res.status_code == 200
    body = res.json
    assert body["latest"]["signal"] in ("BUY", "SELL", "HOLD")
    # NaN must never leak into JSON (browsers reject it)
    assert "NaN" not in res.get_data(as_text=True)


def test_bad_candles_are_400(client):
    res = client.post("/api/analyze", json={"candles": [{"time": "2025-01-01", "open": 1}]})
    assert res.status_code == 400 and "missing columns" in res.json["error"]


def test_desk(client):
    res = client.post("/api/desk", json={"symbol": "MYCSV"}).json
    assert res["verdict"] in ("BUY", "SELL", "WAIT", "STAND ASIDE")
    names = [o["analyst"] for o in res["opinions"]]
    assert names[:5] == ["Trend", "Momentum", "Volatility", "Volume", "Multi-timeframe"]
    assert "Market mood" in names and "News" in names and names[-1] == "Risk Manager"


def test_backtest_endpoint(client):
    res = client.post("/api/backtest", json={"symbol": "MYCSV"}).json
    assert "total_return_pct" in res["metrics"] and len(res["equity"]) > 0


def test_risk_size_respects_cap(client):
    res = client.post("/api/risk/size", json={"equity": 10000, "entry": 100, "stop": 99, "risk_pct": 50}).json
    assert res["risk_cash"] == 200  # capped at 2%


def test_paper_order_flow(client):
    order = client.post(
        "/api/orders", json={"symbol": "X", "side": "buy", "volume": 2, "price": 10, "stop_loss": 9}
    )
    assert order.status_code == 201
    pid = order.json["id"]
    assert len(client.get("/api/account").json["positions"]) == 1
    trade = client.post(f"/api/positions/{pid}/close", json={"price": 11}).json
    assert trade["pnl"] == 2
    assert client.get("/api/account").json["balance"] == 10002


def test_invalid_order_is_400(client):
    res = client.post(
        "/api/orders", json={"symbol": "X", "side": "buy", "volume": 1, "price": 10, "stop_loss": 11}
    )
    assert res.status_code == 400


def test_cli_signal_and_backtest(capsys, tmp_path):
    from apex.cli import main

    csv = tmp_path / "s.csv"
    assert main(["sample-data", "--out", str(csv), "--bars", "1200"]) == 0
    assert main(["signal", "--csv", str(csv)]) == 0
    assert '"signal"' in capsys.readouterr().out
    assert main(["backtest", "--csv", str(csv)]) == 0
    assert "total_return_pct" in capsys.readouterr().out


def test_dotenv_loader(tmp_path, monkeypatch):
    from apex.cli import load_dotenv

    env = tmp_path / ".env"
    env.write_text("# comment\nAPEX_TEST_A=1   # trailing\nAPEX_TEST_B=\n")
    monkeypatch.delenv("APEX_TEST_A", raising=False)
    load_dotenv(str(env))
    import os

    assert os.environ["APEX_TEST_A"] == "1" and "APEX_TEST_B" not in os.environ
    monkeypatch.delenv("APEX_TEST_A")


def test_older_candles_only_for_metatrader(client):
    # Demo markets have no long history to scroll back through: the page is told there is no more.
    r = client.get("/api/candles/older?symbol=DEMO:EURUSD&skip=5000").get_json()
    assert r["cols"] is None and r["done"] is True


def test_unchanged_answers_are_not_sent_again(client):
    first = client.get("/api/symbols")
    tag = first.headers["ETag"]
    again = client.get("/api/symbols", headers={"If-None-Match": tag})
    assert again.status_code == 304 and again.data == b""
