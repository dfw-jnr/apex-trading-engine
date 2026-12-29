import numpy as np
import pandas as pd
import pytest

from apex import daily_levels, trial
from apex.autobot import AutoBot, BotBook
from apex.config import RiskSettings
from apex.signals import SignalEngine

BAR = pd.Timedelta("15min")


def walk(n=2600, seed=5) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    c = 3000 + np.cumsum(rng.normal(0, 3, n))
    o = np.r_[3000, c[:-1]]
    w = np.abs(rng.normal(0, 1.5, (2, n)))
    index = pd.date_range("2026-10-05", periods=n, freq="15min", tz="UTC")
    return pd.DataFrame(
        {
            "open": o,
            "high": np.maximum(o, c) + w[0],
            "low": np.minimum(o, c) - w[1],
            "close": c,
            "volume": 1.0,
        },
        index=index,
    )


@pytest.fixture
def setup():
    """Prices, and the first tradable candle of the rule after the start."""
    b = walk()
    s = daily_levels.setups(b, trial.RULES)
    hour = b.index.hour[s["i"]]
    s = s[(s["kind"] == daily_levels.CLOSE) & (s["i"] > 400) & (hour >= 7) & (hour < 20)]
    assert len(s) >= 5
    return b, s.reset_index(drop=True)


def enter(book, b, i, trend, quote=lambda: None):
    return trial.check_entry(
        book, "XAUUSD", b.iloc[: i + 1], trend, b["close"].iloc[i], quote, b.index[i] + BAR
    )


def test_live_signals_are_the_tested_ones(setup):
    b, s = setup
    wanted = {int(r.i): r for r in s.itertuples()}
    for i in sorted({*wanted, *range(400, len(b), 7)}):
        got = [trial.signal(b.iloc[: i + 1], d) for d in (1, -1)]
        r = wanted.get(i)
        assert [bool(x) for x in got] == [bool(r and r.dir == d) for d in (1, -1)]
        if r:
            assert next(x for x in got if x)["stop"] == pytest.approx(r.stop, rel=1e-6)


def test_no_trade_against_the_trend_or_on_another_market(setup):
    b, s = setup
    i, d = int(s.i[0]), int(s.dir[0])
    book = trial.fresh()
    assert enter(book, b, i, -d) == [] and enter(trial.fresh(), b, i, 0) == []
    now = b.index[i] + BAR
    assert trial.check_entry(trial.fresh(), "NAS100", b.iloc[: i + 1], d, 1.0, lambda: None, now) == []


def test_entry_pays_the_spread_and_aims_for_three_times_the_risk(setup):
    b, s = setup
    i, d = int(s.i[0]), int(s.dir[0])
    book, c = trial.fresh(), float(b["close"].iloc[i])
    enter(book, b, i, d, lambda: {"bid": c, "ask": c + 0.2})
    enter(book, b, i, d)  # the same candle again: no second trade
    (t,) = book["open"]
    assert t["entry"] == pytest.approx(c + (0.2 if d > 0 else 0))
    assert (t["target"] - t["entry"]) * d == pytest.approx(3 * (t["entry"] - t["stop"]) * d)


def test_a_signal_missed_while_apex_was_off_is_left_alone(setup):
    b, s = setup
    i, d = int(s.i[0]), int(s.dir[0])
    book = trial.fresh()
    late = b.index[i] + pd.Timedelta("3h")
    assert trial.check_entry(book, "XAUUSD", b.iloc[: i + 1], d, 1.0, lambda: None, late) == []
    assert book["open"] == []


def test_stop_target_and_opposite_signal(setup):
    b, s = setup
    i, d = int(s.i[0]), int(s.dir[0])
    book = trial.fresh()
    enter(book, b, i, d)
    t = dict(book["open"][0])
    after = b.iloc[: i + 3].copy()
    k = after.index[-1]
    after.loc[k, ["high", "low"]] = [max(t["stop"], t["entry"]) + 1, min(t["stop"], t["entry"]) - 1]
    trial.check_exits(book, "XAUUSD", after)
    assert book["open"] == [] and book["closed"][0]["r"] == pytest.approx(-1, abs=0.6)

    j = next(int(r.i) for r in s.itertuples() if r.dir == -d)
    book = trial.fresh()
    enter(book, b, i, d)
    enter(book, b, j, -d)
    assert book["closed"][0]["reason"] == "opposite signal" and book["open"][0]["dir"] == -d
    assert trial.summary(book, {})["trades"] == 1


def bot_at(tmp_path, b, i, monkeypatch, d):
    bars = b.iloc[: i + 2]
    bot = AutoBot(lambda s: (bars, {}), SignalEngine(), RiskSettings(), tmp_path / "b.json")
    calm = SignalEngine().evaluate(bars).assign(signal="HOLD", score_4h=float(d), regime="x")
    choice = type("C", (), {"variant": "rules"})()
    monkeypatch.setattr("apex.autobot.CHOOSER.analyse", lambda *a: (calm, choice, {}))
    monkeypatch.setattr("apex.autobot.market_open", lambda *a: True)
    monkeypatch.setattr("apex.autobot.NEWS.blocked", lambda *a: None)
    bot.configure(enabled=True, symbols=["XAUUSD"])
    bot.trial = True
    return bot, b.index[i] + BAR + pd.Timedelta("1min")


def test_the_trial_never_reaches_an_account_or_the_bots_own_books(setup, tmp_path, monkeypatch):
    b, s = setup
    i, d = int(s.i[0]), int(s.dir[0])
    bot, now = bot_at(tmp_path, b, i, monkeypatch, d)
    sent = []
    bot.mirror = lambda *a, **k: sent.append(a)
    monkeypatch.setattr(bot.guard, "on_trade_closed", lambda pnl: sent.append(pnl))
    bot.step(now)
    snap = bot.snapshot()
    assert len(snap["trials"][0]["open"]) == 1 and snap["open"] == []
    t = bot.state["trial"]["open"][0]
    t["stop"] = t["entry"] + d * 1e-6  # stopped out at the next look
    t["time"] = (now - pd.Timedelta("1h")).isoformat()
    monkeypatch.setattr("apex.trial.settle", lambda *a: (t["entry"] - d, "stop loss", int(now.timestamp())))
    bot.step(now)
    bot.mirror_open_trades()
    assert len(bot.state["trial"]["closed"]) == 1
    assert sent == [] and bot.state["balance"] == 10_000 and bot.state["closed"] == []
    bot.reset()
    assert len(bot.state["trial"]["closed"]) == 1


def test_a_broken_trial_does_not_stop_the_bot(setup, tmp_path, monkeypatch):
    b, s = setup
    bot, now = bot_at(tmp_path, b, int(s.i[0]), monkeypatch, 1)
    monkeypatch.setattr("apex.trial.signal", lambda *a: 1 / 0)
    bot.step(now)
    assert "error" not in bot.status["XAUUSD"] or bot.status["XAUUSD"]["error"] is None
    assert bot.status["XAUUSD"]["signal"] == "HOLD"


def test_other_peoples_bots_have_no_trial(tmp_path):
    book = BotBook(tmp_path / "bots", tmp_path / "o.json", "owner",
                   lambda p, a: AutoBot(None, SignalEngine(), RiskSettings(), p))  # fmt: skip
    assert book.owner.snapshot()["trials"] == [] and "trial" not in book.owner.state
