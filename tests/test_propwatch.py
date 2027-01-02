from collections import namedtuple
from types import SimpleNamespace as NS

import pytest

from apex.live import LiveAccount
from apex.mytrades import CHALLENGES
from apex.propwatch import PropWatch, check, day_key, due_warnings, programs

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

    TRADE_ACTION_REMOVE = 8

    def __init__(self):
        super().__init__()
        self.sent, self.deals, self.orders = [], [], ()

    def orders_get(self):
        return self.orders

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
        return self.deals

    def positions_get(self, **_):
        return self.pos

    def order_send(self, req):
        self.sent.append(req)
        if req.get("position"):  # the trade is closed
            self.pos = tuple(x for x in self.pos if getattr(x, "ticket", None) != req["position"])
        if req.get("action") == self.TRADE_ACTION_REMOVE:
            self.orders = tuple(o for o in self.orders if o.ticket != req["order"])
        return NS(retcode=10009, order=55, price=req.get("price"))


def linked(tmp_path, fake, notify=None):
    live = LiveAccount(tmp_path / "live.json", mt5=NS(initialize=lambda: False), terminal=lambda a: fake,
                       secrets=tmp_path / "s.json")  # fmt: skip
    w = PropWatch(tmp_path, connect=lambda: fake, live=live, notify=notify)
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


T0, DAY = 1798560000, 86_400  # Tue 29 Dec 2026, 16:00 GMT


def opened(t):  # a position opened at time t (FTMO counts the day)
    return NS(time=t, type=0, entry=0, profit=0.0)


def test_phases_pass_then_phase_two_at_the_challenge_size(tmp_path):
    fake = Broker()
    sent = []
    w = PropWatch(tmp_path, notify=sent.append, connect=lambda: fake)
    w.setup("ftmo-2step", 100_000)
    w.state["started"] = T0 - 60
    fake.deals = [opened(T0), opened(T0 + DAY)]
    fake.balance = fake.equity = 110_500.0
    s = w.status(now=T0 + 3 * DAY)
    assert s["days"] == 2 and s["result"] is None  # target met but 2 of 4 days: not passed yet
    fake.deals += [opened(T0 + 2 * DAY), opened(T0 + 3 * DAY)]
    s = w.status(now=T0 + 4 * DAY)
    assert s["result"] == "passed" and any("passed" in m for m in sent)
    w.next_phase()
    fake.deals = []
    s = w.status(now=T0 + 5 * DAY)
    # phase 2 keeps the 100,000 size: target 5,000, floor 10,000 under the demo's balance at its start
    assert s["phase"] == 2 and s["target"] == 5_000 and s["start_balance"] == 100_000 and s["profit"] == 0
    assert s["max"]["floor"] == 100_500 and s["daily"]["limit"] == 5_000
    fake.equity = 100_400  # past the max loss of phase 2
    s = w.status(now=T0 + 5 * DAY + 60)
    assert s["result"] == "failed" and s["tries"][-1]["result"] == "failed"
    fake.balance = fake.equity = 100_000.0
    w.new_try()
    s = w.status(now=T0 + 6 * DAY)
    assert s["try"] == 2 and s["phase"] == 1 and s["result"] is None and s["target"] == 10_000


def test_a_breach_closes_everything_and_locks_the_try(tmp_path):
    fake = Broker()
    sent = []
    w = PropWatch(tmp_path, notify=sent.append, connect=lambda: fake)
    w.setup("ftmo-2step", 100_000)
    assert w.state["enforce"] is True  # on by default for the demo
    mine = NS(ticket=9, symbol="XAUUSD", type=0, volume=1.0, sl=0, price_current=3000.0)
    bots = NS(ticket=10, symbol="XAUUSD", type=1, volume=0.5, sl=0, price_current=3000.0)
    fake.pos, fake.orders = (mine, bots), (NS(ticket=77),)
    w.tick(now=T0)
    fake.equity = 96_000.0
    w.tick(now=T0 + 1)
    assert fake.sent == []  # 80% used: nothing closed yet
    fake.equity = 94_990.0  # the daily limit is broken, on equity
    w.tick(now=T0 + 2)
    assert {r.get("position") for r in fake.sent} >= {9, 10} and fake.pos == () and fake.orders == ()
    assert all(r["type_filling"] in (0, 1, 2) for r in fake.sent if r.get("position"))
    assert w.state["result"] == "failed" and any("Closed 2 trade" in m for m in sent)
    fake.sent.clear()
    fake.balance = fake.equity = 95_000.0
    fake.pos = (
        NS(ticket=11, symbol="XAUUSD", type=0, volume=0.1, sl=0, price_current=3000.0),
    )  # opened after
    w.tick(now=T0 + 5)
    assert fake.sent and fake.sent[-1]["position"] == 11 and fake.pos == ()  # closed at once while locked
    fake.balance = fake.equity = 100_000.0
    w.new_try()
    fake.sent.clear()
    fake.pos = (NS(ticket=12, symbol="XAUUSD", type=0, volume=0.1, sl=0, price_current=3000.0),)
    w.tick(now=T0 + 10)
    assert fake.sent == [] and w.state["result"] is None  # a new try trades again


def test_never_closes_on_another_account(tmp_path):
    fake = Broker()
    sent = []
    w = PropWatch(tmp_path, notify=sent.append, connect=lambda: fake)
    w.setup("ftmo-2step", 100_000)
    fake.pos = (NS(ticket=9, symbol="XAUUSD", type=0, volume=1.0, sl=0, price_current=3000.0),)
    fake.mode = 2  # signed in to a real account
    fake.equity = 90_000.0
    w.tick(now=T0)
    assert fake.sent == [] and any("closed nothing" in m for m in sent)
    fake.mode = None  # no trade mode at all: not a demo either
    w.tick(now=T0 + 1)
    assert fake.sent == []


def test_switching_enforcing_off_only_watches(tmp_path):
    fake = Broker()
    w = PropWatch(tmp_path, connect=lambda: fake)
    w.setup("ftmo-2step", 100_000)
    w.settings(enforce=False)
    fake.pos, fake.equity = (
        (NS(ticket=9, symbol="XAUUSD", type=0, volume=1.0, sl=0, price_current=3000.0),),
        90_000.0,
    )
    w.status(now=T0)
    assert fake.sent == [] and w.state["result"] == "failed"


def test_consistency_and_day_counting_rules():
    from apex.propwatch import best_day_share, trading_days

    deals = [
        NS(time=T0, type=0, entry=0, profit=0.0),
        NS(time=T0 + 600, type=1, entry=1, profit=25.0),
        NS(time=T0 + DAY, type=0, entry=0, profit=0.0),
        NS(time=T0 + DAY + 60, type=2, entry=0, profit=0.0),
    ]
    assert len(trading_days(deals, T0 - 1, "Europe/Prague", "open")) == 2  # FTMO: days a position opened
    assert len(trading_days(deals, T0 - 1, "Europe/Prague", "pnl")) == 1  # FundedNext: a trade with P&L
    assert best_day_share({"a": 600.0, "b": 400.0}, 1000.0) == 60.0 and best_day_share({}, 0) is None


def test_best_day_rule_holds_back_the_pass(tmp_path):
    fake = Broker()
    w = PropWatch(tmp_path, connect=lambda: fake)
    fake.balance = fake.equity = 10_000.0
    w.setup("ftmo-1step", 10_000)
    w.state["results"] = {"2026-12-01": 900.0, "2026-12-02": 150.0}
    fake.balance = fake.equity = 11_050.0
    w._progress(check(w.state, 11_050.0, 11_050.0, T0), {}, (), T0, fake)
    assert w.state["result"] is None  # 900 of 1,050 is 86%: over FTMO 1-step's 50%


def test_weekend_and_news_windows():
    import pandas as pd

    from apex.propwatch import news_window, weekend_close_due

    friday_late = 1796419800  # Fri 4 Dec 2026 21:30 GMT
    assert weekend_close_due(friday_late) and not weekend_close_due(friday_late - 6 * 3600)
    ev = [{"impact": "High", "title": "NFP", "time": pd.Timestamp(T0, unit="s", tz="UTC")}]
    assert news_window(ev, T0 + 90) and not news_window(ev, T0 + 200)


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
        w.settings(enforce="false")
    with pytest.raises(ValueError):
        w.settings(safety_pct="x")
    w.settings(safety_pct=10)
    assert w.state["safety_pct"] == 30 and w.state["enforce"] is True


def test_each_firm_resets_its_day_in_its_own_time_zone(tmp_path):
    fake = Broker()
    w = PropWatch(tmp_path, connect=lambda: fake)
    w.setup("fundednext-stellar-2", 100_000)
    assert w.state["tz"] == "Europe/Athens"  # FundedNext: server time GMT+2, GMT+3 in summer
    # 22:30 GMT in winter: already the next day in Athens (00:30), still the same day in Prague (23:30)
    assert day_key(1798583400, "Europe/Athens") != day_key(1798583400, "Europe/Prague")
    s = w.status(now=T0)
    assert s["tz"] == "Europe/Athens" and s["room"] == min(s["daily"]["room"], s["max"]["room"])


def test_an_open_loss_carries_into_the_new_day(tmp_path):
    fake = Broker()
    w = PropWatch(tmp_path, connect=lambda: fake)
    w.setup("ftmo-2step", 100_000)
    fake.equity = 97_000.0  # a trade 3,000 down, held over midnight
    w.tick(now=T0)
    s = w.status(now=T0 + DAY)
    assert s["daily"]["used"] == 3_000  # the new day counts from the balance, so the open loss still counts


def test_live_view_with_the_bot_account_linked(tmp_path):
    fake = Broker()
    fake.pos = (NS(ticket=9, symbol="XAUUSD", type=0, volume=0.3, price_open=3000.0, price_current=2990.0,
                   sl=2980.0, tp=3050.0, profit=-300.0, swap=0.0),)  # fmt: skip
    live, w, a = linked(tmp_path, fake)
    fake.equity = 99_700.0
    v = w.live_view(now=T0)
    assert v["connected"] and v["open_pnl"] == -300 and v["positions"][0]["side"] == "BUY"
    assert v["daily"]["used"] == 300 and v["room"] == 4_700


def test_target_met_early_then_lost_is_not_a_pass(tmp_path):
    fake = Broker()
    w = PropWatch(tmp_path, connect=lambda: fake)
    w.setup("ftmo-2step", 10_000)
    fake.balance = fake.equity = 10_000.0
    w.setup("ftmo-2step", 10_000)
    w.state["started"] = T0 - 60
    fake.deals = [opened(T0)]
    fake.balance = fake.equity = 11_147.0  # 1 of 4 days, target already met
    s = w.status(now=T0 + 60)
    assert (
        s["result"] is None and s["daily"]["limit"] == 500 and s["max"]["floor"] == 9_000
    )  # limits still apply
    fake.deals += [opened(T0 + DAY), opened(T0 + 2 * DAY), opened(T0 + 3 * DAY)]
    fake.balance = fake.equity = 10_900.0  # below the 1,000 target by day 4
    s = w.status(now=T0 + 3 * DAY + 60)
    assert s["days"] == 4 and s["result"] is None
    fake.balance = fake.equity = 11_050.0
    assert w.status(now=T0 + 3 * DAY + 120)["result"] == "passed"


def test_market_closed_and_terminal_gone_during_a_breach(tmp_path):
    fake = Broker()
    sent = []
    w = PropWatch(tmp_path, notify=sent.append, connect=lambda: fake)
    w.setup("ftmo-2step", 100_000)
    fake.pos = (NS(ticket=7, symbol="XAUUSD", type=0, volume=1.0, price_open=3000.0, price_current=2900.0,
                   sl=0.0, tp=0.0, profit=-6_000.0, swap=0.0),)  # fmt: skip
    fake.order_send = lambda req: NS(retcode=10018, comment="Market closed")  # every close refused
    fake.equity = 94_000.0
    w.tick(now=T0)
    assert w.state["result"] == "failed"
    assert w.state["enforced"][-1]["failed"] and any("Could not close" in m for m in sent)  # told, not hidden
    fake.account_info = lambda: None  # MetaTrader closed or signed out
    w.tick(now=T0 + 2)  # no crash; nothing more is done
    assert w.status(now=T0 + 4)["connected"] is False


def test_algo_trading_off_warns_once_and_sends_nothing(tmp_path):
    from apex.propwatch import ALGO_OFF

    fake = Broker()
    fake.algo = False
    fake.terminal_info = lambda: NS(trade_allowed=fake.algo, connected=True)
    sent = []
    live, w, a = linked(tmp_path, fake, sent.append)
    assert sum(ALGO_OFF in m for m in sent) == 1  # seen when linking: the phone is told once
    assert w.status(now=T0)["algo"] == ALGO_OFF and sum(ALGO_OFF in m for m in sent) == 1
    with pytest.raises(RuntimeError, match="Algo Trading"):
        w.set_copy(True)  # no copying while MetaTrader refuses every order
    fake.pos = (NS(ticket=7, symbol="XAUUSD", type=0, volume=1.0, price_open=3000.0, price_current=2900.0,
                   sl=0.0, tp=0.0, profit=-6_000.0, swap=0.0),)  # fmt: skip
    fake.equity = 94_000.0  # the daily limit is broken
    for k in range(10):
        w.tick(now=T0 + 2 + 2 * k)
    assert w.state["result"] == "failed" and fake.sent == []  # nothing sent to a MetaTrader that refuses all
    assert len(w.state["enforced"]) == 1 and ALGO_OFF in w.state["enforced"][0]["failed"][0]
    st = w.status(now=T0 + 30)
    assert st["positions"][0]["close_error"] == ALGO_OFF and sum(ALGO_OFF in m for m in sent) == 1
    fake.algo = True  # the owner turns it on: closed at the next look
    assert w.status(now=T0 + 31)["algo"] is None
    w.tick(now=T0 + 32)
    assert fake.sent and fake.sent[-1]["position"] == 7 and fake.pos == ()
    w.set_copy(True)  # and copying may be switched on again


def test_failing_closes_back_off_and_say_why_once(tmp_path):
    fake = Broker()
    fake.order_send = lambda req: fake.sent.append(req)  # MetaTrader gives nothing back
    fake.last_error = lambda: (-2, "Invalid arguments")
    sent = []
    w = PropWatch(tmp_path, notify=sent.append, connect=lambda: fake)
    w.setup("ftmo-2step", 100_000)
    fake.pos = (NS(ticket=7, symbol="XAUUSD", type=0, volume=1.0, price_open=3000.0, price_current=2900.0,
                   sl=0.0, tp=0.0, profit=-6_000.0, swap=0.0),)  # fmt: skip
    fake.equity = 94_000.0
    w.tick(now=T0)
    tries = len(fake.sent)
    assert tries and "Invalid arguments (-2)" in w.state["enforced"][-1]["failed"][0]
    for k in range(1, 5):
        w.tick(now=T0 + 2 * k)  # inside the 10 seconds: MetaTrader isn't asked again
    assert len(fake.sent) == tries
    w.tick(now=T0 + 11)  # asked again, the same answer: not said again
    assert len(fake.sent) == 2 * tries and len(w.state["enforced"]) == 1
    assert sum("Could not close" in m for m in sent) == 1
    assert w.status(now=T0 + 12)["positions"][0]["close_error"].startswith(
        "MetaTrader said Invalid arguments"
    )


def test_changing_the_firm_keeps_the_demo_and_its_settings(tmp_path):
    fake = FakeMT5()
    w = PropWatch(tmp_path, connect=lambda: fake)
    w.setup("ftmo-2step", 100_000)
    w.settings(safety_pct=60, enforce=False)
    w.change_firm("fundednext-stellar-2")  # nothing traded yet: still try 1
    s = w.status()
    assert s["preset"] == "fundednext-stellar-2" and s["phases"] == [8.0, 5.0] and s["min_days"] == 5
    assert s["tz"] == "Europe/Athens" and s["try"] == 1 and s["tries"] == []
    assert s["safety_pct"] == 60 and s["enforce"] is False and s["start_balance"] == 100_000
    fake.balance = fake.equity = 99_000
    w.change_firm("ftmo-1step")  # a traded try is listed as stopped, and the loss doesn't follow
    s = w.status()
    assert s["try"] == 2 and s["tries"][0]["result"] == "stopped" and s["tries"][0]["profit"] == -1000
    assert s["profit"] == 0 and s["daily"]["limit"] == 3000


def test_the_firm_cannot_change_with_a_trade_open_or_to_an_unknown_one(tmp_path):
    fake = FakeMT5()
    w = PropWatch(tmp_path, connect=lambda: fake)
    w.setup("ftmo-2step", 100_000)
    fake.pos = (NS(symbol="XAUUSD"),)
    with pytest.raises(RuntimeError, match="open trades"):
        w.change_firm("ftmo-1step")
    with pytest.raises(ValueError):
        w.change_firm("nope")
    assert w.state["preset"] == "ftmo-2step"


def test_changing_firm_after_a_failed_try_is_a_fresh_try(tmp_path):
    fake = Broker()
    w = PropWatch(tmp_path, connect=lambda: fake)
    w.setup("ftmo-2step", 100_000)
    fake.equity = 94_000.0
    w.tick(now=T0)
    assert w.state["result"] == "failed"
    fake.balance = fake.equity = 94_000.0
    w.change_firm("ftmo-1step")  # not an unlock: a new try counted from the balance now, still enforced
    assert w.state["result"] is None and w.state["try"] == 2 and w.state["base"] == 94_000.0
    assert w.state["enforce"] is True
    assert [t["result"] for t in w.state["tries"]] == ["failed"]


def test_every_preset_has_its_phases():
    from apex.mytrades import CHALLENGES
    from apex.propwatch import PHASES

    assert set(CHALLENGES) == set(PHASES)
    assert all(CHALLENGES[k]["target_pct"] == PHASES[k][0] for k in PHASES)


def test_fundingpips_counts_the_day_from_the_higher_of_balance_and_equity(tmp_path):
    fake = FakeMT5()
    w = PropWatch(tmp_path, connect=lambda: fake)
    w.setup("fundingpips-2step", 100_000)
    s = w.status(now=1798560000)
    assert s["phases"] == [8.0, 5.0] and s["min_days"] == 3 and s["daily"]["limit"] == 5000
    assert s["max"]["floor"] == 90_000 and s["tz"] == "Europe/Athens"
    fake.equity = 102_000  # 2,000 of open profit as the next day starts: the day's loss counts from there
    s = w.status(now=1798560000 + 86_400)
    assert s["daily"]["limit"] == 5100 and s["daily"]["used"] == 0
    fake.equity = 96_950
    s = w.status(now=1798560000 + 86_500)
    assert s["daily"]["used"] == 5050 and s["broken"] is None
    assert s["results"][-1][1] == 0  # a day's result is still the balance's move
    fake.equity = 96_900
    assert w.status(now=1798560000 + 86_600)["broken"] == "Daily loss limit reached"


def test_fundingpips_limit_is_sized_to_the_challenge_on_a_bigger_demo(tmp_path):
    fake = FakeMT5()
    w = PropWatch(tmp_path, connect=lambda: fake)
    w.setup("fundingpips-pro", 10_000)  # the demo holds 100,000
    s = w.status(now=1798560000)
    assert s["daily"]["limit"] == 300 and s["max"]["limit"] == 600


def test_every_program_has_a_card_with_its_rules():
    cards = {p["key"]: p for p in programs()}
    assert set(cards) == set(CHALLENGES) - {"ftmo-2step-p2"}  # phase 2 is shown inside its program
    assert {p["firm"] for p in cards.values()} == {"FTMO", "FundedNext", "FundingPips", "Other firms"}
    for key, p in cards.items():
        assert p["phases"][0] == CHALLENGES[key]["target_pct"] and p["fit"] and "phase" not in p["program"]
    assert cards["fundingpips-pro"]["program"] == "2 Step Pro" and cards["fundingpips-pro"]["phases"] == [
        6.0,
        6.0,
    ]
