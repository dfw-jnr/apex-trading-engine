"""Bugs found while reading the whole of APEX (2027-01-02), one test each."""

import json
import threading
from types import SimpleNamespace as NS

import pandas as pd
import pytest

from apex import hours, providers
from apex.active import ActiveLock
from apex.api import create_app
from apex.autobot import AutoBot
from apex.config import RiskSettings, Settings
from apex.files import save_text
from apex.maps import MapBook
from apex.owner_alerts import OwnerAlerts, telegram_dm
from apex.practice import PracticeBook
from apex.propwatch import PropWatch
from apex.signals import SignalEngine
from apex.telegram import TelegramSignals


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("APEX_OWNER_EMAIL", "owner@example.com")
    return create_app(Settings(data_dir=str(tmp_path)), start_bot=False)


@pytest.fixture
def client(app):
    return app.test_client()


def candles(n=300, price=100.0):
    idx = pd.date_range(end=pd.Timestamp.now(tz="UTC").floor("15min"), periods=n, freq="15min")
    return pd.DataFrame(
        {"open": price, "high": price + 1, "low": price - 1, "close": price, "volume": 1.0}, index=idx
    )


def test_threads_saving_one_file_dont_trip_over_each_other(tmp_path):
    path, failed = tmp_path / "s.json", []

    def save(n):
        for i in range(60):
            try:
                save_text(path, json.dumps({"n": n, "i": i, "pad": "x" * 5000}))
            except OSError as e:
                failed.append(e)

    threads = [threading.Thread(target=save, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not failed and json.loads(path.read_text())["i"] == 59


def test_a_locked_active_file_doesnt_wake_the_laptop_standing_by(tmp_path, monkeypatch):
    a, b = (ActiveLock(tmp_path / "active.json", machine=m) for m in "AB")
    a.beat()
    assert not b.is_active()

    def locked(*_, **__):
        raise PermissionError(13, "OneDrive has it")

    monkeypatch.setattr(type(a.path), "read_text", locked)
    assert not b.is_active() and a.is_active()


def test_one_broken_alert_or_trade_doesnt_stop_the_watcher(tmp_path):
    book = PracticeBook(tmp_path, lambda s: (candles(), {}))
    (tmp_path / "a.json").write_text(
        json.dumps(
            {
                "rev": 1,
                "open": ["nonsense", {"id": "x"}],
                "alerts": [{"symbol": "XAUUSD"}, {"symbol": "XAUUSD", "price": "abc", "dir": "above"}],
            }
        )
    )
    good = {"symbol": "XAUUSD", "price": 90, "dir": "above"}
    (tmp_path / "b.json").write_text(json.dumps({"rev": 1, "open": [], "alerts": [good]}))
    book.step()
    assert json.loads((tmp_path / "b.json").read_text())["alerts"][0]["triggered"]


def test_a_practice_save_without_a_revision_is_a_conflict_not_a_crash(tmp_path):
    book = PracticeBook(tmp_path, lambda s: (candles(), {}))
    assert book.put(None, {"rev": None})[1] == 409
    with pytest.raises(ValueError):
        book.put(None, {"rev": 0, "open": ["x"]})


def make_bot(tmp_path, quote=None):
    return AutoBot(lambda s: (candles(price=101.0), {}), SignalEngine(), RiskSettings(), tmp_path / "bot.json",
                   quote=quote)  # fmt: skip


SELL_TRADE = {"id": "t1", "symbol": "XAUUSD", "side": "SELL", "dir": -1, "entry": 102.0, "stop": 105.0,
              "target": 95.0, "volume": 1.0, "time": "2027-01-01T10:00:00+00:00", "spread": 0.5, "usd": 1.0}  # fmt: skip


def test_closing_a_bot_trade_by_hand_uses_the_real_price(tmp_path):
    bot = make_bot(tmp_path)
    bot.state["open"] = [dict(SELL_TRADE)]
    bot.close("t1")  # straight after a start, before any round: the last price plus the spread, not the entry
    assert bot.state["closed"][0]["exit"] == 101.5
    bot = make_bot(tmp_path / "q", quote=lambda s: {"bid": 100.0, "ask": 100.4})
    bot.state["open"] = [dict(SELL_TRADE)]
    bot.close("t1")
    assert bot.state["closed"][0]["exit"] == 100.4


def test_reset_keeps_profit_protection_off_and_snapshots_are_copies(tmp_path):
    bot = make_bot(tmp_path)
    bot.configure(protect=False)
    assert bot.reset()["protect"] is False
    bot.status["XAUUSD"] = {"price": 1.0}
    snap = bot.snapshot()
    bot.status["XAUUSD"]["signal"] = "BUY"
    bot.status["BTCUSD"] = {}
    assert snap["markets"] == {"XAUUSD": {"price": 1.0}}


def test_an_alert_that_reached_nobody_can_be_said_again(tmp_path):
    now, works, said = [1000.0], [False], []
    alerts = OwnerAlerts(tmp_path / "o.json", lambda t: works[0] and not said.append(t), topic=lambda: None,
                         clock=lambda: now[0])  # fmt: skip
    assert not alerts.tell("Algo Trading is off")
    works[0] = True
    assert not alerts.tell("Algo Trading is off")  # not at once
    now[0] += 61
    assert alerts.tell("Algo Trading is off") and len(said) == 1
    now[0] += 61
    assert not alerts.tell("Algo Trading is off")


def test_no_token_no_question_to_telegram():
    def owner():
        raise AssertionError("asked Telegram without a token")

    assert telegram_dm(lambda: None, owner, None)("x") is False


def test_weekly_results_are_sent_again_when_telegram_was_down(tmp_path, monkeypatch):
    monkeypatch.setenv("APEX_TELEGRAM_TOKEN", "x")
    tg = TelegramSignals(None, None, None, tmp_path / "t.json", markets=lambda: [])
    friday = pd.Timestamp("2026-12-18 21:05", tz="UTC")
    tg.state["results"] = [{"symbol": "EURUSD", "side": "BUY", "closed": "2026-12-17T10:00:00+00:00", "pips": 10,
                            "r": 1, "outcome": "x", "tp": 1}]  # fmt: skip
    sent, up = [], [False]
    tg.send = lambda text, reply_to=None: up[0] and not sent.append(text)
    tg.step(friday)
    up[0] = True
    tg.step(friday + pd.Timedelta(minutes=1))
    tg.step(friday + pd.Timedelta(minutes=2))
    assert len(sent) == 1


def test_a_market_thought_shut_is_looked_at_again(monkeypatch):
    now = pd.Timestamp("2026-12-16 12:00", tz="UTC")
    monkeypatch.setattr(hours, "_last_tick", {"XAUUSD": 1000.0, "BTCUSD": 9000.0})
    assert not hours.market_open("XAUUSD", now)
    assert hours.reopened("XAUUSD", now, lambda s: hours.note_tick(s, 9000.0))
    hours.note_tick("XAUUSD", 1000.0)
    assert not hours.reopened("XAUUSD", now, lambda s: None)
    saturday = pd.Timestamp("2026-12-19 12:00", tz="UTC")
    assert not hours.reopened("XAUUSD", saturday, lambda s: pytest.fail("weekend: no need to ask"))


def test_one_map_per_slot(tmp_path, monkeypatch):
    book = MapBook(
        lambda s: (candles(), {}), lambda s, df: (None, "x"), tmp_path / "m.json", lambda: ["BTCUSD"]
    )
    monkeypatch.setattr("apex.maps.make_map", lambda *a: {"symbol": "BTCUSD", "time": "2026-12-16T11:45:00+00:00",
                                                          "text": "", "outcome": {}})  # fmt: skip
    for minute in range(3):  # the newest candle still is the 11:45 one
        book.step(pd.Timestamp(f"2026-12-16 12:0{minute}", tz="UTC"))
    assert len(book.maps) == 1
    book.step(pd.Timestamp("2026-12-16 16:00", tz="UTC"))
    assert len(book.maps) == 2


def test_a_broker_list_still_loading_isnt_remembered(monkeypatch):
    monkeypatch.setattr(providers, "_mt5_names", {})
    lists = [[], [NS(name="BTCUSDm")], [NS(name="BTCUSDm"), NS(name="XAUUSDm")]]
    asked = []
    mt5 = NS(
        TIMEFRAME_M15=15,
        terminal_info=lambda: NS(connected=True),
        initialize=lambda *a, **k: True,
        last_error=lambda: (0, ""),
        symbols_get=lambda: lists.pop(0),
        symbol_select=lambda name, on: asked.append(name),
        copy_rates_from_pos=lambda *a: None,
    )
    for _ in range(3):
        with pytest.raises(providers.ProviderError):
            providers.fetch_mt5("XAUUSD", mt5=mt5)
    assert asked == ["XAUUSD", "XAUUSDm"]


def test_twelve_data_has_the_other_candle_sizes(monkeypatch):
    md, asked = providers.MarketData(), []
    monkeypatch.setattr(md, "fetch", lambda s: (candles(), {"source": "twelvedata"}))
    monkeypatch.setattr(
        providers, "fetch_twelvedata", lambda t, key, interval: asked.append(interval) or candles()
    )
    for iv in ("5min", "1d", "1w"):
        md.fetch_view("XAUUSD", iv)
    assert asked == ["5min", "1day", "1week"]


def test_a_locked_challenge_file_isnt_forgotten(tmp_path, monkeypatch):
    (tmp_path / "prop.json").write_text(json.dumps({"rule": {"name": "x"}, "login": 1}))
    real, tries = type(tmp_path).read_text, []

    def busy(self, *a, **k):
        if self.name == "prop.json" and len(tries) < 2:
            tries.append(1)
            raise PermissionError(13, "OneDrive has it")
        return real(self, *a, **k)

    monkeypatch.setattr(type(tmp_path), "read_text", busy)
    watch = PropWatch(tmp_path)
    assert watch.state["login"] == 1
    (tmp_path / "prop.json").write_text(json.dumps({"login": 2}))
    watch.reload()
    assert watch.state["login"] == 2


def test_the_paper_accounts_losing_streak_pause_ends(client, monkeypatch):
    order = {"symbol": "DEMO:EURUSD", "side": "BUY", "volume": 1, "price": 1.1}
    for _ in range(RiskSettings().max_consecutive_losses):
        made = client.post("/api/orders", json=order)
        assert made.status_code == 201, made.json
        client.post(f"/api/positions/{made.json['id']}/close", json={"price": 1.0999})
    assert client.post("/api/orders", json=order).status_code == 409
    later = pd.Timestamp.now(tz="UTC") + pd.Timedelta(hours=12)
    monkeypatch.setattr(pd.Timestamp, "now", classmethod(lambda cls, tz=None: later))
    assert client.post("/api/orders", json=order).status_code == 201


def test_a_missing_field_is_named(client):
    r = client.post("/api/orders", json={"symbol": "DEMO:EURUSD", "side": "BUY"})
    assert r.status_code == 400 and r.json["error"] == "volume is missing"
    assert client.get("/api/candles?symbol=NOPE").status_code == 404


def test_the_owners_email_in_capitals_is_still_the_owner(client, monkeypatch):
    monkeypatch.delenv("APEX_TELEGRAM_TOKEN", raising=False)
    r = client.post("/api/telegram/test", headers={"ngrok-auth-user-email": "Owner@Example.com"})
    assert r.status_code == 200


def test_sent_candles_get_their_own_answer(client):
    def rows(step):
        df = candles(400)
        df = df.mul([1 + i * step for i in range(400)], axis=0)
        return [{"time": int(t.timestamp()), **{k: float(v) for k, v in r.items()}} for t, r in df.iterrows()]

    first = client.post("/api/analyze", json={"symbol": "MINE", "candles": rows(0.001)}).json
    assert first["latest"]["time"] > "2020"  # seconds, not 1970

    a, b = (
        client.post("/api/analyze", json={"symbol": "MINE", "candles": rows(p)}).json for p in (0.001, -0.001)
    )
    assert a["latest"]["score"] != b["latest"]["score"]


def test_another_website_cant_press_buttons(client):
    r = client.post("/api/bot/reset", headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403
    assert client.post("/api/bot/reset", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200
    assert (
        client.get("/", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200
    )  # a link still opens it


def test_taking_over_rereads_everything_the_other_laptop_changed(app, tmp_path):
    (tmp_path / "owner_alerts.json").write_text(json.dumps({"telegram": False, "sent": {}}))
    (tmp_path / "prop.json").write_text(json.dumps({"login": 7}))
    (tmp_path / "push.json").write_text(json.dumps({"someone": []}))
    for fn in app.config["ACTIVE"].on_activate:
        fn()
    assert app.config["ALERTS"].telegram is False
    assert app.config["PUSH"].subs == {"someone": []}
