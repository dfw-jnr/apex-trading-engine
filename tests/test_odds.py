"""Odds from past prices: honest, never look ahead, never block the page, never trade."""

import time

import numpy as np
import pandas as pd
import pytest

from apex import odds
from apex.data import generate_sample


def _bars(n=6000):
    return generate_sample(bars=n, start_price=2000.0, seed=3)


def test_outcomes_counts_target_stop_and_unknown():
    # price rises 1 per candle: a buy with a 2-point stop and a 4-point target wins, a sell loses
    n = 50
    c = np.arange(n, dtype=float) + 100
    o, h, lo_ = c - 0.5, c + 0.2, c - 0.7
    risk = np.full(n, 2.0)
    buy = odds.outcomes(o, h, lo_, c, risk, 0.0, 1, horizon=8)
    sell = odds.outcomes(o, h, lo_, c, risk, 0.0, -1, horizon=8)
    assert buy[0] == 1.0 and sell[0] == 0.0
    assert np.isnan(buy[-1]) and np.isnan(sell[-5])  # the future isn't known yet


def test_spread_makes_buys_harder():
    df = _bars(3000)
    o, h, lo_, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    risk = 2 * odds._atr(h, lo_, c)
    free = np.nanmean(odds.outcomes(o, h, lo_, c, risk, 0.0, 1))
    dear = np.nanmean(odds.outcomes(o, h, lo_, c, risk, float(np.nanmean(risk)) * 0.5, 1))
    assert dear < free


def test_features_never_look_ahead():
    df = _bars(4000)
    ev = odds.SignalEngine().evaluate(df)
    full = odds.features(df, ev)
    cut = df.iloc[:3000]
    part = odds.features(cut, odds.SignalEngine().evaluate(cut))
    cols = ["trend_1h", "trend_4h", "to_pdh", "to_pdl", "fib_pos", "asia_pos", "to_swing_high"]
    a, b = full[cols].iloc[2500:2990], part[cols].iloc[2500:2990]
    pd.testing.assert_frame_equal(a, b)


def test_analyse_gives_every_part_with_sample_sizes():
    r = odds.analyse(_bars(6000), spread=0.2, stop_atr=2.0)
    assert {"similar", "levels", "range", "model"} <= set(r)
    s = r["similar"]
    assert s["n"] >= 0 and isinstance(s["low_confidence"], bool) and "trend" in s["setup"]
    assert r["range"]["4h"]["usual"] <= r["range"]["4h"]["high"]
    m = r["model"]
    try:
        import sklearn  # noqa: F401
    except (
        ImportError
    ):  # the learning model is optional (pip install ".[ml]"): it must say it's off, not break
        assert m["available"] is False
        return
    assert m["available"]
    for side in ("buy", "sell", "big_move"):
        assert 0 <= m[side]["pct"] <= 100 and m[side]["record"]
    assert isinstance(m["big_move"]["flag"], bool)


def test_too_little_history_says_so():
    assert "error" in odds.analyse(_bars(500), spread=0.2)


def test_background_work_never_blocks_and_failures_are_reported():
    calls = []

    def slow(symbol):
        calls.append(symbol)
        time.sleep(0.3)
        raise RuntimeError("feed down")

    o = odds.Odds(slow, lambda s, p: 0.1, lambda s: 2.0)
    t = time.time()
    assert o.get("XAUUSD") == {"working": True} and time.time() - t < 0.2
    assert o.get("XAUUSD") == {"working": True}  # asked again while busy: no second job
    for _ in range(50):
        time.sleep(0.05)
        r = o.get("XAUUSD")
        if "error" in r:
            break
    assert "feed down" in r["error"] and calls == ["XAUUSD"]


def test_api_odds(tmp_path):
    from apex.api import create_app
    from apex.config import Settings

    c = create_app(Settings(data_dir=str(tmp_path))).test_client()
    assert c.get("/api/odds?symbol=NOPE").status_code == 404
    sym = c.get("/api/symbols").json["symbols"][0]["symbol"]
    r = c.get(f"/api/odds?symbol={sym}")
    assert r.status_code == 200 and (r.json.get("working") or "similar" in r.json or "error" in r.json)


@pytest.mark.parametrize("module", ["autobot", "live", "telegram", "practice", "strategy"])
def test_nothing_that_trades_reads_the_odds(module):
    import importlib
    import inspect

    src = inspect.getsource(importlib.import_module(f"apex.{module}"))
    assert "apex.odds" not in src and "import odds" not in src and "/api/odds" not in src


def test_a_stray_candle_off_the_grid_doesnt_break_it():
    df = _bars(6000)
    odd = df.iloc[[100]].copy()
    odd.index = odd.index + pd.Timedelta("7min")
    r = odds.analyse(pd.concat([df, odd]).sort_index(), spread=0.2)
    assert "similar" in r


def test_flicking_through_markets_only_works_on_what_is_still_looked_at():
    calls = []

    def slow(symbol):
        calls.append(symbol)
        time.sleep(0.3)
        raise RuntimeError("stop here")

    o = odds.Odds(slow, lambda s, p: 0.1, lambda s: 2.0)
    o.stale_after = 0.1
    for s in ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD"]:
        o.get(s)
    for _ in range(40):  # keep looking at gold, as the page does
        time.sleep(0.05)
        if "error" in o.get("XAUUSD"):
            break
    time.sleep(0.4)
    assert "XAUUSD" in calls and len(calls) <= 2, calls  # the first one may already have started
