"""Offline alert: a phone notification when APEX, its MetaTrader or the whole machine stops.

APEX can't send a message once it has stopped, so it works the other way round. Every 20 minutes, while
APEX is healthy, it books an "APEX is offline" notification on ntfy.sh, due 45 minutes later, and
cancels the one it booked before. While APEX runs, each booked alert is cancelled before it is due.
When APEX, MetaTrader, the internet or the machine stops, the last booked alert is not cancelled,
and ntfy delivers it to the phone within about 45 minutes. Nothing else has to run anywhere.

Not more often: ntfy.sh takes a limited number of messages a day (250 on the free plan), and the trade
alerts share them. Booking every 2 minutes used them all up by the morning of 2026-12-19, and then
neither alert got through. When ntfy does say "too many", APEX waits longer and longer (up to 2 hours).

When APEX starts again after such a stop, it sends "APEX is back online".

With two laptops sharing the data folder (apex.active), only the active one books alerts. The booked
alert is kept in heartbeat.json in that folder, so a laptop taking over cancels the other's alert.

It uses the owner's APEX_NTFY_TOPIC; APEX_OFFLINE_ALERT=0 in .env switches it off.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from apex import ntfy

log = logging.getLogger("apex.heartbeat")
NTFY = "https://ntfy.sh"


def _request(url: str, data: bytes | None = None, method: str = "POST", headers: dict | None = None) -> None:
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    urllib.request.urlopen(req, timeout=15).close()  # noqa: S310 (fixed https host)


class Heartbeat:
    def __init__(self, topic, path: Path, healthy=None, every: float = 1200.0, delay_minutes: int = 45,
                 send=_request):  # fmt: skip
        self.topic = topic  # () -> ntfy topic or None
        self.path = path
        self.healthy = healthy  # () -> (ok, why): no heartbeat while APEX can't trade
        self.every = every
        self.delay = delay_minutes
        self.send = send
        self.machine = socket.gethostname()
        self.refused = 0  # times in a row ntfy said "too many"
        self._stop = threading.Event()
        self.active = None  # () -> bool: False while another laptop is the active one (apex.active)
        self.state = self._load()

    def _load(self) -> dict:
        try:
            doc = json.loads(self.path.read_text())
            return doc if isinstance(doc, dict) else {}
        except (OSError, ValueError):  # only alert bookkeeping: a fresh start is harmless
            return {}

    @property
    def enabled(self) -> bool:
        return os.getenv("APEX_OFFLINE_ALERT", "1") != "0" and bool(self.topic())

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.state))

    def beat(self, now: float | None = None) -> bool:
        """Book the next alert and cancel the previous one. False when APEX is not healthy (no beat)."""
        if not self.enabled or (self.active and not self.active()):
            return False
        self.state = self._load()  # another laptop may have written it
        now = now or time.time()
        topic = self.topic()
        last = self.state.get("last")
        if last and now - last > self.delay * 60 and not self.state.get("back_sent"):
            # The alert went off while we were away: say we are back.
            down = time.strftime("%H:%M", time.gmtime(last))
            try:
                self.send(f"{NTFY}/{topic}", f"✅ APEX is back online on {self.machine} (stopped at {down} GMT).".encode(),
                          headers={"Title": "APEX back online", "Tags": "white_check_mark"})  # fmt: skip
                self.state["back_sent"] = True  # said once, also when the booking below is refused
                self._save()
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    raise  # ntfy's daily limit: tick() waits longer and longer
                log.warning("back-online message failed: ntfy answered %s", e.code)
            except Exception as e:  # noqa: BLE001
                log.warning("back-online message failed: %s", e)
        if self.healthy:
            ok, why = self.healthy()
            if not ok:
                log.warning("no heartbeat: %s", why)
                self.state["why"] = why
                self._save()
                return False
        seq = "apexoff" + uuid.uuid4().hex[:16]
        since = time.strftime("%H:%M", time.gmtime(now))
        text = (
            f"⚠️ APEX on {self.machine} has stopped: nothing heard from it since {since} GMT "
            f"({self.delay}+ minutes). The machine, MetaTrader or the internet may be down, so no trades "
            "or Telegram signals are going out."
        )
        self.send(f"{NTFY}/{topic}/{seq}", text.encode(),
                  headers={"Title": "APEX offline", "Priority": "5", "Tags": "warning",
                           "X-Delay": f"{self.delay}m"})  # fmt: skip
        old = self.state.get("seq")
        if old:
            try:
                self.send(f"{NTFY}/{topic}/{old}", None, method="DELETE")
            except Exception:  # noqa: BLE001 - it may have gone off already
                log.info("couldn't cancel the previous offline alert", exc_info=True)
        self.state.update(seq=seq, last=now, why=None, back_sent=False)
        self._save()
        return True

    def stop_alerts(self) -> None:
        """Cancel the booked alert (a planned shutdown)."""
        old = self.state.get("seq")
        if old and self.topic():
            try:
                self.send(f"{NTFY}/{self.topic()}/{old}", None, method="DELETE")
                self.state["seq"] = None
                self._save()
            except Exception:  # noqa: BLE001
                log.warning("couldn't cancel the offline alert", exc_info=True)

    def tick(self) -> float:
        """One beat; returns the seconds to wait until the next."""
        try:
            self.beat()
            self.refused = 0
        except urllib.error.HTTPError as e:
            if e.code != 429:
                log.warning("heartbeat failed: ntfy answered %s", e.code)
                return self.every
            self.refused += 1
            wait = min(self.every * 2**self.refused, 7200.0)
            ntfy.refused()  # the trade alerts share the same daily limit: they pause too
            log.warning(
                "ntfy takes no more messages for now; next offline-alert booking in %.0f minutes", wait / 60
            )
            return wait
        except Exception as e:  # noqa: BLE001 - a missed beat only risks a false alarm
            log.warning("heartbeat failed: %s", e)
        return self.every

    def start(self) -> None:
        def run():
            while not self._stop.is_set():
                self._stop.wait(self.tick())

        threading.Thread(target=run, name="apex-heartbeat", daemon=True).start()
