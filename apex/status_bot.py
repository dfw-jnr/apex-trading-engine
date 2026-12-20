"""The owner's private /status in Telegram: how the account, the bot and the signals are doing.

Read only: the one thing it can do is answer with a status. It answers only the owner, and only in a
private chat, because the answer holds real balances. Everybody else, and every group, gets no answer.
The owner is the person who created the signals group (Telegram says who that is), or the user id in
APEX_TELEGRAM_OWNER. Without APEX_TELEGRAM_CHAT it stays off: the signals then look for their chat in
the same list of messages, and reading it here would take them away.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable

import pandas as pd

from apex import telegram as tg

log = logging.getLogger("apex.telegram")
ASKS = {"/status", "status", "/start"}
TOO_OLD = 600  # seconds: a question asked while APEX was off is not answered hours later
OWNER_FOR = 3600  # seconds before Telegram is asked again who owns the group
BUTTON = json.dumps({"keyboard": [[{"text": "Status"}]], "resize_keyboard": True, "is_persistent": True})


def money(x: float | None, sign: bool = False) -> str:
    if x is None:
        return "?"
    mark = "-" if round(x, 2) < 0 else "+" if sign and round(x, 2) > 0 else ""
    return f"{mark}${abs(x):,.2f}"


def _clock(at, fmt: str = "%a %H:%M") -> str:
    """A time on this PC's clock."""
    return pd.Timestamp(at).to_pydatetime().astimezone().strftime(fmt)


def format_status(accounts: list[dict], bot: dict, active: dict, next_open: pd.Timestamp | None,
                  posts: list[dict], now: pd.Timestamp) -> str:  # fmt: skip
    out = [f"📊 APEX status, {_clock(now)}"]
    for a in accounts:
        kind = "real money" if a.get("kind") == "real" else "demo"
        out += ["", f"💼 {a.get('broker') or 'Account'} {a.get('login')} ({kind})"]
        if not a.get("connected"):
            out.append("⚠️ Not connected to MetaTrader right now")
            continue
        out.append(f"Balance {money(a.get('balance'))}, equity {money(a.get('equity'))}")
        if a.get("today") is not None:
            out.append(f"Today {money(a['today'], True)} (closed and open trades)")
        out.append(f"Copying the bot: {'ON' if a.get('copy') else 'OFF'}")
        held = a.get("positions") or []
        out.append(f"Open trades: {len(held) or 'none'}")
        out += [f"• {p['symbol']} {p['side']} {p['lots']:g} lots {money(p['pnl'], True)}" for p in held[:15]]
        if len(held) > 15:
            out.append(f"and {len(held) - 15} more")
    out += [
        "",
        f"🤖 Bot {'ON' if bot.get('enabled') else 'OFF'}, {len(bot.get('open') or [])} practice trades open",
    ]
    if (bot.get("protection") or {}).get("halted"):
        out.append("⚠️ Paused by its loss protection")
    if active.get("active"):
        out.append(f"🖥 Running on {active.get('machine')}")
    else:
        out.append(f"🖥 Standing by, {active.get('holder')} is the active PC")
    if next_open is None:
        out.append("🟢 Markets are open")
    else:
        out.append(f"🌙 Weekend pause until {_clock(next_open)}, crypto is open")
    signals = [p for p in posts if str(p.get("text", "")).startswith(("🟢", "🔴"))][-3:]
    out += ["", "📣 Last signals" if signals else "📣 No signals posted yet"]
    for p in reversed(signals):
        head, _, rest = p["text"].partition("\n")
        out.append(f"• {_clock(p['at'])} {head} {rest.partition(chr(10))[0]}".rstrip())
    return "\n".join(out)


class StatusBot:
    def __init__(self, report: Callable[[], str]):
        self.report = report  # () -> the status text
        self.active = None  # () -> bool: False while another laptop is the active one (apex.active)
        self.offset = 0
        self._owner: tuple[float, int] | None = None
        self._stop = threading.Event()

    @property
    def token(self) -> str | None:
        return os.getenv("APEX_TELEGRAM_TOKEN") or None

    @property
    def group(self) -> str | None:
        return os.getenv("APEX_TELEGRAM_CHAT") or None

    def owner(self) -> int | None:
        fixed = (os.getenv("APEX_TELEGRAM_OWNER") or "").split("#")[0].strip()
        if fixed:
            return int(fixed) if fixed.isdigit() else None
        if self._owner and time.monotonic() - self._owner[0] < OWNER_FOR:
            return self._owner[1]
        admins = tg._api(self.token, "getChatAdministrators", {"chat_id": self.group}).get("result") or []
        made_it = [a["user"]["id"] for a in admins if a.get("status") == "creator"]
        if not made_it:
            return None
        self._owner = (time.monotonic(), int(made_it[0]))
        return self._owner[1]

    def answer(self, msg: dict) -> bool:
        """Answer one message if it is the owner's, private, recent and asks for the status."""
        chat, sender = msg.get("chat") or {}, msg.get("from") or {}
        words = str(msg.get("text") or "").strip().lower().split()
        if chat.get("type") != "private" or not words or words[0].partition("@")[0] not in ASKS:
            return False
        if time.time() - float(msg.get("date") or 0) > TOO_OLD:
            return False
        if sender.get("id") is None or sender["id"] != chat.get("id") or sender["id"] != self.owner():
            return False
        try:
            text = self.report()
        except Exception:  # noqa: BLE001 - say so instead of staying silent
            log.exception("status could not be made")
            text = "⚠️ APEX is running, but it couldn't put the status together. Try again in a minute."
        tg._api(self.token, "sendMessage", {"chat_id": chat["id"], "text": text, "reply_markup": BUTTON})
        log.info("status sent to the owner")
        return True

    def step(self) -> bool:
        """One look for new messages; waits up to 10 s for one. False when it is switched off."""
        if not (self.token and self.group) or (self.active and not self.active()):
            return False
        ask = {"offset": self.offset, "timeout": 10, "allowed_updates": '["message"]'}
        for u in tg._api(self.token, "getUpdates", ask).get("result") or []:
            self.offset = int(u["update_id"]) + 1  # before answering: a bad message is not tried for ever
            try:
                self.answer(u.get("message") or {})
            except Exception:  # noqa: BLE001
                log.warning("telegram: a status question could not be answered", exc_info=True)
        return True

    def start(self) -> None:
        def run():
            failed = 0
            while not self._stop.is_set():
                try:
                    wait = 1 if self.step() else 30
                    failed = 0
                except Exception as e:  # noqa: BLE001 - no connection: try again later
                    failed += 1
                    wait = min(300, 15 * failed)
                    if failed in (1, 20):
                        log.warning("telegram: could not look for status questions (%s)", type(e).__name__)
                self._stop.wait(wait)

        threading.Thread(target=run, name="apex-telegram-status", daemon=True).start()
