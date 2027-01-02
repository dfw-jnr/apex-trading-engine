import json
import time

import pandas as pd

from apex.practice import PracticeBook, fill_order, order_trade


def bars(prices, n_before=5):
    idx = pd.date_range(end=pd.Timestamp.now(tz="UTC").floor("15min"), periods=len(prices), freq="15min")
    return pd.DataFrame(
        {"open": [p[0] for p in prices], "high": [p[1] for p in prices], "low": [p[2] for p in prices],
         "close": [p[3] for p in prices], "volume": 1.0}, index=idx)  # fmt: skip


def order(kind, side, price, placed, **kw):
    d = 1 if side == "BUY" else -1
    return {"id": "o1", "symbol": "XAUUSD", "side": side, "dir": d, "kind": kind, "price": price, "time": placed,
            "stop": price - d * 10, "target": price + d * 20, "volume": 0.1, "usd": 1, "spread": 0, **kw}  # fmt: skip


def test_limits_and_stops_fill_where_the_price_gets_to():
    b = bars([(100, 101, 99, 100), (100, 100, 94, 95), (95, 106, 95, 105)])
    placed = int(b.index[0].timestamp()) + 60
    assert fill_order(order("limit", "BUY", 96, placed), b) == (96, int(b.index[1].timestamp()))
    assert fill_order(order("limit", "SELL", 104, placed), b)[0] == 104
    assert fill_order(order("stop", "BUY", 103, placed), b)[0] == 103
    assert fill_order(order("stop", "SELL", 97, placed), b)[0] == 97
    assert fill_order(order("limit", "BUY", 90, placed), b) is None


def test_a_gap_fills_a_limit_better_and_a_stop_worse():
    b = bars([(100, 101, 99, 100), (90, 91, 89, 90)])
    placed = int(b.index[0].timestamp()) + 60
    assert fill_order(order("limit", "BUY", 95, placed), b)[0] == 90  # better than asked
    assert fill_order(order("stop", "SELL", 95, placed), b)[0] == 90  # worse, like a real stop


def test_a_buy_waits_for_the_ask():
    b = bars([(100, 101, 99, 100), (100, 100, 95.5, 96)])
    placed = int(b.index[0].timestamp()) + 60
    assert fill_order(order("limit", "BUY", 96, placed, spread=1), b) is None  # ask only went down to 96.5


def test_the_trade_keeps_its_stop_and_target_distance():
    t = order_trade(order("limit", "BUY", 96, 0), 95, 123)
    assert (t["entry"], t["stop"], t["target"], t["time"], t["id"], t["by"]) == (
        95,
        85,
        115,
        123,
        "o1",
        "you",
    )


def test_the_watcher_fills_and_expires_orders(tmp_path):
    b = bars([(100, 101, 99, 100)] * 3 + [(100, 100, 94, 95)])
    placed = int(b.index[0].timestamp()) + 60
    doc = {"balance": 10_000, "open": [], "closed": [], "alerts": [], "rev": 1,
           "pending": [order("limit", "BUY", 96, placed), {**order("limit", "SELL", 200, placed), "id": "o2", "expires": int(time.time()) - 1}]}  # fmt: skip
    (tmp_path / "me.json").write_text(json.dumps(doc))
    book = PracticeBook(tmp_path, lambda s: (b, {}))
    book.step()
    after = json.loads((tmp_path / "me.json").read_text())
    assert after["pending"] == [] and [t["id"] for t in after["open"]] == ["o1"]
    assert after["open"][0]["entry"] == 96


def test_a_device_keeps_pending_orders_and_drops_filled_ones(tmp_path):
    book = PracticeBook(tmp_path, lambda s: (bars([(1, 1, 1, 1)] * 2), {}))
    doc, code = book.put(
        None, {"rev": 0, "open": [], "closed": [], "pending": [order("limit", "BUY", 96, 0)]}
    )
    assert code == 200 and doc["pending"][0]["id"] == "o1"
    doc, code = book.put(
        None,
        {"rev": doc["rev"], "open": [{**order_trade(doc["pending"][0], 96, 1)}], "pending": doc["pending"]},
    )
    assert code == 200 and doc["pending"] == []
