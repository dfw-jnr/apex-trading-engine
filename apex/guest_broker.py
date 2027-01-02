"""Guests' own MetaTrader 5 accounts: each signed-in guest links their own account, trades it by hand from their
own space, and may let the bot trade it.

Rules:
- Off until the owner switches "Allow guests to link accounts" on; real-money accounts need a second owner switch,
  "Allow real-money guest accounts", and the guest's own "at my own risk" tick.
- Each guest's account runs in its own portable MetaTrader (apex.mt5remote), never the owner's terminals. Everything
  a guest does goes through their own terminal only, so they can't reach the owner's accounts or another guest's.
- The password is sealed with Windows DPAPI in this PC's own secrets file (never the data folder, logs or git), and
  deleted on unlink.
- Every order is checked by MetaTrader (order_check) before it is sent, needs a stop loss, and the page asks to
  confirm it first.
- The bot trades a guest's account only when that guest switched it on, at the risk they chose (at most 1% a
  trade), with a daily loss stop, the same market rules as the owner's copy, and never while the owner's kill
  switch is on. Every bot order is logged in that guest's file.
- At most MAX_RUNNING guest terminals run at once; one that isn't used stops after IDLE seconds (unless its bot is on).
"""

from __future__ import annotations

import contextlib
import json
import logging
import math
import os
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from apex.files import put_in_place, read_json, save_text

log = logging.getLogger("apex.guest_broker")
MAGIC = 270_028  # the guests' bot orders (the owner's copy uses 270_027)
HAND = 270_029  # orders a guest placed by hand
MAX_RUNNING = 3
IDLE = 15 * 60
MAX_RISK = 1.0  # % of the balance a bot trade may risk on a guest's account
FRESH = 300  # seconds: only trades the bot has just opened are copied
KINDS = {0: "demo", 1: "contest", 2: "real"}
DONE = 10009
OWNER_DEFAULTS = {"allow_link": False, "allow_real": False, "stopped": False}


class GuestError(ValueError):
    """Something the guest can fix or should know (shown on their page)."""


def _local() -> Path:
    return Path(os.getenv("LOCALAPPDATA") or Path.home()) / "apex"


NOT_OPEN = "That trade isn't open on your account."


class GuestBrokers:
    def __init__(self, data_dir: Path, secrets: Path | None = None, terminals: Path | None = None,
                 terminal: Callable[[dict], Any] | None = None, clock: Callable[[], float] = time.time,
                 max_running: int = MAX_RUNNING, idle: float = IDLE):  # fmt: skip
        self.folder = Path(data_dir) / "guest_brokers"
        self.settings_path = Path(data_dir) / "guest_brokers.json"
        self.secrets = secrets or Path(
            os.getenv("APEX_GUEST_SECRETS_FILE") or _local() / "guest-secrets.json"
        )
        self.terminals = terminals or _local() / "guest-terminals"
        self._terminal = (
            terminal  # (account with password) -> MetaTrader-like; default: its own portable terminal
        )
        self.clock = clock
        self.max_running, self.idle = max_running, idle
        self.terms: dict[str, list] = {}  # gid -> [handle, last used]
        self.lock = threading.RLock()
        self.locks: dict[str, threading.RLock] = {}
        self.active = None  # () -> bool: False while another laptop is the active one

    # ------------------------------------------------------------------ files

    @property
    def owner(self) -> dict:
        s = read_json(self.settings_path, {})
        return {**OWNER_DEFAULTS, **(s if isinstance(s, dict) else {})}

    def _lock(self, gid: str) -> Any:
        """Held from reading a guest's file to saving it: two at once would undo each other (a bot switched off
        while an order was on its way came back on)."""
        return self.locks.setdefault(gid, threading.RLock())

    def _path(self, gid: str) -> Path:
        if not gid.isalnum():
            raise GuestError("Unknown account.")
        return self.folder / f"{gid}.json"

    def _load(self, gid: str) -> dict:
        d = read_json(self._path(gid), {})
        d = d if isinstance(d, dict) else {}
        d.setdefault("bot", {"on": False, "risk_pct": 0.5, "daily_loss_pct": 3.0})
        d.setdefault("tickets", {})
        d.setdefault("log", [])
        return d

    def _save(self, gid: str, d: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        save_text(self._path(gid), json.dumps(d, indent=1))

    def _log(self, gid: str, d: dict, msg: str) -> None:
        d["log"] = [{"at": int(self.clock()), "msg": msg}, *d["log"]][:200]
        log.info("guest %s: %s", gid, msg)

    def _read_secrets(self) -> dict:
        try:
            return json.loads(self.secrets.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _set_secret(self, gid: str, sealed: str | None) -> None:
        s = self._read_secrets()
        if sealed:
            s[gid] = sealed
        else:
            s.pop(gid, None)
        self.secrets.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.secrets.with_suffix(".tmp")
        tmp.write_text(json.dumps(s), encoding="utf-8")
        put_in_place(tmp, self.secrets)

    # ------------------------------------------------------------------ the owner's switches

    def set_owner(self, **changes: Any) -> dict:
        s = self.owner
        for k in OWNER_DEFAULTS:
            if k in changes and changes[k] is not None:
                s[k] = bool(changes[k])
        save_text(self.settings_path, json.dumps(s))
        if s["stopped"]:  # the kill switch: every guest's bot off
            for gid in self.guests():
                with self._lock(gid):
                    d = self._load(gid)
                    if d["bot"].get("on"):
                        d["bot"]["on"] = False
                        self._log(gid, d, "The owner stopped all guest trading: your bot is off.")
                        self._save(gid, d)
        return s

    def guests(self) -> list[str]:
        return sorted(p.stem for p in self.folder.glob("*.json")) if self.folder.exists() else []

    def overview(self) -> list[dict]:
        out = []
        for gid in self.guests():
            d = self._load(gid)
            if d.get("login"):
                out.append({"gid": gid, "email": d.get("email"), "login": d.get("login"), "server": d.get("server"),
                            "kind": d.get("kind"), "bot": bool(d["bot"].get("on")), "running": gid in self.terms})  # fmt: skip
        return out

    def unlink_all(self) -> int:
        n = 0
        for gid in self.guests():
            if self._load(gid).get("login"):
                self.unlink(gid)
                n += 1
        return n

    # ------------------------------------------------------------------ terminals

    def _start(self, gid: str, d: dict, password: str) -> Any:
        if self._terminal is not None:
            return self._terminal({**d, "password": password})
        from apex.mt5remote import RemoteMT5, make_terminal

        exe = make_terminal(self.terminals / gid)
        return RemoteMT5(exe, int(d["login"]), password, d["server"])

    def _stop(self, gid: str) -> None:
        t = self.terms.pop(gid, None)
        if t is not None:
            with contextlib.suppress(Exception):
                t[0].close()

    def _room(self, gid: str) -> None:
        """Make room for one more terminal, or say it is busy."""
        if gid in self.terms or len(self.terms) < self.max_running:
            return
        now = self.clock()
        idle = [g for g, (_, used) in self.terms.items()
                if not self._load(g)["bot"].get("on") and now - used > 60]  # fmt: skip
        if not idle:
            raise GuestError(
                "APEX is busy with other people's accounts right now. Try again in a few minutes."
            )
        self._stop(min(idle, key=lambda g: self.terms[g][1]))

    def _term(self, gid: str, d: dict) -> Any:
        with self.lock:
            t = self.terms.get(gid)
            if t is not None and getattr(t[0], "alive", True):
                t[1] = self.clock()
                return t[0]
            self._stop(gid)
            sealed = self._read_secrets().get(gid)
            if not sealed:
                raise GuestError("Link your account again: its password isn't saved on this PC.")
            from apex.live import unseal

            try:
                password = unseal(sealed)
            except Exception as e:  # noqa: BLE001
                raise GuestError("Link your account again: its saved password can't be read.") from e
            self._room(gid)
            m = self._start(gid, d, password)
            self.terms[gid] = [m, self.clock()]
            return m

    def reap(self) -> None:
        """Stop terminals nobody used for a while (a guest whose bot is on keeps theirs)."""
        now = self.clock()
        with self.lock:
            for gid, (_, used) in list(self.terms.items()):
                if now - used > self.idle and not self._load(gid)["bot"].get("on"):
                    self._stop(gid)

    def start(self) -> None:
        def run():
            while True:
                time.sleep(60)
                try:
                    self.retry()
                    self.reap()
                except Exception:  # noqa: BLE001
                    log.exception("guest terminals: reap failed")

        threading.Thread(target=run, daemon=True, name="guest-terminals").start()

    # ------------------------------------------------------------------ a guest's own actions

    def status(self, gid: str, start: bool = False) -> dict:
        o, d = self.owner, self._load(gid)
        base = {"allowed": o["allow_link"] and not o["stopped"], "allow_real": o["allow_real"], "stopped": o["stopped"],
                "linked": bool(d.get("login")), "bot": d["bot"], "log": d["log"][:30], "max_risk": MAX_RISK}  # fmt: skip
        if not d.get("login"):
            return base
        base.update(login=d["login"], server=d["server"], kind=d.get("kind"), real_ack=bool(d.get("real_ack")),
                    company=d.get("company"), running=gid in self.terms)  # fmt: skip
        if gid not in self.terms and not start:  # MetaTrader isn't started just to look
            return {**base, "account": d.get("seen"), "positions": None}
        try:
            with self._lock(gid):
                m = self._term(gid, d)
                info = m.account_info()
                pos = [p for p in (m.positions_get() or [])]
                waiting = [
                    o
                    for o in ((m.orders_get() if hasattr(m, "orders_get") else None) or [])
                    if int(o.type) in self.NAMES
                ]
            seen = {"balance": float(info.balance), "equity": float(info.equity), "currency": info.currency}
            d["seen"] = seen
            return {**base, "account": seen,
                    "positions": [{"ticket": int(p.ticket), "symbol": p.symbol, "side": "BUY" if int(p.type) == 0 else "SELL",
                                   "volume": float(p.volume), "open": float(p.price_open), "now": float(p.price_current),
                                   "sl": float(p.sl or 0), "tp": float(p.tp or 0), "profit": float(p.profit),
                                   "bot": int(getattr(p, "magic", 0)) == MAGIC} for p in pos],
                    "orders": [{"ticket": int(o.ticket), "symbol": o.symbol, "kind": self.NAMES[int(o.type)],
                                "volume": float(o.volume_current), "price": float(o.price_open), "sl": float(o.sl or 0),
                                "tp": float(o.tp or 0), "day": int(o.type_time) == int(getattr(m, "ORDER_TIME_DAY", 1))} for o in waiting]}  # fmt: skip
        except Exception as e:  # noqa: BLE001
            return {**base, "account": d.get("seen"), "positions": None, "error": str(e)}

    def link(
        self, gid: str, email: str, server: str, login: str, password: str, real_ack: bool = False
    ) -> dict:
        o = self.owner
        if not o["allow_link"] or o["stopped"]:
            raise GuestError("Linking broker accounts is switched off by the owner.")
        login, server = str(login).strip(), str(server).strip()
        if not login.isdigit():
            raise GuestError("The account number should be digits only.")
        if not server or not password:
            raise GuestError("Type the server exactly as MetaTrader shows it, and the account's password.")
        with self._lock(gid):
            if self._load(gid).get("login"):
                self.unlink(gid)
            d = {**self._load(gid), "email": email, "login": int(login), "server": server}
            with self.lock:
                self._room(gid)
                try:
                    m = self._start(gid, d, password)
                except Exception as e:  # noqa: BLE001
                    raise GuestError(f"MetaTrader could not log in: {e}") from e
                self.terms[gid] = [m, self.clock()]
            try:
                info = m.account_info()
                if info is None or int(info.login) != int(login):
                    raise GuestError("MetaTrader didn't open that account: check the number and server.")
                kind = KINDS.get(int(info.trade_mode), "real")
                if kind == "real" and not o["allow_real"]:
                    raise GuestError(
                        "Only demo accounts can be linked for now (the owner hasn't allowed real money)."
                    )
                if kind == "real" and not real_ack:
                    raise GuestError(
                        'This is a real-money account: tick "I trade at my own risk" to link it.'
                    )
            except Exception:
                self._stop(gid)
                raise
            from apex.live import seal

            self._set_secret(gid, seal(password))
            d.update(kind=kind, company=info.company, real_ack=bool(real_ack) and kind == "real",
                     seen={"balance": float(info.balance), "equity": float(info.equity), "currency": info.currency})  # fmt: skip
            self._log(gid, d, f"Linked {info.company} account {login} ({kind}).")
            self._save(gid, d)
        return self.status(gid)

    def unlink(self, gid: str) -> dict:
        with self._lock(gid):
            return self._unlink(gid)

    def _unlink(self, gid: str) -> dict:
        with self.lock:
            self._stop(gid)
        self._set_secret(gid, None)
        with contextlib.suppress(OSError):
            shutil.rmtree(self.terminals / gid)
        d = self._load(gid)
        if d.get("login"):
            self._log(gid, d, f"Unlinked account {d['login']}; its saved password was deleted.")
        for k in ("login", "server", "kind", "company", "seen", "real_ack"):
            d.pop(k, None)
        d["bot"]["on"] = False
        d["tickets"] = {}
        d.pop("closing", None)
        self._save(gid, d)
        return self.status(gid)

    def _may_trade(self, d: dict) -> None:
        o = self.owner
        if o["stopped"]:
            raise GuestError("The owner has stopped all guest trading for now.")
        if not d.get("login"):
            raise GuestError("Link your MetaTrader account first.")
        if d.get("kind") == "real" and not (o["allow_real"] and d.get("real_ack")):
            raise GuestError("Real-money trading is switched off by the owner.")

    def order(self, gid: str, symbol: str, side: str, volume: float, sl: float, tp: float | None = None,
              confirm: bool = False, kind: str = "market", price: float | None = None, expiry: str = "gtc") -> dict:  # fmt: skip
        from apex.providers import practice_only, watch_only

        self._may_trade(self._load(gid))
        if not confirm:
            raise GuestError("Confirm the order first.")
        side = str(side).upper()
        if side not in ("BUY", "SELL"):
            raise GuestError("Choose Buy or Sell.")
        if practice_only(symbol):
            raise GuestError("That market is for practice only.")
        if watch_only(symbol):
            raise GuestError("That market is for watching only.")
        try:
            volume, sl, tp = float(volume), float(sl or 0), float(tp or 0)
        except (TypeError, ValueError) as e:
            raise GuestError("Lots, stop loss and take profit must be numbers.") from e
        if not all(math.isfinite(x) for x in (volume, sl, tp)) or tp < 0:
            raise GuestError("Lots, stop loss and take profit must be numbers.")
        if volume <= 0 or sl <= 0:
            raise GuestError("Every order needs a size and a stop loss.")
        kind = str(kind or "market").lower()
        if kind not in ("market", "limit", "stop"):
            raise GuestError("Choose Market, Limit or Stop.")
        if kind != "market":
            try:
                price = float(price or 0)
            except (TypeError, ValueError) as e:
                raise GuestError("The order price must be a number.") from e
            if not math.isfinite(price) or price <= 0:
                raise GuestError("A limit or stop order needs its price.")
        with self._lock(gid):
            d = self._load(gid)
            self._may_trade(d)  # again: it may have been stopped while another order was being sent
            m = self._term(gid, d)
            if kind == "market":
                r, msg = self._send(m, symbol, side == "BUY", volume, sl, tp, HAND, "APEX guest")
            else:
                r, msg = self._send_pending(
                    m, symbol, side == "BUY", kind, float(price), volume, sl, tp, expiry
                )
            self._log(gid, d, msg)
            self._save(gid, d)
        if r is None:
            raise GuestError(msg)
        return self.status(gid)

    def cancel(self, gid: str, ticket: int) -> dict:
        """Delete a pending order. Allowed with the kill switch on too: it only lowers risk."""
        if not self._load(gid).get("login"):
            raise GuestError("Link your MetaTrader account first.")
        with self._lock(gid):
            d = self._load(gid)
            m = self._term(gid, d)
            ok, msg = self._cancel(m, int(ticket))
            self._log(gid, d, msg)
            self._save(gid, d)
        if not ok:
            raise GuestError(msg)
        return self.status(gid)

    def modify(self, gid: str, ticket: int, price: float, sl: float, tp: float | None = None) -> dict:
        """Move a pending order: its price, stop loss and take profit."""
        self._may_trade(self._load(gid))
        try:
            price, sl, tp = float(price), float(sl or 0), float(tp or 0)
        except (TypeError, ValueError) as e:
            raise GuestError("Price, stop loss and take profit must be numbers.") from e
        if not all(math.isfinite(x) for x in (price, sl, tp)) or price <= 0 or sl <= 0 or tp < 0:
            raise GuestError("Every order needs a price and a stop loss.")
        with self._lock(gid):
            d = self._load(gid)
            self._may_trade(d)
            m = self._term(gid, d)
            ok, msg = self._modify(m, int(ticket), price, sl, tp)
            self._log(gid, d, msg)
            self._save(gid, d)
        if not ok:
            raise GuestError(msg)
        return self.status(gid)

    def close(self, gid: str, ticket: int) -> dict:
        if not self._load(gid).get(
            "login"
        ):  # closing is allowed even with the kill switch on: it only lowers risk
            raise GuestError("Link your MetaTrader account first.")
        with self._lock(gid):
            d = self._load(gid)
            m = self._term(gid, d)  # this guest's own terminal: another account's ticket isn't there
            ok, msg = self._close(m, int(ticket))
            self._log(gid, d, msg)
            self._save(gid, d)
        if not ok:
            raise GuestError(msg)
        return self.status(gid)

    def set_bot(self, gid: str, on: bool | None = None, risk_pct: float | None = None,
                daily_loss_pct: float | None = None, accept: bool = False) -> dict:  # fmt: skip
        with self._lock(gid):
            return self._set_bot(gid, on, risk_pct, daily_loss_pct, accept)

    def _set_bot(self, gid: str, on, risk_pct, daily_loss_pct, accept) -> dict:
        d = self._load(gid)
        if on:
            self._may_trade(d)
            if not accept:
                raise GuestError("Tick that you understand the bot trades your own money at your own risk.")
        b = d["bot"]
        if risk_pct is not None:
            b["risk_pct"] = max(0.05, min(MAX_RISK, float(risk_pct)))
        if daily_loss_pct is not None:
            b["daily_loss_pct"] = max(0.5, min(10.0, float(daily_loss_pct)))
        if on is not None:
            b["on"] = bool(on)
            self._log(
                gid,
                d,
                f"Bot {'on' if on else 'off'}"
                + (
                    f", risking {b['risk_pct']:g}% a trade, daily stop {b['daily_loss_pct']:g}%."
                    if on
                    else "."
                ),
            )
        self._save(gid, d)
        return self.status(gid)

    # ------------------------------------------------------------------ MetaTrader orders

    @staticmethod
    def _symbol(m: Any, symbol: str) -> str:
        from apex.providers import resolve_mt5_symbol

        names = [x.name for x in (m.symbols_get() or [])]
        sym = resolve_mt5_symbol(symbol, names) or symbol
        if not m.symbol_select(sym, True):
            raise GuestError(f"{symbol} isn't offered by this broker.")
        return sym

    @staticmethod
    def _filling(m: Any, si: Any) -> int:
        mode = int(getattr(si, "filling_mode", 0) or 0)
        return (
            m.ORDER_FILLING_IOC if mode & 2 else m.ORDER_FILLING_FOK if mode & 1 else m.ORDER_FILLING_RETURN
        )

    def request(self, m: Any, symbol: str, buy: bool, volume: float, sl: float, tp: float, magic: int,
                comment: str) -> dict:  # fmt: skip
        """The order for MetaTrader (checked, never sent here), with the size snapped to the broker's steps."""
        sym = self._symbol(m, symbol)
        si, tick = m.symbol_info(sym), m.symbol_info_tick(sym)
        if si is None or tick is None or not tick.bid or not tick.ask:
            raise GuestError(f"No price for {sym} from the broker right now.")
        price = float(tick.ask if buy else tick.bid)
        if (buy and sl >= price) or (not buy and sl <= price):
            raise GuestError("The stop loss must be below the price for a buy and above it for a sell.")
        if tp and ((buy and tp <= price) or (not buy and tp >= price)):
            raise GuestError("The take profit must be above the price for a buy and below it for a sell.")
        step = float(si.volume_step or 0.01)
        lots = round(int(volume / step + 1e-9) * step, 8)
        if lots < float(si.volume_min) or lots > float(si.volume_max):
            raise GuestError(f"The size must be between {si.volume_min} and {si.volume_max} lots.")
        return {"action": m.TRADE_ACTION_DEAL, "symbol": sym, "volume": lots,
                "type": m.ORDER_TYPE_BUY if buy else m.ORDER_TYPE_SELL, "price": price,
                "sl": round(sl, si.digits), "tp": round(tp, si.digits) if tp else 0.0, "deviation": 30,
                "magic": magic, "comment": comment, "type_time": m.ORDER_TIME_GTC, "type_filling": self._filling(m, si)}  # fmt: skip

    def _send(self, m: Any, symbol: str, buy: bool, volume: float, sl: float, tp: float, magic: int,
              comment: str) -> tuple[Any, str]:  # fmt: skip
        try:
            req = self.request(m, symbol, buy, volume, sl, tp, magic, comment)
        except GuestError as e:
            return None, str(e)
        chk = m.order_check(req)
        if chk is None or int(getattr(chk, "retcode", -1)) != 0:
            return None, f"MetaTrader refused the order: {getattr(chk, 'comment', '') or m.last_error()}"
        r = m.order_send(req)
        if r is None or int(r.retcode) != DONE:
            return (
                None,
                f"The broker rejected the order ({getattr(r, 'retcode', None)} {getattr(r, 'comment', '')})",
            )
        side = "BUY" if buy else "SELL"
        return r, f"{side} {req['volume']:g} {req['symbol']} @ {float(r.price):g}, stop {req['sl']:g}" + (
            f", target {req['tp']:g}." if req["tp"] else "."
        )

    # Pending orders: buy/sell limit (waits for a better price) and buy/sell stop (waits for a breakout).
    PENDING = {("limit", True): "ORDER_TYPE_BUY_LIMIT", ("limit", False): "ORDER_TYPE_SELL_LIMIT",
               ("stop", True): "ORDER_TYPE_BUY_STOP", ("stop", False): "ORDER_TYPE_SELL_STOP"}  # fmt: skip
    NAMES = {2: "Buy limit", 3: "Sell limit", 4: "Buy stop", 5: "Sell stop"}

    def pending_request(self, m: Any, symbol: str, buy: bool, kind: str, price: float, volume: float, sl: float,
                        tp: float, expiry: str, magic: int, comment: str) -> dict:  # fmt: skip
        """A pending order for MetaTrader (checked, never sent here), with the size snapped to the broker's steps."""
        sym = self._symbol(m, symbol)
        si, tick = m.symbol_info(sym), m.symbol_info_tick(sym)
        if si is None or tick is None or not tick.bid or not tick.ask:
            raise GuestError(f"No price for {sym} from the broker right now.")
        now = float(tick.ask if buy else tick.bid)
        below = buy == (kind == "limit")  # a buy limit and a sell stop wait for the price to come down
        name = f"{'buy' if buy else 'sell'} {kind}"
        if (below and price >= now) or (not below and price <= now):
            raise GuestError(
                f"A {name} goes {'below' if below else 'above'} the {'ask' if buy else 'bid'} ({now:g})."
            )
        gap = float(getattr(si, "trade_stops_level", 0) or 0) * float(getattr(si, "point", 0) or 0)
        if gap and abs(price - now) < gap:
            raise GuestError(f"The broker wants the order at least {gap:g} away from the price.")
        if (buy and sl >= price) or (not buy and sl <= price):
            raise GuestError("The stop loss must be below the order price for a buy and above it for a sell.")
        if tp and ((buy and tp <= price) or (not buy and tp >= price)):
            raise GuestError(
                "The take profit must be above the order price for a buy and below it for a sell."
            )
        step = float(si.volume_step or 0.01)
        lots = round(int(volume / step + 1e-9) * step, 8)
        if lots < float(si.volume_min) or lots > float(si.volume_max):
            raise GuestError(f"The size must be between {si.volume_min} and {si.volume_max} lots.")
        return {"action": m.TRADE_ACTION_PENDING, "symbol": sym, "volume": lots, "type": getattr(m, self.PENDING[(kind, buy)]),
                "price": round(price, si.digits), "sl": round(sl, si.digits), "tp": round(tp, si.digits) if tp else 0.0,
                "deviation": 30, "magic": magic, "comment": comment,
                "type_time": m.ORDER_TIME_DAY if expiry == "day" else m.ORDER_TIME_GTC,
                "type_filling": m.ORDER_FILLING_RETURN}  # fmt: skip

    def _send_pending(self, m: Any, symbol: str, buy: bool, kind: str, price: float, volume: float, sl: float,
                      tp: float, expiry: str) -> tuple[Any, str]:  # fmt: skip
        try:
            req = self.pending_request(
                m, symbol, buy, kind, price, volume, sl, tp, expiry, HAND, "APEX guest"
            )
        except GuestError as e:
            return None, str(e)
        chk = m.order_check(req)
        if chk is None or int(getattr(chk, "retcode", -1)) != 0:
            return None, f"MetaTrader refused the order: {getattr(chk, 'comment', '') or m.last_error()}"
        r = m.order_send(req)
        if r is None or int(r.retcode) != DONE:
            return (
                None,
                f"The broker rejected the order ({getattr(r, 'retcode', None)} {getattr(r, 'comment', '')})",
            )
        name = f"{'Buy' if buy else 'Sell'} {kind}"
        return (
            r,
            f"{name} {req['volume']:g} {req['symbol']} @ {req['price']:g} placed, stop {req['sl']:g}"
            + (f", target {req['tp']:g}." if req["tp"] else "."),
        )

    def _cancel(self, m: Any, ticket: int) -> tuple[bool, str]:
        orders = m.orders_get(ticket=ticket)
        if orders is None:
            return False, "MetaTrader can't show your orders right now."
        if not orders:
            return False, "That order isn't waiting any more (filled or cancelled)."
        o = orders[0]
        req = {"action": m.TRADE_ACTION_REMOVE, "order": int(o.ticket)}
        r = m.order_send(req)
        if r is None or int(r.retcode) != DONE:
            left = m.orders_get(ticket=ticket)
            if left is not None and not left:  # no answer, but it's gone: it was cancelled
                return True, f"Cancelled {o.symbol} order #{o.ticket}."
            return (
                False,
                f"The broker didn't cancel it ({getattr(r, 'retcode', None)} {getattr(r, 'comment', '')})",
            )
        return True, f"Cancelled {self.NAMES.get(int(o.type), 'order')} {o.symbol} #{o.ticket}."

    def _modify(self, m: Any, ticket: int, price: float, sl: float, tp: float) -> tuple[bool, str]:
        orders = m.orders_get(ticket=ticket)
        if orders is None:
            return False, "MetaTrader can't show your orders right now."
        if not orders:
            return False, "That order isn't waiting any more (filled or cancelled)."
        o = orders[0]
        kind, buy = {2: ("limit", True), 3: ("limit", False), 4: ("stop", True), 5: ("stop", False)}.get(
            int(o.type), (None, None)
        )
        if kind is None:
            return False, "Only limit and stop orders can be moved here."
        try:  # the same checks as a new order, at the new price
            req = self.pending_request(
                m, o.symbol, buy, kind, price, float(o.volume_current), sl, tp, "gtc", HAND, ""
            )
        except GuestError as e:
            return False, str(e)
        mod = {"action": m.TRADE_ACTION_MODIFY, "order": int(o.ticket), "symbol": o.symbol, "price": req["price"],
               "sl": req["sl"], "tp": req["tp"], "type_time": int(o.type_time), "expiration": int(getattr(o, "time_expiration", 0) or 0)}  # fmt: skip
        r = m.order_send(mod)
        if r is None or int(r.retcode) != DONE:
            now = m.orders_get(ticket=ticket)
            if now and abs(float(now[0].price_open) - req["price"]) < 1e-9:  # no answer, but it moved
                return True, f"Moved {o.symbol} order #{o.ticket} to {req['price']:g}."
            return (
                False,
                f"The broker didn't move it ({getattr(r, 'retcode', None)} {getattr(r, 'comment', '')})",
            )
        return (
            True,
            f"Moved {self.NAMES.get(int(o.type), 'order')} {o.symbol} #{o.ticket} to {req['price']:g}, stop {req['sl']:g}.",
        )

    def _close(self, m: Any, ticket: int) -> tuple[bool, str]:
        pos = m.positions_get(ticket=ticket)
        if pos is None:
            return False, "MetaTrader can't show your open trades right now."
        if not pos:
            return False, NOT_OPEN
        p = pos[0]
        tick = m.symbol_info_tick(p.symbol)
        si = m.symbol_info(p.symbol)
        buy = int(p.type) == 0
        req = {"action": m.TRADE_ACTION_DEAL, "symbol": p.symbol, "volume": float(p.volume), "position": int(p.ticket),
               "type": m.ORDER_TYPE_SELL if buy else m.ORDER_TYPE_BUY, "price": float(tick.bid if buy else tick.ask),
               "deviation": 30, "magic": int(getattr(p, "magic", 0) or HAND), "comment": "APEX close",
               "type_time": m.ORDER_TIME_GTC, "type_filling": self._filling(m, si)}  # fmt: skip
        chk = m.order_check(req)
        if chk is None or int(getattr(chk, "retcode", -1)) != 0:
            return False, f"MetaTrader refused the close: {getattr(chk, 'comment', '') or m.last_error()}"
        r = m.order_send(req)
        if r is None or int(r.retcode) != DONE:
            return (
                False,
                f"The broker didn't close it ({getattr(r, 'retcode', None)} {getattr(r, 'comment', '')})",
            )
        return True, f"Closed {p.symbol} #{p.ticket}, {float(p.profit):+,.2f}."

    # ------------------------------------------------------------------ the bot, for guests who allowed it

    def on_bot(self, event: str, t: dict, **_: Any) -> None:
        """Each of the owner's bot trades (open/close/modify), copied onto the guests who switched their bot on."""
        if self.active and not self.active():
            return
        if (
            self.owner["stopped"] and event != "close"
        ):  # closing only lowers risk: a copy is never left behind
            return
        for gid in self.guests():
            d = self._load(gid)
            if not d.get("login") or not (d["bot"].get("on") or t["id"] in d["tickets"]):
                continue
            threading.Thread(target=self._bot_one, args=(gid, event, t), daemon=True).start()

    def _bot_one(self, gid: str, event: str, t: dict) -> None:
        with self._lock(gid):
            d = self._load(gid)
            try:
                m = self._term(gid, d)
                if event == "open":
                    self._bot_open(gid, d, m, t)
                elif event == "close" and t["id"] in d["tickets"]:
                    self._bot_close(gid, d, m, t["id"])
                elif event == "modify" and t["id"] in d["tickets"]:
                    self._bot_modify(gid, d, m, t)
            except Exception as e:  # noqa: BLE001 - the owner's bot carries on whatever a guest's broker says
                self._log(gid, d, f"Bot {event} {t.get('symbol')}: failed: {e}")
                if event == "close" and t["id"] in d["tickets"]:
                    d.setdefault("closing", {})[t["id"]] = 1
            self._save(gid, d)

    def _bot_close(self, gid: str, d: dict, m: Any, tid: str) -> None:
        """Close a copied trade. Its ticket is forgotten only once it is gone; until then `retry` tries again."""
        ok, msg = self._close(m, int(d["tickets"][tid]["ticket"]))
        tries = d.get("closing", {}).get(tid, 0)
        if ok or msg == NOT_OPEN:
            d["tickets"].pop(tid)
            d.get("closing", {}).pop(tid, None)
        else:
            d.setdefault("closing", {})[tid] = tries + 1
        if ok or tries in (0, 5):  # not every minute
            self._log(gid, d, f"Bot: {msg}" + ("" if ok or msg == NOT_OPEN else " APEX keeps trying."))

    def retry(self) -> None:
        """Bot trades that couldn't be closed on a guest's account: tried again every minute."""
        if self.active and not self.active():
            return
        for gid in self.guests():
            if not self._load(gid).get("closing"):
                continue
            with self._lock(gid):
                d = self._load(gid)
                for tid in list(d.get("closing") or {}):
                    if tid not in d["tickets"]:
                        d["closing"].pop(tid)
                        continue
                    try:
                        self._bot_close(gid, d, self._term(gid, d), tid)
                    except Exception:  # noqa: BLE001 - next minute again
                        log.warning("guest %s: closing %s failed again", gid, tid, exc_info=True)
                self._save(gid, d)

    def wants(self, d: dict, t: dict) -> str | None:
        """Why a bot trade is not taken on this guest's account (None: take it)."""
        from apex.live import LiveAccount, _epoch
        from apex.providers import practice_only

        if not d["bot"].get("on") or self.owner["stopped"]:
            return "bot off"
        if t["id"] in d["tickets"]:
            return "already open"
        if self.clock() - _epoch(t.get("time")) > FRESH:
            return "too late to copy"
        if practice_only(t.get("symbol") or ""):
            return "practice-only market"
        if d.get("kind") == "real":
            if not (self.owner["allow_real"] and d.get("real_ack")):
                return "real money not allowed"
            if LiveAccount.braked(d, t):
                return "strategy losing on this market"
            if not LiveAccount.top_tier(t):
                return "real money takes top-tier trades only (gold or NAS100 at 60%+)"
        return None

    def _bot_open(self, gid: str, d: dict, m: Any, t: dict) -> None:
        why = self.wants(d, t)
        if why:
            if why not in ("bot off", "already open"):
                self._log(gid, d, f"Bot: {t.get('symbol')} not copied, {why}.")
            return
        info = m.account_info()
        if info is None:
            raise GuestError("MetaTrader isn't signed in to the account right now.")
        balance, equity = float(info.balance), float(info.equity)
        day = time.strftime("%Y-%m-%d", time.gmtime(self.clock()))
        if d.get("day", {}).get("date") != day:
            d["day"] = {"date": day, "start": equity}
        stop_pct = float(d["bot"].get("daily_loss_pct", 3.0))
        if equity <= d["day"]["start"] * (1 - stop_pct / 100):
            self._log(
                gid,
                d,
                f"Bot: {t['symbol']} skipped, daily loss stop ({stop_pct:g}%) reached. It starts again at 00:00 GMT.",
            )
            return
        comment = f"APEX bot {t['id']}"
        sym = self._symbol(m, t["symbol"])
        for p in (
            m.positions_get(symbol=sym) or []
        ):  # sent before but the answer got lost: never send it twice
            if int(getattr(p, "magic", 0)) == MAGIC and str(getattr(p, "comment", "")) == comment:
                d["tickets"][t["id"]] = {
                    "ticket": int(p.ticket),
                    "offset": float(p.price_open) - float(t["entry"]),
                }
                return
        buy = t["dir"] > 0
        tick = m.symbol_info_tick(sym)
        price = float(tick.ask if buy else tick.bid)
        stop = price - t["dir"] * abs(t["entry"] - t["stop"])
        target = price + t["dir"] * abs(t["target"] - t["entry"])
        loss = abs(
            m.order_calc_profit(m.ORDER_TYPE_BUY if buy else m.ORDER_TYPE_SELL, sym, 1.0, price, stop) or 0
        )
        if loss <= 0 or balance <= 0:
            self._log(gid, d, f"Bot: {t['symbol']} skipped, the broker could not price the stop.")
            return
        pct = min(MAX_RISK, float(d["bot"].get("risk_pct", 0.5)))
        lots = balance * pct / 100 / loss
        si = m.symbol_info(sym)
        if lots < float(si.volume_min):  # never bigger than the guest's chosen risk
            self._log(
                gid,
                d,
                f"Bot: {t['symbol']} skipped, the smallest size ({si.volume_min} lot) risks more than your {pct:g}%.",
            )
            return
        r, msg = self._send(m, t["symbol"], buy, lots, stop, target, MAGIC, comment)
        if r is None:
            self._log(gid, d, f"Bot: {t['symbol']} not opened: {msg}")
            return
        d["tickets"][t["id"]] = {"ticket": int(r.order), "offset": float(r.price) - float(t["entry"])}
        self._log(gid, d, f"Bot: {msg} (risk {pct:g}%).")

    def _bot_modify(self, gid: str, d: dict, m: Any, t: dict) -> None:
        k = d["tickets"][t["id"]]
        pos = m.positions_get(ticket=int(k["ticket"]))
        if pos is None:
            raise GuestError("MetaTrader can't show the open trades right now.")
        if not pos:
            d["tickets"].pop(t["id"], None)
            return
        p, si = pos[0], m.symbol_info(pos[0].symbol)
        sl = round(float(t["stop"]) + float(k.get("offset", 0)), si.digits)
        req = {
            "action": m.TRADE_ACTION_SLTP,
            "symbol": p.symbol,
            "position": int(p.ticket),
            "sl": sl,
            "tp": float(p.tp or 0),
        }
        r = m.order_send(req)
        ok = r is not None and int(r.retcode) == DONE
        self._log(
            gid,
            d,
            f"Bot: {p.symbol} stop moved to {sl:g}."
            if ok
            else f"Bot: {p.symbol} stop not moved ({getattr(r, 'retcode', None)}).",
        )
