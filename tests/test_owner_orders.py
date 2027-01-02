import threading
from types import SimpleNamespace as NS

import pytest

from apex.owner_orders import OrderError, OwnerOrders, pending_risk


class Term:
    ORDER_TYPE_BUY, ORDER_TYPE_SELL, TRADE_ACTION_DEAL, TRADE_ACTION_PENDING = 0, 1, 1, 5
    ORDER_TYPE_BUY_LIMIT, ORDER_TYPE_SELL_LIMIT, ORDER_TYPE_BUY_STOP, ORDER_TYPE_SELL_STOP = 2, 3, 4, 5
    ORDER_TIME_GTC, ORDER_TIME_DAY, ORDER_FILLING_RETURN, ORDER_FILLING_IOC, ORDER_FILLING_FOK = 0, 1, 2, 1, 0

    def __init__(self):
        self.sent, self.waiting = [], []

    def account_info(self):
        return NS(balance=10_000.0, currency="USD")

    def symbols_get(self):
        return [NS(name="XAUUSD")]

    def symbol_select(self, *_):
        return True

    def symbol_info(self, _):
        return NS(digits=2, point=0.01, trade_stops_level=0, volume_step=0.01, volume_min=0.01, volume_max=50,
                  filling_mode=2)  # fmt: skip

    def symbol_info_tick(self, _):
        return NS(bid=100.0, ask=100.2)

    def order_calc_profit(self, kind, sym, vol, a, b):
        return (b - a) * vol * 100 * (1 if kind == 0 else -1)

    def order_check(self, req):
        return NS(retcode=0, comment="Done")

    def orders_get(self, **_):
        return self.waiting

    def positions_get(self, **_):
        return []

    def order_send(self, req):
        self.sent.append(req)
        return NS(retcode=10009, order=1, price=req["price"], comment="")


def setup(prop=None):
    m = Term()
    live = NS(state={"accounts": {"1": {"login": "1", "kind": "real", "prop": prop is not None}}},
              _main_info=lambda: None, _handle=lambda a, i: (m, threading.Lock()), prop_guard=prop,
              _log=lambda msg: None)  # fmt: skip
    return m, OwnerOrders(live)


def test_sized_from_the_risk_and_only_checked_until_confirmed():
    m, o = setup()
    c = o.place("1", "XAUUSD", "BUY", "limit", 95, 90, 110, 0.5)
    assert c["checked"] and c["volume"] == 0.1 and c["risk"] == 50 and c["real"] and not m.sent
    o.place("1", "XAUUSD", "BUY", "limit", 95, 90, 110, 0.5, confirm=True)
    assert m.sent[-1]["action"] == 5 and m.sent[-1]["magic"] == 270_030


def test_the_challenge_rules_refuse_when_locked_or_too_risky():
    _, o = setup(lambda a, m: (False, 0, "try 2 failed"))
    with pytest.raises(OrderError, match="try 2 failed"):
        o.place("1", "XAUUSD", "BUY", "limit", 95, 90, 0, 0.1)
    _, o = setup(lambda a, m: (True, 0.3, "room"))
    with pytest.raises(OrderError, match="0.30%"):
        o.place("1", "XAUUSD", "SELL", "stop", 95, 99, 0, 0.5)
    assert o.place("1", "XAUUSD", "SELL", "stop", 95, 99, 0, 0.25)["checked"]


def test_waiting_orders_count_as_risk():
    m = Term()
    orders = [NS(type=2, symbol="XAUUSD", volume_current=0.1, price_open=95, sl=90),
              NS(type=5, symbol="XAUUSD", volume_current=0.2, price_open=95, sl=97),
              NS(type=2, symbol="XAUUSD", volume_current=0.1, price_open=95, sl=0)]  # fmt: skip
    assert pending_risk(m, orders) == pytest.approx(50 + 40)
