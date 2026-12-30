import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from apex import files
from apex.files import save_text
from apex.ml import Forecaster
from apex.signals import SignalEngine
from apex.telegram import TelegramSignals


def test_waits_for_onedrive_to_let_go(tmp_path, monkeypatch):
    tmp, path = tmp_path / "a.tmp", tmp_path / "a.json"
    tmp.write_text("new")
    path.write_text("old")
    real, tries, naps = Path.replace, [], []

    def busy(self, target):
        tries.append(1)
        if len(tries) < 4:
            raise PermissionError(5, "Access is denied")
        return real(self, target)

    monkeypatch.setattr(Path, "replace", busy)
    monkeypatch.setattr(files.time, "sleep", naps.append)
    files.put_in_place(tmp, path)
    assert path.read_text() == "new" and len(naps) == 3

    monkeypatch.setattr(Path, "replace", lambda *_: (_ for _ in ()).throw(PermissionError(5, "no")))
    with pytest.raises(PermissionError):
        files.put_in_place(tmp, path)
    assert sum(naps[3:]) < 5  # gives up, it never hangs


def test_telegram_lives_through_a_bad_round(tmp_path):
    tg = TelegramSignals(None, None, None, tmp_path / "t.json", interval=0.01)
    rounds, twice = [], threading.Event()

    def step():
        rounds.append(1)
        if len(rounds) == 1:
            raise PermissionError(5, "Access is denied")
        twice.set()

    tg.step = step
    tg.start()
    assert twice.wait(5)
    tg._stop.set()


def test_the_same_text_is_not_written_twice(tmp_path):
    p = tmp_path / "deep" / "s.json"
    assert save_text(p, '{"a": "é"}')
    before = p.stat().st_mtime_ns
    assert not save_text(p, '{"a": "é"}') and p.stat().st_mtime_ns == before
    assert save_text(p, '{"a": 2}') and p.read_text(encoding="utf-8") == '{"a": 2}'


def test_a_weekly_model_is_asked_once_and_answers_the_same(sample):
    pytest.importorskip("sklearn")
    f, engine = Forecaster(min_train=800), SignalEngine()
    first = f.scores(sample, engine, "X")
    assert first.notna().any() and f._answers
    asked = []
    for k, m in list(f._models.items()):
        f._models[k] = SimpleNamespace(
            classes_=m.classes_, predict_proba=lambda X, m=m: asked.append(1) or m.predict_proba(X)
        )
    assert f.scores(sample, engine, "X").equals(first) and not asked  # nothing changed: nothing asked
    moved = sample.copy()
    moved.iloc[-1, moved.columns.get_loc("close")] *= 1.001
    now = f.scores(moved, engine, "X")
    assert asked and len(asked) < len(f._models)  # only where a candle moved
    assert now.equals(Forecaster(min_train=800, _models=dict(f._models)).scores(moved, engine, "X"))
