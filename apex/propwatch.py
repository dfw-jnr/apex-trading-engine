"""A prop-firm MetaTrader 5 account, watched live against the firm's rules. It only reads and warns.

The account runs in its own portable MetaTrader (%LOCALAPPDATA%\\apex\\prop-terminal, copied from the
installed one), so the main Exness terminal and its prices are never touched. The owner signs in to that
terminal himself: APEX never sees or keeps the password. APEX then attaches to the terminal by its path
(one helper process, apex/mt5remote.py) and reads balance, equity and open positions.

Rules (from the challenge presets in apex/mytrades.py, or the owner's own numbers):
- daily loss: from the balance at the firm's day reset (FTMO and most firms: midnight Prague time,
  22:00/23:00 GMT), measured on equity, so open losses count as the firms count them;
- maximum loss: from the starting balance, or trailing from the highest balance;
- profit target and minimum trading days are shown, not enforced.
Warnings go out once per rule per level (50, 80, 95% of a limit used) per day. Nothing is ever closed.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import subprocess
import threading
import time
from datetime import UTC
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from apex.mytrades import CHALLENGES

log = logging.getLogger("apex.propwatch")
LEVELS = (50, 80, 95)
RESET_TZ = "Europe/Prague"  # where FTMO, FundedNext and most firms reset the trading day


def terminal_dir() -> Path:
    return Path(os.getenv("LOCALAPPDATA", ".")) / "apex" / "prop-terminal"


def day_key(now: float, tz: str = RESET_TZ) -> str:
    """The firm's trading day: a new one starts at midnight in the firm's time zone."""
    return time.strftime("%Y-%m-%d", time.gmtime(now + ZoneInfo(tz).utcoffset(_dt(now)).total_seconds()))


def _dt(now: float):
    from datetime import datetime

    return datetime.fromtimestamp(now, UTC)


def check(state: dict, balance: float, equity: float, now: float) -> dict:
    """The rules against the account right now. `state` keeps the day's starting balance and the peak."""
    rule = state["rule"]
    start = float(state["start_balance"])
    key = day_key(now, state.get("tz", RESET_TZ))
    if state.get("day") != key:  # a new trading day: its loss counts from this balance
        state["day"], state["day_start"], state["warned"] = key, balance, {}
    state["peak"] = max(float(state.get("peak", start)), balance)
    daily_limit = start * rule["daily_loss_pct"] / 100
    max_limit = start * rule["max_loss_pct"] / 100
    floor = (state["peak"] if rule.get("trailing") else start) - max_limit
    daily_used = max(0.0, state["day_start"] - equity)
    max_used = max(0.0, (floor + max_limit) - equity)
    target = start * rule["target_pct"] / 100
    out = {
        "balance": round(balance, 2), "equity": round(equity, 2),
        "profit": round(balance - start, 2), "target": round(target, 2),
        "target_pct_done": round(max(0.0, (balance - start) / target * 100), 1) if target else 0,
        "daily": {"limit": round(daily_limit, 2), "used": round(daily_used, 2),
                  "pct": round(daily_used / daily_limit * 100, 1) if daily_limit else 0,
                  "room": round(daily_limit - daily_used, 2)},
        "max": {"limit": round(max_limit, 2), "used": round(max_used, 2), "floor": round(floor, 2),
                "pct": round(max_used / max_limit * 100, 1) if max_limit else 0,
                "room": round(equity - floor, 2)},
        "days": len(state.get("days", [])), "min_days": rule.get("min_days", 0),
        "broken": None,
    }  # fmt: skip
    if daily_used >= daily_limit:
        out["broken"] = "Daily loss limit reached"
    elif equity <= floor:
        out["broken"] = "Maximum loss reached"
    return out


def due_warnings(state: dict, status: dict) -> list[str]:
    """Each rule warns once per level per trading day."""
    warned = state.setdefault("warned", {})
    out = []
    for k, label in (("daily", "daily loss limit"), ("max", "maximum loss")):
        used = status[k]["pct"]
        for lvl in LEVELS:
            if used >= lvl and not warned.get(f"{k}{lvl}"):
                warned[f"{k}{lvl}"] = True
                if lvl == max(x for x in LEVELS if used >= x):  # only the highest new level speaks
                    out.append(
                        f"Prop account: {used:.0f}% of the {label} used, {status[k]['room']:.2f} left."
                    )
    return out


GUARD_PCT = (
    80  # the bot stops copying onto the challenge once 80% of a loss limit is used (or would be at the stops)
)


def open_risk(mt5, positions) -> float:
    """What the open trades lose together if every one of them hits its stop (0 for one without a stop)."""
    total = 0.0
    for p in positions or ():
        try:
            if not getattr(p, "sl", 0):
                continue
            kind = mt5.ORDER_TYPE_BUY if int(p.type) == 0 else mt5.ORDER_TYPE_SELL
            total += max(
                0.0, -float(mt5.order_calc_profit(kind, p.symbol, p.volume, p.price_current, p.sl) or 0)
            )
        except Exception:  # noqa: BLE001
            continue
    return total


class PropWatch:
    """The linked prop-challenge account: rules in data/prop.json, the account itself in apex.live
    (attach-only, demo-only copying) and its MetaTrader in its own folder."""

    def __init__(self, data_dir: Path, notify=None, connect=None, live=None):
        self.path = Path(data_dir) / "prop.json"
        self.notify = notify or (lambda text: None)
        self._connect = connect  # tests give a fake MetaTrader; default: attach to the prop terminal
        self.live = live
        self._mt5 = None
        self._lock = threading.RLock()
        self.state: dict[str, Any] = {}
        if self.path.exists():
            try:
                self.state = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.state = {}
        if live is not None:
            live.prop_guard = self.guard

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def _account(self) -> dict | None:
        return self.live.prop_account() if self.live is not None else None

    def _attach(self):
        if self._connect:
            return self._connect()
        from apex.mt5remote import RemoteMT5

        exe = terminal_dir() / "terminal64.exe"
        if not exe.exists():
            raise RuntimeError(
                "The challenge account's MetaTrader isn't set up yet: tap Open its MetaTrader first."
            )
        return RemoteMT5(exe, 0, "", "")  # attach only: the owner signed in himself

    def setup(self, preset: str, start_balance: float, custom: dict | None = None) -> dict:
        rule = dict(CHALLENGES.get(preset) or CHALLENGES["ftmo-2step"])
        if custom:
            for k in ("target_pct", "daily_loss_pct", "max_loss_pct", "min_days"):
                if custom.get(k) not in (None, ""):
                    rule[k] = float(custom[k])
            if "trailing" in custom:
                rule["trailing"] = bool(custom["trailing"])
            rule["name"] = custom.get("name") or rule["name"]
        with self._lock:
            m = self._attach()
            info = m.account_info()
            if info is None:
                with contextlib.suppress(Exception):
                    m.close()
                raise RuntimeError("Sign in to the demo account in its MetaTrader window first.")
            if self.live is not None:
                self.live.add_prop(info, m)
            else:
                self._mt5 = m
            self.state = {"preset": preset, "rule": rule, "start_balance": float(start_balance),
                          "login": int(info.login), "linked": time.time(), "tz": RESET_TZ, "days": []}  # fmt: skip
            self.save()
        return self.state

    def unlink(self) -> None:
        with self._lock:
            self.state = {}
            if self.path.exists():
                self.path.unlink()
            if self.live is not None:
                self.live.drop_prop()
            elif self._mt5 is not None:
                with contextlib.suppress(Exception):
                    self._mt5.close()
            self._mt5 = None

    def set_copy(self, on: bool) -> None:
        a = self._account()
        if a is None:
            raise RuntimeError("Link the challenge account first.")
        if on and a.get("kind") != "demo":
            raise RuntimeError(
                "The bot copies only onto a demo challenge account, and this one isn't a demo."
            )
        self.live.configure(login=a["login"], copy=bool(on))

    def open_terminal(self) -> str:
        """Start the challenge account's own MetaTrader, for the owner to sign in to."""
        from apex.mt5remote import make_terminal

        exe = make_terminal(terminal_dir())
        subprocess.Popen([str(exe), "/portable"], cwd=str(exe.parent))  # noqa: S603 - our own copy
        return str(exe)

    def _terminal(self):
        a = self._account()
        if a is not None:
            return self.live._own(a)
        if self._mt5 is None or not getattr(self._mt5, "alive", True):
            self._mt5 = self._attach()
        return self._mt5

    def guard(self, a: dict, mt5) -> tuple[bool, float, str]:
        """May the bot open one more trade on the challenge, and with at most what risk (% of balance)?"""
        with self._lock:
            if not self.state.get("rule"):
                return True, 1.0, "no challenge rules set"
            info = mt5.account_info()
            if info is None:
                return False, 0.0, "the challenge account is signed out"
            st = check(self.state, float(info.balance), float(info.equity), time.time())
            self.save()
            if st["broken"]:
                return False, 0.0, f"{st['broken'].lower()} on the challenge"
            at_risk = open_risk(mt5, mt5.positions_get() or ())
            room = min(st["daily"]["limit"] * GUARD_PCT / 100 - st["daily"]["used"],
                       st["max"]["limit"] * GUARD_PCT / 100 - st["max"]["used"]) - at_risk  # fmt: skip
            if room <= 0:
                return False, 0.0, (f"the challenge's loss limits are {GUARD_PCT}% used counting the open trades' "
                                    "stops. Copying starts again tomorrow")  # fmt: skip
            cap = min(1.0, room / float(info.balance) * 100)
            return True, cap, f"{room:,.0f} of room left today"

    def status(self, now: float | None = None) -> dict:
        now = now or time.time()
        with self._lock:
            if not self.state.get("rule"):
                return {"linked": False, "presets": {k: v["name"] for k, v in CHALLENGES.items()}}
            a = self._account() or {}
            base = {"linked": True, "rule": self.state["rule"], "start_balance": self.state["start_balance"],
                    "copy": bool(a.get("copy")), "kind": a.get("kind"), "risk_pct": a.get("risk_pct")}  # fmt: skip
            try:
                mt5 = self._terminal()
                info = mt5.account_info()
                if info is None:
                    raise RuntimeError("Signed out: sign in to the demo account in its MetaTrader window.")
                info = info._asdict() if hasattr(info, "_asdict") else dict(info)
                positions = mt5.positions_get() or ()
            except Exception as e:  # noqa: BLE001
                self._mt5 = None
                return {**base, "connected": False, "error": str(e)}
            if positions:
                days = set(self.state.get("days", []))
                days.add(day_key(now, self.state.get("tz", RESET_TZ)))
                self.state["days"] = sorted(days)
            st = check(self.state, float(info["balance"]), float(info["equity"]), now)
            for text in due_warnings(self.state, st):
                self.notify(text)
            self.save()
            demo = info.get("trade_mode") == 0 if "trade_mode" in info else a.get("kind") == "demo"
            return {**base, "connected": True, "login": info.get("login"), "server": info.get("server"),
                    "company": info.get("company"), "demo": demo, "open": len(positions), **st}  # fmt: skip
