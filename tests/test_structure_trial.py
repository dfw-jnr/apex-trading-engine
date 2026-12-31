import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from apex import structure_trial, trial
from apex.autobot import AutoBot
from apex.config import RiskSettings
from apex.signals import SignalEngine

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import bos_test  # noqa: E402
import external_test  # noqa: E402

BAR = pd.Timedelta("15min")


@pytest.fixture(scope="module")
def bars() -> pd.DataFrame:
    rng = np.random.default_rng(3)
    n = 1300
    c = 3000 + np.cumsum(rng.standard_t(3, n))
    o = np.r_[3000, c[:-1]]
    w = np.abs(rng.normal(0, 0.8, (2, n)))
    index = pd.date_range("2026-09-01", periods=n, freq="15min", tz="UTC")
    rows = {"open": o, "high": np.maximum(o, c) + w[0], "low": np.minimum(o, c) - w[1], "close": c}
    return pd.DataFrame(rows, index=index).assign(volume=1.0)


def run(rule, bars, first=300, symbol="XAUUSD"):
    """The trial candle by candle, as the bot does it, without a spread."""
    book = trial.fresh()
    for i in range(first, len(bars)):
        done, now = bars.iloc[: i + 1], bars.index[i] + BAR
        rule.check_exits(book, symbol, done, now)
        rule.check_entry(book, symbol, done, 0.0, float(done["close"].iloc[-1]), lambda: None, now)
    return book


def backtest(tool, bars, tmp_path, **pick):
    path = tmp_path / "XAUUSD.csv.gz"
    out = bars.assign(time=bars.index.as_unit("s").asi8)
    out[["time", "open", "high", "low", "close"]].to_csv(path, index=False)
    job = (
        ("XAUUSD", tmp_path, 0.0, 0, 3, None)
        if tool is bos_test
        else ("XAUUSD", tmp_path, None, 0.0, 0, 3, 20)
    )
    d = tool.market(job)
    for k, v in pick.items():
        d = d[d[k] == v]
    return d


@pytest.mark.parametrize("which", ["valid", "external"])
def test_the_trial_makes_the_tested_trades(which, bars, tmp_path):
    if which == "valid":
        want = backtest(bos_test, bars, tmp_path, kind="valid", zone="candle", target="low", hours="all day")
        book = run(structure_trial.VALID, bars)
    else:
        want = backtest(external_test, bars, tmp_path, kind="sweep", target="low", hours="all day")
        book = run(structure_trial.EXTERNAL, bars)
    assert len(want) >= 3
    live = {(pd.Timestamp(t["time"]).floor("15min"), t["dir"]): t["r"] for t in book["closed"]}
    late = [x for x in want.itertuples() if x.j > 320 and x.end < len(bars) - 2]
    same = [x for x in late if (bars.index[x.j], x.dir) in live]
    assert len(late) >= 2 and len(same) >= 0.8 * len(late)
    close = [x for x in same if live[(bars.index[x.j], x.dir)] == pytest.approx(x.r, abs=0.06)]
    assert len(close) >= 0.8 * len(same)


def test_only_its_markets_and_no_old_candles(bars):
    assert run(structure_trial.EXTERNAL, bars.iloc[:700], symbol="USOIL") == trial.fresh()
    book = trial.fresh()
    late = bars.index[-1] + pd.Timedelta("5h")
    assert structure_trial.VALID.check_entry(book, "US30", bars, 0, 3000.0, lambda: None, late) == []
    assert book["open"] == [] and not book.get("waiting")


def test_it_runs_beside_the_bot_and_never_reaches_an_account(bars, tmp_path, monkeypatch):
    seen = {"now": 0}
    bot = AutoBot(
        lambda s: (bars.iloc[: seen["now"] + 1], {}), SignalEngine(), RiskSettings(), tmp_path / "b.json"
    )
    monkeypatch.setattr("apex.autobot.market_open", lambda *a: True)
    monkeypatch.setattr("apex.autobot.NEWS.blocked", lambda *a: None)
    monkeypatch.setattr(structure_trial, "MARKETS", ("US30",))
    bot.configure(enabled=True, symbols=[])
    bot.state["symbols"] = []
    bot.trial, sent = True, []
    bot.mirror = lambda *a, **k: sent.append(a)
    for i in range(600, 850):
        seen["now"] = i
        bot.step(bars.index[i] + BAR)
    bot.mirror_open_trades()
    books = [bot.state[k] for k in ("valid_break_trial", "external_trial")]
    trades = [t for b in books for t in b["open"] + b["closed"]]
    assert trades and {t["symbol"] for t in trades} == {"US30"}
    assert sent == [] and bot.state["open"] == bot.state["closed"] == [] and bot.state["balance"] == 10_000
    assert (
        bot.state["trial"]["last"] == bot.state["asia_trial"]["last"] == {}
    )  # the older trials keep to the bot's markets
    assert not any("Practice trial" in x["msg"] for x in bot.state["log"])
    shown = bot.snapshot()["trials"][2]
    assert sum(m["trades"] for m in shown["by_market"]) == shown["trades"]
