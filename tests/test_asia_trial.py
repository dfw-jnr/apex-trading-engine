import numpy as np
import pandas as pd
import pytest

from apex import asia_gap, asia_trial, trial
from apex.autobot import AutoBot
from apex.config import RiskSettings
from apex.signals import SignalEngine

BAR = pd.Timedelta("15min")


def walk(n=6000, seed=1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    c = 3000 + np.cumsum(rng.standard_t(3, n))
    o = np.r_[3000, c[:-1]]
    w = np.abs(rng.normal(0, 0.3, (2, n)))
    index = pd.date_range("2026-09-01", periods=n, freq="15min", tz="UTC")
    rows = {"open": o, "high": np.maximum(o, c) + w[0], "low": np.minimum(o, c) - w[1], "close": c}
    return pd.DataFrame(rows, index=index).assign(volume=1.0)


@pytest.fixture(scope="module")
def prices():
    """Prices and the rule's tradable setups in them."""
    b = walk()
    good = []
    for s in asia_gap.setups(b):
        e = b["close"].iloc[s.i]
        risk = (e - s.stop) * s.dir
        if s.i > 400 and s.eq_ok and (s.gap4 - e) * s.dir >= 0.6 * risk:
            good.append(s)
    assert len(good) >= 3
    return b, good


def enter(book, b, i, quote=lambda: None, symbol="XAUUSD"):
    return asia_trial.check_entry(
        book, symbol, b.iloc[: i + 1], 0.0, float(b["close"].iloc[i]), quote, b.index[i] + BAR
    )


def test_live_signals_are_the_tested_ones(prices):
    b, _ = prices
    wanted = {s.i: s for s in asia_gap.setups(b) if s.eq_ok and np.isfinite(s.gap4) and s.i > 400}
    for i in sorted({*wanted, *range(4000, 4200)}):
        got, s = asia_trial.signal(b.iloc[: i + 1]), wanted.get(i)
        assert bool(got) == bool(s)
        if s:
            assert got == {"dir": s.dir, "stop": pytest.approx(s.stop), "target": pytest.approx(s.gap4)}


def test_a_trade_pays_the_spread_and_only_one_a_night(prices):
    b, good = prices
    s = good[0]
    book, c = trial.fresh(), float(b["close"].iloc[s.i])
    enter(book, b, s.i, lambda: {"bid": c, "ask": c + 0.1})
    (t,) = book["open"]
    assert (t["dir"], t["target"]) == (s.dir, pytest.approx(s.gap4))
    assert t["entry"] == pytest.approx(c + (0.1 if s.dir > 0 else 0))
    book["open"], book["closed"], book["last"] = [], [{**t, "r": 1.0}], {}
    assert enter(book, b, s.i) == [] and book["open"] == []  # tonight's trade is done
    assert enter(trial.fresh(), b, s.i, symbol="BTCUSD") and not enter(trial.fresh(), b, s.i, symbol="NAS100")


def test_a_wide_spread_or_an_old_candle_means_no_trade(prices):
    b, good = prices
    i, c = good[0].i, float(b["close"].iloc[good[0].i])
    assert enter(trial.fresh(), b, i, lambda: {"bid": c, "ask": c + 50}) == []
    late = b.index[i] + pd.Timedelta("2h")
    assert asia_trial.check_entry(trial.fresh(), "XAUUSD", b.iloc[: i + 1], 0, c, lambda: None, late) == []


@pytest.mark.parametrize("day, end", [("2026-07-01", "20:45"), ("2026-12-01", "21:45")])
def test_the_last_exit_is_1645_new_york_the_next_day(day, end):
    evening = pd.Timestamp(f"{day} 21:00", tz="America/New_York")
    after_midnight = evening + pd.Timedelta("3h")
    next_day = pd.Timestamp(day) + pd.Timedelta(days=1)
    for x in (evening, after_midnight):
        assert asia_trial.last_exit(x.tz_convert("UTC")) == pd.Timestamp(f"{next_day.date()} {end}", tz="UTC")


@pytest.mark.parametrize("d", [1, -1])
def test_closed_at_the_end_of_the_day_even_when_seen_later(d):
    b = walk(400)
    b[["open", "high", "low", "close"]] = 3000.0
    entered = pd.Timestamp("2026-09-01 20:30", tz="America/New_York").tz_convert("UTC")
    end = asia_trial.last_exit(entered)
    b.loc[b.index[b.index < end][-1], ["high", "close"]] = 3004.0
    b.loc[b.index >= end, ["low", "close"]] = 2000.0  # what happens later doesn't count
    book = trial.fresh()
    trial.enter(book, "XAUUSD", d, 3000.0, 3000.0 - 10 * d, 3000.0 + 90 * d, 0.5, entered, asia_trial.NAME)
    assert asia_trial.check_exits(book, "XAUUSD", b[b.index < end], end - pd.Timedelta("1min")) == []
    asia_trial.check_exits(book, "XAUUSD", b, end + pd.Timedelta("9h"))
    (t,) = book["closed"]
    assert t["reason"] == "end of the day" and pd.Timestamp(t["exit_time"]) == end
    assert t["r"] == pytest.approx(0.4 if d > 0 else -0.45)


def test_it_never_reaches_an_account_or_the_bots_own_books(prices, tmp_path, monkeypatch):
    b, good = prices
    s = good[0]
    bars = b.iloc[: s.i + 2]
    bot = AutoBot(lambda _: (bars, {}), SignalEngine(), RiskSettings(), tmp_path / "b.json")
    calm = SignalEngine().evaluate(bars).assign(signal="HOLD", score_4h=0.0, regime="x")
    choice = type("C", (), {"variant": "rules"})()
    monkeypatch.setattr("apex.autobot.CHOOSER.analyse", lambda *a: (calm, choice, {}))
    monkeypatch.setattr("apex.autobot.market_open", lambda *a: True)
    monkeypatch.setattr("apex.autobot.NEWS.blocked", lambda *a: None)
    bot.configure(enabled=True, symbols=["BTCUSD"])
    bot.trial, sent = True, []
    bot.mirror = lambda *a, **k: sent.append(a)
    now = b.index[s.i] + BAR + pd.Timedelta("1min")
    bot.step(now)
    snap = bot.snapshot()
    assert [len(t["open"]) for t in snap["trials"][:2]] == [0, 1] and snap["open"] == []
    bars = b.iloc[: s.i + 200]
    bot.step(now + pd.Timedelta("48h"))
    bot.mirror_open_trades()
    first = snap["trials"][1]["open"][0]["id"]
    assert [t["id"] for t in bot.state["asia_trial"]["closed"]] == [first]
    assert sent == [] and bot.state["balance"] == 10_000 and bot.state["closed"] == []
    bot.reset()
    assert len(bot.state["asia_trial"]["closed"]) == 1
