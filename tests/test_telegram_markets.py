"""Telegram's markets are the ones ticked in the owner's bot."""

from types import SimpleNamespace as NS

import pandas as pd
import pytest

import apex.telegram as tgm
from apex.config import RiskSettings
from apex.signals import SignalEngine
from apex.telegram import TelegramSignals

NOW = pd.Timestamp("2026-12-17 12:00", tz="UTC")
MINUTE = pd.Timedelta("1min")


@pytest.fixture
def group(tmp_path, monkeypatch):
    """(the signals, the ticked markets, what was posted); every market shows a BUY since 11:30."""
    monkeypatch.setenv("APEX_TELEGRAM_TOKEN", "x")
    idx = pd.date_range("2026-12-17 10:00", periods=8, freq="15min", tz="UTC")
    df = pd.DataFrame({"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0}, index=idx)
    sigs = pd.DataFrame({"signal": ["HOLD"] * 6 + ["BUY", "BUY"], "score": 0.7, "atr": 5.0}, index=idx)
    monkeypatch.setattr(tgm.CHOOSER, "analyse", lambda df, engine, symbol: (sigs, NS(variant="base"), {}))
    monkeypatch.setitem(tgm.NAMES, "base", "Base")
    monkeypatch.setattr(tgm, "market_open", lambda s, now: s not in shut)
    monkeypatch.setattr(tgm.NEWS, "blocked", lambda *a: None)
    ticked, posted, shut = ["XAUUSD", "NAS100"], [], set()
    tg = TelegramSignals(lambda s: (df, {}), SignalEngine(("15min",), (1.0,)), RiskSettings(), tmp_path / "t.json",
                         quote=lambda s: {"bid": 100.0, "ask": 100.1}, markets=lambda: ticked)  # fmt: skip
    monkeypatch.setattr(tg, "send", lambda text, reply_to=None: posted.append(text.split("\n")[0]) or 99)
    tg.shut, tg.sigs = shut, sigs
    tg.step(NOW)
    assert posted == []  # the first look ever: signals from before are not sent
    return tg, ticked, posted


def test_a_ticked_market_joins_its_signal_once(group):
    tg, ticked, posted = group
    ticked.append("EURUSD")
    tg.step(NOW + MINUTE)
    tg.step(NOW + 2 * MINUTE)
    assert len(posted) == 1 and "EURUSD - BUY" in posted[0]
    assert [s["symbol"] for s in tg.state["live"]] == ["EURUSD"]
    ticked.remove("EURUSD")
    tg.step(NOW + 3 * MINUTE)
    ticked.append("EURUSD")  # unticked by mistake and back: the same signal isn't sent twice
    tg.step(NOW + 4 * MINUTE)
    assert len(posted) == 1


def test_an_unticked_market_gets_no_new_signal_but_the_sent_one_is_followed(group, monkeypatch):
    tg, ticked, posted = group
    ticked.append("EURUSD")
    tg.step(NOW + MINUTE)
    ticked.remove("EURUSD")
    tg.sigs["signal"] = ["HOLD"] * 7 + ["SELL"]
    tg.step(NOW + 2 * MINUTE)
    assert len(posted) == 3 and not any("EURUSD - SELL" in p for p in posted)  # gold and Nasdaq only
    tg.quote = lambda s: {"bid": 1.0, "ask": 1.1} if s == "EURUSD" else {"bid": 100.0, "ask": 100.1}
    tg.step(NOW + 3 * MINUTE)
    assert "EURUSD" not in [s["symbol"] for s in tg.state["live"]]
    assert [r["symbol"] for r in tg.state["results"]] == ["EURUSD"]


def test_a_market_ticked_while_shut_joins_when_it_opens(group):
    tg, ticked, posted = group
    tg.shut.add("US30")
    ticked.append("US30")
    tg.step(NOW + MINUTE)
    assert posted == []
    tg.reload()  # a restart in between
    tg.shut.clear()
    tg.step(NOW + 2 * MINUTE)
    assert len(posted) == 1 and "US30 - BUY" in posted[0]


def test_nothing_ticked_means_nothing_posted(group):
    tg, ticked, posted = group
    ticked.clear()
    tg.sigs["signal"] = ["HOLD"] * 7 + ["SELL"]
    tg.step(NOW + MINUTE)
    assert posted == [] and tg.symbols == []


def test_a_new_signal_the_same_way_leaves_the_running_one_alone(group):
    tg, ticked, posted = group
    ticked.append("EURUSD")
    tg.step(NOW + MINUTE)
    (first,) = tg.state["live"]
    tg.sigs["signal"] = ["BUY"] * 5 + ["HOLD"] + ["HOLD", "BUY"]  # a new BUY while the first still runs
    tg.step(NOW + 2 * MINUTE)
    assert [s for s in tg.state["live"] if s["symbol"] == "EURUSD"] == [first]
    assert sum("EURUSD" in p for p in posted) == 1
    tg.sigs["signal"] = ["HOLD"] * 6 + ["SELL", "SELL"]  # the other way: replaced
    tg.step(NOW + 3 * MINUTE)
    assert [s["side"] for s in tg.state["live"] if s["symbol"] == "EURUSD"] == ["SELL"]
