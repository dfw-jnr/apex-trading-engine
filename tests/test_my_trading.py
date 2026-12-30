"""Your own trading: results from MetaTrader's deals, guardrails (warnings only), challenge mode,
plain-words news, the store and the web endpoints."""

from types import SimpleNamespace as NS

import numpy as np
import pandas as pd

from apex import headlines, mytrades, plainnews, setupmemory
from apex.api import create_app
from apex.config import Settings
from apex.data import generate_sample
from apex.signals import SignalEngine

DAY = 86400
T0 = 1_798_000_000 - 1_798_000_000 % DAY  # a GMT midnight


def deal(pos, t, kind, entry, price, profit=0.0, magic=0, symbol="XAUUSD", volume=0.1):
    return NS(
        position_id=pos,
        time=t,
        type=kind,
        entry=entry,
        price=price,
        profit=profit,
        commission=0.0,
        swap=0.0,
        fee=0.0,
        magic=magic,
        symbol=symbol,
        volume=volume,
    )


def sample_deals():
    return [
        deal(0, T0 - 5, 2, 0, 0, profit=300.0),  # a deposit: not a trade
        deal(1, T0 + 3600, 0, 0, 2000.0),
        deal(1, T0 + 7200, 1, 1, 2010.0, profit=10.0),
        deal(2, T0 + 8000, 1, 0, 2010.0),
        deal(2, T0 + 8600, 0, 1, 2015.0, profit=-5.0),
        deal(3, T0 + 9000, 0, 0, 2015.0, magic=270_027),
        deal(3, T0 + 9900, 1, 1, 2005.0, profit=-10.0),
    ]


def test_deals_become_trades_split_by_who_placed_them():
    trades = mytrades.trades_from_deals(sample_deals(), 270_027)
    assert [t["id"] for t in trades] == [1, 2, 3]
    assert trades[0]["side"] == "BUY" and trades[0]["pnl"] == 10.0 and trades[0]["minutes"] == 60
    assert trades[1]["side"] == "SELL" and trades[2]["by"] == "APEX" and trades[0]["by"] == "you"
    s = mytrades.summary([t for t in trades if t["by"] == "you"])
    assert s["trades"] == 2 and s["win_rate_pct"] == 50 and s["result"] == 5.0 and s["profit_factor"] == 2.0


def trade(o, c, pnl, side="BUY", entry=100.0, exit=99.0, symbol="XAUUSD"):
    return {"open": T0 + o, "close": T0 + c, "pnl": pnl, "side": side, "entry": entry, "exit": exit, "symbol": symbol}  # fmt: skip


def test_habits_split_trades_by_session_hold_and_what_came_before():
    rows = [
        trade(3600, 7200, -5.0),  # Asia, first of the day
        trade(7500, 7800, -4.0),  # 5 minutes after that loss
        trade(9 * 3600, 15 * 3600, 6.0),  # London, later after a loss, held 6 hours
        trade(16 * 3600, 16 * 3600 + 60, 1.0),  # New York, after a win
        trade(DAY + 60, DAY + 120, 2.0),  # a new day starts again
    ]
    h = mytrades.habits(rows)
    assert [(g["key"], g["result"]) for g in h["session"]] == [
        ("Asia", -7.0),
        ("London", 6.0),
        ("New York", 1.0),
    ]
    assert {g["key"]: g["trades"] for g in h["before"]} == {
        "First of the day": 2, "Within 15 min of a loss": 1, "Later after a loss": 1, "After a win": 1}  # fmt: skip
    assert {g["key"]: g["trades"] for g in h["number"]} == {"1st": 2, "2nd": 1, "3rd": 1, "4th and later": 1}
    assert h["hold"][0]["key"] == "Under 15 min" and h["hold"][-1]["key"] == "4 to 24 hours"
    assert mytrades.habits([]) == {"session": [], "hold": [], "before": [], "number": []}


def test_losers_that_were_winning_first():
    idx = pd.date_range(pd.Timestamp(T0, unit="s", tz="UTC"), periods=12, freq="5min")
    df = pd.DataFrame({"high": 100.2, "low": 99.8}, index=idx)
    df.loc[idx[3], "high"] = 101.5
    rows = [
        trade(60, 3000, -10.0),  # was 1.5 up, lost 1
        trade(1500, 3000, -7.0),  # opened after the high: never ahead
        trade(60, 3000, -3.0, side="SELL", exit=101.0),  # only 0.2 ahead
        trade(-9000, 3000, -2.0),  # older than the prices: left out
        trade(60, 3000, 8.0, exit=101.0),
    ]
    assert mytrades.turned(rows, lambda s: df) == {"losers": 4, "seen": 3, "turned": 1, "cost": 10.0}
    assert mytrades.turned(rows, lambda s: 1 / 0)["seen"] == 0


def test_guardrails_warn_and_never_act():
    trades = [{"by": "you", "close": T0 + 100 * i, "pnl": -10.0} for i in range(1, 4)]
    w = mytrades.guard_check(
        trades, {"daily_loss": 25, "max_trades": 3, "cool_minutes": 15, "max_losses_in_row": 3}, T0 + 400
    )
    assert {x["rule"] for x in w} == {"daily_loss", "max_trades", "cool_down", "losses_in_row"}
    assert mytrades.guard_check(trades, {"on": False}, T0 + 400) == []
    assert mytrades.guard_check(trades, {}, T0 + DAY + 10) == []  # a new day


def test_challenge_passes_fails_and_runs():
    rule = mytrades.CHALLENGES["ftmo-2step"]
    win = [{"close": T0 + i * DAY, "pnl": 300.0} for i in range(4)]
    assert mytrades.challenge_check(win, rule, 10_000, T0 - 1, T0 + 5 * DAY)["status"] == "passed"
    bad_day = [{"close": T0 + 10, "pnl": -300.0}, {"close": T0 + 20, "pnl": -250.0}]
    r = mytrades.challenge_check(bad_day, rule, 10_000, T0 - 1, T0 + DAY)
    assert r["status"] == "failed" and "daily loss" in r["why"]
    r = mytrades.challenge_check(win[:2], rule, 10_000, T0 - 1, T0 + 3 * DAY)
    assert r["status"] == "running" and r["progress_pct"] == 60.0


def test_plain_news_explains_and_warns():
    now = pd.Timestamp("2026-12-30 13:00", tz="UTC")
    events = [
        {
            "title": "Non-Farm Employment Change",
            "currency": "USD",
            "impact": "High",
            "time": now + pd.Timedelta(minutes=20),
        },
        {"title": "Some speech", "currency": "JPY", "impact": "Low", "time": now},
    ]
    cal = plainnews.calendar(events, now)
    assert len(cal) == 1 and "jobs" in cal[0]["what"].lower() and cal[0]["minutes"] == 20
    assert plainnews.heads_up(events, now, {"USD"}) and not plainnews.heads_up(events, now, {"EUR"})


def test_a_setup_matches_itself_and_not_its_opposite():
    df = generate_sample(3000, seed=4)
    eng = SignalEngine()
    used, feats, scale = setupmemory.fingerprint(df, eng, df.index[-200])
    assert setupmemory.likeness(feats, feats, scale) == 100.0
    flipped = {k: (-v if k.startswith("score") else v) for k, v in feats.items()}
    if any(k.startswith("score") and v for k, v in feats.items()):
        assert setupmemory.likeness(feats, flipped, scale) == 0.0
    assert not np.isnan(setupmemory.likeness(feats, setupmemory.fingerprint(df, eng)[1], scale))


def test_endpoints_work_without_a_broker(tmp_path, monkeypatch):
    c = create_app(Settings(data_dir=str(tmp_path))).test_client()
    assert c.get("/api/my/results?who=bot").status_code == 200
    r = c.get("/api/my/results?who=you").get_json()
    assert r["summary"]["trades"] == 0
    assert c.get("/api/my/turned?who=bot").get_json()["turned"] == 0
    assert c.post("/api/my/guard", json={"daily_loss": 50, "max_trades": "x"}).status_code == 400
    assert c.post("/api/my/guard", json={"daily_loss": 50}).get_json()["rules"]["daily_loss"] == 50
    assert (
        c.post("/api/my/note", json={"key": "you::1", "text": "Chased it", "mood": "angry"}).get_json()[
            "mood"
        ]
        == "angry"
    )
    assert (
        c.post("/api/my/challenge", json={"preset": "ftmo-2step", "who": "bot"}).get_json()["running"][
            "status"
        ]
        == "running"
    )
    assert c.post("/api/my/checklist", json={"items": ["A", " ", "B"]}).get_json()["items"] == ["A", "B"]
    assert "events" in c.get("/api/news/plain").get_json()
    monkeypatch.setattr(headlines.HEADLINES, "feeds", [])
    assert c.get("/api/news/headlines").get_json()["stories"] == []
    assert {"events", "currencies", "symbols"} <= set(c.get("/api/news/week").get_json())
    assert c.get("/api/my/report?who=bot").status_code == 200
