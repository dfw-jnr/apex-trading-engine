import numpy as np
import pandas as pd
import pytest

from apex.evaluate import Evaluator, wilson_interval, with_threshold
from apex.signals import BUY, HOLD, SELL, SignalEngine


def random_walk(seed: int, n: int = 4000) -> pd.DataFrame:
    """A market with no pattern at all: nothing should be able to predict it."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-01-01", periods=n, freq="15min", tz="UTC")
    close = 1.1 * np.exp(np.cumsum(rng.normal(0, 0.0007, n)))
    open_ = np.r_[close[0], close[:-1]]
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.0003, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.0003, n)))
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": 100.0}, index=idx)


def test_wilson_interval():
    assert wilson_interval(0, 0) == (0.0, 1.0)
    lo, hi = wilson_interval(55, 100)
    assert lo < 0.55 < hi
    assert round(lo, 3) == 0.452 and round(hi, 3) == 0.644


def test_with_threshold_only_changes_the_cut_off(sample):
    sig = SignalEngine().evaluate(sample)
    strict = with_threshold(sig, 0.9, "score_4h")
    loose = with_threshold(sig, 0.05, "score_4h")
    assert (strict["signal"] != HOLD).sum() < (loose["signal"] != HOLD).sum()
    assert strict["score"].equals(sig["score"])
    same = with_threshold(sig, SignalEngine().threshold, "score_4h")
    assert same["signal"].equals(sig["signal"])


def test_report_shape(sample):
    r = Evaluator(folds=3, random_runs=3).run(sample, "SAMPLE")
    assert r["symbol"] == "SAMPLE"
    assert len(r["walk_forward"]) == 3
    assert "tuned" not in r["walk_forward"][0]  # nothing before the first window to tune on
    assert all("tuned_threshold" in w for w in r["walk_forward"][1:])
    assert [h["horizon_bars"] for h in r["hit_rates"]] == [4, 16]
    assert r["random_baseline"]["runs"] == 3
    assert r["verdict"]["level"] in {"good", "mixed", "bad", "unknown"}
    # windows are consecutive and don't overlap
    ends = [w["to"] for w in r["walk_forward"]]
    starts = [w["from"] for w in r["walk_forward"]]
    assert all(s >= e for s, e in zip(starts[1:], ends[:-1], strict=True))


def test_costs_make_results_worse(sample):
    free = Evaluator(folds=2, random_runs=0).run(sample, "S")["overall"]["total_return_pct"]
    costly = Evaluator(folds=2, random_runs=0, spread=0.002).run(sample, "S")["overall"]["total_return_pct"]
    assert costly < free


def test_kelly_and_loss_limits_do_not_hide_signals(sample):
    """Even when the strategy loses, every signal keeps being traded so it can be judged."""
    r = Evaluator(folds=2, random_runs=0, spread=0.003).run(sample, "S")
    assert r["overall"]["halted_reason"] is None
    assert r["overall"]["trades"] >= 30


@pytest.mark.parametrize("seed", [3, 11])
def test_random_market_never_shows_an_edge(seed):
    r = Evaluator(random_runs=10, spread=0.0001).run(random_walk(seed), "RW")
    assert r["verdict"]["level"] != "good"


def test_hit_rate_counts_correct_directions():
    idx = pd.date_range("2025-01-01", periods=10, freq="15min", tz="UTC")
    bars = pd.DataFrame({"close": [1, 2, 3, 4, 5, 4, 3, 2, 1, 0.5]}, index=idx, dtype=float)
    sig = pd.DataFrame({"signal": [BUY, BUY, HOLD, HOLD, SELL, HOLD, HOLD, HOLD, HOLD, HOLD]}, index=idx)
    (h,) = Evaluator(horizons=(2,))._hit_rates(sig, bars)
    assert h["signals"] == 2  # the repeated BUY counts once
    assert h["hit_rate_pct"] == 100.0


def test_evaluate_endpoint_and_cli(capsys):
    from apex.api import create_app
    from apex.cli import main
    from apex.data import generate_sample

    client = create_app().test_client()
    df = generate_sample(bars=2500, seed=3)
    candles = [
        {
            "time": t.isoformat(),
            "open": r.open,
            "high": r.high,
            "low": r.low,
            "close": r.close,
            "volume": r.volume,
        }
        for t, r in df.iterrows()
    ]
    res = client.post("/api/evaluate", json={"candles": candles, "symbol": "X", "folds": 3, "random_runs": 2})
    assert res.status_code == 200
    assert res.json["symbol"] == "X" and len(res.json["walk_forward"]) == 3

    assert main(["evaluate", "--runs", "2", "--folds", "3"]) == 0
    out = capsys.readouterr().out
    assert "verdict" in out and "SAMPLE" in out
