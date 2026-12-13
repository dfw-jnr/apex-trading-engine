from types import SimpleNamespace

import pandas as pd
import pytest

from apex.broker import BrokerError, PaperBroker, Side, create_broker
from apex.broker.mt5 import MT5Broker

T = pd.Timestamp("2025-01-01", tz="UTC")


def bar(o, h, l, c):  # noqa: E741
    return pd.Series({"open": o, "high": h, "low": l, "close": c, "volume": 1})


def test_buy_hits_take_profit():
    b = PaperBroker(1_000)
    b.place_order("X", Side.BUY, 10, price=100, stop_loss=95, take_profit=110, time=T)
    closed = b.on_bar("X", T, bar(100, 111, 99, 108))
    assert closed[0].reason == "take_profit"
    assert b.balance() == pytest.approx(1_100)


def test_stop_wins_when_both_levels_inside_bar():
    b = PaperBroker(1_000)
    b.place_order("X", Side.SELL, 10, price=100, stop_loss=105, take_profit=90, time=T)
    closed = b.on_bar("X", T, bar(100, 106, 89, 95))
    assert closed[0].reason == "stop_loss"
    assert b.balance() == pytest.approx(950)


def test_gap_through_stop_fills_at_open():
    b = PaperBroker(1_000)
    b.place_order("X", Side.BUY, 10, price=100, stop_loss=95, time=T)
    closed = b.on_bar("X", T, bar(90, 91, 88, 89))
    assert closed[0].exit_price == 90


def test_spread_and_commission_cost_money():
    b = PaperBroker(1_000, spread=0.2, commission=0.5)
    p = b.place_order("X", Side.BUY, 10, price=100, time=T)
    b.close_position(p.id, price=100, time=T)
    assert b.balance() == pytest.approx(1_000 - 2 - 10)


def test_equity_includes_floating_pnl():
    b = PaperBroker(1_000)
    b.place_order("X", Side.BUY, 10, price=100, time=T)
    assert b.equity({"X": 103}) == pytest.approx(1_030)


@pytest.mark.parametrize("kwargs", [{"volume": 0}, {"stop_loss": 101}, {"take_profit": 99}])
def test_order_validation(kwargs):
    b = PaperBroker()
    args = {"symbol": "X", "side": Side.BUY, "volume": 1, "price": 100, **kwargs}
    with pytest.raises(BrokerError):
        b.place_order(**args)


def test_factory():
    assert isinstance(create_broker("paper"), PaperBroker)
    with pytest.raises(ValueError):
        create_broker("nope")


class FakeMT5:
    """Just enough of the MetaTrader5 module to exercise the adapter."""

    TRADE_ACTION_DEAL, ORDER_TYPE_BUY, ORDER_TYPE_SELL = 1, 0, 1
    ORDER_TIME_GTC, ORDER_FILLING_IOC, TRADE_RETCODE_DONE, POSITION_TYPE_BUY = 0, 1, 10009, 0

    def __init__(self):
        self.sent = []

    def initialize(self, **kw):
        return True

    def last_error(self):
        return (0, "ok")

    def account_info(self):
        return SimpleNamespace(balance=5000.0, equity=5100.0)

    def symbol_select(self, s, on):
        return True

    def symbol_info_tick(self, s):
        return SimpleNamespace(ask=1.1002, bid=1.1000)

    def order_send(self, req):
        self.sent.append(req)
        return SimpleNamespace(retcode=10009, order=42, volume=req["volume"], price=req["price"])

    def positions_get(self):
        return [
            SimpleNamespace(
                ticket=42, symbol="EURUSD", type=0, volume=0.1, price_open=1.1002, time=0, sl=1.09, tp=0.0
            )
        ]


def test_mt5_adapter_with_fake_terminal():
    fake = FakeMT5()
    broker = MT5Broker(mt5=fake)
    assert broker.equity() == 5100.0
    pos = broker.place_order("EURUSD", Side.BUY, 0.1, stop_loss=1.09)
    assert pos.entry_price == 1.1002 and fake.sent[0]["sl"] == 1.09
    assert broker.positions()[0].take_profit is None
    trade = broker.close_position("42")
    assert fake.sent[-1]["position"] == 42 and trade.exit_price == 1.1000
