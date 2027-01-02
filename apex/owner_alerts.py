"""The owner's important alerts, off the page: challenge breach, Algo Trading off, a stop loss or take profit
hit, a price alert reached.

They go to the owner's PRIVATE chat with the Telegram bot (the chat /status answers in; the owner is the
same person apex.status_bot knows), never to the signals group, and to the owner's phones through the Home
Screen app (apex.webpush). ntfy is used only when APEX_NTFY_TOPIC is set.

Each alert is sent once: the same text again within DEDUPE seconds is dropped, and at most PER_HOUR go out in
an hour, so a loop somewhere (a close tried every few seconds) can't flood the chat. Switched on by default;
the owner can switch it off in the page (stored in data/owner_alerts.json).
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

from apex import ntfy
from apex.files import read_json, save_text

log = logging.getLogger("apex.owner_alerts")
DEDUPE = 6 * 3600  # seconds the same alert stays said
RETRY = 60  # an alert that reached nobody may be said again after this many seconds
PER_HOUR = 20


class OwnerAlerts:
    def __init__(self, path: Path, send_dm: Callable[[str], bool], topic: Callable[[], str | None] | None = None,
                 clock: Callable[[], float] = time.time):  # fmt: skip
        self.path = Path(path)
        self.send_dm = send_dm  # (text) -> delivered; the private chat with the owner
        self.topic = topic or (lambda: os.getenv("APEX_NTFY_TOPIC") or None)
        self.clock = clock
        self.push: Callable[[str, str, bool], bool] | None = None  # (text, title, urgent): the owner's phones
        self._lock = threading.Lock()
        self.reload()

    def reload(self) -> None:
        """Read the file (again: another laptop may have changed it while this one stood by)."""
        doc = read_json(self.path, None)
        with self._lock:
            self.state = doc if isinstance(doc, dict) else {}
            self.state.setdefault("telegram", True)
            self.state.setdefault("sent", {})

    @property
    def telegram(self) -> bool:
        return bool(self.state.get("telegram", True))

    def set_telegram(self, on: bool) -> None:
        with self._lock:
            self.state["telegram"] = bool(on)
            self._save()

    def _save(self) -> None:
        save_text(self.path, json.dumps(self.state))

    def tell(self, text: str, title: str = "APEX", key: str | None = None, urgent: bool = False) -> bool:
        """Send one important alert. False when it was dropped (said already, too many, or switched off)."""
        now = self.clock()
        key = key or f"{title}|{text}"
        with self._lock:
            sent = {k: t for k, t in self.state["sent"].items() if now - t < DEDUPE}
            if key in sent:
                return False
            if sum(1 for t in sent.values() if now - t < 3600) >= PER_HOUR:
                log.warning("owner alert dropped, %d sent this hour already: %s", PER_HOUR, text[:80])
                return False
            sent[key] = now
            self.state["sent"] = sent
            self._save()
        ok = False
        if self.telegram:
            try:
                ok = bool(self.send_dm(f"{'🚨' if urgent else '🔔'} {title}\n{text}"))
            except Exception:  # noqa: BLE001 - a lost alert must not stop anything
                log.warning("owner alert: Telegram failed", exc_info=True)
        if self.push:  # the Home Screen app on the owner's phone (apex.webpush), whatever the Telegram switch
            try:
                ok = bool(self.push(text, title, urgent)) or ok
            except Exception:  # noqa: BLE001
                log.warning("owner alert: phone push failed", exc_info=True)
        topic = self.topic()
        if topic:
            ok = ntfy.post(topic, text, title=title, tags="warning" if urgent else "bell") or ok
        if not ok:
            with self._lock:
                if self.state["sent"].get(key) == now:
                    self.state["sent"][key] = now - DEDUPE + RETRY
                    self._save()
        return ok


def telegram_dm(
    token: Callable[[], str | None], owner: Callable[[], int | None], api
) -> Callable[[str], bool]:
    """A sender for the owner's private chat with the bot: the chat id of a private chat is the user's id."""

    def send(text: str) -> bool:
        t = token()
        who = owner() if t else None  # finding the owner asks Telegram, which needs the token
        if not who:
            return False
        r = api(t, "sendMessage", {"chat_id": who, "text": text})
        return bool(r.get("ok"))

    return send
