"""MetaTrader 5 adapter.

The official `MetaTrader5` Python package only runs on Windows next to an
installed MT5 terminal, so it is imported lazily. Everything else in APEX (and
the whole test suite) works without it by using PaperBroker.

Always test against a demo account first.
"""

from __future__ import annotations

import os
from typing import Any

import pandas as pd

from apex.broker.base import Broker, BrokerError, Position, Side, Trade


def _load_mt5() -> Any:
    try:
        import MetaTrader5 as mt5  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - depends on the OS
        raise BrokerError(
            "MetaTrader5 package not available. It needs Windows and the MT5 terminal: "
            "pip install 'apex-trading[mt5]'"
        ) from exc
    return mt5


class MT5Broker(Broker):
    MAGIC = 270_027  # tags orders placed by APEX so they can be told apart from manual trades

    def __init__(
        self,
        login: int | None = None,
        password: str | None = None,
        server: str | None = None,
        mt5: Any = None,
    ):
        self.mt5 = mt5 or _load_mt5()
        raw_login = os.getenv("MT5_LOGIN", "").strip()
        login = login or (int(raw_login) if raw_login.isdigit() else 0)
        password = password or os.getenv("MT5_PASSWORD")
        server = server or os.getenv("MT5_SERVER")
        kwargs = {"login": login, "password": password, "server": server} if login else {}
        from apex.mt5remote import INSTALLED

        exe = INSTALLED / "terminal64.exe"
        if getattr(self.mt5, "__name__", "") == "MetaTrader5" and exe.exists():
            kwargs["path"] = str(exe)  # never a prop account's second MetaTrader
        if not self.mt5.initialize(**kwargs):
            raise BrokerError(f"MT5 initialize failed: {self.mt5.last_error()}")

    def shutdown(self) -> None:
        self.mt5.shutdown()

    def _account(self) -> Any:
        info = self.mt5.account_info()
        if info is None:
            raise BrokerError(f"account_info failed: {self.mt5.last_error()}")
        return info

    def balance(self) -> float:
        return float(self._account().balance)

    def equity(self, prices: dict[str, float] | None = None) -> float:
        return float(self._account().equity)

    def positions(self) -> list[Position]:
        result = []
        for p in self.mt5.positions_get() or []:
            result.append(
                Position(
                    id=str(p.ticket),
                    symbol=p.symbol,
                    side=Side.BUY if p.type == self.mt5.POSITION_TYPE_BUY else Side.SELL,
                    volume=float(p.volume),
                    entry_price=float(p.price_open),
                    entry_time=pd.Timestamp(p.time, unit="s", tz="UTC"),
                    stop_loss=float(p.sl) or None,
                    take_profit=float(p.tp) or None,
                )
            )
        return result

    def _resolve(self, symbol: str) -> str:
        """Use the broker's own name for a symbol (e.g. Exness EURUSDm or btcusd)."""
        from apex.providers import resolve_mt5_symbol

        symbols = self.mt5.symbols_get() if hasattr(self.mt5, "symbols_get") else None
        if not symbols:
            return symbol
        return resolve_mt5_symbol(symbol, [s.name for s in symbols]) or symbol

    def _price(self, symbol: str, side: Side) -> float:
        tick = self.mt5.symbol_info_tick(symbol)
        if tick is None:
            raise BrokerError(f"no tick for {symbol}: {self.mt5.last_error()}")
        return float(tick.ask if side is Side.BUY else tick.bid)

    def _send(self, request: dict) -> Any:
        result = self.mt5.order_send(request)
        if result is None or result.retcode != self.mt5.TRADE_RETCODE_DONE:
            code = getattr(result, "retcode", None)
            raise BrokerError(f"order rejected (retcode={code}): {self.mt5.last_error()}")
        return result

    def place_order(
        self,
        symbol: str,
        side: Side,
        volume: float,
        price: float | None = None,
        stop_loss: float | None = None,
        take_profit: float | None = None,
        time: pd.Timestamp | None = None,
    ) -> Position:
        """`volume` is in lots, as MT5 expects."""
        side = Side(side)
        symbol = self._resolve(symbol)
        if not self.mt5.symbol_select(symbol, True):
            raise BrokerError(f"symbol {symbol} not available")
        price = self._price(symbol, side)
        request = {
            "action": self.mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": round(volume, 2),
            "type": self.mt5.ORDER_TYPE_BUY if side is Side.BUY else self.mt5.ORDER_TYPE_SELL,
            "price": price,
            "sl": stop_loss or 0.0,
            "tp": take_profit or 0.0,
            "deviation": 20,
            "magic": self.MAGIC,
            "comment": "APEX",
            "type_time": self.mt5.ORDER_TIME_GTC,
            "type_filling": self.mt5.ORDER_FILLING_IOC,
        }
        result = self._send(request)
        return Position(
            id=str(result.order),
            symbol=symbol,
            side=side,
            volume=float(result.volume),
            entry_price=float(result.price),
            entry_time=time or pd.Timestamp.now(tz="UTC"),
            stop_loss=stop_loss,
            take_profit=take_profit,
        )

    def close_position(
        self, position_id: str, price: float | None = None, time: pd.Timestamp | None = None
    ) -> Trade:
        position = next((p for p in self.positions() if p.id == position_id), None)
        if position is None:
            raise BrokerError(f"unknown position {position_id}")
        opposite = Side.SELL if position.side is Side.BUY else Side.BUY
        exit_price = self._price(position.symbol, opposite)
        self._send(
            {
                "action": self.mt5.TRADE_ACTION_DEAL,
                "symbol": position.symbol,
                "volume": position.volume,
                "type": self.mt5.ORDER_TYPE_SELL if opposite is Side.SELL else self.mt5.ORDER_TYPE_BUY,
                "position": int(position_id),
                "price": exit_price,
                "deviation": 20,
                "magic": self.MAGIC,
                "comment": "APEX close",
                "type_time": self.mt5.ORDER_TIME_GTC,
                "type_filling": self.mt5.ORDER_FILLING_IOC,
            }
        )
        return Trade(position, exit_price, time or pd.Timestamp.now(tz="UTC"), "manual")
