"""Trained models are kept between restarts, give the same scores, and a broken file is just retrained."""

import pytest

from apex import ml
from apex.data import generate_sample
from apex.signals import SignalEngine

pytestmark = pytest.mark.skipif(not ml.available(), reason="the learning model is optional")


def test_a_restart_reuses_the_kept_models_with_the_same_scores(tmp_path, monkeypatch):
    df = generate_sample(5000, seed=11)
    eng = SignalEngine()
    first = ml.Forecaster(cache_dir=tmp_path)
    a = first.scores(df, eng, "XAUUSD")
    kept = list(tmp_path.glob("*.pkl"))
    assert kept

    second = ml.Forecaster(cache_dir=tmp_path)  # as after a restart
    monkeypatch.setattr(second, "_fit", lambda *a, **k: pytest.fail("trained again"))
    b = second.scores(df, eng, "XAUUSD")
    assert a.equals(b)


def test_a_broken_file_is_trained_again(tmp_path):
    df = generate_sample(5000, seed=11)
    eng = SignalEngine()
    ml.Forecaster(cache_dir=tmp_path).scores(df, eng, "XAUUSD")
    for f in tmp_path.glob("*.pkl"):
        f.write_bytes(b"not a model")
    out = ml.Forecaster(cache_dir=tmp_path).scores(df, eng, "XAUUSD")
    assert out.notna().any()
