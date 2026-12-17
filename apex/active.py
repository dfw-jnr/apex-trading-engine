"""Only one laptop at a time trades, posts to Telegram and copies onto the broker account.

When the data folder is shared between laptops (e.g. in OneDrive), each running APEX would otherwise
post every signal and copy every trade again. The active laptop writes its name and the time into
active.json in the data folder every 30 seconds. Another laptop that sees a fresh entry from someone
else stands by: its pages still work, but its bot, Telegram sender, broker copier, maps and practice
watcher do nothing. When the active laptop stops (switched off, APEX closed) its entry goes stale after
3 minutes and the laptop standing by takes over on its own, after reading the shared files again.
"Take over" in the page does the same at once.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger("apex.active")
BEAT_SECONDS = 30.0
STALE_SECONDS = 180.0


def machine_name() -> str:
    return os.getenv("APEX_MACHINE") or os.getenv("COMPUTERNAME") or socket.gethostname()


class ActiveLock:
    def __init__(self, path: Path, machine: str | None = None, stale: float = STALE_SECONDS,
                 beat: float = BEAT_SECONDS, clock: Callable[[], float] = time.time):  # fmt: skip
        self.path = path
        self.machine = machine or machine_name()
        self.stale = stale
        self.beat_every = beat
        self.clock = clock
        self.on_activate: list[Callable[[], None]] = []  # run when this laptop takes over from another
        self._active: bool | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()

    # ------------------------------------------------------------------ the file

    def holder(self) -> dict | None:
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
            return doc if isinstance(doc, dict) and doc.get("machine") else None
        except (OSError, ValueError):
            return None

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f"{self.path.stem}.{self.machine}.tmp")
        tmp.write_text(json.dumps({"machine": self.machine, "at": self.clock()}), encoding="utf-8")
        tmp.replace(self.path)

    def _other_fresh(self, doc: dict | None) -> bool:
        return (
            bool(doc)
            and doc["machine"] != self.machine
            and self.clock() - float(doc.get("at") or 0) < self.stale
        )

    # ------------------------------------------------------------------ checks

    def is_active(self) -> bool:
        """True when no other laptop has been active in the last 3 minutes."""
        return not self._other_fresh(self.holder())

    def __call__(self) -> bool:
        return self.is_active()

    def beat(self) -> bool:
        """One heartbeat: claim or keep the lock if no other laptop holds it. Returns whether active."""
        with self._lock:
            active = self.is_active()
            if active:
                try:
                    self._write()
                except OSError:
                    log.warning("could not write %s", self.path, exc_info=True)
            was, self._active = self._active, active
        if active and was is False:  # back from standby: the other laptop changed the shared files
            log.info("%s is the active laptop again", self.machine)
            for fn in self.on_activate:
                try:
                    fn()
                except Exception:  # noqa: BLE001 - one reload failing must not block the others
                    log.warning("reload after taking over failed", exc_info=True)
        elif not active and was is not False:
            log.info("standing by: %s is the active laptop", (self.holder() or {}).get("machine"))
        return active

    def take_over(self) -> dict:
        with self._lock:
            self._write()
            self._active = False  # so the beat below runs the reloads
        self.beat()
        return self.status()

    def status(self) -> dict:
        doc = self.holder()
        active = not self._other_fresh(doc)
        age = None if not doc else max(0, int(self.clock() - float(doc.get("at") or 0)))
        return {
            "machine": self.machine,
            "active": active,
            "holder": doc["machine"] if doc else None,
            "seconds_since_beat": age,
            "stale_after": int(self.stale),
        }

    def start(self) -> None:
        self.beat()

        def run():
            while not self._stop.wait(self.beat_every):
                self.beat()

        threading.Thread(target=run, name="apex-active", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
