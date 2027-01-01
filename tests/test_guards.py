"""Stale signals, Telegram follow-ups and weekly results, the daily loss limit and the offline alert."""

from types import SimpleNamespace as NS

import pandas as pd

from apex.checks import pip_size, stale_reason
from apex.heartbeat import Heartbeat
from apex.telegram import TelegramSignals, format_weekly


def test_stale_signal_reasons():
    # a buy from 100 with a 10 stop: fine at 100.5
    assert stale_reason(1, 100.0, 10.0, 100.4, 100.6) is None
    assert "spread" in stale_reason(1, 100.0, 10.0, 100.0, 106.0)
    assert "through the stop" in stale_reason(1, 100.0, 10.0, 89.9, 90.0)
    assert "full stop distance" in stale_reason(1, 100.0, 10.0, 110.0, 110.2)
    assert "through the stop" in stale_reason(-1, 100.0, 10.0, 110.0, 110.1)  # a sell: above its stop
    assert stale_reason(1, 100.0, 10.0, None, None) is None


def test_pip_sizes():
    assert pip_size("XAUUSD", 3600) == 0.1
    assert pip_size("EURUSD", 1.1) == 0.0001
    assert pip_size("USDJPY", 150) == 0.01
    assert pip_size("NAS100", 25000) == 1.0 and pip_size("ETHUSD", 3000) == 1.0
    assert pip_size("XRPUSD", 2.1) == 0.0001


def _tg(tmp_path, monkeypatch, quotes):
    monkeypatch.setenv("APEX_TELEGRAM_TOKEN", "x")
    idx = pd.date_range("2026-12-17 10:00", periods=8, freq="15min", tz="UTC")
    df = pd.DataFrame({"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0}, index=idx)
    tg = TelegramSignals(lambda s: (tg.df, {}), None, None, tmp_path / "t.json",
                         quote=lambda s: quotes[-1])  # fmt: skip
    tg.df = df
    sent = []
    monkeypatch.setattr(tg, "send", lambda text, reply_to=None: sent.append((text, reply_to)) or 99)
    info = {"symbol": "XAUUSD", "side": "BUY", "dir": 1, "entry": 100.0, "stop": 90.0, "dist": 10.0,
            "at": "2026-12-17T10:00:30+00:00"}  # fmt: skip
    tg._track(info, 42)
    return tg, sent


def test_follow_ups_take_profits_then_breakeven(tmp_path, monkeypatch):
    quotes = [{"bid": 104.0, "ask": 104.1}]
    tg, sent = _tg(tmp_path, monkeypatch, quotes)
    now = pd.Timestamp("2026-12-17 12:00", tz="UTC")
    tg.df.loc[tg.df.index[2], "high"] = 105.5  # TP1 (105) on the 10:30 candle
    tg.df.loc[tg.df.index[3] :, "low"] = 95.0  # a pullback past the entry: the signal lives on
    tg.follow(now)
    assert len(sent) == 1 and "TP1 hit: +50 pips" in sent[0][0]
    assert "Keep the stop loss at 90.00 until TP3" in sent[0][0]
    assert sent[0][1] == 42  # a reply under the signal
    tg.follow(now)
    assert len(sent) == 1  # nothing new, nothing repeated
    quotes.append({"bid": 110.0, "ask": 110.1})
    tg.follow(now + pd.Timedelta(minutes=1))
    assert "TP2 hit" in sent[-1][0] and "Move the stop loss" not in sent[-1][0]  # not yet: at TP3
    quotes.append({"bid": 115.0, "ask": 115.1})
    tg.follow(now + pd.Timedelta(minutes=2))
    assert "TP3 hit" in sent[-1][0] and "Move the stop loss to entry (100.00)" in sent[-1][0]
    quotes.append({"bid": 99.9, "ask": 100.0})  # back to the entry
    tg.follow(now + pd.Timedelta(minutes=3))
    assert "breakeven" in sent[-1][0] and tg.state["live"] == []
    r = tg.state["results"][0]
    assert (
        r["pips"] == 60 and r["tp"] == 3
    )  # a fifth at each of TP1, TP2 and TP3 (50, 100, 150), the rest at entry


def test_a_stop_after_tp1_counts_what_was_banked(tmp_path, monkeypatch):
    quotes = [{"bid": 105.0, "ask": 105.1}, {"bid": 89.0, "ask": 89.1}]
    tg, sent = _tg(tmp_path, monkeypatch, quotes[:1])
    now = pd.Timestamp("2026-12-17 12:00", tz="UTC")
    tg.follow(now)
    tg.quote = lambda s: quotes[1]
    tg.follow(now + pd.Timedelta(minutes=1))
    assert "Stop loss hit after TP1: -70 pips" in sent[-1][0]  # 10 banked, four fifths lost 100
    assert tg.state["results"][0]["pips"] == -70


def test_a_signal_from_before_the_change_keeps_its_stop_at_the_entry(tmp_path, monkeypatch):
    quotes = [{"bid": 99.0, "ask": 99.1}]
    tg, sent = _tg(tmp_path, monkeypatch, quotes)
    s = tg.state["live"][0]
    del s["move_at"]
    s["hit"] = 1  # its followers were told to move the stop at TP1
    tg.follow(pd.Timestamp("2026-12-17 12:00", tz="UTC"))
    assert "breakeven" in sent[-1][0]


def test_follow_ups_stop_loss_and_new_signal(tmp_path, monkeypatch):
    quotes = [{"bid": 100.0, "ask": 100.1}]
    tg, sent = _tg(tmp_path, monkeypatch, quotes)
    tg.df.loc[tg.df.index[3], "low"] = 89.0
    tg.follow(pd.Timestamp("2026-12-17 12:00", tz="UTC"))
    assert "Stop loss hit: -100 pips" in sent[-1][0] and tg.state["results"][0]["pips"] == -100
    # a new signal on the same market closes the one before it at the live price
    tg._track({"symbol": "XAUUSD", "side": "SELL", "dir": -1, "entry": 100.0, "stop": 110.0, "dist": 10.0,
               "at": "2026-12-17T12:00:00+00:00"}, 50)  # fmt: skip
    quotes.append({"bid": 96.9, "ask": 97.0})
    tg._track({"symbol": "XAUUSD", "side": "BUY", "dir": 1, "entry": 97.0, "stop": 87.0, "dist": 10.0,
               "at": "2026-12-17T12:30:00+00:00"}, 51)  # fmt: skip
    assert "new signal" in sent[-1][0] and "+30 pips" in sent[-1][0] and sent[-1][1] == 50
    assert [s["msg"] for s in tg.state["live"]] == [51]


def test_weekly_results_post(tmp_path, monkeypatch):
    tg, _ = _tg(tmp_path, monkeypatch, [{"bid": 100.0, "ask": 100.1}])
    tg.state["results"] = [
        {"symbol": "XAUUSD", "side": "BUY", "closed": "2026-12-16T10:00:00+00:00", "pips": 150.0},
        {"symbol": "NAS100", "side": "SELL", "closed": "2026-12-17T10:00:00+00:00", "pips": -40.0},
        {"symbol": "XAUUSD", "side": "SELL", "closed": "2026-12-01T10:00:00+00:00", "pips": 500.0},  # older
    ]
    assert tg.weekly(pd.Timestamp("2026-12-18 20:59", tz="UTC")) is None  # Friday, before 21:00
    msg = tg.weekly(pd.Timestamp("2026-12-18 21:00", tz="UTC"))
    assert "Signals closed: 2" in msg and "Win rate: 50%" in msg and "Net: +150 pips, -40 points" in msg
    assert tg.weekly(pd.Timestamp("2026-12-18 22:00", tz="UTC")) is None  # once a week
    assert "Net: +150 pips, -40 points" in msg and "Worst: NAS100 SELL -40 points" in format_weekly(tg.state["results"][:2], 0, pd.Timestamp("2026-12-12"),
                                                           pd.Timestamp("2026-12-18"))  # fmt: skip


def test_stale_signal_is_not_sent(tmp_path, monkeypatch):
    from apex.config import RiskSettings
    from apex.signals import SignalEngine

    monkeypatch.setenv("APEX_TELEGRAM_TOKEN", "x")
    idx = pd.date_range("2026-12-17 10:00", periods=8, freq="15min", tz="UTC")
    df = pd.DataFrame({"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0}, index=idx)
    sigs = pd.DataFrame({"signal": ["HOLD"] * 6 + ["BUY", "BUY"], "score": 0.7, "atr": 5.0}, index=idx)
    import apex.telegram as tgm

    monkeypatch.setattr(tgm.CHOOSER, "analyse", lambda df, engine, symbol: (sigs, NS(variant="base"), {}))
    monkeypatch.setitem(tgm.NAMES, "base", "Base")
    q = {"bid": 100.0, "ask": 100.1}
    tg = TelegramSignals(lambda s: (df, {}), SignalEngine(("15min",), (1.0,)), RiskSettings(), tmp_path / "t.json",
                         quote=lambda s: q)  # fmt: skip
    now = pd.Timestamp("2026-12-17 12:00", tz="UTC")
    assert tg.check("EURUSD", now) and tg.last_info["entry"] == 100.1
    tg.state["sent"] = {}
    q.update(bid=105.0, ask=110.0)  # spread wider than half the 10-point stop
    assert tg.check("EURUSD", now) is None and "spread" in tg.state["skipped"][0]["why"]
    assert tg.check("EURUSD", now) is None and len(tg.state["skipped"]) == 1  # the run is skipped once


def test_daily_loss_limit(tmp_path):
    from apex.live import LiveAccount

    deals = [NS(type=0, profit=-6.0, commission=0.0, swap=0.0, fee=0.0),
             NS(type=2, profit=500.0, commission=0.0, swap=0.0, fee=0.0)]  # a deposit doesn't count  # fmt: skip
    mt5 = NS(account_info=lambda: NS(balance=294.0, equity=291.0), history_deals_get=lambda a, b: deals)
    live = LiveAccount(tmp_path / "l.json", mt5=mt5)
    # started the day at 300, lost 6 closed + 3 open = 3%
    assert round(live.today_loss_pct(mt5), 2) == 3.0
    a = {"login": 1, "copy": True, "kind": "demo", "tickets": {}, "seen": {"balance": 294.0}}
    live.state["accounts"]["1"] = a
    live._symbol = lambda s, m=None: s
    mt5.symbol_select = lambda s, on: True
    live._open(a, {"symbol": "XAUUSD", "dir": 1, "entry": 100, "stop": 90, "target": 130, "id": "t1", "side": "BUY"},
               mt5)  # fmt: skip
    assert a["tickets"] == {} and "daily loss limit" in live.state["log"][0]["msg"]
    live.configure("1", daily_loss_pct=0)
    assert live.status()["accounts"][0]["daily_loss_pct"] == 0


def test_offline_alert_books_and_cancels(tmp_path, monkeypatch):
    calls = []
    hb = Heartbeat(lambda: "topic", tmp_path / "hb.json",
                   send=lambda url, data=None, method="POST", headers=None: calls.append((method, url, headers)))  # fmt: skip
    assert hb.beat(1000.0)
    assert (
        calls[0][0] == "POST"
        and calls[0][2]["X-Delay"] == "45m"
        and calls[0][1].startswith("https://ntfy.sh/topic/")
    )
    first = calls[0][1]
    hb.beat(1120.0)
    assert calls[1][0] == "POST" and calls[2] == ("DELETE", first, None)  # the old alert is cancelled
    # unhealthy: no beat, so the booked alert goes off
    hb.healthy = lambda: (False, "MetaTrader is not giving prices")
    assert not hb.beat(1240.0) and len(calls) == 3
    # back after an hour: "back online", then beating again
    hb.healthy = None
    hb.beat(1120.0 + 3600)
    assert calls[3][2]["Title"] == "APEX back online" and calls[4][0] == "POST"
    hb.active = lambda: False  # standing by: the other laptop books the alerts
    assert not hb.beat(5000.0)
    monkeypatch.setenv("APEX_OFFLINE_ALERT", "0")
    hb.active = None
    assert not hb.beat(5500.0)


def test_indices_count_points():
    from apex.checks import unit

    assert unit("NAS100") == "points" and unit("ETHUSD", 3000) == "points"
    assert unit("XAUUSD") == "pips" and unit("EURUSD", 1.1) == "pips" and unit("XRPUSD", 2.0) == "pips"


def test_late_copy_stop_move_falls_back_to_a_valid_stop(tmp_path):
    from apex.live import LiveAccount

    sent = []

    class M:
        POSITION_TYPE_BUY, TRADE_ACTION_SLTP, TRADE_RETCODE_DONE = 0, 6, 10009
        pos = NS(ticket=7, symbol="USTEC", type=0, sl=27000.0, tp=27600.0)

        def positions_get(self, ticket=None):
            return [self.pos]

        def symbol_info(self, s):
            return NS(digits=2, trade_stops_level=100, point=0.01)

        def symbol_info_tick(self, s):
            return NS(bid=27300.0, ask=27301.0)

        def order_send(self, req):
            sent.append(req)
            return NS(retcode=10009)

    live = LiveAccount(tmp_path / "l.json", mt5=M())
    # copied late, 115 points above the bot's entry: the shifted stop (27365) would be above the price
    a = {"login": 1, "tickets": {"t1": {"ticket": 7, "offset": 115.0}}}
    live._modify(a, {"id": "t1", "symbol": "NAS100", "stop": 27250.0}, M())
    assert sent[-1]["sl"] == 27250.0 and sent[-1]["tp"] == 27600.0  # the bot's own stop, the TP untouched
    # a normal copy: the shifted stop is used
    a["tickets"]["t1"]["offset"] = 10.0
    M.pos.sl = 27000.0
    live._modify(a, {"id": "t1", "symbol": "NAS100", "stop": 27250.0}, M())
    assert sent[-1]["sl"] == 27260.0
    # never loosened, never past the price: nothing sent
    n = len(sent)
    M.pos.sl = 27280.0
    live._modify(a, {"id": "t1", "symbol": "NAS100", "stop": 27250.0}, M())
    assert len(sent) == n
