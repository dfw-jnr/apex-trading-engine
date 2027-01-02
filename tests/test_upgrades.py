"""Market mood, learning model, strategy chooser, news guard and the always-on bot."""

import numpy as np
import pandas as pd
import pytest

from apex import ml, news, regime
from apex.api import create_app
from apex.autobot import AutoBot
from apex.config import RiskSettings, Settings
from apex.data import generate_sample, resample
from apex.signals import BUY, HOLD, SignalEngine
from apex.strategy import RULES, RULES_FILTERED, StrategyChooser, signals_for


def test_regime_labels(trending, sample):
    assert (regime.classify(trending).iloc[300:] == regime.TRENDING).mean() > 0.9
    labels = set(regime.classify(sample).dropna())
    assert labels <= {regime.TRENDING, regime.RANGING, regime.VOLATILE}


def test_regime_uses_past_bars_only(sample):
    full = regime.classify(sample)
    cut = regime.classify(sample.iloc[:2000])
    assert (full.iloc[:2000] == cut).all()


def test_mood_filter_only_trades_trends(sample):
    engine = SignalEngine()
    ev = engine.evaluate(sample)
    moods = regime.classify(resample(sample, "15min"))
    out = signals_for(RULES_FILTERED, ev, moods, None)
    assert (out.loc[moods != regime.TRENDING, "signal"] == HOLD).all()
    plain = signals_for(RULES, ev, moods, None)
    assert (plain["signal"] == ev["signal"]).all()


@pytest.mark.skipif(not ml.available(), reason="scikit-learn not installed")
def test_model_scores_are_out_of_sample():
    df = generate_sample(bars=3000, seed=5)
    f = ml.Forecaster(min_train=800)
    engine = SignalEngine()
    scores = f.scores(df, engine, "T")
    assert scores.notna().sum() > 300 and scores.dropna().between(-1, 1).all()
    # Every model was trained only on bars that ended (with their outcome) before its first prediction.
    for (_, _, boundary), model in f._models.items():
        assert model.n_features_in_ > 30
        assert boundary > df.index[0]
    # Changing the future must not change past scores.
    later = df.copy()
    later.iloc[-200:, :4] *= 1.05
    later["high"] = later[["open", "high", "low", "close"]].max(axis=1)
    later["low"] = later[["open", "high", "low", "close"]].min(axis=1)
    again = ml.Forecaster(min_train=800).scores(later, engine, "T2")
    first = scores.first_valid_index()
    span = scores.loc[first : df.index[-200 - 16 * 3]].index
    assert np.allclose(scores.loc[span].fillna(9), again.loc[span].fillna(9))


def test_chooser_keeps_rules_without_clear_evidence(sample):
    ch = StrategyChooser()
    sigs, choice, _ = ch.analyse(sample, SignalEngine(), "S")
    assert choice.variant in {"rules", "rules+mood", "model", "model+mood"}
    assert {r["variant"] for r in choice.table} >= {"rules", "rules+mood", "smart"}
    assert len(sigs) == len(resample(sample, "15min"))


def test_news_guard_blocks_around_release(monkeypatch):
    t = pd.Timestamp("2026-12-15 13:30", tz="UTC")
    g = news.NewsGuard()
    monkeypatch.setattr(
        g, "events", lambda: [{"title": "CPI", "currency": "USD", "impact": "High", "time": t}]
    )
    assert g.blocked("XAUUSD", t - pd.Timedelta(minutes=20))
    assert g.blocked("NAS100", t + pd.Timedelta(minutes=29))
    assert not g.blocked("XAUUSD", t - pd.Timedelta(minutes=45))
    assert not g.blocked("GER40", t)  # EUR market, USD release
    assert news.currencies_for("EURJPY") == ("EUR", "JPY")


def _bot(tmp_path, df):
    return AutoBot(
        fetch=lambda s: (df, {}), engine=SignalEngine(), risk=RiskSettings(), path=tmp_path / "b.json"
    )


def test_bot_opens_on_closed_signal_and_persists(tmp_path, trending):
    bot = _bot(tmp_path, trending)
    bot.configure(enabled=True, symbols=["TREND"])
    now = trending.index[-1] + pd.Timedelta("16min")
    bot.step(now)
    snap = bot.snapshot()
    assert len(snap["open"]) == 1 and snap["open"][0]["side"] == BUY and snap["open"][0]["by"] == "bot"
    bot.step(now)  # same signal again: no duplicate
    assert len(bot.snapshot()["open"]) == 1
    again = _bot(tmp_path, trending)  # a restart keeps the account
    assert len(again.snapshot()["open"]) == 1 and again.snapshot()["enabled"]


def test_bot_stop_loss_closes(tmp_path, trending):
    bot = _bot(tmp_path, trending)
    bot.configure(enabled=True, symbols=["TREND"])
    now = trending.index[-1] + pd.Timedelta("16min")
    bot.step(now)
    t = bot.state["open"][0]
    crash = trending.copy()
    extra = pd.DataFrame(
        {"open": t["entry"], "high": t["entry"], "low": t["stop"] - 1, "close": t["stop"] - 1, "volume": 1.0},
        index=[now.floor("15min") + pd.Timedelta("15min")],
    )
    bot.fetch = lambda s: (pd.concat([crash, extra]), {})
    bot.step(now + pd.Timedelta("31min"))
    snap = bot.snapshot()
    assert not snap["open"] and snap["closed"][0]["reason"] == "stop loss"
    assert snap["balance"] < 10_000


def test_bot_respects_news(tmp_path, trending, monkeypatch):
    from apex import autobot

    bot = _bot(tmp_path, trending)
    bot.configure(enabled=True, symbols=["TREND"])
    monkeypatch.setattr(
        autobot.NEWS,
        "blocked",
        lambda s, now=None: {"title": "NFP", "currency": "USD", "time": pd.Timestamp.now(tz="UTC")},
    )
    bot.step(trending.index[-1] + pd.Timedelta("16min"))
    assert not bot.snapshot()["open"]
    assert "skipped" in bot.snapshot()["log"][0]["msg"]


def test_bot_api(tmp_path):
    generate_sample(bars=1500, seed=3).to_csv(tmp_path / "MYCSV.csv")
    client = create_app(Settings(data_dir=str(tmp_path))).test_client()
    assert client.get("/api/bot").json["enabled"] is False
    res = client.post("/api/bot", json={"enabled": True, "symbols": ["MYCSV"]}).json
    assert res["enabled"] and res["symbols"] == ["MYCSV"]
    assert client.post("/api/bot", json={"symbols": ["NOPE"]}).status_code == 400
    res = client.post("/api/analyze", json={"symbol": "MYCSV"}).json
    assert res["strategy"]["variant"] and "regime" in res and "news" in res


def test_account_is_shared_per_signed_in_person(tmp_path):
    client = create_app(Settings(data_dir=str(tmp_path))).test_client()
    boss = {"ngrok-auth-user-email": "boss@example.com"}
    assert client.get("/api/practice", headers=boss).json["rev"] == 0
    doc = {"balance": 10_050.0, "open": [], "closed": [{"id": "a", "pnl": 50}], "prices": {}, "rev": 0}
    assert client.put("/api/practice", json=doc, headers=boss).json["rev"] == 1
    assert client.get("/api/practice", headers=boss).json["balance"] == 10_050.0  # the other device sees it
    assert (
        client.put("/api/practice", json=doc, headers=boss).status_code == 409
    )  # stale copy can't overwrite
    friend = {"ngrok-auth-user-email": "friend@example.com"}
    assert client.get("/api/practice", headers=friend).json["rev"] == 0  # each person has their own


def test_maps_zone_and_grading():
    from apex.maps import grade, make_map

    df = generate_sample(bars=3000, seed=2)
    early = df.iloc[:2500]
    m = make_map("XAUUSD", early, SignalEngine().evaluate(early), "Indicator rules")
    z = m["zone"]
    assert z["low"] <= z["high"]
    assert (z["low"] >= m["price"]) if m["lean"] == "sell" else (z["high"] <= m["price"])
    assert grade(m, resample(df, "15min"))["status"] in {"held", "broke", "reached", "not reached"}


def test_maps_api(tmp_path):
    generate_sample(bars=1500, seed=3).to_csv(tmp_path / "MYCSV.csv")
    client = create_app(Settings(data_dir=str(tmp_path))).test_client()
    m = client.post("/api/maps/now", json={"symbol": "MYCSV"}).json
    assert m["zone"]["side"] in {"buy", "sell"}
    res = client.get("/api/maps?symbol=MYCSV").json
    assert res["maps"][0]["id"] == m["id"]


def test_lot_rounding_and_dollar_value():
    from apex import money

    s = money.size(10_000, 1, 3660, 3647, "XAUUSD")
    assert s["lots"] == 0.07 and s["volume"] == pytest.approx(7) and s["risk_cash"] <= 100
    tiny = money.size(100, 0.1, 3660, 3600, "XAUUSD")  # 0.10 risk, but 0.01 lot risks 60
    assert tiny["too_small"] and tiny["min_risk"] == pytest.approx(60)
    jpy = money.size(10_000, 1, 155.0, 154.8, "USDJPY", usd_per_unit=1 / 155)
    assert jpy["lots"] == pytest.approx(0.77) and jpy["risk_cash"] <= 100
    assert money.quote_currency("USDJPY") == "JPY" and money.quote_currency("GER40") == "EUR"
    assert money.quote_currency("XAUUSD") == "USD" and money.contract_size("EURUSD") == 100_000


def _bars(rows, start="2026-12-14 10:00"):
    idx = pd.date_range(start, periods=len(rows), freq="15min", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx).assign(volume=1.0)


def test_practice_watcher_closes_stops_and_fires_alerts(tmp_path):
    from apex.practice import PracticeBook, settle

    opened = int(pd.Timestamp("2026-12-14 10:00", tz="UTC").timestamp())
    long = {
        "id": "a",
        "symbol": "XAUUSD",
        "side": "BUY",
        "dir": 1,
        "entry": 100,
        "stop": 98,
        "target": 104,
        "volume": 10,
        "time": opened,
        "usd": 1,
    }
    short = {**long, "id": "b", "side": "SELL", "dir": -1, "stop": 102, "target": 96, "spread": 0.5}
    bars = _bars([[100, 103, 97, 100], [100, 101.6, 99, 100], [100, 101, 95, 96]])
    # the opening candle only counts its close; the next candle's high + spread reaches the short's stop
    assert settle(long, bars)[1] == "stop loss" and settle(long, bars)[2] == opened + 1800
    assert settle(short, bars)[:2] == (102, "stop loss")
    book = PracticeBook(tmp_path, fetch=lambda s: (bars, {}))
    doc, _ = book.put(
        None,
        {
            "rev": 0,
            "balance": 10_000,
            "open": [long],
            "closed": [],
            "alerts": [{"id": "x", "symbol": "XAUUSD", "price": 97, "dir": "below"}],
        },
    )
    book.step()
    after = book.read(None)
    assert not after["open"] and after["closed"][0]["reason"] == "stop loss"
    assert after["balance"] == pytest.approx(10_000 - 20) and after["rev"] == 2
    assert after["alerts"][0]["triggered"]
    assert book.put(None, {**doc})[1] == 409  # the page's old copy can't overwrite the watcher


def test_each_person_has_their_own_bot(tmp_path, monkeypatch):
    monkeypatch.setenv("APEX_OWNER_EMAIL", "boss@example.com")
    generate_sample(bars=1500, seed=3).to_csv(tmp_path / "MYCSV.csv")
    client = create_app(Settings(data_dir=str(tmp_path))).test_client()
    boss = {"ngrok-auth-user-email": "Boss@Example.com"}
    friend = {"ngrok-auth-user-email": "friend@example.com"}
    client.post("/api/bot", json={"enabled": True, "symbols": ["MYCSV"], "risk_pct": 0.5}, headers=boss)
    mine = client.get("/api/bot", headers=friend).json
    assert mine["enabled"] is False and mine["symbols"] != ["MYCSV"]  # the friend can't see the owner's bot
    assert client.post("/api/bot", json={"enabled": True}, headers=friend).json["enabled"] is True
    assert client.get("/api/bot", headers=boss).json["risk_pct"] == 0.5  # the owner's bot is untouched
    assert client.get("/api/bot").json["symbols"] == ["MYCSV"]  # the laptop itself is the owner
    assert (tmp_path / "bots").is_dir() and (tmp_path / "bot_account.json").is_file()
    assert client.get("/api/practice").json["rev"] == client.get("/api/practice", headers=boss).json["rev"]


def test_stops_ignore_prices_from_another_feed():
    import pandas as pd

    from apex.practice import settle

    idx = pd.date_range("2026-12-14 16:45", periods=4, freq="15min", tz="UTC")
    t = {"dir": -1, "entry": 3663.0, "stop": 3677.6, "target": 3640.0, "time": int(idx[0].timestamp())}
    futures = pd.DataFrame({"open": 3687.0, "high": 3689.0, "low": 3683.0, "close": 3684.0}, index=idx)
    assert settle(t, futures) is None  # gold futures sit ~$20 above spot: not this trade's prices
    spot = pd.DataFrame(
        {"open": 3663.0, "high": [3664.0, 3670.0, 3678.0, 3665.0], "low": 3660.0, "close": 3663.0}, index=idx
    )
    assert settle(t, spot)[1] == "stop loss"  # a real move to the stop still closes it


def test_telegram_signal_message():
    import pandas as pd

    from apex.telegram import format_signal

    msg = format_signal(
        "XAUUSD", "BUY", 3789.8, 3779.8, 0.62, "BUY signal", pd.Timestamp("2026-12-15 14:00:45", tz="UTC")
    )
    assert "XAUUSD - BUY" in msg and "TP1 3794.80" in msg and "TP5 3814.80" in msg
    assert "SL 3779.80" in msg and "62.0%" in msg and "14:00:45" in msg


def test_gold_profile_needs_higher_timeframes_to_agree():
    import pandas as pd

    from apex.config import RiskSettings
    from apex.profiles import filter_signals, risk_for

    tfs = ("15min", "1h", "4h")
    at = pd.date_range("2026-12-16 10:00", periods=3, freq="15min", tz="UTC")
    s = pd.DataFrame({"signal": ["BUY", "BUY", "SELL"], "score": [0.7, 0.7, -0.5], "score_15min": [0.5, 0.5, -0.5],
                      "score_1h": [0.4, -0.1, -0.3], "score_4h": [0.2, 0.3, -0.2]}, index=at)  # fmt: skip
    # gold: higher timeframes must agree, and only signals of 50%+
    assert list(filter_signals(s, "XAUUSD", tfs)["signal"]) == ["BUY", "HOLD", "SELL"]
    assert list(filter_signals(s, "EURUSD", tfs)["signal"]) == [
        "BUY",
        "BUY",
        "SELL",
    ]  # other markets unchanged
    assert list(filter_signals(s, "BTCUSD", tfs)["signal"]) == ["BUY", "BUY", "SELL"]  # inside 07-20 GMT
    night = s.set_axis(at - pd.Timedelta(hours=8))
    assert list(filter_signals(night, "BTCUSD", tfs)["signal"]) == ["HOLD", "HOLD", "HOLD"]  # BTC: 02:00 GMT
    assert risk_for(RiskSettings(), "XAUUSD").stop_atr_multiple == 2.0
    assert (
        risk_for(RiskSettings(stop_atr_multiple=1.5), "BTCUSD").stop_atr_multiple == 1.5
    )  # others keep the default


def test_bot_trades_are_copied_into_the_practice_account(tmp_path):
    from apex.practice import PracticeBook

    book = PracticeBook(tmp_path, fetch=None)
    t = {"id": "b1", "symbol": "XAUUSD", "side": "SELL", "dir": -1, "entry": 3700.0, "stop": 3710.0,
         "target": 3670.0, "volume": 10.0, "time": "2026-12-15T15:00:00+00:00"}  # fmt: skip
    book.mirror_bot("acct", "open", t)
    book.mirror_bot("acct", "open", t)  # once only
    doc = book.read_path(tmp_path / "acct.json")
    assert len(doc["open"]) == 1 and doc["open"][0]["by"] == "bot" and doc["open"][0]["time"] == 1797346800
    book.mirror_bot("acct", "close", t, price=3690.0, reason="take profit", when="2026-12-15T16:00:00+00:00")
    doc = book.read_path(tmp_path / "acct.json")
    assert doc["open"] == [] and doc["closed"][0]["pnl"] == 100.0 and doc["balance"] == 10_100.0


def test_telegram_four_hour_update_is_a_short_reply_four_hours_after_each_signal(tmp_path, monkeypatch):
    import pandas as pd

    from apex.telegram import TelegramSignals

    monkeypatch.setenv("APEX_TELEGRAM_TOKEN", "x")
    tg = TelegramSignals(None, None, None, tmp_path / "t.json")
    live = {"symbol": "XAUUSD", "side": "SELL", "dir": -1, "entry": 3580.28, "stop": 3594.69, "dist": 14.41,
            "at": "2026-12-15T07:45:20+00:00", "msg": 7, "hit": 1, "move_at": 3}  # fmt: skip
    tg.state = {"sent": {"XAUUSD": "a"}, "chat": None, "live": [live]}
    calls = []
    monkeypatch.setattr(tg, "check", lambda sym, now: None)
    monkeypatch.setattr(tg, "follow", lambda now: None)
    monkeypatch.setattr(tg, "_price_for", lambda s: 3569.5)
    monkeypatch.setattr(tg, "send", lambda text, reply_to=None: calls.append((text, reply_to)) or True)
    monkeypatch.setattr(TelegramSignals, "symbols", property(lambda self: ["XAUUSD"]))
    tg.step(pd.Timestamp("2026-12-15 08:01", tz="UTC"))  # 08:00 GMT is no reason: it was sent at 07:45
    tg.step(pd.Timestamp("2026-12-15 11:45", tz="UTC"))
    assert calls == []
    tg.step(pd.Timestamp("2026-12-15 11:46", tz="UTC"))  # 4 hours after it was sent
    tg.step(pd.Timestamp("2026-12-15 12:30", tz="UTC"))
    ((text, under),) = calls
    assert under == 7  # a reply under the signal itself
    assert (
        text
        == "🔁 4-hour update: XAUUSD SELL still running. Price 3,569.50 (+0.3%), TP1 hit, stop loss 3,594.69"
    )
    live["hit"] = 3
    tg.step(pd.Timestamp("2026-12-15 15:45", tz="UTC"))
    assert len(calls) == 1  # 4 hours from the last update
    tg.step(pd.Timestamp("2026-12-15 15:46", tz="UTC"))
    assert calls[-1][0].endswith("TP3 hit, stop loss at entry")
    tg.state["live"] = []
    tg.step(pd.Timestamp("2026-12-16 04:00", tz="UTC"))
    assert len(calls) == 2  # nothing running, nothing posted


def test_telegram_new_signals_move_the_stop_at_tp3_and_running_ones_keep_tp2(tmp_path):
    from apex.telegram import MOVE_STOP_AT, format_update

    assert MOVE_STOP_AT == 3
    old = {
        "symbol": "EURUSD",
        "side": "BUY",
        "dir": 1,
        "entry": 1.05,
        "stop": 1.049,
        "dist": 0.001,
        "hit": 2,
        "move_at": 2,
    }
    assert format_update(old, None).endswith(
        "TP2 hit, stop loss at entry"
    )  # it was told TP2, so TP2 it stays


def test_telegram_shows_spx500_with_its_everyday_name():
    import pandas as pd

    from apex.telegram import format_signal, format_update, format_weekly

    sig = format_signal(
        "SPX500", "SELL", 7310.0, 7330.0, -0.6, "test", pd.Timestamp("2026-12-31 08:00", tz="UTC")
    )
    assert "SPX500 (S&P500) - SELL" in sig

    up = {
        "symbol": "SPX500",
        "side": "SELL",
        "dir": -1,
        "entry": 7310.0,
        "stop": 7330.0,
        "dist": 20.0,
        "hit": 0,
    }
    assert "SPX500 (S&P500) SELL still running" in format_update(up, None)
    r = {"symbol": "SPX500", "side": "SELL", "sent": "2026-12-30T10:00:00+00:00", "closed": "2026-12-30T12:00:00+00:00",
         "pips": 20.0, "r": 1.0, "unit": "points", "outcome": "all targets", "tp": 5}  # fmt: skip
    now = pd.Timestamp("2026-12-31 21:00", tz="UTC")
    assert "SPX500 (S&P500)" in format_weekly([r], 0, now - pd.Timedelta(days=7), now)


def test_broker_account_copies_bot_trades(tmp_path):
    import json
    import sys
    from types import SimpleNamespace as NS

    import pandas as pd
    import pytest

    if sys.platform != "win32":
        pytest.skip("the password lock uses Windows")
    from apex.live import LiveAccount, unseal

    class FakeMT5:
        ORDER_TYPE_BUY, ORDER_TYPE_SELL, POSITION_TYPE_BUY = 0, 1, 0
        TRADE_ACTION_DEAL, ORDER_TIME_GTC, TRADE_RETCODE_DONE = 1, 0, 10009
        ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN = 0, 1, 2

        def __init__(self):
            self.sent, self.who = [], None

        def initialize(self):
            return True

        def last_error(self):
            return (1, "x")

        def login(self, login, password, server):
            self.who = (login, password, server)
            return password == "pw"

        def account_info(self):
            return (
                NS(
                    login=self.who[0],
                    server=self.who[2],
                    trade_mode=0,
                    company="Broker",
                    name="B",
                    currency="USD",
                    balance=1000.0,
                    equity=1000.0,
                )
                if self.who
                else None
            )

        def symbols_get(self):
            return [NS(name="XAUUSDm")]

        def symbol_select(self, s, on):
            return True

        def symbol_info(self, s):
            return NS(volume_step=0.01, volume_min=0.01, volume_max=100, digits=2, filling_mode=2)

        def symbol_info_tick(self, s):
            return NS(bid=2000.0, ask=2000.2)

        def order_calc_profit(self, kind, s, lots, a, b):
            return (b - a) * 100 * lots * (1 if kind == 0 else -1)

        def order_send(self, r):
            self.sent.append(r)
            return NS(retcode=10009, order=len(self.sent), price=r["price"])

        def positions_get(self, ticket=None):
            return [
                NS(ticket=t, type=0, symbol="XAUUSDm", volume=0.05, profit=3.0)
                for t in ([ticket] if ticket else range(1, len(self.sent) + 1))
            ]

    mt5, own = FakeMT5(), FakeMT5()
    own.who = (456, "pw", "Srv-2")

    def terminal(a):  # the second account's own MetaTrader, logged in with its saved password
        assert unseal(a["password"]) == "pw"
        return own

    acct = LiveAccount(tmp_path / "live.json", mt5=mt5, terminal=terminal)
    with pytest.raises(RuntimeError):
        acct.connect("Broker", "Srv-1", "123", "wrong")
    st = acct.connect("Broker", "Srv-1", "123", "pw")["accounts"][0]
    assert st["connected"] and st["kind"] == "demo" and "password" not in st
    assert '"pw"' not in (tmp_path / "live.json").read_text()
    assert "password" not in acct.state["accounts"]["123"]  # kept in this laptop's own file instead
    assert unseal(json.loads(acct.secrets.read_text())["123"]) == "pw"
    acct.connect("Broker", "Srv-2", "456", "pw")  # a second account gets its own terminal, the main stays put
    assert mt5.who[0] == 123 and acct.status()["accounts"][1]["own_terminal"]
    t = {
        "id": "a1",
        "symbol": "XAUUSD",
        "side": "BUY",
        "dir": 1,
        "entry": 2000.0,
        "stop": 1990.0,
        "target": 2030.0,
        "time": pd.Timestamp.now(tz="UTC").isoformat(),
    }
    acct.on_bot("open", t)
    assert mt5.sent == []  # copying is off until switched on
    acct.configure("123", copy=True)
    acct.configure("456", copy=True)
    acct.on_bot("open", t)
    assert len(mt5.sent) == 1 and mt5.who[0] == 123 and len(own.sent) == 1  # both accounts, at once
    r = mt5.sent[0]
    assert (
        r["symbol"] == "XAUUSDm" and r["volume"] == 0.01 and r["sl"] == 1990.2
    )  # 1% of 1000 over a $10 stop
    acct.on_bot("open", {**t, "id": "old", "time": "2026-01-01T00:00:00+00:00"})
    assert len(mt5.sent) == 1  # an old trade is not copied late
    acct.on_bot("close", t)
    assert (
        len(mt5.sent) == 2
        and len(own.sent) == 2
        and all(not a["tickets"] for a in acct.state["accounts"].values())
    )


def test_real_accounts_take_top_tier_trades_only():
    from apex.live import LiveAccount

    acct = LiveAccount.__new__(LiveAccount)
    real = {"copy": True, "allow_real": True, "kind": "real"}
    assert acct.wants(real, {"symbol": "XAUUSD", "score": -0.7})
    assert not acct.wants(real, {"symbol": "XAUUSD", "score": 0.5})
    assert not acct.wants(real, {"symbol": "GBPUSD", "score": 0.9})
    assert acct.wants({"copy": True, "kind": "demo"}, {"symbol": "GBPUSD", "score": 0.3})
    assert acct.wants({**real, "top_only": False}, {"symbol": "GBPUSD", "score": 0.3})


def test_crypto_can_be_copied_from_its_own_strength(tmp_path):
    from apex.live import LiveAccount

    acct = LiveAccount.__new__(LiveAccount)
    real = {"copy": True, "allow_real": True, "kind": "real", "login": 1}
    strong = {"symbol": "BTCUSD", "score": -0.6}
    assert not acct.wants(real, strong)  # off unless switched on
    acct.state = {"accounts": {"1": real}}
    acct._save, acct.status = lambda: None, lambda: None
    acct.configure("1", crypto_copy=True)
    assert acct.wants(real, strong) and not acct.wants(real, {"symbol": "BTCUSD", "score": 0.59})
    assert acct.wants(real, {"symbol": "ETHUSD", "score": 0.6})
    assert not acct.wants(real, {"symbol": "EURUSD", "score": 0.9})  # crypto only
    assert not acct.wants(real, {"symbol": "XAUUSD", "score": 0.59})  # the top-tier rule is unchanged
    assert acct.wants(real, {"symbol": "XAUUSD", "score": 0.6})
    acct.configure("1", crypto_min=75)
    assert not acct.wants(real, strong) and acct.wants(real, {"symbol": "BTCUSD", "score": 0.75})
    assert not acct.wants({**real, "allow_real": False}, {"symbol": "BTCUSD", "score": 0.9})


def test_smart_risk_scales_each_trade():
    from types import SimpleNamespace as NS

    from apex.live import LiveAccount

    acct = LiveAccount.__new__(LiveAccount)
    acct._mt5 = NS(history_deals_get=lambda a, b: [])
    a = {"risk_pct": 1.0, "max_risk_pct": 3.0}
    assert acct.risk_for(a, {"symbol": "XAUUSD", "score": -0.85})[0] == 1.5
    assert acct.risk_for(a, {"symbol": "GBPUSD", "score": 0.55})[0] == 0.375
    assert acct.risk_for({**a, "risk_pct": 2.5}, {"symbol": "NAS100", "score": 0.9})[0] == 3.0  # the cap
    assert acct.risk_for({**a, "smart": False}, {"symbol": "GBPUSD", "score": 0.55})[0] == 1.0
    loss = NS(magic=270_027, entry=1, profit=-5.0, commission=0, swap=0, time=1)
    acct._mt5 = NS(history_deals_get=lambda a, b: [loss, loss, loss])
    assert acct.risk_for(a, {"symbol": "XAUUSD", "score": 0.65})[0] == 0.25  # 3 losses in a row


def test_profit_protection_trails_the_stop(tmp_path):
    import pandas as pd

    from apex.autobot import AutoBot
    from apex.config import Settings
    from apex.signals import SignalEngine

    s = Settings()
    b = AutoBot(fetch=None, engine=SignalEngine(s.timeframes, s.timeframe_weights, s.signal_threshold),
                risk=s.risk, path=tmp_path / "b.json")  # fmt: skip
    moves = []
    b.mirror = lambda event, t, **kw: moves.append((event, t["stop"]))
    idx = pd.date_range("2026-12-16 00:00", periods=20, freq="15min", tz="UTC")
    bars = pd.DataFrame({"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0}, index=idx)
    t = {
        "id": "x",
        "symbol": "XAUUSD",
        "side": "BUY",
        "dir": 1,
        "entry": 100.0,
        "stop": 96.0,
        "target": 112.0,
        "time": idx[15].isoformat(),
    }
    b._protect(t, bars)
    assert moves == []  # not 1.5R up yet
    bars.loc[idx[18] :, ["high", "close"]] = [107.0, 106.5]  # 1.75R up
    b._protect(t, bars)
    assert moves and moves[-1][0] == "modify" and 100.0 < t["stop"] < 106.5  # profit locked, below the price
    before = t["stop"]
    bars.loc[idx[19], ["high", "close"]] = [104.0, 103.0]
    b._protect(t, bars)
    assert t["stop"] >= before  # never loosened


def test_moved_stop_counts_only_from_when_it_moved():
    import pandas as pd

    from apex.practice import settle

    idx = pd.date_range("2026-12-16 07:00", periods=4, freq="15min", tz="UTC")
    bars = pd.DataFrame({"open": [100.0, 99.9, 98.5, 98.6], "high": [100.2, 99.95, 98.8, 99.3],
                         "low": [99.8, 98.4, 98.3, 98.5], "close": [99.9, 98.5, 98.6, 99.2]}, index=idx)  # fmt: skip
    t = {"dir": -1, "entry": 100.0, "stop": 99.0, "target": 95.0, "time": int(idx[0].timestamp()),
         "stop_at": int(idx[2].timestamp()) + 60}  # moved during the third candle  # fmt: skip
    assert settle(t, bars.iloc[:3]) is None  # the second candle's 99.95 came before the move
    price, reason, when = settle(t, bars)
    assert reason == "stop loss" and price == 99.0 and when == int(idx[3].timestamp())
    assert settle({**t, "stop_at": 0}, bars)[2] == int(idx[0].timestamp())  # without it: the old bug


def test_a_device_cannot_close_the_bots_trades(tmp_path):
    from apex.practice import PracticeBook

    book = PracticeBook(tmp_path, fetch=None)
    bot = {"id": "b1", "symbol": "AUDUSD", "by": "bot", "dir": -1, "entry": 0.64, "stop": 0.641, "target": 0.63,
           "volume": 1000, "time": 1}  # fmt: skip
    book._write(book.path(None), {"balance": 10_000.0, "open": [bot], "closed": [], "rev": 3})
    closed = {**bot, "exit": 0.641, "exitTime": 2, "pnl": -1.0, "reason": "stop loss"}
    doc, status = book.put(None, {"balance": 9_999.0, "open": [], "closed": [closed], "rev": 3})
    assert status == 200 and doc["open"] == [bot] and doc["closed"] == [] and doc["balance"] == 10_000.0
    doc, _ = book.put(
        None, {**doc, "balance": 9_999.0, "open": [], "closed": [{**closed, "reason": "closed by you"}]}
    )
    assert doc["open"] == [] and doc["balance"] == 9_999.0  # the person's own Close still works


def test_practice_leaves_running_bot_trades_to_the_bot(tmp_path):
    import pandas as pd

    from apex.practice import PracticeBook

    idx = pd.date_range("2026-12-16 07:00", periods=3, freq="15min", tz="UTC")
    df = pd.DataFrame({"open": [100.0] * 3, "high": [100.1, 103, 100.1], "low": [99.9] * 3, "close": [100.0] * 3,
                       "volume": [1.0] * 3}, index=idx)  # fmt: skip
    book = PracticeBook(tmp_path, fetch=lambda s: (df, {}))
    t = {"id": "b1", "symbol": "X", "by": "bot", "side": "SELL", "dir": -1, "entry": 100.0, "stop": 102.0,
         "target": 90.0, "volume": 1, "time": int(idx[0].timestamp())}  # fmt: skip
    book._write(book.path(None), {"balance": 10_000.0, "open": [t], "closed": [], "rev": 1})
    book.bot_open = lambda acc: ["b1"]
    book.step()
    assert book.read(None)["open"] == [t]  # the bot is still running it: the bot closes it
    book.bot_open = lambda acc: []
    book.step()
    assert book.read(None)["open"] == []  # no bot running it any more: settled here
