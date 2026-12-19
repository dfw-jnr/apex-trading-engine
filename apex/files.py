"""Saving a file whole: readers see the old version or the new one, never half of one."""

from __future__ import annotations

import time
from pathlib import Path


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
