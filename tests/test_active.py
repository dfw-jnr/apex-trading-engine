"""One active laptop at a time, and broker passwords kept per laptop."""

import json
import sys
from types import SimpleNamespace as NS

import pandas as pd
import pytest

from apex.active import ActiveLock
from apex.api import create_app
from apex.config import Settings


class Clock:
    def __init__(self, t: float = 1000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


def test_one_laptop_is_active_and_the_other_takes_over_when_it_stops(tmp_path):
    clock = Clock()
    a = ActiveLock(tmp_path / "active.json", machine="A", clock=clock)
    b = ActiveLock(tmp_path / "active.json", machine="B", clock=clock)
    assert a.beat() is True  # first one in
    assert b.beat() is False and not b.is_active() and b.status()["holder"] == "A"
    clock.t += 120
    assert a.beat() and not b.beat()  # A keeps beating: B stays on standby
    reloads = []
    b.on_activate.append(lambda: reloads.append("b"))
    clock.t += 181  # A stopped beating 3 minutes ago
    assert b.beat() is True and reloads == ["b"]  # B takes over and reads the shared files again
    assert not a.is_active() and a.beat() is False
    assert a.take_over()["active"] is True and not b.is_active()  # "Take over" is immediate
    st = b.status()
    assert {k: st[k] for k in ("machine", "active", "holder", "seconds_since_beat", "stale_after")} == {
        "machine": "B", "active": False, "holder": "A", "seconds_since_beat": 0, "stale_after": 180}  # fmt: skip
    assert set(st["seen"]) == {"A", "B"}


def test_a_broken_lock_file_does_not_stop_trading(tmp_path):
    (tmp_path / "active.json").write_text("{not json")
    lock = ActiveLock(tmp_path / "active.json", machine="A")
    assert lock.is_active() and lock.beat()
    assert json.loads((tmp_path / "active.json").read_text())["machine"] == "A"


def test_standby_laptop_posts_and_trades_nothing(tmp_path, monkeypatch):
    from apex.telegram import TelegramSignals

    clock = Clock()
    ActiveLock(tmp_path / "active.json", machine="OTHER", clock=clock).beat()
    me = ActiveLock(tmp_path / "active.json", machine="ME", clock=clock)

    monkeypatch.setenv("APEX_TELEGRAM_TOKEN", "x")
    tg = TelegramSignals(
        lambda s: (_ for _ in ()).throw(AssertionError("fetched")), None, None, tmp_path / "t.json"
    )
    tg.active = me
    tg.step(pd.Timestamp("2026-12-17T10:00Z"))  # nothing fetched, nothing sent
    assert not (tmp_path / "t.json").exists()

    from apex.live import LiveAccount

    acct = LiveAccount(
        tmp_path / "live.json", mt5=NS(initialize=lambda: (_ for _ in ()).throw(AssertionError))
    )
    acct.active = me
    acct.on_bot("open", {"id": "1", "symbol": "XAUUSD", "time": pd.Timestamp.now(tz="UTC").isoformat()})
    acct.state["accounts"]["1"] = {"login": 1}
    with pytest.raises(RuntimeError, match="take over"):
        acct.copy_open("1", [])


def test_api_reports_and_takes_over(tmp_path, monkeypatch):
    monkeypatch.setenv("APEX_MACHINE", "HERE")
    (tmp_path / "active.json").write_text(json.dumps({"machine": "THERE", "at": 9e12}))
    client = create_app(Settings(data_dir=str(tmp_path))).test_client()
    st = client.get("/api/active").get_json()
    assert st["machine"] == "HERE" and st["holder"] == "THERE" and not st["active"]
    assert client.get("/api/health").get_json()["active"] is False
    assert client.post("/api/active", json={}).get_json()["active"] is True
    assert json.loads((tmp_path / "active.json").read_text())["machine"] == "HERE"
    other = {"ngrok-auth-user-email": "someone@else.com"}
    assert client.post("/api/active", json={}, headers=other).status_code == 403


def test_telegram_state_is_saved_safely(tmp_path):
    from apex.telegram import TelegramSignals

    tg = TelegramSignals(None, None, None, tmp_path / "t.json")
    tg.state["sent"]["XAUUSD"] = "2026-12-17T08:00:00+00:00"
    tg._save()
    assert not (tmp_path / "t.tmp").exists()
    tg.state = {}
    tg.reload()
    assert tg.state["sent"]["XAUUSD"] == "2026-12-17T08:00:00+00:00"


@pytest.mark.skipif(sys.platform != "win32", reason="the password lock uses Windows")
def test_passwords_move_out_of_the_shared_file(tmp_path):
    from apex.live import LiveAccount, seal

    shared = tmp_path / "shared" / "live.json"
    shared.parent.mkdir()
    shared.write_text(json.dumps({"accounts": {
        "1": {"login": 1, "server": "S", "password": seal("mine")},
        "2": {"login": 2, "server": "S", "password": "c29tZW9uZSBlbHNlJ3M="},  # sealed on another laptop
    }}))  # fmt: skip
    acct = LiveAccount(shared, mt5=NS())
    text = shared.read_text()
    assert '"password":' not in text  # nothing machine-locked left in the shared folder
    assert acct._password(acct.state["accounts"]["1"]) == "mine"
    assert acct._password(acct.state["accounts"]["2"]) is None  # unreadable: as if never saved
    assert "mine" not in acct.secrets.read_text()  # still sealed on disk
    assert any("another laptop" in e["msg"] for e in acct.state["log"])

    # MetaTrader already on the account: no password needed at all
    info = NS(login=2, server="S", trade_mode=0, company="B", currency="USD", balance=1.0, equity=1.0)
    acct._mt5 = NS(initialize=lambda: True, account_info=lambda: info)
    assert acct._login(acct.state["accounts"]["2"]) is info
    acct.forget("1")
    assert "1" not in json.loads(acct.secrets.read_text())


def test_sync_warning_and_last_active_times(tmp_path, monkeypatch):
    from apex import active as act

    monkeypatch.setenv("OneDrive", str(tmp_path / "OneDrive"))
    shared = tmp_path / "OneDrive" / "APEX" / "data"
    shared.mkdir(parents=True)
    assert act.in_onedrive(shared) and not act.in_onedrive(tmp_path / "local")
    assert act.sync_warning(shared, True) is None and act.sync_warning(shared, None) is None
    assert "not running" in act.sync_warning(shared, False)
    assert "not in OneDrive" in act.sync_warning(tmp_path / "local", True)

    t = [1000.0]
    old = ActiveLock(shared / "active.json", machine="OLD", clock=lambda: t[0])
    old.beat()
    t[0] += 500  # the old laptop went off
    new = ActiveLock(shared / "active.json", machine="NEW", clock=lambda: t[0])
    new.beat()
    assert new.status()["seen"] == {"OLD": 1000.0, "NEW": 1500.0}
