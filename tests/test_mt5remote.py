import pickle
from collections import namedtuple

from apex.mt5remote import Rec, plain, wrap


def test_records_cross_the_process_boundary():
    # Built inside a function, like MetaTrader's own classes, so pickle can't find it by name.
    def make():
        Request = namedtuple("TradeRequest", "symbol volume")
        Result = namedtuple("OrderSendResult", "retcode deal request")
        Info = namedtuple("AccountInfo", "login balance trade_mode")
        return Info(5100123, 10_000.0, 0), Result(10009, 7, Request("XAUUSDz", 0.3))

    info, result = make()
    positions = (info, info)
    for raw in (info, result, positions):
        try:
            pickle.dumps(raw)
            raise AssertionError("the raw record should not pickle")
        except (pickle.PicklingError, AttributeError):
            pass
    got = wrap(pickle.loads(pickle.dumps(plain(info))))
    assert got.login == 5100123 and got._asdict()["balance"] == 10_000.0
    r = wrap(pickle.loads(pickle.dumps(plain(result))))
    assert r.retcode == 10009 and r.request.symbol == "XAUUSDz"
    many = wrap(pickle.loads(pickle.dumps(plain(positions))))
    assert isinstance(many, tuple) and len(many) == 2 and isinstance(many[0], Rec)
    assert plain(None) is None and plain(3.5) == 3.5


def test_only_builtins_cross():
    Info = namedtuple("AccountInfo", "login")
    sent = pickle.dumps(plain((Info(1), Info(2))))
    assert b"apex" not in sent  # the helper and APEX may have loaded different versions of this file
