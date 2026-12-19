import threading
from pathlib import Path

import pytest

from apex import files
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
