"""A simulated broker used for backtests, CI and demo mode. No real money moves."""

from __future__ import annotations

import itertools

import pandas as pd

from apex.broker.base import Broker, BrokerError, Position, Side, Trade


class PaperBroker(Broker):
    def __init__(self, starting_balance: float = 10_000.0, spread: float = 0.0, commission: float = 0.0):
        """
        spread: full bid/ask spread in price units, half is paid on entry and half on exit.
        commission: cash charged per unit of volume per side.
        """
        if starting_balance <= 0:
            raise ValueError("starting_balance must be positive")
        self._balance = starting_balance
        self.spread = spread
        self.commission = commission
        self._positions: dict[str, Position] = {}
        self.trades: list[Trade] = []
        self._ids = itertools.count(1)
        self._last_price: dict[str, float] = {}

    # ------------------------------------------------------------- account

    def balance(self) -> float:
        return self._balance

    def equity(self, prices: dict[str, float] | None = None) -> float:
        prices = {**self._last_price, **(prices or {})}
        floating = sum(
            p.unrealised_pnl(prices.get(p.symbol, p.entry_price)) for p in self._positions.values()
        )
        return self._balance + floating

    def positions(self) -> list[Position]:
        return list(self._positions.values())

    # ------------------------------------------------------------- orders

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
        side = Side(side)
        price = price if price is not None else self._last_price.get(symbol)
        if price is None:
            raise BrokerError(f"no price for {symbol}: pass price or feed a bar first")
        if volume <= 0:
            raise BrokerError("volume must be positive")
        if stop_loss is not None and (stop_loss - price) * side.direction >= 0:
            raise BrokerError("stop loss must be on the losing side of the entry price")
        if take_profit is not None and (take_profit - price) * side.direction <= 0:
            raise BrokerError("take profit must be on the winning side of the entry price")

        fill = price + side.direction * self.spread / 2
        self._balance -= self.commission * volume
        position = Position(
            id=str(next(self._ids)),
            symbol=symbol,
            side=side,
            volume=volume,
            entry_price=fill,
            entry_time=time or pd.Timestamp.now(tz="UTC"),
            stop_loss=stop_loss,
            take_profit=take_profit,
        )
        self._positions[position.id] = position
        return position

    def close_position(
        self,
        position_id: str,
        price: float | None = None,
        time: pd.Timestamp | None = None,
        reason: str = "manual",
    ) -> Trade:
        position = self._positions.pop(position_id, None)
        if position is None:
            raise BrokerError(f"unknown position {position_id}")
        price = price if price is not None else self._last_price.get(position.symbol, position.entry_price)
        fill = price - position.side.direction * self.spread / 2
        trade = Trade(position, fill, time or pd.Timestamp.now(tz="UTC"), reason)
        self._balance += trade.pnl - self.commission * position.volume
        self.trades.append(trade)
        return trade

    # ------------------------------------------------------------- simulation

    def on_bar(self, symbol: str, time: pd.Timestamp, bar: pd.Series, jumps: bool = False) -> list[Trade]:
        """Feed one candle. Closes positions whose stop loss or take profit was touched.

        If both levels sit inside the same candle we cannot know which came first,
        so the stop loss wins. Backtests stay pessimistic rather than flattering. With `jumps` (Crash 1000)
        a buy's stop fills at the candle's low, because the price falls past the stop in one tick.
        """
        closed: list[Trade] = []
        for position in [p for p in self._positions.values() if p.symbol == symbol]:
            sl, tp = position.stop_loss, position.take_profit
            if position.side is Side.BUY:
                hit_sl = sl is not None and bar["low"] <= sl
                hit_tp = tp is not None and bar["high"] >= tp
            else:
                hit_sl = sl is not None and bar["high"] >= sl
                hit_tp = tp is not None and bar["low"] <= tp
            if hit_sl:
                # A gap through the stop fills at the open, not at the stop price.
                gap = (bar["open"] - sl) * position.side.direction < 0
                fill = bar["open"] if gap else sl
                if jumps and position.side is Side.BUY:
                    fill = min(fill, bar["low"])
                closed.append(self.close_position(position.id, fill, time, "stop_loss"))
            elif hit_tp:
                closed.append(self.close_position(position.id, tp, time, "take_profit"))
        self._last_price[symbol] = float(bar["close"])
        return closed
