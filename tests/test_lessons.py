"""The trade diary, and the lessons the bot draws from it (practice only)."""

from types import SimpleNamespace

import numpy as np
import pandas as pd

from apex import lessons
from apex.autobot import AutoBot
from apex.config import RiskSettings
from apex.data import generate_sample
from apex.diary import Diary, bot_rows, broker_rows, practice_rows, telegram_rows
from apex.lessons import Learner, Older, compare, decide, replay, work_out
from apex.signals import SignalEngine

T0 = pd.Timestamp("2026-12-20 08:00", tz="UTC")


def _trade(i, r, symbol="BTCUSD", score=0.3, **more):
    """A closed bot trade risking 10."""
    at = T0 + pd.Timedelta(hours=i)
    return {"id": f"t{i}", "symbol": symbol, "side": "BUY", "dir": 1, "strategy": "Indicator rules", "entry": 100.0,
            "stop": 99.0, "stop0": 95.0, "volume": 2.0, "usd": 1.0, "pnl": 10.0 * r, "score": score, "exit": 1.0,
            "time": at.isoformat(), "exit_time": (at + pd.Timedelta(minutes=30)).isoformat(), **more}  # fmt: skip


def _old(r_weak, r_strong, n=200):
    """Older trades at 30% and at 70% confidence, with these average results in the older and the newer part."""
    out = []
    for i in range(n):
        part = i >= 0.7 * n
        for score, r in ((0.3, r_weak[part]), (0.7, r_strong[part])):
            when = (T0 - pd.Timedelta(days=300) + pd.Timedelta(hours=i)).isoformat()
            out.append(["rules", "BUY", score, when, "trending", r])
    return {"BTCUSD": out}


LOSING = [-1, -1, -1, 1] * 6
WEAK = ("rules", "confidence", "under 50%")


def _lesson(rows, old, group=WEAK):
    return next(x for x in work_out(rows, Older(old)) if tuple(x["group"]) == group)


def test_the_diary_keeps_wins_and_losses_once_and_survives_a_cut_line(tmp_path):
    d = Diary(tmp_path / "diary.jsonl")
    rows = bot_rows({"closed": [_trade(0, 2), _trade(1, -1), {**_trade(2, 1), "voided": True}]})
    assert [r["r"] for r in rows] == [2.0, -1.0]
    assert (d.add(rows), d.add(rows)) == (2, 0)
    with d.path.open("a") as f:
        f.write('{"key": "bot:cut')
    again = Diary(d.path)
    assert again.add(bot_rows({"closed": [_trade(1, -1), _trade(3, 1)]})) == 1
    assert [r["key"] for r in Diary(d.path).rows or again.rows] == ["bot:t0", "bot:t1", "bot:t3"]


def test_practice_trades_count_once_and_not_while_the_bot_still_has_them():
    doc = {"closed": [
        {**_trade(0, 1), "by": "bot", "time": 1797462394, "exitTime": 1797469200},
        {**_trade(1, 1), "by": "bot", "time": 1797462394, "exitTime": 1797469200},
        {"id": "me", "by": "you", "symbol": "XAUUSD", "dir": -1, "entry": 1.0, "volume": 1, "pnl": -5.0,
         "time": 1797462394000, "exitTime": 1797469200000},
        {"id": "odd"},
    ]}  # fmt: skip
    rows = practice_rows(doc, running={"t1"})
    assert [r["key"] for r in rows] == ["bot:t0", "you:me"]
    assert rows[1]["open"] == rows[0]["open"] and rows[1]["r"] is None and rows[1]["side"] == "SELL"


def test_broker_copies_name_the_bot_trade_and_a_part_closed_one_waits():
    def deal(pos, entry, type_, comment="", magic=7):
        return SimpleNamespace(position_id=pos, entry=entry, type=type_, comment=comment, magic=magic, time=1000 + entry,
                               symbol="XAUUSDm", price=10.0, volume=0.1, profit=3.0 * entry, commission=0.0, swap=0.0)  # fmt: skip

    deals = [deal(1, 0, 0, "APEX bot abc123"), deal(1, 1, 1, "[sl]"), deal(2, 0, 0), deal(2, 1, 1)]
    acc = {"login": 5, "kind": "demo", "deals": deals, "positions": [SimpleNamespace(identifier=2, ticket=2)]}
    (row,) = broker_rows([acc], 7)
    assert (row["key"], row["copy_of"], row["by"], row["pnl"]) == ("broker:5:1", "abc123", "APEX", 3.0)


def test_telegram_results_from_before_and_after_the_change():
    old = {"symbol": "BTCUSD", "side": "BUY", "sent": T0.isoformat(), "closed": T0.isoformat(), "pips": 5,
           "unit": "points", "outcome": "stop loss", "tp": 0}  # fmt: skip
    rows = telegram_rows(
        {"results": [old, {**old, "sent": "2026-12-21", "r": 1.5, "strategy": "Indicator rules"}]}
    )
    assert [r["r"] for r in rows] == [None, 1.5]
    assert rows[1]["strategy"] == "Indicator rules" and rows[0]["reason"] == "stop loss"


def test_a_losing_group_is_a_lesson_only_when_older_prices_agree_twice():
    rows = bot_rows({"closed": [_trade(i, r) for i, r in enumerate(LOSING)]})
    assert _lesson(rows, _old((-0.2, -0.1), (0.1, 0.1)))["action"] == "skip"
    assert _lesson(rows, _old((-0.2, 0.1), (0.1, 0.1)))["action"] is None  # the newest part disagrees
    assert (
        _lesson(rows, _old((-0.2, -0.2), (-0.3, -0.3)))["action"] is None
    )  # nothing special: all of it loses
    assert _lesson(rows, _old((-0.2, -0.1), (0.1, 0.1), n=50))["action"] is None  # too few older trades
    assert _lesson(rows, {})["action"] is None
    assert not work_out(rows[:19], Older(_old((-0.2, -0.1), (0.1, 0.1))))  # too few of its own


def test_wins_are_learned_from_too_and_a_lesson_goes_when_the_trades_turn():
    wins = [_trade(i, r, score=0.7) for i, r in enumerate([2, 2, -1] * 8)]
    strong, old = ("rules", "confidence", "60% or more"), _old((-0.2, -0.1), (0.1, 0.2))
    assert _lesson(bot_rows({"closed": wins}), old, strong)["action"] == "more"
    turned = wins + [_trade(100 + i, -1, score=0.7) for i in range(30)]
    assert _lesson(bot_rows({"closed": turned}), old, strong)["action"] is None


def test_deciding_and_comparing_on_the_same_trades():
    found = [{"group": list(WEAK), "text": "weak", "action": "skip"},
             {"group": ["rules", "market", "BTCUSD"], "text": "btc", "action": "more"}]  # fmt: skip
    weak, strong = _trade(0, -1), _trade(1, 2, score=0.7)
    assert decide(found, weak, None, T0) == {"size": 0, "why": ["weak"]}
    assert decide(found, strong, None, T0) == {"size": 1.5, "why": ["btc"]}
    assert decide(found, _trade(2, 1, "XAUUSD", 0.7), None, T0)["size"] == 1
    closed = [{**t, "lesson": decide(found, t, None, T0)} for t in (weak, strong)]
    c = compare(
        bot_rows({"closed": [*closed, _trade(3, 5)]})
    )  # the last is from before the lessons: not counted
    assert (c["plain"]["total_r"], c["learned"]["total_r"], c["skipped"]) == (1.0, 3.0, 1)
    assert c["plain"]["balance"] == round(10_000 * 0.99 * 1.02, 2) and c["learned"]["balance"] == 10_300


def test_replay_pays_the_spread_and_takes_stop_target_and_opposite_signal():
    idx = pd.date_range("2026-01-01", periods=8, freq="15min", tz="UTC")
    c = [100, 100, 104, 100, 100, 97, 100, 100]
    bars = pd.DataFrame({"open": [100, 100, 100, 100, 100, 100, 100, 100], "close": c}, index=idx).astype(
        float
    )
    bars["high"], bars["low"] = bars[["open", "close"]].max(axis=1), bars[["open", "close"]].min(axis=1)
    sigs = pd.DataFrame({"signal": ["BUY", "HOLD", "HOLD", "HOLD", "BUY", "HOLD", "SELL", "HOLD"], "score": 0.4, "atr": 1.0},
                        index=idx)  # fmt: skip
    risk = RiskSettings(stop_atr_multiple=2.0, reward_risk_ratio=1.5)
    got = replay(bars, sigs, risk, 0.5)
    assert [(i, d, round(r, 2)) for i, d, _, r in got] == [(0, 1, 1.5), (4, 1, -1.0)]
    sigs["signal"] = ["BUY", "SELL"] + ["HOLD"] * 6
    flat = bars.assign(open=100.0, high=100.1, low=99.9, close=100.0)
    assert [round(r, 2) for *_, r in replay(flat, sigs, risk, 0.5)] == [-0.25]  # only the spread was lost


def _bot(tmp_path, df, name, learner=None):
    seen = []
    bot = AutoBot(lambda s: (df, {}), SignalEngine(("15min", "1h", "4h"), (0.5, 0.3, 0.2), 0.25), RiskSettings(),
                  tmp_path / name)  # fmt: skip
    bot.mirror = lambda event, t, **kw: seen.append((event, dict(t)))
    bot.learner = learner
    bot.configure(enabled=True, symbols=["DEMO:X"])
    return bot, seen


def test_lessons_never_change_what_the_bot_trades_or_hands_to_the_copier(tmp_path, monkeypatch):
    from apex import autobot

    df = generate_sample(bars=3000, seed=1)
    sigs = SignalEngine().evaluate(df).assign(regime="trending", ml_score=np.nan)
    monkeypatch.setattr(autobot.CHOOSER, "analyse", lambda d, e, s: (
        sigs[sigs.index <= d.index[-1]], SimpleNamespace(variant="rules"), {}))  # fmt: skip
    learner = Learner(tmp_path, SignalEngine(), RiskSettings())
    learner.lessons = [{"group": ["rules", "market", "DEMO:X"], "text": "all of it", "action": "skip"}]
    plain, a = _bot(tmp_path, df, "a.json")
    taught, b = _bot(tmp_path, df, "b.json", learner)
    for end in range(1500, 1900, 4):
        part, now = df.iloc[:end], df.index[end - 1] + pd.Timedelta("15min")
        for bot in (plain, taught):
            bot.fetch = lambda s, part=part: (part, {})
            bot.step(now)
    assert len(a) > 3

    def same(events):
        return [
            (e, {k: v for k, v in t.items() if k not in ("id", "seen", "lesson", "stop_at")})
            for e, t in events
        ]

    assert same(a) == same(b)
    assert all(t["lesson"]["size"] == 0 and t["seen"]["mood"] == "trending" for e, t in b if e == "open")
    learner.bot = taught
    learner.step()
    assert learner.summary()["skipped"] == learner.summary()["plain"]["trades"] > 0
    assert learner.summary()["learned"]["balance"] == 10_000


def test_a_failing_learner_never_stops_a_trade(tmp_path, monkeypatch):
    from apex import autobot

    df = generate_sample(bars=3000, seed=1)
    sigs = SignalEngine().evaluate(df).assign(regime="trending")
    last = sigs.index[sigs["signal"] == "BUY"][-1]
    df, sigs = df.loc[:last], sigs.loc[:last]
    monkeypatch.setattr(
        autobot.CHOOSER, "analyse", lambda d, e, s: (sigs, SimpleNamespace(variant="rules"), {})
    )

    class Broken:
        summary = staticmethod(dict)

        def stamp(self, *_):
            raise RuntimeError("boom")

    bot, seen = _bot(tmp_path, df, "c.json", Broken())
    bot.step(last + pd.Timedelta("15min"))
    assert [e for e, _ in seen] == ["open"]


def test_a_round_goes_through_older_prices_from_before_the_first_trade_only(tmp_path):
    df = generate_sample(bars=6000, seed=2)
    start = df.index[5000]
    t = {**_trade(0, 1), "time": start.isoformat(), "exit_time": (start + pd.Timedelta("1h")).isoformat()}
    import threading

    bot = SimpleNamespace(lock=threading.RLock(), state={"open": [], "closed": [t]})
    learner = Learner(
        tmp_path, SignalEngine(), RiskSettings(), bot=bot, history=lambda s: df, spread=lambda s, p: 0.1
    )
    learner.step()
    old = learner._old["BTCUSD"]["trades"]
    assert old and max(x[3] for x in old) < start.isoformat()
    assert learner.summary()["recorded"]["bot"] == 1 and learner.summary()["markets_checked"] == 1
    fresh = Learner(tmp_path, SignalEngine(), RiskSettings(), bot=bot, history=lambda s: 1 / 0)
    fresh.step()  # kept on disk: no need to go through them again
    assert fresh.summary()["markets_checked"] == 1
    fresh.active = lambda: False
    bot.state["closed"].append(_trade(9, 1))
    fresh.step()
    assert len(fresh.diary.rows) == 1  # the standby laptop writes nothing


def test_every_group_has_words():
    for g in lessons.groups("rules", "XAUUSD", "SELL", 0.55, T0, "ranging"):
        assert lessons.words(g).startswith("Indicator rules trades ")


def test_the_bot_page_and_the_diary_download(tmp_path, monkeypatch):
    from apex.api import create_app
    from apex.config import Settings

    monkeypatch.setenv("APEX_DATA_DIR", str(tmp_path))
    app = create_app(Settings(data_dir=str(tmp_path)))
    app.config["LEARNER"].diary.add(bot_rows({"closed": [_trade(0, 2)]}))
    c = app.test_client()
    assert c.get("/api/bot").get_json()["learning"] == {"ready": False}
    r = c.get("/api/diary.csv")
    assert r.mimetype == "text/csv" and b"BTCUSD" in r.data
