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
Warnings go out once per rule per level (50, 80, 95% of a limit used) per day.

A challenge runs in phases (phase 1, phase 2, then funded, as the firm publishes them). A broken limit
ends the try; a reached target with the minimum days and nothing open passes the phase, and the owner
starts the next one. Trades are closed only if the owner switched on "close before a breach" (off by
default), and only on a demo account.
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
# Profit target of each phase, from the firms' published rules; after the last one the account is funded.
PHASES = {"ftmo-2step": [10.0, 5.0], "ftmo-2step-p2": [5.0], "fundednext-stellar-2": [8.0, 5.0],
          "fundednext-stellar-1": [10.0], "one-step-trailing": [10.0]}  # fmt: skip
CLOSE_AT = 95  # "close before a breach": at 95% of a loss limit used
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


def next_reset(now: float, tz: str = RESET_TZ) -> float:
    """When the firm's next trading day starts (midnight in its time zone)."""
    from datetime import datetime, timedelta

    local = datetime.fromtimestamp(now, ZoneInfo(tz))
    return (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def close_all(mt5, positions) -> int:
    """Close every open trade at the market (only for "close before a breach", which is off by default)."""
    n = 0
    for p in positions:
        try:
            tick = mt5.symbol_info_tick(p.symbol)
            buy = int(p.type) == 0
            r = mt5.order_send({"action": mt5.TRADE_ACTION_DEAL, "symbol": p.symbol, "volume": p.volume,
                                "type": mt5.ORDER_TYPE_SELL if buy else mt5.ORDER_TYPE_BUY, "position": p.ticket,
                                "price": tick.bid if buy else tick.ask, "deviation": 50,
                                "comment": "APEX: before a breach"})  # fmt: skip
            n += int(r is not None and r.retcode == mt5.TRADE_RETCODE_DONE)
        except Exception:  # noqa: BLE001
            log.warning("prop: could not close %s", getattr(p, "ticket", "?"), exc_info=True)
    return n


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
        if preset not in CHALLENGES:
            raise ValueError(f"Unknown challenge rules {preset!r}: pick one from the list.")
        rule = dict(CHALLENGES[preset])
        if custom:
            for k, lo, hi in (("target_pct", 0, 100), ("daily_loss_pct", 0.1, 50), ("max_loss_pct", 0.1, 50),
                              ("min_days", 0, 60)):  # fmt: skip
                if custom.get(k) not in (None, ""):
                    try:
                        v = float(custom[k])
                    except (TypeError, ValueError):
                        raise ValueError(f"{k.replace('_', ' ')} must be a number.") from None
                    if not lo <= v <= hi:
                        raise ValueError(f"{k.replace('_', ' ')} must be between {lo:g} and {hi:g}.")
                    rule[k] = v
            if "trailing" in custom:
                rule["trailing"] = bool(custom["trailing"])
            rule["name"] = custom.get("name") or rule["name"]
        with self._lock:
            m = self._attach()
            try:
                info = m.account_info()
            except Exception:
                with contextlib.suppress(Exception):
                    m.close()  # don't leave its helper process running after a failed link
                raise
            if info is None:
                with contextlib.suppress(Exception):
                    m.close()
                raise RuntimeError("Sign in to the demo account in its MetaTrader window first.")
            if self.live is not None:
                self.live.add_prop(info, m)
            else:
                self._mt5 = m
            phases = PHASES.get(preset, [rule["target_pct"]])
            rule["target_pct"] = phases[0]
            self.state = {"preset": preset, "rule": rule, "start_balance": float(start_balance),
                          "login": int(info.login), "linked": time.time(), "tz": RESET_TZ, "days": [],
                          "phases": phases, "phase": 1, "try": 1, "tries": [], "result": None,
                          "safety_pct": GUARD_PCT, "auto_close": False, "curve": [], "results": {},
                          "started": time.time()}  # fmt: skip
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
            if self.state.get("result"):
                return (
                    False,
                    0.0,
                    f"this challenge phase has {self.state['result']}: start the next one first",
                )
            safe = float(self.state.get("safety_pct", GUARD_PCT))
            at_risk = open_risk(mt5, mt5.positions_get() or ())
            room = min(st["daily"]["limit"] * safe / 100 - st["daily"]["used"],
                       st["max"]["limit"] * safe / 100 - st["max"]["used"]) - at_risk  # fmt: skip
            if room <= 0:
                return False, 0.0, (f"your safety stop: {safe:g}% of a loss limit would be used counting the open "
                                    "trades' stops. Copying starts again tomorrow")  # fmt: skip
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
            self._progress(st, info, positions, now, mt5)
            self.save()
            demo = info.get("trade_mode") == 0 if "trade_mode" in info else a.get("kind") == "demo"
            s = self.state
            phases = s.get("phases") or [s["rule"]["target_pct"]]
            return {**base, "connected": True, "login": info.get("login"), "server": info.get("server"),
                    "company": info.get("company"), "demo": demo, "open": len(positions), **st,
                    "phase": s.get("phase", 1), "phases": phases, "funded": s.get("phase", 1) > len(phases),
                    "try": s.get("try", 1), "tries": s.get("tries", []), "result": s.get("result"),
                    "why": s.get("why"), "safety_pct": s.get("safety_pct", GUARD_PCT),
                    "auto_close": bool(s.get("auto_close")), "curve": s.get("curve", [])[-400:],
                    "results": sorted(s.get("results", {}).items())[-14:],
                    "resets_in": next_reset(now, s.get("tz", RESET_TZ)) - now}  # fmt: skip

    def _progress(self, st: dict, info: dict, positions, now: float, mt5) -> None:
        """Balance curve, each day's result, pass or fail, and "close before a breach"."""
        s = self.state
        curve = s.setdefault("curve", [])
        if not curve or now - curve[-1][0] >= 300 or st["broken"]:
            curve.append([int(now), st["balance"], st["equity"]])
            del curve[:-2000]
        s.setdefault("results", {})[s["day"]] = round(st["balance"] - s["day_start"], 2)
        if (s.get("auto_close") and positions and not s.get("result") and info.get("trade_mode", 0) == 0
                and max(st["daily"]["pct"], st["max"]["pct"]) >= CLOSE_AT):  # fmt: skip
            n = close_all(mt5, positions)
            self.notify(
                f"Challenge account: {n} trade(s) closed at {CLOSE_AT}% of a loss limit, before a breach."
            )
            log.warning("prop: closed %s positions before a breach", n)
        if s.get("result"):
            return
        phases = s.get("phases") or [s["rule"]["target_pct"]]
        target = st["target"]
        if st["broken"]:
            self._end("failed", st["broken"], st, now)
        elif (s.get("phase", 1) <= len(phases) and target and st["profit"] >= target and not positions
              and st["days"] >= st["min_days"]):  # fmt: skip
            self._end("passed", f"target reached in {st['days']} trading day(s)", st, now)

    def _end(self, result: str, why: str, st: dict, now: float) -> None:
        s = self.state
        s["result"], s["why"] = result, why
        s.setdefault("tries", []).append({"try": s.get("try", 1), "phase": s.get("phase", 1), "result": result,
                                          "why": why, "start": s.get("started"), "end": now,
                                          "profit": st["profit"]})  # fmt: skip
        word = "passed ✓" if result == "passed" else "failed"
        self.notify(f"Challenge phase {s.get('phase', 1)} {word}: {why}.")

    def next_phase(self, start_balance: float | None = None) -> None:
        """After a pass: the next phase (or funded), counted from the balance now (or a new demo's)."""
        with self._lock:
            if self.state.get("result") != "passed":
                raise RuntimeError("Pass this phase first.")
            self._restart(start_balance, phase=self.state.get("phase", 1) + 1, try_=self.state.get("try", 1))

    def new_try(self, start_balance: float | None = None) -> None:
        with self._lock:
            self._restart(start_balance, phase=1, try_=self.state.get("try", 1) + 1)

    def _restart(self, start_balance: float | None, phase: int, try_: int) -> None:
        s = self.state
        if not start_balance:
            info = self._terminal().account_info()
            if info is None:
                raise RuntimeError("Sign in to the demo account in its MetaTrader window first.")
            start_balance = float(info.balance)
        phases = s.get("phases") or [s["rule"]["target_pct"]]
        s["rule"]["target_pct"] = phases[phase - 1] if phase <= len(phases) else 0.0
        s.update({"start_balance": float(start_balance), "phase": phase, "try": try_, "result": None, "why": None,
                  "days": [], "peak": float(start_balance), "day": None, "warned": {}, "curve": [], "results": {},
                  "started": time.time()})  # fmt: skip
        self.save()

    def settings(self, safety_pct: float | None = None, auto_close: bool | None = None) -> None:
        with self._lock:
            if safety_pct is not None:
                try:
                    pct = float(safety_pct)
                except (TypeError, ValueError):
                    raise ValueError("The safety stop must be a number of percent.") from None
                self.state["safety_pct"] = min(max(pct, 30.0), 95.0)
            if auto_close is not None:
                if not isinstance(auto_close, bool):  # "false" as text would otherwise switch it on
                    raise ValueError("auto_close must be true or false.")
                self.state["auto_close"] = auto_close
            self.save()
