"""Phone notifications through ntfy.sh, with one shared brake for "too many messages".

ntfy.sh's free plan takes about 250 messages a day. Once they are used up it answers 429 to every
message until the day resets. Without a brake every trade alert, map alert and back-online message kept
trying (and logged a full error each time): about 1,000 refusals between 20 and 23 December 2026.
Now the first refusal pauses all notifications for 30 minutes, then 1 hour, then 2 hours, and one plain
line goes in the log instead of a traceback per message.
"""

from __future__ import annotations

import logging
import threading
import time
import urllib.error
import urllib.request

log = logging.getLogger("apex.ntfy")
BASE = "https://ntfy.sh"
FIRST_PAUSE, LONGEST_PAUSE = 1800.0, 7200.0

_lock = threading.Lock()
_paused_until = 0.0
_refused = 0


def paused(now: float | None = None) -> bool:
    return (now or time.time()) < _paused_until


def refused(now: float | None = None, retry_after: str | None = None) -> float:
    """ntfy said "too many": pause every notification for a while. Returns the pause in seconds."""
    global _paused_until, _refused
    with _lock:
        _refused += 1
        wait = min(FIRST_PAUSE * 2 ** (_refused - 1), LONGEST_PAUSE)
        if retry_after and retry_after.strip().isdigit():
            wait = max(wait, min(float(retry_after), LONGEST_PAUSE))
        _paused_until = (now or time.time()) + wait
    log.warning(
        "ntfy takes no more messages for now (daily limit); phone alerts pause for %.0f minutes", wait / 60
    )
    return wait


def accepted() -> None:
    global _refused
    with _lock:
        _refused = 0


def reset() -> None:
    """Forget any pause (tests)."""
    global _paused_until, _refused
    with _lock:
        _paused_until, _refused = 0.0, 0


def post(topic: str | None, text: str, title: str = "APEX", tags: str = "chart_with_upwards_trend",
         timeout: float = 10.0, send=None) -> bool:  # fmt: skip
    """Send one notification. False when it wasn't sent (no topic, paused, refused or no connection);
    never raises, because a lost notification must not stop trading."""
    if not topic or paused():
        return False
    req = urllib.request.Request(f"{BASE}/{topic}", data=text.encode(), method="POST",
                                 headers={"Title": title, "Tags": tags})  # fmt: skip
    try:
        if send:
            send(req)
        else:
            urllib.request.urlopen(req, timeout=timeout).close()  # noqa: S310 (fixed https host)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            refused(retry_after=e.headers.get("Retry-After") if e.headers else None)
        else:
            log.warning("notification failed: ntfy answered %s", e.code)
        return False
    except Exception as e:  # noqa: BLE001 - no internet, timeout...
        log.warning("notification failed: %s", e)
        return False
    accepted()
    return True
