from collections import namedtuple
from types import SimpleNamespace as NS

import pytest

from apex.live import LiveAccount
from apex.propwatch import PropWatch, check, day_key, due_warnings

Info = namedtuple("Info", "login server company balance equity trade_mode currency")


class FakeMT5:
    alive = True

    def __init__(self):
        self.balance, self.equity, self.pos, self.mode = 100_000.0, 100_000.0, (), 0

    def account_info(self):
        return Info(123, "Exness-MT5Trial", "Exness", self.balance, self.equity, self.mode, "USD")

    def positions_get(self):
        return self.pos

    def close(self):
        pass


def test_day_resets_at_prague_midnight():
    # 22:30 GMT in winter is 23:30 in Prague (same day); 23:30 GMT is the next day there
    assert day_key(1798583400) != day_key(1798587000)


def test_daily_and_max_loss_warnings(tmp_path):
    fake = FakeMT5()
    sent = []
    w = PropWatch(tmp_path, notify=sent.append, connect=lambda: fake)
    assert w.status()["linked"] is False
    w.setup("ftmo-2step", 100_000)
    s = w.status(now=1798560000)
    assert s["connected"] and s["daily"]["limit"] == 5000 and s["max"]["floor"] == 90_000
    fake.equity = 97_400  # 2,600 down today: 52% of the daily limit
    s = w.status(now=1798560100)
    assert s["daily"]["pct"] == 52.0 and len(sent) == 1 and "52%" in sent[0]
    w.status(now=1798560200)
    assert len(sent) == 1  # once per level per day
    fake.equity = 95_000
    s = w.status(now=1798560300)
    assert s["broken"] == "Daily loss limit reached" and any("100%" in m for m in sent)


def test_trailing_floor_follows_the_peak():
    st = {
        "rule": {"target_pct": 10, "daily_loss_pct": 4, "max_loss_pct": 6, "trailing": True, "min_days": 2},
        "start_balance": 10_000,
    }
    check(st, 10_500, 10_500, 1798560000)
    s = check(st, 10_400, 10_000, 1798560100)
    assert s["max"]["floor"] == 9_900 and s["max"]["room"] == 100
    assert due_warnings(st, s)  # 83% of the max loss used


def test_signed_out_terminal_reports_it(tmp_path):
    fake = FakeMT5()
    w = PropWatch(tmp_path, connect=lambda: fake)
    fake.account_info = lambda: None
    with pytest.raises(RuntimeError, match="Sign in"):
        w.setup("ftmo-2step", 100_000)
    del fake.account_info
    w.setup("ftmo-2step", 100_000)
    fake.account_info = lambda: None
    s = w.status()
    assert s["connected"] is False and "sign in" in s["error"]


class Broker(FakeMT5):
    """Enough of MetaTrader for the copier to open a trade."""

    ORDER_TYPE_BUY, ORDER_TYPE_SELL, TRADE_ACTION_DEAL, TRADE_RETCODE_DONE = 0, 1, 1, 10009
    ORDER_TIME_GTC, ORDER_FILLING_IOC, ORDER_FILLING_FOK, ORDER_FILLING_RETURN = 0, 1, 0, 2

    def __init__(self):
        super().__init__()
        self.sent = []

    def symbols_get(self):
        return [NS(name="XAUUSD")]

    def symbol_select(self, s, on):
        return True

    def symbol_info(self, s):
        return NS(volume_step=0.01, volume_max=100, volume_min=0.01, digits=2, filling_mode=1)

    def symbol_info_tick(self, s):
        return NS(bid=3000.0, ask=3000.2)

    def order_calc_profit(self, kind, sym, lots, price, stop):
        return -abs(price - stop) * 100 * lots  # 100 oz a lot

    def history_deals_get(self, a, b):
        return []

    def positions_get(self, **_):
        return self.pos

    def order_send(self, req):
        self.sent.append(req)
        return NS(retcode=10009, order=55, price=req["price"])


def linked(tmp_path, fake):
    live = LiveAccount(tmp_path / "live.json", mt5=NS(initialize=lambda: False), terminal=lambda a: fake,
                       secrets=tmp_path / "s.json")  # fmt: skip
    w = PropWatch(tmp_path, connect=lambda: fake, live=live)
    w.setup("ftmo-2step", 100_000)
    return live, w, live.prop_account()


def test_bot_copies_only_onto_a_demo_challenge(tmp_path):
    fake = Broker()
    live, w, a = linked(tmp_path, fake)
    assert a["copy"] is False and a["kind"] == "demo" and not live.allowed(a)  # off until switched on
    w.set_copy(True)
    assert live.allowed(a) and w.status()["copy"] is True
    fake.mode = 2  # the terminal got signed in to a real account: never copied onto
    live._refresh(a, fake)
    assert not live.allowed(a)
    with pytest.raises(RuntimeError, match="demo"):
        w.set_copy(True)


def test_challenge_rules_cap_and_stop_the_copies(tmp_path):
    fake = Broker()
    live, w, a = linked(tmp_path, fake)
    w.set_copy(True)
    t = {"id": "b1", "symbol": "XAUUSD", "dir": 1, "side": "BUY", "entry": 3000.0, "stop": 2990.0,
         "target": 3030.0, "score": 0.9, "time": 0}  # fmt: skip
    live._open(a, t, fake)
    risk = fake.sent[-1]["volume"] * 10 * 100
    assert risk <= 1000  # never more than 1% of the challenge balance per trade
    # 3,700 down today: 80% of the 5,000 daily limit is 4,000, so a stop can only take 300 more
    fake.equity = 96_300
    ok, cap, _ = w.guard(a, fake)
    assert ok and cap == pytest.approx(0.3)
    fake.equity = 95_900  # past 80% of the daily limit: no more copies today
    n = len(fake.sent)
    live._open(a, {**t, "id": "b2"}, fake)
    assert len(fake.sent) == n and "skipped" in live.state["log"][0]["msg"]


def test_unlink_removes_the_account(tmp_path):
    live, w, a = linked(tmp_path, Broker())
    w.unlink()
    assert live.prop_account() is None and w.status()["linked"] is False


def test_phases_pass_then_funded_and_a_failed_try(tmp_path):
    fake = Broker()
    sent = []
    w = PropWatch(tmp_path, notify=sent.append, connect=lambda: fake)
    w.setup("ftmo-2step", 100_000)
    day = 86_400
    fake.pos = ("x",)  # a trade open on day 1 and day 2 (minimum days counts them)
    w.status(now=1798560000)
    w.status(now=1798560000 + day)
    fake.pos, fake.balance, fake.equity = (), 110_500.0, 110_500.0
    s = w.status(now=1798560000 + 3 * day)
    assert s["phase"] == 1 and s["result"] is None  # 2 of 4 trading days: not passed yet
    for d in (4, 5):
        fake.pos = ("x",)
        w.status(now=1798560000 + d * day)
    fake.pos = ()
    s = w.status(now=1798560000 + 6 * day)
    assert s["result"] == "passed" and any("passed" in m for m in sent)
    w.next_phase()
    s = w.status(now=1798560000 + 7 * day)
    assert s["phase"] == 2 and s["target"] == 110_500 * 0.05 and s["start_balance"] == 110_500
    fake.equity = 99_000  # past the 10% max loss of the phase-2 start
    s = w.status(now=1798560000 + 7 * day + 60)
    assert s["result"] == "failed" and s["tries"][-1]["result"] == "failed"
    fake.balance = fake.equity = 100_000.0
    w.new_try()
    s = w.status(now=1798560000 + 8 * day)
    assert s["try"] == 2 and s["phase"] == 1 and s["result"] is None


def test_close_before_breach_is_off_unless_switched_on(tmp_path):
    fake = Broker()
    pos = NS(ticket=9, symbol="XAUUSD", type=0, volume=1.0, sl=0, price_current=3000.0)
    w = PropWatch(tmp_path, connect=lambda: fake)
    w.setup("ftmo-2step", 100_000)
    w.status(now=1798560000)
    fake.pos, fake.equity = (pos,), 95_200.0  # 96% of the daily limit used
    w.status(now=1798560100)
    assert fake.sent == []  # off by default: nothing closed
    w.settings(auto_close=True)
    fake.equity = 95_100.0  # 98%
    w.status(now=1798560200)
    assert fake.sent and fake.sent[-1]["position"] == 9


def test_bad_settings_are_refused(tmp_path):
    fake = Broker()
    w = PropWatch(tmp_path, connect=lambda: fake)
    with pytest.raises(ValueError):
        w.setup("no-such-firm", 10_000)
    with pytest.raises(ValueError):
        w.setup("ftmo-2step", 10_000, custom={"max_loss_pct": 0})
    with pytest.raises(ValueError):
        w.setup("ftmo-2step", 10_000, custom={"daily_loss_pct": "lots"})
    w.setup("ftmo-2step", 10_000)
    with pytest.raises(ValueError):
        w.settings(auto_close="false")
    with pytest.raises(ValueError):
        w.settings(safety_pct="x")
    w.settings(safety_pct=10)
    assert w.state["safety_pct"] == 30 and w.state["auto_close"] is False

