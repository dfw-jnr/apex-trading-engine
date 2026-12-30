"""Guests' own MetaTrader accounts: their own terminal only, the owner's switches, checks before every order."""

import time
from types import SimpleNamespace as NS

import pytest

from apex.api import create_app
from apex.config import Settings
from apex.guest_broker import MAGIC, GuestBrokers, GuestError


class FakeMT5:
    """One guest's own terminal: its own account and positions."""

    ORDER_TYPE_BUY, ORDER_TYPE_SELL, TRADE_ACTION_DEAL, TRADE_ACTION_SLTP = 0, 1, 1, 6
    ORDER_TIME_GTC, ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN = 0, 0, 1, 2

    def __init__(self, login, trade_mode=0, balance=10_000.0, equity=None):
        self.login, self.trade_mode, self.balance = login, trade_mode, balance
        self.equity = balance if equity is None else equity
        self.positions, self.calls, self.closed, self.next = [], [], False, 1000

    alive = True

    def account_info(self):
        return NS(
            login=self.login,
            trade_mode=self.trade_mode,
            company="Broker Ltd",
            balance=self.balance,
            equity=self.equity,
            currency="USD",
        )

    def symbols_get(self):
        return [NS(name="XAUUSDm"), NS(name="EURUSDm")]

    def symbol_select(self, sym, on):
        return True

    def symbol_info(self, sym):
        return NS(volume_step=0.01, volume_min=0.01, volume_max=50.0, digits=2, filling_mode=2)

    def symbol_info_tick(self, sym):
        return NS(bid=3500.0, ask=3500.5)

    def order_calc_profit(self, kind, sym, vol, a, b):
        return -abs(a - b) * 100 * vol  # $100 a point for 1 lot

    def order_check(self, req):
        self.calls.append(("check", req))
        return NS(retcode=0, comment="Done")

    def order_send(self, req):
        self.calls.append(("send", req))
        if req.get("position"):
            self.positions = [p for p in self.positions if p.ticket != req["position"]]
            return NS(retcode=10009, order=req["position"], price=req.get("price", 0))
        if req["action"] == self.TRADE_ACTION_SLTP:
            return NS(retcode=10009, order=req["position"], price=0)
        self.next += 1
        self.positions.append(
            NS(
                ticket=self.next,
                symbol=req["symbol"],
                type=req["type"],
                volume=req["volume"],
                price_open=req["price"],
                price_current=req["price"],
                sl=req["sl"],
                tp=req["tp"],
                profit=0.0,
                magic=req["magic"],
                comment=req["comment"],
            )
        )
        return NS(retcode=10009, order=self.next, price=req["price"])

    def positions_get(self, ticket=None, symbol=None):
        return [
            p
            for p in self.positions
            if (ticket is None or p.ticket == ticket) and (symbol is None or p.symbol == symbol)
        ]

    def last_error(self):
        return (1, "ok")

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def no_dpapi(monkeypatch):
    # Windows' DPAPI isn't on the Linux CI: a stand-in that still never stores the plain password.
    import apex.live

    monkeypatch.setattr(apex.live, "seal", lambda pw: "sealed:" + pw[::-1])
    monkeypatch.setattr(apex.live, "unseal", lambda s: s.removeprefix("sealed:")[::-1])


@pytest.fixture
def setup(tmp_path):
    terms = {}

    def terminal(acct):
        assert acct["password"] == "pw"  # the guest's own password, from their own form
        m = terms.setdefault(
            acct["login"], FakeMT5(acct["login"], trade_mode=2 if acct["login"] >= 900 else 0)
        )
        return m

    g = GuestBrokers(
        tmp_path, secrets=tmp_path / "secrets.json", terminals=tmp_path / "terms", terminal=terminal
    )
    return g, terms


def allow(g, real=False):
    g.set_owner(allow_link=True, allow_real=real)


def test_linking_is_off_until_the_owner_allows_it(setup):
    g, _ = setup
    with pytest.raises(GuestError, match="switched off"):
        g.link("aaa", "a@x.com", "Broker-Demo", "111", "pw")
    allow(g)
    s = g.link("aaa", "a@x.com", "Broker-Demo", "111", "pw")
    assert s["linked"] and s["kind"] == "demo"


def test_the_password_is_sealed_off_the_data_folder_and_deleted_on_unlink(setup, tmp_path):
    g, _ = setup
    allow(g)
    g.link("aaa", "a@x.com", "Broker-Demo", "111", "pw")
    assert "pw" not in (tmp_path / "guest_brokers" / "aaa.json").read_text()
    assert (
        "aaa" in (tmp_path / "secrets.json").read_text()
        and '"pw"' not in (tmp_path / "secrets.json").read_text()
    )
    g.unlink("aaa")
    assert "aaa" not in (tmp_path / "secrets.json").read_text()
    assert not g.status("aaa")["linked"]


def test_real_money_needs_the_owner_switch_and_the_guests_own_tick(setup):
    g, terms = setup
    allow(g)
    with pytest.raises(GuestError, match="demo"):
        g.link("bbb", "b@x.com", "Broker-Real", "901", "pw")
    allow(g, real=True)
    with pytest.raises(GuestError, match="own risk"):
        g.link("bbb", "b@x.com", "Broker-Real", "901", "pw")
    assert g.link("bbb", "b@x.com", "Broker-Real", "901", "pw", real_ack=True)["kind"] == "real"
    g.set_owner(allow_real=False)  # the owner can take real money away at any time
    with pytest.raises(GuestError, match="Real-money"):
        g.order("bbb", "XAUUSD", "BUY", 0.1, 3490, None, confirm=True)


def test_every_order_needs_a_confirm_a_stop_and_is_checked_before_it_is_sent(setup):
    g, terms = setup
    allow(g)
    g.link("aaa", "a@x.com", "Broker-Demo", "111", "pw")
    with pytest.raises(GuestError, match="Confirm"):
        g.order("aaa", "XAUUSD", "BUY", 0.1, 3490)
    with pytest.raises(GuestError, match="stop loss"):
        g.order("aaa", "XAUUSD", "BUY", 0.1, 0, confirm=True)
    with pytest.raises(GuestError, match="below the price"):
        g.order("aaa", "XAUUSD", "BUY", 0.1, 3510, confirm=True)
    s = g.order("aaa", "XAUUSD", "BUY", 0.1, 3490, 3520, confirm=True)
    assert [c[0] for c in terms[111].calls] == ["check", "send"]
    assert terms[111].calls[1][1]["symbol"] == "XAUUSDm" and s["positions"][0]["sl"] == 3490


def test_a_guest_can_only_touch_their_own_account(setup):
    g, terms = setup
    allow(g)
    g.link("aaa", "a@x.com", "Broker-Demo", "111", "pw")
    g.link("ccc", "c@x.com", "Broker-Demo", "222", "pw")
    g.order("ccc", "XAUUSD", "SELL", 0.1, 3510, confirm=True)
    theirs = terms[222].positions[0].ticket
    with pytest.raises(GuestError, match="isn't open on your account"):
        g.close("aaa", theirs)
    assert terms[222].positions and not any(c[0] == "send" for c in terms[111].calls)
    g.close("ccc", theirs)
    assert not terms[222].positions


def test_the_kill_switch_stops_orders_and_every_guests_bot(setup):
    g, terms = setup
    allow(g)
    g.link("aaa", "a@x.com", "Broker-Demo", "111", "pw")
    g.set_bot("aaa", on=True, risk_pct=0.5, accept=True)
    g.set_owner(stopped=True)
    assert not g.status("aaa")["bot"]["on"]
    with pytest.raises(GuestError, match="stopped"):
        g.order("aaa", "XAUUSD", "BUY", 0.1, 3490, confirm=True)
    with pytest.raises(GuestError, match="stopped"):
        g.set_bot("aaa", on=True, accept=True)


def trade(**kw):
    return {
        "id": "t1",
        "symbol": "XAUUSD",
        "side": "BUY",
        "dir": 1,
        "entry": 3500.0,
        "stop": 3490.0,
        "target": 3520.0,
        "score": 0.7,
        "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        **kw,
    }


def test_the_bot_trades_a_guest_only_when_they_switched_it_on_and_caps_the_risk(setup):
    g, terms = setup
    allow(g)
    g.link("aaa", "a@x.com", "Broker-Demo", "111", "pw")
    g._bot_one("aaa", "open", trade())
    assert not terms[111].positions  # off by default
    with pytest.raises(GuestError, match="own risk"):
        g.set_bot("aaa", on=True)
    g.set_bot("aaa", on=True, risk_pct=5, accept=True)  # asked for 5%: capped at 1%
    assert g.status("aaa")["bot"]["risk_pct"] == 1.0
    g._bot_one("aaa", "open", trade())
    p = terms[111].positions[0]
    assert p.magic == MAGIC and p.volume == pytest.approx(
        0.1
    )  # $10,000 x 1% / ($100 x 10.5 points) = 0.095 -> 0.09
    g._bot_one("aaa", "open", trade())  # the same trade again: never twice
    assert len(terms[111].positions) == 1
    g._bot_one("aaa", "close", trade())
    assert not terms[111].positions


def test_the_daily_loss_stop_and_real_moneys_top_tier_rule(setup):
    g, terms = setup
    allow(g, real=True)
    g.link("bbb", "b@x.com", "Broker-Real", "901", "pw", real_ack=True)
    g.set_bot("bbb", on=True, risk_pct=0.5, daily_loss_pct=3, accept=True)
    g._bot_one("bbb", "open", trade(id="weak", score=0.3))
    assert not terms[901].positions and "top-tier" in g.status("bbb")["log"][0]["msg"]
    g._bot_one("bbb", "open", trade(id="t2"))
    assert len(terms[901].positions) == 1
    terms[901].equity = 9_600  # down 4% today
    g._bot_one("bbb", "open", trade(id="t3"))
    assert len(terms[901].positions) == 1 and "daily loss stop" in g.status("bbb")["log"][0]["msg"]


def test_at_most_three_guest_terminals_run_at_once(setup):
    g, terms = setup
    allow(g)
    for i, gid in enumerate(["g1", "g2", "g3"]):
        g.link(gid, f"{gid}@x.com", "Broker-Demo", str(300 + i), "pw")
    g.clock = lambda: time.time() + 30  # all used just now: nothing to stop
    with pytest.raises(GuestError, match="busy"):
        g.link("g4", "g4@x.com", "Broker-Demo", "304", "pw")
    g.clock = lambda: time.time() + 3600  # an hour later the idle ones make room
    g.link("g4", "g4@x.com", "Broker-Demo", "304", "pw")
    assert len(g.terms) == 3
    g.clock = lambda: time.time() + 3 * 3600  # nobody used them since
    g.reap()
    assert not g.terms


GUEST = {
    "Host": "x.ngrok-free.app",
    "X-Forwarded-For": "1.2.3.4",
    "ngrok-auth-user-email": "guest@example.com",
}


def test_the_api_keeps_guests_and_the_owner_apart(tmp_path, monkeypatch):
    monkeypatch.setenv("APEX_OWNER_EMAIL", "owner@example.com")
    client = create_app(Settings(data_dir=str(tmp_path))).test_client()
    assert client.get("/api/my/broker").status_code == 403  # the owner has the Account tab's accounts
    assert client.get("/api/guest-brokers", headers=GUEST).status_code == 403
    assert client.post("/api/guest-brokers", json={"allow_link": True}, headers=GUEST).status_code == 403
    assert client.get("/api/my/broker", headers=GUEST).get_json()["allowed"] is False
    r = client.post(
        "/api/my/broker", json={"action": "link", "server": "S", "login": "1", "password": "p"}, headers=GUEST
    )
    assert r.status_code == 400 and "switched off" in r.get_json()["error"]
    assert client.post("/api/guest-brokers", json={"allow_link": True}).get_json()["allow_link"] is True
