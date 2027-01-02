"""Only one laptop at a time trades, posts to Telegram and copies onto the broker account.

When the data folder is shared between laptops (e.g. in OneDrive), each running APEX would otherwise
post every signal and copy every trade again. The active laptop writes its name and the time into
active.json in the data folder every 30 seconds. Another laptop that sees a fresh entry from someone
else stands by: its pages still work, but its bot, Telegram sender, broker copier, maps and practice
watcher do nothing. When the active laptop stops (switched off, APEX closed) its entry goes stale after
3 minutes and the laptop standing by takes over on its own, after reading the shared files again.
"Take over" in the page does the same at once.

Switching laptops only carries on where the other left off when they really share the folder, so the
page warns when the data folder is not in OneDrive or OneDrive is not running on this laptop.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from apex.files import put_in_place

log = logging.getLogger("apex.active")
BEAT_SECONDS = 30.0
STALE_SECONDS = 180.0


def machine_name() -> str:
    return os.getenv("APEX_MACHINE") or os.getenv("COMPUTERNAME") or socket.gethostname()


def in_onedrive(folder: Path) -> bool:
    """True when `folder` is inside a OneDrive folder (personal or work), so other laptops get its files."""
    try:
        here = Path(folder).resolve()
    except OSError:
        return False
    roots = [os.getenv(k) for k in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")]
    for root in filter(None, roots):
        try:
            if here.is_relative_to(Path(root).resolve()):
                return True
        except OSError:
            continue
    return any(part.lower().startswith("onedrive") for part in here.parts)


_onedrive_seen: list = [None, 0.0]  # (running?, when checked)


def onedrive_running() -> bool | None:
    """Whether OneDrive is running on this Windows laptop (None elsewhere). Checked at most once a minute."""
    if sys.platform != "win32":
        return None
    if time.time() - _onedrive_seen[1] > 60:
        try:
            out = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq OneDrive.exe", "/NH"],
                capture_output=True, text=True, timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).stdout  # fmt: skip
            _onedrive_seen[:] = ["onedrive.exe" in out.lower(), time.time()]
        except (OSError, subprocess.SubprocessError):
            _onedrive_seen[:] = [None, time.time()]
    return _onedrive_seen[0]


def sync_warning(folder: Path, running: bool | None) -> str | None:
    if not in_onedrive(folder):
        return (f"APEX's data folder ({folder}) is not in OneDrive, so the other laptop won't get this one's "
                "balance and trades. Set APEX_DATA_DIR in .env to the OneDrive APEX\\data folder.")  # fmt: skip
    if running is False:
        return ("OneDrive is not running on this laptop, so its balance and trades are not reaching the other "
                "laptop. Start OneDrive and let it finish syncing.")  # fmt: skip
    return None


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
        self._last: dict | None = None  # the last reading that worked
        self._lock = threading.Lock()
        self._stop = threading.Event()

    # ------------------------------------------------------------------ the file

    def holder(self) -> dict | None:
        """Who holds the lock. OneDrive can lock the file for a moment: that is tried again, and after that the
        last good reading counts (it goes stale after 3 minutes like any other). Calling it "nobody" let the
        laptop standing by trade and post next to the active one."""
        for i in range(4):
            try:
                doc = json.loads(self.path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                self._last = None
                return None
            except (OSError, ValueError):
                if i < 3:
                    time.sleep(0.05)
                continue
            self._last = doc if isinstance(doc, dict) and doc.get("machine") else None
            return self._last
        return self._last

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f"{self.path.stem}.{self.machine}.tmp")
        now = self.clock()
        seen = dict((self.holder() or {}).get("seen") or {})  # when each laptop was last the active one
        seen[self.machine] = now
        tmp.write_text(json.dumps({"machine": self.machine, "at": now, "seen": seen}), encoding="utf-8")
        put_in_place(tmp, self.path)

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
            "seen": (doc or {}).get("seen") or {},
            "sync_warning": sync_warning(self.path.parent, onedrive_running()),
        }

    def start(self) -> None:
        self.beat()

        def run():
            while not self._stop.wait(self.beat_every):
                try:
                    self.beat()
                except Exception:  # noqa: BLE001 - one bad round must not end the beats
                    log.exception("active beat failed")

        threading.Thread(target=run, name="apex-active", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
