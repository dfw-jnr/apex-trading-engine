from apex.broker.base import Broker, BrokerError, Position, Side, Trade
from apex.broker.paper import PaperBroker


def create_broker(name: str, starting_balance: float = 10_000.0) -> Broker:
    """Factory used by the API and CLI. `mt5` is only importable on Windows."""
    name = name.lower()
    if name == "paper":
        return PaperBroker(starting_balance)
    if name == "mt5":
        from apex.broker.mt5 import MT5Broker

        return MT5Broker()
    raise ValueError(f"unknown broker '{name}' (use 'paper' or 'mt5')")


__all__ = ["Broker", "BrokerError", "PaperBroker", "Position", "Side", "Trade", "create_broker"]
