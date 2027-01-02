"""A prop-firm MetaTrader 5 account, watched live against the firm's rules. It only reads and warns.

The account runs in its own portable MetaTrader (%LOCALAPPDATA%\\apex\\prop-terminal, copied from the
installed one), so the main Exness terminal and its prices are never touched. The owner signs in to that
terminal himself: APEX never sees or keeps the password. APEX then attaches to the terminal by its path
(one helper process, apex/mt5remote.py) and reads balance, equity and open positions.

Rules (the challenge presets in apex/mytrades.py, from each firm's published pages, or the owner's own):
- daily loss: from the balance at the firm's day reset (midnight Prague time; FundingPips: the higher of
  balance and equity), measured on equity, so open losses count as the firms count them;
- maximum loss: from the starting balance, trailing from the highest balance, or (FTMO 1-step) trailing
  from each day's opening balance up to the starting balance;
- profit target, counted only once the minimum trading days are met (and, where the firm has one, the
  best-day consistency rule holds);
- inactivity, news windows and weekend holding where the firm has them.
Limits are sizes of the challenge (10,000 -> 5% is 500); profit and loss count from the demo's balance at
the start of the phase, so a demo that holds a different amount still works.

Enforced like a prop firm, on the demo only: breaking a limit closes every open trade (the owner's too),
cancels pending orders and ends the try. While a try is over (failed, or passed and waiting for the next
phase) anything opened on the demo is closed at once. Before closing anything APEX checks the account is
a demo and is the linked login; on any other account it only warns. The owner can switch enforcing off.
A fast check runs every 2 seconds; the full one (history, curve, trading days) every 30.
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

from apex.files import read_json, save_text
from apex.mytrades import CHALLENGES

log = logging.getLogger("apex.propwatch")
LEVELS = (50, 80, 95)
# Profit target of each phase, from the firms' published rules; after the last one the account is funded.
PHASES = {"ftmo-2step": [10.0, 5.0], "ftmo-2step-p2": [5.0], "ftmo-1step": [10.0],
          "fundednext-stellar-2": [8.0, 5.0], "fundednext-stellar-1": [10.0], "one-step-trailing": [10.0],
          "fundingpips-2step": [8.0, 5.0], "fundingpips-2step-3": [8.0, 5.0], "fundingpips-pro": [6.0, 6.0],
          "fundingpips-flex": [10.0, 8.0], "fundingpips-1step": [12.0], "fundingpips-1step-2": [12.0]}  # fmt: skip
FIT = {  # one plain line on what sets each program apart, from its own numbers
    "ftmo-2step": "Wide loss limits, but two targets and at least 4 trading days in each phase.",
    "ftmo-1step": "One target. The day limit is tight, and the max loss line follows your best end-of-day balance.",
    "fundednext-stellar-2": "A lower first target with wide limits, but at least 5 trading days in each phase.",
    "fundednext-stellar-1": "One target and done in 2 days at the earliest, with only 6% to lose in total.",
    "fundingpips-2step": "Wide limits and a lower first target, with 3 trading days in each phase.",
    "fundingpips-2step-3": "The same targets with no minimum days, in return for a tighter day limit.",
    "fundingpips-pro": "The lowest first target here, but the least room: 6% to lose in total.",
    "fundingpips-flex": "More total room than most (12%), in return for higher targets.",
    "fundingpips-1step": "One target, the highest here, with 12% of total room.",
    "fundingpips-1step-2": "The same single target with the tightest day limit here.",
    "one-step-trailing": "For firms whose max loss line climbs with your balance. Not one firm's own rules.",
}
DEMO = 0  # MetaTrader's ACCOUNT_TRADE_MODE_DEMO
NEWS_MIN = 2  # minutes either side of a high-impact release, where a challenge forbids news trading
RESET_TZ = "Europe/Prague"  # where FTMO, FundedNext and most firms reset the trading day


def programs() -> list[dict]:
    """Every challenge with its rules, grouped by firm on the page's cards. Phase 2 is part of its program, not a card."""
    out = []
    for key, r in CHALLENGES.items():
        if key == "ftmo-2step-p2":
            continue
        name = r["name"].replace(" (phase 1)", "")
        firm, program = name.split(" ", 1) if r["source"] else ("Other firms", name)
        keep = ("daily_loss_pct", "max_loss_pct", "min_days", "trailing", "day_rule", "consistency", "inactivity_days",
                "news", "weekend", "leverage", "tz", "source")  # fmt: skip
        out.append({"key": key, "firm": firm, "program": program[0].upper() + program[1:], "phases": PHASES[key],
                    "fit": FIT[key], "higher": r.get("day_from") == "higher", "read": r.get("read", "30 Dec 2026"),
                    **{k: r[k] for k in keep}})  # fmt: skip
    return out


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
    size = float(state["start_balance"])  # the challenge's size: the limits are % of it
    base = float(state.get("base", size))  # the demo's balance when this phase started
    key = day_key(now, state.get("tz", RESET_TZ))
    trailing = rule.get("trailing")
    if state.get("day") != key:  # a new trading day: its loss counts from this balance
        state["day"], state["day_start"], state["warned"] = key, balance, {}
        state["day_from"] = max(balance, equity) if rule.get("day_from") == "higher" else balance
        if trailing == "eod":
            state["peak"] = max(float(state.get("peak", base)), balance)
    if trailing and trailing != "eod":
        state["peak"] = max(float(state.get("peak", base)), balance)
    day_from = float(state.get("day_from", state["day_start"]))
    of = size + day_from - base if rule.get("day_from") == "higher" else size  # what the daily % is taken of
    daily_limit = of * rule["daily_loss_pct"] / 100
    max_limit = size * rule["max_loss_pct"] / 100
    peak = float(state.get("peak", base))
    # "eod": moves up with each day's opening balance, up to the start
    floor = min(peak - max_limit, base) if trailing == "eod" else (peak if trailing else base) - max_limit
    daily_used = max(0.0, day_from - equity)
    max_used = max(0.0, (floor + max_limit) - equity)
    target = size * rule["target_pct"] / 100
    out = {
        "balance": round(balance, 2), "equity": round(equity, 2),
        "profit": round(balance - base, 2), "target": round(target, 2),
        "target_pct_done": round(max(0.0, (balance - base) / target * 100), 1) if target else 0,
        "daily": {"limit": round(daily_limit, 2), "used": round(daily_used, 2),
                  "pct": round(daily_used / daily_limit * 100, 1) if daily_limit else 0,
                  "room": round(daily_limit - daily_used, 2)},
        "max": {"limit": round(max_limit, 2), "used": round(max_used, 2), "floor": round(floor, 2),
                "pct": round(max_used / max_limit * 100, 1) if max_limit else 0,
                "room": round(equity - floor, 2)},
        "room": round(min(daily_limit - daily_used, equity - floor), 2),  # the nearer of the two limits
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


def as_dict(info) -> dict:
    """A MetaTrader record (or a test double) as a dict."""
    if hasattr(info, "_asdict"):
        return info._asdict()
    return dict(info) if isinstance(info, dict) else dict(vars(info))


def open_trades(positions, why: dict | None = None) -> list[dict]:
    """The open trades for the page, with why APEX couldn't close one where it tried."""
    out, why = [], why or {}
    for p in positions or ():
        try:
            out.append({"ticket": p.ticket, "symbol": p.symbol, "side": "BUY" if int(p.type) == 0 else "SELL",
                        "lots": p.volume, "open": p.price_open, "now": p.price_current,
                        "sl": getattr(p, "sl", 0) or None, "tp": getattr(p, "tp", 0) or None,
                        "pnl": round(float(p.profit) + float(getattr(p, "swap", 0) or 0), 2),
                        "close_error": why.get(p.ticket)})  # fmt: skip
        except (AttributeError, TypeError, ValueError):
            continue
    return out


def is_safe_demo(info, login) -> bool:
    """Only a demo, and only the linked one: a missing trade mode or another login never counts."""
    if info is None:
        return False
    get = info.get if isinstance(info, dict) else (lambda k, d=None: getattr(info, k, d))
    mode = get("trade_mode")
    try:
        return mode is not None and int(mode) == DEMO and int(get("login") or -1) == int(login)
    except (TypeError, ValueError):
        return False


def fillings(mt5, symbol: str) -> list[int]:
    """The order-filling types to try for a symbol, the ones it says it takes first."""
    mode = int(getattr(mt5.symbol_info(symbol), "filling_mode", 0) or 0)
    order = []
    if mode & 2:
        order.append(mt5.ORDER_FILLING_IOC)
    if mode & 1:
        order.append(mt5.ORDER_FILLING_FOK)
    order.append(mt5.ORDER_FILLING_RETURN)
    for f in (mt5.ORDER_FILLING_IOC, mt5.ORDER_FILLING_FOK):  # the broker may answer otherwise
        if f not in order:
            order.append(f)
    return order


ALGO_OFF = "Algo Trading is off in the challenge MetaTrader: APEX can't close trades or copy. Turn it on (toolbar button goes green)."
RETRY_CLOSE = 10  # seconds between tries to close while closing keeps failing


def algo_off(mt5, info=None) -> str | None:
    """Why MetaTrader won't take APEX's orders, or None. Its Algo Trading button (terminal) and the account's
    own "expert advisors may trade" flag both have to be on; a fake or old terminal without them counts as on."""
    try:
        term = mt5.terminal_info() if hasattr(mt5, "terminal_info") else None
    except Exception:  # noqa: BLE001
        term = None
    if term is not None and getattr(term, "trade_allowed", True) is False:
        return ALGO_OFF
    if info is None:
        try:
            info = mt5.account_info()
        except Exception:  # noqa: BLE001
            info = None
    expert = info.get("trade_expert", True) if isinstance(info, dict) else getattr(info, "trade_expert", True)
    if expert is False:
        return "This account doesn't let expert advisors trade, so APEX can't close trades or copy."
    return None


def _no_answer(mt5) -> str:
    """MetaTrader's own reason when order_send returned nothing."""
    try:
        code, text = mt5.last_error()
        return f"MetaTrader said {text} ({code})"
    except Exception:  # noqa: BLE001
        return "MetaTrader gave no answer"


def close_all(mt5, positions, why: str = "APEX: challenge rule", rounds: int = 3) -> tuple[int, list[str]]:
    """Close every open trade at the market. Returns how many closed and what could not be closed."""
    done, failed = 0, []
    for p in positions:
        last = "no answer"
        for _ in range(rounds):
            ok = False
            for fill in fillings(mt5, p.symbol):
                try:
                    tick = mt5.symbol_info_tick(p.symbol)
                    buy = int(p.type) == 0
                    r = mt5.order_send({"action": mt5.TRADE_ACTION_DEAL, "symbol": p.symbol, "volume": p.volume,
                                        "type": mt5.ORDER_TYPE_SELL if buy else mt5.ORDER_TYPE_BUY,
                                        "position": p.ticket, "price": tick.bid if buy else tick.ask,
                                        "deviation": 100, "type_filling": fill, "comment": why[:31]})  # fmt: skip
                except Exception as e:  # noqa: BLE001
                    last = str(e)
                    continue
                if r is not None and r.retcode == mt5.TRADE_RETCODE_DONE:
                    ok = True
                    break
                last = _no_answer(mt5) if r is None else f"{r.retcode} {getattr(r, 'comment', '')}".strip()
            if ok:
                done += 1
                break
            time.sleep(0.2)
        else:
            failed.append(f"{p.symbol} #{p.ticket}: {last}")
    return done, failed


def cancel_orders(mt5, orders) -> int:
    n = 0
    for o in orders or ():
        try:
            r = mt5.order_send({"action": mt5.TRADE_ACTION_REMOVE, "order": o.ticket})
            n += int(r is not None and r.retcode == mt5.TRADE_RETCODE_DONE)
        except Exception:  # noqa: BLE001
            log.warning("prop: could not cancel order %s", getattr(o, "ticket", "?"), exc_info=True)
    return n


def day_split(deals, since: float, tz: str) -> dict[str, list[float]]:
    """Each day's closed trades and fees apart: MetaTrader's history shows a trade's profit without the
    commission, which Exness books when the trade opens, so the day's result is the two together."""
    out: dict[str, list[float]] = {}
    for d in deals or ():
        if float(d.time) < since or getattr(d, "type", 0) not in (0, 1):  # buys and sells, not balance
            continue
        day = out.setdefault(day_key(float(d.time), tz), [0.0, 0.0])
        day[0] += float(getattr(d, "profit", 0) or 0)
        day[1] += sum(float(getattr(d, k, 0) or 0) for k in ("commission", "swap", "fee"))
    return {k: [round(a, 2), round(b, 2)] for k, (a, b) in out.items()}


def trading_days(deals, since: float, tz: str, day_rule: str = "open") -> list[str]:
    """Days that count, as the firm counts them: a position opened that day ("open", FTMO) or a trade
    closed with a profit or loss ("pnl", FundedNext)."""
    days = set()
    for d in deals or ():
        if float(d.time) < since or getattr(d, "type", 0) not in (0, 1):  # buys and sells, not balance
            continue
        entry = int(getattr(d, "entry", 0))
        if (day_rule == "pnl" and entry in (1, 2, 3) and float(d.profit) != 0) or (
            day_rule != "pnl" and entry == 0
        ):
            days.add(day_key(float(d.time), tz))
    return sorted(days)


def best_day_share(results: dict, profit: float) -> float | None:
    """The best day's profit as % of the total profit (None while there's no profit)."""
    if profit <= 0 or not results:
        return None
    return round(max(results.values()) / profit * 100, 1)


def weekend_close_due(now: float) -> bool:
    """Friday from 20:45 UTC, before most markets close for the weekend, until Sunday night."""
    t = time.gmtime(now)
    return (
        (t.tm_wday == 4 and (t.tm_hour, t.tm_min) >= (20, 45))
        or t.tm_wday == 5
        or (t.tm_wday == 6 and t.tm_hour < 21)
    )


def news_window(events, now: float, minutes: int = NEWS_MIN) -> dict | None:
    """A high-impact release within `minutes` of now, or None."""
    for e in events or ():
        at = e["time"].timestamp() if hasattr(e["time"], "timestamp") else float(e["time"])
        if e.get("impact") == "High" and abs(now - at) <= minutes * 60:
            return e
    return None


class PropWatch:
    """The linked prop-challenge account: rules in data/prop.json, the account itself in apex.live
    (attach-only, demo-only copying) and its MetaTrader in its own folder."""

    def __init__(self, data_dir: Path, notify=None, connect=None, live=None, news=None):
        self.path = Path(data_dir) / "prop.json"
        self.notify = notify or (lambda text: None)
        self._connect = connect  # tests give a fake MetaTrader; default: attach to the prop terminal
        self.live = live
        self.news = news  # () -> high-impact events, for a challenge that forbids news trading
        self._mt5 = None
        self._said: set[str] = set()  # warnings already sent this try
        self._next_close = 0.0  # while closing keeps failing: not before this time
        self._close_why: dict[int, str] = {}  # ticket -> why it couldn't be closed, for the page
        self._lock = threading.RLock()
        self.state: dict[str, Any] = self._load()
        if live is not None:
            live.prop_guard = self.guard

    def _load(self) -> dict[str, Any]:
        doc = read_json(self.path, {})  # waits for OneDrive: starting empty would forget the whole challenge
        return doc if isinstance(doc, dict) else {}

    def reload(self) -> None:
        """Read the challenge again: another laptop ran it while this one stood by."""
        with self._lock:
            self.state = self._load()
            self._said.clear()
            self._same = None

    def save(self) -> None:
        # Checked every few seconds; the file sits in OneDrive, which uploads every write. Write when something
        # other than the "last trade" clock changed, or at least every two minutes.
        text = json.dumps(self.state, indent=1)
        same = json.dumps({k: v for k, v in self.state.items() if k != "last_trade"}, sort_keys=True)
        if same == getattr(self, "_same", None) and time.time() - getattr(self, "_wrote", 0) < 120:
            return
        save_text(self.path, text)
        self._same, self._wrote = same, time.time()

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
            base = float(info.balance)
            self.state = {"preset": preset, "rule": rule, "start_balance": float(start_balance), "base": base,
                          "peak": base, "login": int(info.login), "linked": time.time(), "tz": rule.get("tz") or RESET_TZ,
                          "days": [], "phases": phases, "phase": 1, "try": 1, "tries": [], "result": None,
                          "safety_pct": GUARD_PCT, "enforce": True, "curve": [], "results": {},
                          "started": time.time(), "last_trade": time.time()}  # fmt: skip
            self._said = set()
            self._algo(m, info)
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
        if on:
            with self._lock:
                off = algo_off(self._terminal())
            if off:
                raise RuntimeError(off)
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
            held = mt5.positions_get()
            if held is None:  # an error, not "no trades": how much is at risk isn't known
                return False, 0.0, "its open trades can't be read right now"
            at_risk = open_risk(mt5, held)
            with contextlib.suppress(Exception):  # waiting orders count as if they filled and hit their stops
                from apex.owner_orders import pending_risk

                at_risk += pending_risk(mt5, mt5.orders_get() if hasattr(mt5, "orders_get") else ())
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
                info = as_dict(info)
                positions = mt5.positions_get() or ()
            except Exception as e:  # noqa: BLE001
                self._mt5 = None
                return {**base, "connected": False, "error": str(e)}
            s = self.state
            tz, rule = s.get("tz", RESET_TZ), s["rule"]
            since = float(s.get("started") or 0)
            try:
                deals = (
                    mt5.history_deals_get(since - 60, now + 86_400)
                    if hasattr(mt5, "history_deals_get")
                    else None
                )
            except Exception:  # noqa: BLE001
                deals = None
            if deals is not None:
                s["days"] = trading_days(deals, since, tz, rule.get("day_rule", "open"))
                s["split"] = day_split(deals, since, tz)
                trades = [float(d.time) for d in deals if getattr(d, "type", 0) in (0, 1)]
                if trades:
                    s["last_trade"] = max(trades + [float(s.get("last_trade") or 0)])
            elif positions:  # no history from this terminal: a day with a trade open counts
                s["days"] = sorted({*s.get("days", []), day_key(now, tz)})
            if positions:
                s["last_trade"] = now
            st = check(s, float(info["balance"]), float(info["equity"]), now)
            for text in due_warnings(s, st):
                self.notify(text)
            self._progress(st, info, positions, now, mt5)
            self._enforce(st, info, positions, now, mt5)
            self.save()
            demo = is_safe_demo(info, s.get("login", info.get("login")))
            phases = s.get("phases") or [s["rule"]["target_pct"]]
            return {**base, "connected": True, "tz": s.get("tz", RESET_TZ), "login": info.get("login"), "server": info.get("server"),
                    "company": info.get("company"), "demo": demo, "open": len(positions), **st,
                    "preset": s.get("preset"), "presets": {k: v["name"] for k, v in CHALLENGES.items()},
                    "phase": s.get("phase", 1), "phases": phases, "funded": s.get("phase", 1) > len(phases),
                    "try": s.get("try", 1), "tries": s.get("tries", []), "result": s.get("result"),
                    "why": s.get("why"), "safety_pct": s.get("safety_pct", GUARD_PCT),
                    "enforce": bool(s.get("enforce", True)), "enforced": s.get("enforced", []),
                    "rules": self.rules(st, now), "leverage": info.get("leverage"), "base": s.get("base"),
                    "positions": open_trades(positions, self._close_why), "algo": self._algo(mt5, info),
                    "open_pnl": round(float(info["equity"]) - float(info["balance"]), 2),
                    "profit_open": round(float(info["equity"]) - float(s.get("base", s["start_balance"])), 2),
                    "curve": s.get("curve", [])[-400:],
                    "results": sorted(s.get("results", {}).items())[-14:], "split": s.get("split", {}),
                    "resets_in": next_reset(now, s.get("tz", RESET_TZ)) - now}  # fmt: skip

    def _progress(self, st: dict, info: dict, positions, now: float, mt5) -> None:
        """Balance curve, each day's result, pass or fail, and "close before a breach"."""
        s = self.state
        curve = s.setdefault("curve", [])
        if not curve or now - curve[-1][0] >= 300 or st["broken"]:
            curve.append([int(now), st["balance"], st["equity"]])
            del curve[:-2000]
        s.setdefault("results", {})[s["day"]] = round(st["balance"] - s["day_start"], 2)
        if s.get("result"):
            return
        phases = s.get("phases") or [s["rule"]["target_pct"]]
        target, rule = st["target"], s["rule"]
        idle = rule.get("inactivity_days")
        share = best_day_share(s.get("results", {}), st["profit"])
        consistent = not rule.get("consistency") or (share is not None and share <= rule["consistency"])
        if st["broken"]:
            self._end("failed", st["broken"], st, now)
        elif idle and now - float(s.get("last_trade") or s.get("started") or now) > idle * 86_400:
            self._end("failed", f"No trade for {idle} days", st, now)
        elif (s.get("phase", 1) <= len(phases) and target and st["profit"] >= target and not positions
              and st["days"] >= st["min_days"] and consistent):  # fmt: skip
            self._end("passed", f"target reached in {st['days']} trading day(s)", st, now)

    def _end(self, result: str, why: str, st: dict, now: float) -> None:
        s = self.state
        s["result"], s["why"] = result, why
        phases = s.get("phases") or [s["rule"]["target_pct"]]
        s.setdefault("tries", []).append({"try": s.get("try", 1), "phase": s.get("phase", 1), "result": result,
                                          "why": why, "start": s.get("started"), "end": now, "profit": st["profit"],
                                          "preset": s.get("preset"), "phases": len(phases),
                                          "all_passed": result == "passed" and s.get("phase", 1) >= len(phases)})  # fmt: skip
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

    def change_firm(self, preset: str) -> None:
        """The same demo under another firm's rules, from phase 1. Its size, safety stop, enforcing and copying
        stay. A try that was already being traded is kept in the list as stopped."""
        if preset not in CHALLENGES:
            raise ValueError(f"Unknown challenge rules {preset!r}: pick one from the list.")
        with self._lock:
            s = self.state
            if not s.get("rule"):
                raise RuntimeError("Link the challenge account first.")
            m = self._terminal()
            info = m.account_info()
            if info is None:
                raise RuntimeError("Sign in to the demo account in its MetaTrader window first.")
            if m.positions_get():
                raise RuntimeError(
                    "Close the demo's open trades first: a firm's rules can't change mid-trade."
                )
            try_, now, base = s.get("try", 1), time.time(), float(info.balance)
            traded = bool(s.get("days")) or abs(base - float(s.get("base", base))) >= 0.01
            if traded and not s.get("result"):
                s.setdefault("tries", []).append({"try": try_, "phase": s.get("phase", 1), "result": "stopped",
                                                  "why": "Changed to another firm", "start": s.get("started"), "end": now,
                                                  "profit": round(base - float(s.get("base", base)), 2),
                                                  "preset": s.get("preset"), "phases": len(s.get("phases") or [1]),
                                                  "all_passed": False})  # fmt: skip
            rule = dict(CHALLENGES[preset])
            s.update({"preset": preset, "rule": rule, "tz": rule.get("tz") or RESET_TZ,
                      "phases": PHASES.get(preset, [rule["target_pct"]])})  # fmt: skip
            self._restart(base, phase=1, try_=try_ + 1 if traded or s.get("result") else try_)

    def _restart(self, start_balance: float | None, phase: int, try_: int) -> None:
        """A new phase or try: the challenge keeps its size; profit and loss count from the demo's balance now
        (or from `start_balance`, when the owner opened a new demo holding that much)."""
        s = self.state
        base = start_balance
        if not base:
            info = self._terminal().account_info()
            if info is None:
                raise RuntimeError("Sign in to the demo account in its MetaTrader window first.")
            base = float(info.balance)
        phases = s.get("phases") or [s["rule"]["target_pct"]]
        s["rule"]["target_pct"] = phases[phase - 1] if phase <= len(phases) else 0.0
        s.update({"base": float(base), "phase": phase, "try": try_, "result": None, "why": None, "days": [],
                  "peak": float(base), "day": None, "warned": {}, "curve": [], "results": {}, "enforced": [],
                  "started": time.time(), "last_trade": time.time()})  # fmt: skip
        self._said = set()
        self.save()

    def settings(self, safety_pct: float | None = None, enforce: bool | None = None) -> None:
        with self._lock:
            if safety_pct is not None:
                try:
                    pct = float(safety_pct)
                except (TypeError, ValueError):
                    raise ValueError("The safety stop must be a number of percent.") from None
                self.state["safety_pct"] = min(max(pct, 30.0), 95.0)
            if enforce is not None:
                if not isinstance(enforce, bool):  # "false" as text would otherwise switch it on
                    raise ValueError("enforce must be true or false.")
                self.state["enforce"] = enforce
            self.save()

    # ------------------------------------------------------------------ enforcing, like a prop firm
    def tick(self, now: float | None = None) -> None:
        """The fast check (every 2 seconds): balance, equity and open trades only, and act on a breach."""
        now = now or time.time()
        with self._lock:
            s = self.state
            if not s.get("rule") or not s.get("enforce", True):
                return
            try:
                mt5 = self._terminal()
                info = mt5.account_info()
                if info is None:
                    return
                info = as_dict(info)
                positions = mt5.positions_get() or ()
            except Exception:  # noqa: BLE001
                self._mt5 = None
                return
            day, result = s.get("day"), s.get("result")
            st = check(s, float(info["balance"]), float(info["equity"]), now)
            if st["broken"] and not result:
                self._end("failed", st["broken"], st, now)
            self._enforce(st, info, positions, now, mt5)
            if s.get("day") != day or s.get("result") != result:
                self.save()

    def live_view(self, now: float | None = None) -> dict:
        """The light answer for the page every 2 seconds while it's open: the numbers that move."""
        now = now or time.time()
        with self._lock:
            s = self.state
            if not s.get("rule"):
                return {"linked": False}
            try:
                mt5 = self._terminal()
                info = mt5.account_info()
                if info is None:
                    return {"linked": True, "connected": False}
                positions = mt5.positions_get() or ()
            except Exception as e:  # noqa: BLE001
                self._mt5 = None
                return {"linked": True, "connected": False, "error": str(e)}
            st = check(
                dict(s, warned={}), float(info.balance), float(info.equity), now
            )  # a copy: saves nothing
            phases = s.get("phases") or [s["rule"]["target_pct"]]
            return {"linked": True, "connected": True, **st, "result": s.get("result"),
                    "phase": s.get("phase", 1), "funded": s.get("phase", 1) > len(phases),
                    "open_pnl": round(float(info.equity) - float(info.balance), 2),
                    "profit_open": round(float(info.equity) - float(s.get("base", s["start_balance"])), 2),
                    "positions": open_trades(positions, self._close_why), "algo": self._algo(mt5, info),
                    "resets_in": next_reset(now, s.get("tz", RESET_TZ)) - now}  # fmt: skip

    def _enforce(self, st: dict, info: dict, positions, now: float, mt5) -> None:
        """Breaking a rule closes everything; while a try is over, anything opened is closed at once."""
        s = self.state
        if not s.get("enforce", True):
            return
        rule = s["rule"]
        why = None
        if s.get("result") == "failed":
            why = f"try {s.get('try', 1)} failed ({s.get('why')})"
        elif s.get("result") == "passed":
            why = f"phase {s.get('phase', 1)} passed: start the next phase to trade again"
        elif rule.get("weekend") is False and weekend_close_due(now):
            why = "no trades over the weekend in this challenge"
        elif rule.get("news") is False and self.news and (e := news_window(self.news(), now)):
            why = f"no trading {NEWS_MIN} min around {e.get('title', 'a big release')}"
        if not why:
            return
        try:
            orders = mt5.orders_get() if hasattr(mt5, "orders_get") else ()
        except Exception:  # noqa: BLE001
            orders = ()
        if not positions and not orders:
            return
        if not is_safe_demo(info, s.get("login")):  # never close anything on another account
            key = f"notdemo:{info.get('login')}"
            if key not in self._said:
                self._said.add(key)
                self.notify(
                    f"Challenge account: {why}, but this isn't the linked demo account, so APEX closed nothing."
                )
            return
        if now < self._next_close:
            return  # the last try failed: wait a little rather than ask MetaTrader every 2 seconds
        off = self._algo(mt5, info)
        if off:  # MetaTrader would refuse every order: don't send any, say why once
            self._close_why = {p.ticket: off for p in positions}
            self._next_close = now + RETRY_CLOSE
            if "closefail:" + off not in self._said:
                self._said.add("closefail:" + off)
                log.warning("prop: %s, but couldn't close %d trade(s): %s", why, len(positions), off)
                self._record(now, why, 0, 0, [f"{p.symbol} #{p.ticket}: {off}" for p in positions])
            return
        closed, failed = close_all(mt5, positions, "APEX challenge rule")
        cancelled = cancel_orders(mt5, orders)
        self._close_why = {}
        for f in failed:
            head, _, reason = f.partition(": ")
            with contextlib.suppress(ValueError):
                self._close_why[int(head.rsplit("#", 1)[1])] = reason
        self._next_close = now + RETRY_CLOSE if failed else 0.0
        reasons = sorted({f.partition(": ")[2] for f in failed})
        key = "closefail:" + "|".join(reasons)
        if failed and key in self._said and not closed and not cancelled:
            return  # the same failure again: said already
        if failed:
            self._said.add(key)
            log.warning("prop: %s; couldn't close %s", why, "; ".join(failed))
        text = f"Challenge account: {why}. Closed {closed} trade(s)" + (
            f", cancelled {cancelled} order(s)" if cancelled else ""
        )
        if failed:
            text += f". Could not close: {'; '.join(failed)}"
        self.notify(text + ".")
        self._record(now, why, closed, cancelled, failed)

    def _record(self, now: float, why: str, closed: int, cancelled: int, failed: list[str]) -> None:
        s = self.state
        s.setdefault("enforced", []).append({"at": int(now), "why": why, "closed": closed, "cancelled": cancelled,
                                             "failed": failed})  # fmt: skip
        del s["enforced"][:-50]
        self.save()

    def _algo(self, mt5, info=None) -> str | None:
        """Is MetaTrader taking APEX's orders? Warns the phone once each time it stops (not the Telegram group)."""
        off = algo_off(mt5, info)
        if off and "algo" not in self._said:
            self._said.add("algo")
            self.notify(f"Challenge account: {off}")
        elif (
            not off and "algo" in self._said
        ):  # back on: warn again next time, and try to close straight away
            self._said = {k for k in self._said if k != "algo" and not k.startswith("closefail:")}
            self._next_close, self._close_why = 0.0, {}
        return off

    def rules(self, st: dict, now: float) -> list[dict]:
        """Each rule of the challenge with its live state, for the page: ok, warn, bad or info."""
        s, rule = self.state, self.state["rule"]
        lvl = lambda pct: "bad" if pct >= 100 else "warn" if pct >= 50 else "ok"  # noqa: E731
        where = {
            "Europe/Prague": "Prague time",
            "Europe/Athens": "server time, GMT+2 or GMT+3 in summer",
        }.get(s.get("tz", RESET_TZ), s.get("tz", RESET_TZ))
        out = [
            {"name": "Daily loss", "value": f"{rule['daily_loss_pct']:g}%", "state": lvl(st["daily"]["pct"]),
             "live": f"{st['daily']['used']:,.2f} of {st['daily']['limit']:,.2f} used today",
             "how": f"Counted on equity from the higher of balance and equity when the firm's day starts (midnight {where}), "
                    "so profit still open at that moment counts as yours to lose." if rule.get("day_from") == "higher" else
                    f"Counted on equity from the balance when the firm's day starts (midnight {where}), so a "
                    "trade's open loss carries into the new day, as the firm counts it."},
            {"name": "Max loss", "value": f"{rule['max_loss_pct']:g}%"
             + {"eod": ", trails daily", True: ", trailing"}.get(rule.get("trailing"), ", static"),
             "state": lvl(st["max"]["pct"]), "live": f"equity must stay above {st['max']['floor']:,.2f}",
             "how": "Breaking it, even for a moment, closes everything and ends the try."},
            {"name": "Profit target", "value": f"{rule['target_pct']:g}%" if rule["target_pct"] else "none",
             "state": "ok" if st["target_pct_done"] >= 100 else "info",
             "live": f"{st['profit']:+,.2f} of {st['target']:,.2f}, with every trade closed",
             "how": "Counts only once the minimum trading days are met."},
            {"name": "Minimum trading days", "value": str(rule.get("min_days") or 0),
             "state": "ok" if st["days"] >= st["min_days"] else "info", "live": f"{st['days']} so far",
             "how": ("A day with a trade closed with a profit or loss, " if rule.get("day_rule") == "pnl" else
                     "A day with a position opened, ") + f"midnight to midnight ({where})."},
        ]  # fmt: skip
        if rule.get("consistency"):
            share = best_day_share(s.get("results", {}), st["profit"])
            out.append({"name": "Best day", "value": f"at most {rule['consistency']:g}% of the profit",
                        "state": "info" if share is None else "ok" if share <= rule["consistency"] else "warn",
                        "live": "no profit yet" if share is None else f"best day is {share:g}% of the profit",
                        "how": "Doesn't end the try: the target only counts while it holds."})  # fmt: skip
        if rule.get("inactivity_days"):
            idle = (now - float(s.get("last_trade") or s.get("started") or now)) / 86_400
            out.append({"name": "Inactivity", "value": f"{rule['inactivity_days']} days without a trade",
                        "state": "warn" if idle > rule["inactivity_days"] * 0.8 else "ok",
                        "live": f"last trade {idle:.0f} day(s) ago", "how": "Going past it ends the try."})  # fmt: skip
        out.append({"name": "News trading", "value": "allowed" if rule.get("news", True) else f"not {NEWS_MIN} min around big news",
                    "state": "info", "live": "", "how": "" if rule.get("news", True) else
                    "APEX uses its News calendar's high-impact releases and closes trades in the window."})  # fmt: skip
        out.append({"name": "Weekend holding", "value": "allowed" if rule.get("weekend", True) else "not allowed",
                    "state": "info", "live": "", "how": "" if rule.get("weekend", True) else
                    "APEX closes every trade from Friday 20:45 UTC."})  # fmt: skip
        if rule.get("leverage"):
            out.append(
                {
                    "name": "Leverage",
                    "value": rule["leverage"],
                    "state": "info",
                    "live": "",
                    "how": "Not enforced: APEX sizes the bot's trades by risk, not leverage.",
                }
            )
        return out
