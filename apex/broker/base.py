"""The broker interface every execution backend implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from enum import StrEnum

import pandas as pd


class Side(StrEnum):
    BUY = "BUY"
    SELL = "SELL"

    @property
    def direction(self) -> int:
        return 1 if self is Side.BUY else -1


@dataclass
class Position:
    id: str
    symbol: str
    side: Side
    volume: float
    entry_price: float
    entry_time: pd.Timestamp
    stop_loss: float | None = None
    take_profit: float | None = None

    def unrealised_pnl(self, price: float) -> float:
        return (price - self.entry_price) * self.volume * self.side.direction

    def to_dict(self) -> dict:
        d = asdict(self)
        d["side"] = self.side.value
        d["entry_time"] = self.entry_time.isoformat()
        return d


@dataclass
class Trade:
    """A closed position."""

    position: Position
    exit_price: float
    exit_time: pd.Timestamp
    reason: str
    pnl: float = field(init=False)

    def __post_init__(self) -> None:
        self.pnl = self.position.unrealised_pnl(self.exit_price)

    def to_dict(self) -> dict:
        return {
            **self.position.to_dict(),
            "exit_price": self.exit_price,
            "exit_time": self.exit_time.isoformat(),
            "reason": self.reason,
            "pnl": round(self.pnl, 2),
        }


class BrokerError(RuntimeError):
    pass


class Broker(ABC):
    @abstractmethod
    def balance(self) -> float: ...

    @abstractmethod
    def equity(self, prices: dict[str, float] | None = None) -> float: ...

    @abstractmethod
    def positions(self) -> list[Position]: ...

    @abstractmethod
    def place_order(
        self,
        symbol: str,
        side: Side,
        volume: float,
        price: float | None = None,
        stop_loss: float | None = None,
        take_profit: float | None = None,
        time: pd.Timestamp | None = None,
    ) -> Position: ...

    @abstractmethod
    def close_position(
        self, position_id: str, price: float | None = None, time: pd.Timestamp | None = None
    ) -> Trade: ...
