"""Copied trades are never lost track of: refused closes, no answers, and orders racing each other (2027-01-02)."""

import threading
import time
from types import SimpleNamespace as NS

import pandas as pd
import pytest
from test_guest_broker import FakeMT5, allow, no_dpapi, setup, trade  # noqa: F401

from apex.autobot import AutoBot, BotBook
from apex.config import RiskSettings
from apex.guest_broker import GuestError
from apex.live import LiveAccount
from apex.mt5remote import RemoteMT5
from apex.signals import SignalEngine


class Broker(FakeMT5):
    TRADE_RETCODE_DONE, POSITION_TYPE_BUY = 10009, 0
    refuse = blind = silent = False

    def initialize(self, **_):
        return True

    def history_deals_get(self, *_):
        return []

    def positions_get(self, ticket=None, symbol=None):
        return None if self.blind else super().positions_get(ticket, symbol)

    def order_send(self, req):
        if self.refuse:
            return NS(retcode=10018, comment="Market closed", order=0, price=0)
        r = super().order_send(req)
        if self.silent:
            raise RuntimeError("MetaTrader did not answer order_send")
        return r


@pytest.fixture
def copying(tmp_path):
    m = Broker(5)
    live = LiveAccount(tmp_path / "live.json", mt5=NS(initialize=lambda: False), terminal=lambda a: m,
                       secrets=tmp_path / "s.json")  # fmt: skip
    a = {"broker": "B", "server": "S", "login": "5", "copy": True, "kind": "demo", "risk_pct": 1.0, "tickets": {},
         "top_only": False, "smart": False}  # fmt: skip
    live.state["accounts"]["5"] = a
    live.terms["5"] = m
    return live, m, live.state["accounts"]["5"]


def test_a_refused_close_is_tried_again_until_it_is_closed(copying):
    live, m, a = copying
    live.on_bot("open", trade())
    assert len(m.positions) == 1
    m.refuse = True
    live.on_bot("close", trade())
    assert a["tickets"] and len(m.positions) == 1
    now = time.time()
    live.retry(now + 31)
    live.retry(now + 32)  # waits longer after each refusal
    assert a["closing"]["t1"]["tries"] == 2
    m.refuse = False
    live.retry(now + 3600)
    assert not m.positions and not a["tickets"] and not a["closing"]


def test_open_trades_that_cant_be_read_arent_forgotten(copying):
    live, m, a = copying
    live.on_bot("open", trade())
    m.blind = True
    live.status()
    live.on_bot("close", trade())
    assert "t1" in a["tickets"]
    m.blind = False
    live.retry(time.time() + 60)
    assert not m.positions and not a["tickets"]


def test_an_open_without_an_answer_is_found_and_closed_with_the_bot(copying):
    live, m, a = copying
    m.silent = True
    live.on_bot("open", trade())
    assert not a["tickets"] and len(m.positions) == 1  # it did go through
    live.on_bot("close", trade())
    m.silent = False
    live.retry()
    assert not m.positions and not a["tickets"] and not a["unsure"]
    sent = len(m.calls)
    live.retry(time.time() + 9999)
    assert len(m.calls) == sent


def test_a_rejected_open_is_never_sent_again(copying):
    live, m, a = copying
    m.refuse = True
    live.on_bot("open", trade())
    m.refuse = False
    live.retry()
    live.retry(time.time() + 1000)
    assert not m.positions and not a["unsure"]


def test_a_close_waits_for_its_open(copying):
    live, m, a = copying
    real, started = m.order_send, threading.Event()

    def slow(req):
        started.set()
        time.sleep(0.3)
        return real(req)

    m.order_send = slow
    opening = threading.Thread(target=live.on_bot, args=("open", trade()))
    opening.start()
    started.wait(5)
    live.on_bot("close", trade())
    opening.join()
    assert not m.positions and not a["tickets"]
    live.on_bot("open", trade())  # and an open that arrives after the close doesn't enter
    assert not m.positions


def test_a_late_answer_is_never_read_as_the_next_one():
    m = object.__new__(RemoteMT5)
    ended = []
    m._lock, m._lost = threading.Lock(), False
    m._conn = NS(send=lambda x: None, poll=lambda s: False, recv=lambda: ("ok", "late", None))
    m._proc = NS(is_alive=lambda: True, terminate=lambda: ended.append(1))
    with pytest.raises(RuntimeError, match="did not answer"):
        m._call("order_send", {})
    assert not m.alive and ended
    with pytest.raises(RuntimeError, match="stopped"):
        m._call("positions_get")


def test_a_guests_close_is_retried_and_the_kill_switch_still_lets_it_close(setup):  # noqa: F811
    g, terms = setup
    allow(g)
    g.link("aaa", "a@x.com", "Broker-Demo", "111", "pw")
    g.set_bot("aaa", on=True, accept=True)
    g._bot_one("aaa", "open", trade())
    m = terms[111]
    real = m.order_send
    m.order_send = lambda req: NS(retcode=10018, comment="Market closed")
    g.set_owner(stopped=True)
    g._bot_one("aaa", "open", trade(id="t9"))
    g.on_bot("close", trade())
    for _ in range(100):
        if g._load("aaa").get("closing"):
            break
        time.sleep(0.02)
    assert g._load("aaa")["tickets"] and len(m.positions) == 1
    m.order_send = real
    g.retry()
    d = g._load("aaa")
    assert not m.positions and not d["tickets"] and not d["closing"]


def test_switching_a_guests_bot_off_during_an_order_sticks(setup):  # noqa: F811
    g, terms = setup
    allow(g)
    g.link("aaa", "a@x.com", "Broker-Demo", "111", "pw")
    g.set_bot("aaa", on=True, accept=True)
    real, started = terms[111].order_send, threading.Event()

    def slow(req):
        started.set()
        time.sleep(0.3)
        return real(req)

    terms[111].order_send = slow
    th = threading.Thread(target=g._bot_one, args=("aaa", "open", trade()))
    th.start()
    started.wait(5)
    g.set_bot("aaa", on=False)
    th.join()
    d = g._load("aaa")
    assert d["bot"]["on"] is False and "t1" in d["tickets"]


def test_a_guests_order_needs_real_numbers_and_a_market_that_trades(setup):  # noqa: F811
    g, terms = setup
    allow(g)
    g.link("aaa", "a@x.com", "Broker-Demo", "111", "pw")
    for bad in ({"volume": "nan"}, {"volume": "inf"}, {"sl": "nan"}, {"tp": "nan"}):
        with pytest.raises(GuestError, match="numbers"):
            g.order(
                "aaa",
                **{"symbol": "XAUUSD", "side": "BUY", "volume": 0.1, "sl": 3400, "confirm": True, **bad},
            )
    with pytest.raises(GuestError, match="watching"):
        g.order("aaa", "DXY", "BUY", 0.1, 90, confirm=True)
    assert not terms[111].positions


def test_the_losing_streak_pause_is_16_candles_and_survives_a_restart(tmp_path):
    def fetch(_):
        idx = pd.date_range("2026-12-01", periods=50, freq="15min", tz="UTC")
        return pd.DataFrame({k: 1.0 for k in ("open", "high", "low", "close", "volume")}, index=idx), {}

    def make(path, _):
        b = AutoBot(fetch, SignalEngine(), RiskSettings(), path)
        b.state["symbols"] = []
        return b

    bars = RiskSettings().cooldown_bars
    bot = make(tmp_path / "b.json", None)
    start = pd.Timestamp("2026-12-16 12:00", tz="UTC")
    bot.step(start)
    for _ in range(RiskSettings().max_consecutive_losses):
        bot.guard.on_trade_closed(-1)
    for minute in range(1, 31):
        bot.step(start + pd.Timedelta(minutes=minute))
    assert bot.guard.cooldown_left == bars - 2  # two candles, not thirty looks
    book = BotBook(tmp_path / "bots", tmp_path / "b.json", "me", make)
    assert book.owner.guard.cooldown_left == bars - 2
    book.owner.guard.cooldown_left = 0
    book.reload()
    assert book.owner.guard.cooldown_left == bars - 2
