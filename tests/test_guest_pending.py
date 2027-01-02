from types import SimpleNamespace as NS

import pytest

from apex.guest_broker import HAND, GuestBrokers, GuestError


class Term:
    TRADE_ACTION_PENDING, TRADE_ACTION_REMOVE, TRADE_ACTION_MODIFY = 5, 8, 7
    ORDER_TYPE_BUY_LIMIT, ORDER_TYPE_SELL_LIMIT, ORDER_TYPE_BUY_STOP, ORDER_TYPE_SELL_STOP = 2, 3, 4, 5
    ORDER_TIME_GTC, ORDER_TIME_DAY, ORDER_FILLING_RETURN = 0, 1, 2

    def __init__(self):
        self.sent, self.orders = [], [NS(ticket=7, symbol="XAUUSD", type=2, volume_current=0.1, price_open=95.0, sl=90.0,
                                         tp=110.0, type_time=0, time_expiration=0)]  # fmt: skip

    def symbols_get(self):
        return [NS(name="XAUUSD")]

    def symbol_select(self, *_):
        return True

    def symbol_info(self, _):
        return NS(digits=2, point=0.01, trade_stops_level=0, volume_step=0.01, volume_min=0.01, volume_max=50)

    def symbol_info_tick(self, _):
        return NS(bid=100.0, ask=100.2)

    def orders_get(self, ticket=None):
        return [o for o in self.orders if ticket is None or o.ticket == ticket]

    def order_send(self, req):
        self.sent.append(req)
        if req["action"] == self.TRADE_ACTION_REMOVE:
            self.orders = [o for o in self.orders if o.ticket != req["order"]]
        return NS(retcode=10009, order=9, price=req.get("price", 0), comment="")


g = GuestBrokers.__new__(GuestBrokers)


def test_a_pending_order_is_built_for_each_kind():
    m = Term()
    r = g.pending_request(m, "XAUUSD", True, "limit", 95, 0.1, 90, 110, "gtc", HAND, "x")
    assert (r["action"], r["type"], r["price"], r["type_time"]) == (5, 2, 95, 0)
    assert g.pending_request(m, "XAUUSD", False, "stop", 95, 0.1, 99, 0, "day", HAND, "x")["type"] == 5
    assert g.pending_request(m, "XAUUSD", True, "stop", 105, 0.1, 100, 0, "day", HAND, "x")["type_time"] == 1


@pytest.mark.parametrize(("buy", "kind", "price", "sl"), [(True, "limit", 101, 95), (False, "limit", 99, 105),
                                                          (True, "stop", 99, 95), (False, "stop", 101, 105)])  # fmt: skip
def test_an_order_on_the_wrong_side_is_refused(buy, kind, price, sl):
    with pytest.raises(GuestError, match="goes"):
        g.pending_request(Term(), "XAUUSD", buy, kind, price, 0.1, sl, 0, "gtc", HAND, "x")


def test_the_stop_loss_is_checked_against_the_order_price():
    with pytest.raises(GuestError, match="stop loss"):
        g.pending_request(Term(), "XAUUSD", True, "limit", 95, 0.1, 96, 0, "gtc", HAND, "x")


def test_cancel_and_move():
    m = Term()
    ok, msg = g._modify(m, 7, 96, 91, 111)
    assert ok and m.sent[-1]["action"] == 7 and m.sent[-1]["price"] == 96
    ok, msg = g._cancel(m, 7)
    assert ok and m.sent[-1] == {"action": 8, "order": 7}
    assert g._cancel(m, 7) == (False, "That order isn't waiting any more (filled or cancelled).")
