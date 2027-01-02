"""Saving a file whole: readers see the old version or the new one, never half of one."""

from __future__ import annotations

import json
import logging
import shutil
import threading
import time
from pathlib import Path

log = logging.getLogger("apex.files")
_locks: dict[str, threading.Lock] = {}  # one per saved file: two threads saving it share its .tmp name
_locks_guard = threading.Lock()


def _lock_for(path: Path) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(str(path), threading.Lock())


def put_in_place(tmp: Path, path: Path, tries: int = 8) -> None:
    """Move the finished `tmp` over `path`.

    Windows refuses this while another program has `path` open. OneDrive does that for a moment each time
    it syncs a file of the shared data folder, so a refusal is tried again for about 4 seconds.
    """
    for i in range(tries):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.05 * 2**i if i < 5 else 1.0)


def save_text(path: Path, text: str) -> bool:
    """Save `text` as `path`, only if it differs from what is there. True when it was written.

    The shared data folder sits in OneDrive and is indexed by Windows: every write, even of the very same
    text, is uploaded and indexed again. Files saved each minute "just in case" kept the PC busy all day.
    """
    data = text.encode("utf-8")
    with _lock_for(path):
        try:
            if path.read_bytes() == data:
                return False
        except OSError:
            pass  # not there yet, or open in another program for a moment: save it the normal way
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        put_in_place(tmp, path)
        return True


def read_json(path: Path, default, tries: int = 8):
    """A saved state file, read safely.

    - No file yet: `default` (a fresh start).
    - Locked for a moment (OneDrive syncing it, Windows refuses the read): tried again for about 4 seconds.
    - Broken (half written, a sync conflict) or still unreadable: a copy is kept beside it as
      <name>.bad-<time> before `default` is used. Starting fresh used to happen silently and the next save
      then overwrote the real file: the bot's balance and trades, the Telegram record of what was posted
      and the broker accounts' links to their trades would all be gone.
    """
    path = Path(path)
    for i in range(tries):
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except PermissionError:
            if i < tries - 1:
                time.sleep(0.05 * 2**i if i < 5 else 1.0)
                continue
            why = "still locked by another program"
        except (OSError, ValueError) as e:
            why = f"unreadable ({type(e).__name__}: {e})"
        keep = path.with_name(f"{path.name}.bad-{time.strftime('%Y%m%d-%H%M%S')}")
        try:
            shutil.copy2(path, keep)
            log.error("%s is %s; kept a copy as %s and started from a fresh one", path.name, why, keep.name)
        except OSError:
            log.error("%s is %s and couldn't be copied aside; starting from a fresh one", path.name, why)
        return default
    return default
