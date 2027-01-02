"""Orders the owner places by hand on his own MetaTrader accounts (his broker account and the challenge demo).

Market, limit and stop orders, sized from the risk % on the account's own balance. Every order is checked by
MetaTrader first and sent only after the owner confirmed what the check showed. On the challenge demo the
challenge rules decide: nothing new while a try is over or a loss limit is near, and never more risk than is left.
"""

from __future__ import annotations

import math
import uuid
from typing import Any

from apex.guest_broker import DONE, GuestBrokers, GuestError

OWNER = 270_030  # orders the owner placed by hand from APEX
MAX_RISK = 2.0  # % of the balance one hand order may risk (the trade bar's own limit)
_mt = GuestBrokers.__new__(GuestBrokers)  # its MetaTrader helpers (symbol names, checks, order requests)


class OrderError(ValueError):
    pass


def pending_risk(m: Any, orders: Any) -> float:
    """What the waiting orders would lose together if each filled and then hit its stop."""
    total = 0.0
    for o in orders or ():
        try:
            if int(o.type) not in GuestBrokers.NAMES or not getattr(o, "sl", 0):
                continue
            kind = m.ORDER_TYPE_BUY if int(o.type) in (2, 4) else m.ORDER_TYPE_SELL
            total += max(
                0.0, -float(m.order_calc_profit(kind, o.symbol, o.volume_current, o.price_open, o.sl) or 0)
            )
        except Exception:  # noqa: BLE001
            continue
    return total


def _num(x: Any, name: str, need: bool = True) -> float:
    try:
        v = float(x or 0)
    except (TypeError, ValueError) as e:
        raise OrderError(f"{name} must be a number.") from e
    if not math.isfinite(v) or v < 0 or (need and v <= 0):
        raise OrderError(f"{name} {'is needed' if need else 'must be a number'}.")
    return v


class OwnerOrders:
    def __init__(self, live: Any):
        self.live = live

    def _account(self, login: Any) -> dict:
        a = self.live.state["accounts"].get(str(login or ""))
        if not a:
            raise OrderError("That MetaTrader account isn't linked in APEX.")
        return a

    def _term(self, a: dict) -> tuple[Any, Any]:
        try:
            return self.live._handle(a, self.live._main_info())
        except Exception as e:  # noqa: BLE001
            raise OrderError(f"Can't reach {a['login']}'s MetaTrader: {e}") from e

    def accounts(self) -> list[dict]:
        return [{"login": k, "broker": a.get("broker"), "kind": a.get("kind"), "prop": bool(a.get("prop"))}
                for k, a in self.live.state["accounts"].items()]  # fmt: skip

    def orders(self, login: Any, symbol: str = "") -> dict:
        a = self._account(login)
        m, lock = self._term(a)
        with lock:
            here = None
            if symbol:
                try:
                    here = _mt._symbol(m, symbol)
                except GuestError:
                    here = None
            got = m.orders_get() if hasattr(m, "orders_get") else ()
            info = m.account_info()
        if got is None:
            raise OrderError("MetaTrader can't show the orders right now.")
        rows = []
        for o in got:
            t = int(o.type)
            if t not in GuestBrokers.NAMES:
                continue
            rows.append({"ticket": int(o.ticket), "symbol": o.symbol, "side": "BUY" if t in (2, 4) else "SELL",
                         "kind": "limit" if t in (2, 3) else "stop", "volume": float(o.volume_current),
                         "price": float(o.price_open), "sl": float(o.sl or 0), "tp": float(o.tp or 0),
                         "day": int(o.type_time) == int(getattr(m, "ORDER_TIME_DAY", 1)),
                         "mine": int(getattr(o, "magic", 0) or 0) == OWNER})  # fmt: skip
        return {"login": a["login"], "kind": a.get("kind"), "prop": bool(a.get("prop")), "here": here,
                "currency": getattr(info, "currency", ""), "balance": float(getattr(info, "balance", 0) or 0),
                "orders": rows}  # fmt: skip

    def _prop_room(self, a: dict, m: Any) -> float:
        """For the challenge demo: the most % of the balance a new order may risk (refused when none)."""
        if not a.get("prop") or self.live.prop_guard is None:
            return MAX_RISK
        ok, cap, why = self.live.prop_guard(a, m)
        if not ok:
            raise OrderError(f"The challenge rules block new orders: {why}.")
        return cap

    def place(self, login: Any, symbol: str, side: str, kind: str, price: Any, sl: Any, tp: Any, risk_pct: Any,
              expiry: str = "gtc", confirm: bool = False) -> dict:  # fmt: skip
        """With confirm off: checks the order and says its size and risk. With confirm on: sends it."""
        from apex.providers import practice_only, watch_only

        a = self._account(login)
        side, kind = str(side).upper(), str(kind or "market").lower()
        if side not in ("BUY", "SELL") or kind not in ("market", "limit", "stop"):
            raise OrderError("Choose Buy or Sell, and Market, Limit or Stop.")
        if practice_only(symbol) or watch_only(symbol):
            raise OrderError(f"{symbol} can't be traded on MetaTrader.")
        sl, tp, pct = (
            _num(sl, "The stop loss"),
            _num(tp, "The take profit", False),
            _num(risk_pct, "The risk %"),
        )
        at = _num(price, "The order price") if kind != "market" else 0.0
        buy = side == "BUY"
        m, lock = self._term(a)
        with lock:
            cap = min(MAX_RISK, self._prop_room(a, m))
            if pct > cap + 1e-9:
                raise OrderError(f"{pct:g}% is more than this account allows for one order now ({cap:.2f}%)"
                                 + (", under the challenge rules." if a.get("prop") else "."))  # fmt: skip
            info = m.account_info()
            if info is None:
                raise OrderError("That MetaTrader account is signed out.")
            try:
                sym = _mt._symbol(m, symbol)
                si, tick = m.symbol_info(sym), m.symbol_info_tick(sym)
                if si is None or tick is None or not tick.bid or not tick.ask:
                    raise OrderError(f"No price for {sym} from the broker right now.")
                entry = at or float(tick.ask if buy else tick.bid)
                per_lot = -float(
                    m.order_calc_profit(m.ORDER_TYPE_BUY if buy else m.ORDER_TYPE_SELL, sym, 1.0, entry, sl)
                    or 0
                )
                if per_lot <= 0:
                    raise OrderError(
                        "The stop loss must be below the price for a buy and above it for a sell."
                    )
                step = float(si.volume_step or 0.01)
                lots = int(float(info.balance) * pct / 100 / per_lot / step + 1e-9) * step
                if lots < float(si.volume_min):
                    raise OrderError(f"Too small: the smallest size ({si.volume_min} lot) risks "
                                     f"{float(si.volume_min) * per_lot / float(info.balance) * 100:.2f}%, more than {pct:g}%.")  # fmt: skip
                lots = min(lots, float(si.volume_max))
                tag = f"APEX you {uuid.uuid4().hex[:6]}"
                req = (_mt.request(m, sym, buy, lots, sl, tp, OWNER, tag) if kind == "market"
                       else _mt.pending_request(m, sym, buy, kind, at, lots, sl, tp, expiry, OWNER, tag))  # fmt: skip
            except GuestError as e:
                raise OrderError(str(e)) from e
            chk = m.order_check(req)
            if chk is None or int(getattr(chk, "retcode", -1)) != 0:
                raise OrderError(
                    f"MetaTrader refused the order: {getattr(chk, 'comment', '') or m.last_error()}"
                )
            risk = per_lot * req["volume"]
            out = {"login": a["login"], "real": a.get("kind") == "real", "symbol": req["symbol"], "side": side,
                   "kind": kind, "volume": req["volume"], "price": req["price"], "sl": req["sl"], "tp": req["tp"],
                   "risk": round(risk, 2), "risk_pct": round(risk / float(info.balance) * 100, 2),
                   "currency": info.currency}  # fmt: skip
            if not confirm:
                return {**out, "checked": True}
            r = m.order_send(req)
            if r is None or int(r.retcode) != DONE:
                # No answer can still mean it went through: look for it before calling it failed.
                seen = [
                    x
                    for x in (m.orders_get() or []) + list(m.positions_get() or [])
                    if getattr(x, "comment", "") == tag
                ]
                if not seen:
                    raise OrderError(
                        f"The broker rejected the order ({getattr(r, 'retcode', None)} {getattr(r, 'comment', '')})"
                    )
            self.live._log(f"{a['login']}: you placed {side} {kind} {req['volume']:g} {req['symbol']}"
                           + (f" @ {req['price']:g}" if kind != "market" else "") + f", stop {req['sl']:g}.")  # fmt: skip
        return {**out, "placed": True}

    def modify(self, login: Any, ticket: Any, price: Any, sl: Any, tp: Any) -> dict:
        a = self._account(login)
        m, lock = self._term(a)
        with lock:
            self._prop_room(a, m)
            ok, msg = _mt._modify(m, int(ticket or 0), _num(price, "The price"), _num(sl, "The stop loss"),
                                  _num(tp, "The take profit", False))  # fmt: skip
        if not ok:
            raise OrderError(msg)
        self.live._log(f"{a['login']}: {msg}")
        return {"ok": True, "message": msg}

    def cancel(self, login: Any, ticket: Any) -> dict:
        """Always allowed: cancelling only lowers risk."""
        a = self._account(login)
        m, lock = self._term(a)
        with lock:
            ok, msg = _mt._cancel(m, int(ticket or 0))
        if not ok:
            raise OrderError(msg)
        self.live._log(f"{a['login']}: {msg}")
        return {"ok": True, "message": msg}
