import pandas as pd

from apex.autobot import AutoBot
from apex.config import RiskSettings
from apex.hours import is_crypto, market_open
from apex.signals import SignalEngine

FRI_2059 = pd.Timestamp("2026-12-18 20:59", tz="UTC")  # a Friday
FRI_2100 = pd.Timestamp("2026-12-18 21:00", tz="UTC")
SAT = pd.Timestamp("2026-12-19 12:00", tz="UTC")
SUN_2159 = pd.Timestamp("2026-12-20 21:59", tz="UTC")
SUN_2200 = pd.Timestamp("2026-12-20 22:00", tz="UTC")


def test_weekend_hours():
    assert market_open("EURUSD", FRI_2059)
    for t in (FRI_2100, SAT, SUN_2159):
        for s in ("EURUSD", "XAUUSD", "NAS100", "USOIL"):
            assert not market_open(s, t)
    assert market_open("XAUUSD", SUN_2200)
    assert market_open("XAUUSD", pd.Timestamp("2026-12-21 03:00"))  # naive times count as GMT


def test_crypto_never_closes():
    assert is_crypto("BTCUSD") and is_crypto("DOGEUSD") and not is_crypto("USDCAD")
    assert market_open("BTCUSD", SAT) and market_open("ETHUSD", SUN_2159)
    assert market_open("DEMO:EURUSD", SAT)


def test_bot_waits_for_the_market_to_open(tmp_path, trending):
    # The same closed-candle signal: no trade while the market is shut, then the bot trades by itself.
    bars = trending.copy()
    bars.index = bars.index - bars.index[-1] + (SAT - pd.Timedelta("16min"))
    bot = AutoBot(
        fetch=lambda s: (bars, {}), engine=SignalEngine(), risk=RiskSettings(), path=tmp_path / "b.json"
    )
    bot.configure(enabled=True, symbols=["TREND"])
    bot.step(SAT)
    snap = bot.snapshot()
    assert snap["open"] == [] and snap["markets"]["TREND"].get("closed")

    bars.index = bars.index - bars.index[-1] + (SUN_2200 - pd.Timedelta("16min"))
    bot.step(SUN_2200)
    snap = bot.snapshot()
    assert len(snap["open"]) == 1 and not snap["markets"]["TREND"].get("closed")


def test_telegram_skips_closed_markets(tmp_path, monkeypatch):
    from apex.telegram import TelegramSignals

    monkeypatch.setenv("APEX_TELEGRAM_TOKEN", "x")
    tg = TelegramSignals(None, None, None, tmp_path / "t.json")
    tg.state = {"sent": {"XAUUSD": "a", "BTCUSD": "a"}, "chat": None}
    checked = []
    monkeypatch.setattr(tg, "check", lambda sym, now, update=False: checked.append(sym))
    monkeypatch.setattr(tg, "send", lambda text: True)
    monkeypatch.setattr(TelegramSignals, "symbols", property(lambda self: ["XAUUSD", "BTCUSD"]))
    tg.step(SAT)
    assert checked == ["BTCUSD"]


def test_telegram_remembers_each_post(tmp_path, monkeypatch):
    from apex import telegram
    from apex.telegram import TelegramSignals

    monkeypatch.setenv("APEX_TELEGRAM_TOKEN", "x")
    monkeypatch.setenv("APEX_TELEGRAM_CHAT", "1")
    ids = iter(range(100, 500))
    monkeypatch.setattr(
        telegram, "_api", lambda token, method, params=None: {"ok": True, "result": {"message_id": next(ids)}}
    )
    tg = TelegramSignals(None, None, None, tmp_path / "t.json")
    assert tg.send("NAS100 - BUY update") == 100
    assert tg.state["posts"][-1]["id"] == 100 and tg.state["posts"][-1]["text"].startswith("NAS100")
    for _ in range(310):
        tg.send("x")
    assert len(tg.state["posts"]) == 300
