import gzip
import urllib.error
from types import SimpleNamespace as NS

import pandas as pd

from apex.api import create_app
from apex.config import Settings
from apex.heartbeat import Heartbeat
from apex.hours import next_open
from apex.live import LiveAccount
from apex.overview import Watchlist, results, row_for


def deal(time, kind, entry, profit, pos=0, magic=0, commission=0.0):
    return NS(time=time, type=kind, entry=entry, profit=profit, position_id=pos, magic=magic, swap=0.0,
              commission=commission)  # fmt: skip


DEALS = [
    deal(100, 2, 0, 300.0),  # paid in: not a result
    deal(200, 0, 0, 0.0, 1, 7, -0.5),
    deal(300, 1, 1, 10.0, 1, 0),  # closed by hand: still APEX's trade
    deal(1000, 1, 0, 0.0, 2),
    deal(1100, 0, 1, -4.0, 2),
    deal(1200, 0, 0, 0.0, 3),  # still open
]


def test_results_leave_out_money_paid_in():
    r = results(DEALS, 7, 1000)
    assert r["result"] == 5.5 and r["paid_in"] == 300 and r["today_closed"] == -4
    assert (r["trades"], r["wins"], r["win_rate_pct"]) == (2, 1, 50)
    assert (r["apex_trades"], r["apex_result"]) == (1, 9.5) and r["worst_drop"] == 4
    assert r["points"] == [[300, 9.5], [1100, 5.5]]
    assert results([], 7, 0)["win_rate_pct"] is None


def test_long_history_keeps_the_last_point():
    r = results([deal(i, 1, 1, 1.0, i) for i in range(1, 1002)], 7, 0)
    assert len(r["points"]) <= 400 and r["points"][-1] == [1001, 1001.0]


def test_weekend_countdown():
    assert next_open(pd.Timestamp("2026-12-16 12:00", tz="UTC")) is None
    for now in ("2026-12-18 21:30", "2026-12-19 12:00", "2026-12-20 21:59"):
        assert next_open(pd.Timestamp(now, tz="UTC")) == pd.Timestamp("2026-12-20 22:00", tz="UTC")


def test_watchlist_rows_and_one_bad_market(trending):
    row = row_for(trending)
    assert row["price"] == trending["close"].iloc[-1] == row["spark"][-1] and row["change_pct"] > 0
    looked, worked = [], []

    def candles(s):
        looked.append(s)
        if s == "BAD":
            raise RuntimeError("no prices")
        return trending

    w = Watchlist(lambda: [{"symbol": s, "name": s, "category": "x"} for s in ("BAD", "BTCUSD", "ETHUSD")],
                  candles, lambda s, df: (worked.append(s), w.note(s, "BUY", 0.7)))  # fmt: skip
    w.step(1000.0)
    w.step(1001.0)  # nothing is due yet
    assert looked == ["BAD", "BTCUSD", "ETHUSD"] and worked == ["BTCUSD"]  # one signal at a time
    w.step(1031.0)
    assert worked == ["BTCUSD", "ETHUSD"]
    w._thread = NS(is_alive=lambda: True)  # no background thread in this test
    rows = {r["symbol"]: r for r in w.get()["markets"]}
    assert rows["BAD"]["error"] and rows["BAD"]["signal"] is None
    assert rows["ETHUSD"]["signal"] == "BUY" and rows["ETHUSD"]["score"] == 0.7


def test_dashboard_only_looks(tmp_path):
    class MT5:  # has nothing that could place or change an order
        def initialize(self):
            return True

        def account_info(self):
            return NS(
                login=1, server="S", trade_mode=2, company="C", currency="USD", balance=100.0, equity=98.0
            )

        def positions_get(self):
            return [NS(ticket=5, symbol="XAUUSDm", type=1, volume=0.1, price_open=10.0, price_current=11.0,
                       sl=0.0, tp=9.0, profit=-2.0, swap=0.0, magic=0)]  # fmt: skip

        def history_deals_get(self, *_):
            return DEALS

    live = LiveAccount(tmp_path / "l.json", mt5=MT5())
    live.state["accounts"]["1"] = {"login": "1", "server": "S", "kind": "real", "copy": False, "tickets": {},
                                   "allow_real": False, "risk_pct": 1}  # fmt: skip
    a = live.overview()[0]
    assert a["balance"] == 100 and a["today"] == -2 and a["results"]["trades"] == 2
    p = a["positions"][0]
    assert p["side"] == "SELL" and p["sl"] is None and not p["apex"]
    assert live.overview()[0] is a  # asked again at once: the same answer


def test_endpoints(tmp_path):
    app = create_app(Settings(data_dir=str(tmp_path)))
    c = app.test_client()
    d = c.get("/api/dashboard").json
    assert d["accounts"] == [] and "next_open" in d and "active" in d


def test_home_never_waits_for_the_broker(tmp_path, monkeypatch):
    def slow(self):
        raise AssertionError("Home doesn't show the account, so it must not be read")

    c = create_app(Settings(data_dir=str(tmp_path))).test_client()
    monkeypatch.setattr(LiveAccount, "overview", slow)
    d = c.get("/api/dashboard?accounts=0").json
    assert d["accounts"] == [] and "system" in d


def test_page_files_are_compressed_once_and_right(tmp_path):
    c = create_app(Settings(data_dir=str(tmp_path))).test_client()
    plain = c.get("/static/app.js?v=1").data
    for _ in range(2):
        r = c.get("/static/app.js?v=1", headers={"Accept-Encoding": "gzip"})
        assert r.headers["Content-Encoding"] == "gzip" and gzip.decompress(r.data) == plain
    part = c.get("/static/style.css?v=1", headers={"Accept-Encoding": "gzip", "Range": "bytes=0-4999"})
    assert len(gzip.decompress(part.data)) == 5000  # a piece of a file is never kept as the whole file
    whole = c.get("/static/style.css?v=1", headers={"Accept-Encoding": "gzip"})
    assert gzip.decompress(whole.data) == c.get("/static/style.css?v=1").data


def test_heartbeat_slows_down_when_refused(tmp_path):
    sent = []

    def send(url, data=None, method="POST", headers=None):
        sent.append(method)
        if len(sent) < 3:
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", None, None)

    hb = Heartbeat(lambda: "t", tmp_path / "h.json", send=send)
    assert [hb.tick(), hb.tick(), hb.tick()] == [2400, 4800, 1200]
    assert 2 * 86400 / hb.every < 150  # leaves room for the trade alerts in ntfy's 250 a day
