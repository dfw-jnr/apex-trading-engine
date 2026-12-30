"""The chart the way each person left it: their drawings, the indicators they picked and those
indicators' settings, kept on the laptop so the same chart shows on every device they sign in on.

Each person has their own file (by signed-in email, like the practice account): a guest never sees
the owner's drawings, and the owner's laptop and phone share one. Each setting is kept with the
revision it last changed in, so a device asks only for what changed since it last looked, and two
devices changing different things never overwrite each other.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from apex.files import read_json, save_text
from apex.practice import account_id

# The page's own names for what is kept (its localStorage keys).
KEY = re.compile(r"^apex-(drawings:\S{1,40}|draw-opts|indicators|ind-set|ind-colors|clean-chart)$")
MAX_VALUE = 512_000  # one market's drawings, or one setting
MAX_TOTAL = 4_000_000  # everything one person keeps
MAX_KEYS = 600


class ChartError(ValueError):
    pass


class ChartStore:
    def __init__(self, folder: Path):
        self.folder = folder
        self.lock = threading.Lock()

    def path(self, email: str | None) -> Path:
        return self.folder / f"{account_id(email)}.json"

    def _doc(self, email: str | None) -> dict:
        doc = read_json(self.path(email), None)
        if not isinstance(doc, dict) or not isinstance(doc.get("items"), dict):
            return {"rev": 0, "items": {}}
        return doc

    def read(self, email: str | None, since: int = 0) -> dict:
        """What changed after revision `since` (everything for 0). A deleted setting comes as None."""
        with self.lock:
            doc = self._doc(email)
        items = {k: x.get("v") for k, x in doc["items"].items() if int(x.get("rev", 0)) > since}
        return {"rev": doc["rev"], "items": items}

    def put(self, email: str | None, changes: dict) -> dict:
        if not isinstance(changes, dict) or not changes:
            raise ChartError("Nothing to save.")
        for k, v in changes.items():
            if not isinstance(k, str) or not KEY.match(k):
                raise ChartError(f"APEX doesn't keep {str(k)[:60]!r}.")
            if v is not None and (not isinstance(v, str) or len(v) > MAX_VALUE):
                raise ChartError(f"{k} is too big to keep.")
        with self.lock:
            doc = self._doc(email)
            rev = int(doc["rev"]) + 1
            items = dict(doc["items"])
            for k, v in changes.items():
                # A deletion is kept as None, so the other devices delete it too.
                items[k] = {"v": v, "rev": rev}
            if len(items) > MAX_KEYS:
                raise ChartError("Too many drawings and settings to keep.")
            text = json.dumps({"rev": rev, "items": items})
            if len(text) > MAX_TOTAL:
                raise ChartError("Your drawings are too big to keep: delete some old ones first.")
            save_text(self.path(email), text)
        return {"rev": rev}
