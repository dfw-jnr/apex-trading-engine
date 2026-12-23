"""Failing safely: broken state files, ntfy's daily limit, lost broker answers, unexpected API errors."""

import json
import urllib.error
from types import SimpleNamespace as NS

import pytest

from apex import ntfy
from apex.api import create_app
from apex.config import Settings
from apex.files import read_json


def test_a_broken_state_file_is_kept_aside_not_lost(tmp_path):
    f = tmp_path / "bot_account.json"
    assert read_json(f, {"fresh": 1}) == {"fresh": 1}  # no file yet: a fresh start
    f.write_text('{"balance": 12345, "open": [')  # half written / a sync conflict
    assert read_json(f, {"fresh": 1}) == {"fresh": 1}
    kept = list(tmp_path.glob("bot_account.json.bad-*"))
    assert len(kept) == 1 and kept[0].read_text().startswith('{"balance": 12345')
    f.write_text(json.dumps({"balance": 1}))
    assert read_json(f, {}) == {"balance": 1}


def test_a_locked_file_is_read_again(tmp_path, monkeypatch):
    f = tmp_path / "telegram.json"
    f.write_text('{"sent": {"x": 1}}')
    real, calls = type(f).read_text, []

    def flaky(self, *a, **k):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("OneDrive has it open")
        return real(self, *a, **k)

    monkeypatch.setattr(type(f), "read_text", flaky)
    assert read_json(f, None) == {"sent": {"x": 1}} and len(calls) == 3


def test_the_bot_keeps_its_file_when_it_cant_read_it(tmp_path):
    from apex.autobot import AutoBot

    f = tmp_path / "bot.json"
    f.write_text("{not json")
    bot = AutoBot.__new__(AutoBot)
    bot.path = f
    state = bot._load()
    assert state["balance"] > 0 and list(tmp_path.glob("bot.json.bad-*"))


def test_ntfy_pauses_after_the_daily_limit():
    ntfy.reset()
    sent = []

    def refuse(req):
        sent.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", None, None)

    assert ntfy.post("topic", "trade opened", send=refuse) is False
    assert ntfy.paused()
    assert ntfy.post("topic", "trade closed", send=refuse) is False and len(sent) == 1  # not even tried
    assert ntfy.post(None, "x") is False
    ntfy.reset()
    assert ntfy.post("topic", "ok", send=lambda req: None) is True


def test_ntfy_never_raises():
    ntfy.reset()

    def offline(req):
        raise OSError("no internet")

    assert ntfy.post("topic", "x", send=offline) is False and not ntfy.paused()


def test_unexpected_errors_come_back_as_json(tmp_path):
    app = create_app(Settings(data_dir=str(tmp_path)))

    @app.get("/api/boom")
    def boom():
        raise ZeroDivisionError("division by zero")

    c = app.test_client()
    r = c.get("/api/boom")
    assert r.status_code == 500 and "ZeroDivisionError" in r.json["error"]
    r = c.get("/api/nothing-here")
    assert r.status_code == 404 and r.is_json


class Broker:
    """MetaTrader that executes the order but loses the answer, like a dropped connection."""

    ORDER_TYPE_BUY, ORDER_TYPE_SELL, TRADE_ACTION_DEAL, ORDER_TIME_GTC, TRADE_RETCODE_DONE = 0, 1, 1, 0, 10009
    ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN = 0, 1, 2

    def __init__(self, lose_answer=True, tick=True):
        self.sent, self.open, self.lose, self.tick = [], [], lose_answer, tick

    def symbol_select(self, s, on):
        return True

    def symbols_get(self):
        return [NS(name="XAUUSD")]

    def symbol_info(self, s):
        return NS(volume_step=0.01, volume_min=0.01, volume_max=100, digits=2, filling_mode=2)

    def symbol_info_tick(self, s):
        return NS(bid=2000.0, ask=2000.2) if self.tick else None

    def order_calc_profit(self, kind, s, lots, a, b):
        return (b - a) * 100 * lots * (1 if kind == 0 else -1)

    def account_info(self):
        return NS(balance=1000.0, equity=1000.0)

    def history_deals_get(self, *a):
        return []

    def positions_get(self, symbol=None, ticket=None):
        return list(self.open)

    def order_send(self, r):
        from apex.live import MAGIC

        self.sent.append(r)
        self.open.append(
            NS(ticket=77, magic=MAGIC, comment=r["comment"], price_open=r["price"], symbol=r["symbol"])
        )
        return None if self.lose else NS(retcode=10009, order=77, price=r["price"])


def _trade():
    return {"id": "t1", "symbol": "XAUUSD", "side": "BUY", "dir": 1, "entry": 2000.0, "stop": 1990.0,
            "target": 2030.0, "score": 0.9}  # fmt: skip


def _account(tmp_path):
    from apex.live import LiveAccount

    acct = LiveAccount.__new__(LiveAccount)
    acct.path, acct.state = tmp_path / "live.json", {"accounts": {}, "log": []}
    acct.allowed = lambda a: True
    acct.risk_for = lambda a, t, m: (1.0, "test")
    acct._symbol = lambda s, m: s
    acct.today_loss_pct = lambda m=None: 0.0
    return acct, {"login": 1, "tickets": {}, "seen": {"balance": 1000.0}, "daily_loss_pct": 3}


def test_a_lost_broker_answer_never_sends_the_trade_twice(tmp_path):
    acct, a = _account(tmp_path)
    mt5 = Broker(lose_answer=True)
    acct._open(a, _trade(), mt5)  # the order went through but no answer came back
    assert a["tickets"]["t1"]["ticket"] == 77 and len(mt5.sent) == 1
    a["tickets"].clear()  # even if the link were lost, a retry adopts the open position
    acct._open(a, _trade(), mt5)
    assert len(mt5.sent) == 1 and a["tickets"]["t1"]["ticket"] == 77


def test_no_price_means_no_trade(tmp_path):
    acct, a = _account(tmp_path)
    mt5 = Broker(tick=False)
    with pytest.raises(RuntimeError, match="no price"):
        acct._open(a, _trade(), mt5)
    assert mt5.sent == [] and a["tickets"] == {}
