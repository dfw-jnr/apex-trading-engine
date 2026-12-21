"""The smart-money checklist: BOS, liquidity sweep, FVG and OTE retracement."""

import numpy as np
import pandas as pd
import pytest

from apex import smart_money as sm
from apex import strategy
from apex.api import create_app
from apex.config import Settings
from apex.data import generate_sample
from apex.live import LiveAccount
from apex.signals import BUY, HOLD, SELL, SignalEngine

# open, high, low, close: a swing low at 98, a sweep of it to 97.5, a gap up through the 101.2 swing high.
SETUP = [
    (100, 100.5, 99.8, 100), (100, 100.4, 99.5, 99.7), (99.7, 99.9, 99, 99.2),
    (99.2, 99.4, 98, 98.8), (98.8, 99.6, 98.7, 99.5), (99.5, 100.2, 99.3, 100.1), (100.1, 100.7, 100, 100.6),
    (100.6, 101.2, 100.4, 100.8), (100.8, 100.9, 100, 100.1), (100.1, 100.3, 99.2, 99.4), (99.4, 99.6, 98.6, 98.8),
    (98.8, 99, 97.5, 98.6),  # sweeps the 98 low and closes back above it
    (98.6, 99.2, 98.5, 99.1), (99.1, 101, 99, 100.9), (100.9, 102.5, 100.6, 102.4),  # gap, then the break
]  # fmt: skip
PULLBACK = (102.4, 102.4, 99.3, 99.4)  # back into 61.8%-79% of 97.5 -> 102.5, above the gap's 99.2


def _bars(rows) -> pd.DataFrame:
    idx = pd.date_range("2026-01-05", periods=len(rows), freq="15min", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx, dtype=float).assign(
        volume=1.0
    )


def _mirror(rows):
    return [(200 - o, 200 - lo, 200 - hi, 200 - c) for o, hi, lo, c in rows]


def test_break_ticks_everything_but_the_retracement():
    last = sm.checklist(_bars(SETUP)).iloc[-1]
    assert last["dir"] == 1 and last["ticks"] == 3
    assert last["bos"] and last["sweep"] and last["fvg"] and not last["ote"]
    assert sm.checklist(_bars(SETUP[:-1])).iloc[-1]["ticks"] == 0  # no break yet, no setup


def test_pullback_completes_the_buy_and_its_mirror_the_sell():
    up = sm.card(sm.checklist(_bars([*SETUP, PULLBACK])))
    assert (up["signal"], up["met"], up["pct"]) == (BUY, 4, 100)
    down = sm.card(sm.checklist(_bars(_mirror([*SETUP, PULLBACK]))))
    assert (down["signal"], down["met"]) == (SELL, 4)


def test_closing_through_the_gap_unticks_it_and_through_the_start_flips_the_side():
    filled = sm.checklist(_bars([*SETUP, (102.4, 102.4, 98.7, 98.9)])).iloc[-1]
    assert filled["bos"] and not filled["fvg"]
    broken = sm.checklist(_bars([*SETUP, (102.4, 102.4, 97, 97.2)])).iloc[-1]
    assert broken["dir"] == -1 and broken["ticks"] < 4  # under the swing low: structure broke down


def test_without_a_sweep_that_check_stays_empty():
    rows = list(SETUP)
    rows[11] = (98.8, 99, 98.2, 98.6)  # holds above the 98 low
    last = sm.checklist(_bars(rows)).iloc[-1]
    assert last["bos"] and not last["sweep"]


def test_past_candles_never_change(sample):
    full = sm.checklist(sample)
    for cut in (700, 1501, 2222):
        pd.testing.assert_frame_equal(full.iloc[:cut], sm.checklist(sample.iloc[:cut]))
    assert (full["ticks"] == 4).any()


def test_signals_need_all_four(sample):
    checks = sm.checklist(sample)
    out = sm.smart_signals(SignalEngine().evaluate(sample), checks)
    assert ((out["signal"] != HOLD) == (checks["ticks"] == 4)).all()
    assert np.allclose(out["score"].abs(), checks["ticks"] / 4)


@pytest.mark.parametrize("allowed", [False, True])
def test_it_only_takes_charge_when_switched_on(sample, monkeypatch, allowed):
    monkeypatch.setenv("APEX_SMART_MONEY_TRADES", "1" if allowed else "0")

    class Fake:
        def __init__(self, sigs):
            smart = np.allclose(sigs["score"].abs() * 4 % 1, 0)
            self.m = {"trades": 50, "total_return_pct": 50.0 if smart else 1.0, "win_rate_pct": 50.0,
                      "profit_factor": 2.0 if smart else 1.0, "max_drawdown_pct": -1.0}  # fmt: skip

        def metrics(self):
            return self.m

    class Bt:
        def run(self, df, symbol, sigs):
            return Fake(sigs)

    ch = strategy.StrategyChooser()
    monkeypatch.setattr(ch, "_bt", lambda engine: Bt())
    _, choice, _ = ch.analyse(sample, SignalEngine(), "S")
    assert (choice.variant == strategy.SMART) is allowed


def test_the_page_gets_the_card(tmp_path):
    generate_sample(bars=1500, seed=3).to_csv(tmp_path / "MYCSV.csv")
    client = create_app(Settings(data_dir=str(tmp_path))).test_client()
    smart = client.post("/api/analyze", json={"symbol": "MYCSV"}).json["strategy"]["smart_money"]
    assert [c["name"] for c in smart["checks"]] == ["BOS", "Liquidity Sweep", "FVG", "OTE Retracement"]
    assert smart["pct"] == 25 * smart["met"] and smart["trades"] is False


def test_real_trades_from_the_checklist_are_not_sized_up(tmp_path, monkeypatch):
    acc = LiveAccount(tmp_path / "live.json")
    monkeypatch.setattr(acc, "_streak", lambda m=None: (0, 0.0))
    a = {"risk_pct": 1.0, "smart": True}
    t = {"symbol": "XAUUSD", "score": 1.0}
    assert acc.risk_for(a, {**t, "strategy": sm.NAME})[0] == 1.0
    assert acc.risk_for(a, {**t, "strategy": strategy.NAMES[strategy.RULES]})[0] == 1.5
