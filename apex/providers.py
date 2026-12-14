"""Market data providers: forex, commodities, indices and crypto.

Each instrument has a friendly name (XAUUSD, BTCUSD...) and a ticker per source.
Sources are tried in order of quality, and results are cached briefly so the web
app can poll without hammering anyone:

1. MetaTrader 5   (APEX_DATA_SOURCE=mt5) - your broker's exact prices, Windows only
2. Twelve Data    (TWELVEDATA_API_KEY set) - spot gold/silver, forex and crypto, free key
3. Binance        - crypto, real time, no key
4. Yahoo Finance  - forex, commodity futures and index futures, no key, ~15 min delay
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

import pandas as pd

from apex.data import validate_ohlcv

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


@dataclass(frozen=True)
class Instrument:
    symbol: str
    name: str
    category: str  # Forex | Commodities | Indices | Crypto
    tickers: dict[str, str] = field(default_factory=dict)  # source -> ticker


def _fx(pair: str, name: str) -> Instrument:
    return Instrument(
        pair,
        name,
        "Forex",
        {"mt5": pair, "twelvedata": f"{pair[:3]}/{pair[3:]}", "yahoo": f"{pair}=X"},
    )


def _crypto(coin: str, name: str) -> Instrument:
    return Instrument(
        f"{coin}USD",
        name,
        "Crypto",
        {"mt5": f"{coin}USD", "binance": f"{coin}USDT", "twelvedata": f"{coin}/USD", "yahoo": f"{coin}-USD"},
    )


CATALOGUE: dict[str, Instrument] = {
    i.symbol: i
    for i in [
        _fx("EURUSD", "Euro / US Dollar"),
        _fx("GBPUSD", "British Pound / US Dollar"),
        _fx("USDJPY", "US Dollar / Japanese Yen"),
        _fx("USDCHF", "US Dollar / Swiss Franc"),
        _fx("AUDUSD", "Australian Dollar / US Dollar"),
        _fx("USDCAD", "US Dollar / Canadian Dollar"),
        _fx("NZDUSD", "New Zealand Dollar / US Dollar"),
        _fx("EURGBP", "Euro / British Pound"),
        _fx("EURJPY", "Euro / Japanese Yen"),
        _fx("GBPJPY", "British Pound / Japanese Yen"),
        _fx("AUDJPY", "Australian Dollar / Japanese Yen"),
        _fx("EURCHF", "Euro / Swiss Franc"),
        Instrument(
            "XAUUSD", "Gold", "Commodities", {"mt5": "XAUUSD", "twelvedata": "XAU/USD", "yahoo": "GC=F"}
        ),
        Instrument(
            "XAGUSD", "Silver", "Commodities", {"mt5": "XAGUSD", "twelvedata": "XAG/USD", "yahoo": "SI=F"}
        ),
        Instrument("XPTUSD", "Platinum", "Commodities", {"mt5": "XPTUSD", "yahoo": "PL=F"}),
        Instrument("USOIL", "WTI Crude Oil", "Commodities", {"mt5": "USOIL", "yahoo": "CL=F"}),
        Instrument("UKOIL", "Brent Crude Oil", "Commodities", {"mt5": "UKOIL", "yahoo": "BZ=F"}),
        Instrument("NATGAS", "Natural Gas", "Commodities", {"mt5": "NATGAS", "yahoo": "NG=F"}),
        Instrument("COPPER", "Copper", "Commodities", {"mt5": "COPPER", "yahoo": "HG=F"}),
        Instrument("US30", "Dow Jones 30", "Indices", {"mt5": "US30", "yahoo": "YM=F"}),
        Instrument("NAS100", "Nasdaq 100", "Indices", {"mt5": "NAS100", "yahoo": "NQ=F"}),
        Instrument("SPX500", "S&P 500", "Indices", {"mt5": "SPX500", "yahoo": "ES=F"}),
        Instrument("GER40", "DAX 40", "Indices", {"mt5": "GER40", "yahoo": "^GDAXI"}),
        _crypto("BTC", "Bitcoin"),
        _crypto("ETH", "Ethereum"),
        _crypto("SOL", "Solana"),
        _crypto("XRP", "XRP"),
        _crypto("BNB", "BNB"),
        _crypto("DOGE", "Dogecoin"),
        _crypto("ADA", "Cardano"),
        _crypto("LTC", "Litecoin"),
    ]
}

# Notes shown in the UI so nobody mistakes a proxy for the exact instrument.
YAHOO_NOTES = {
    "GC=F": "COMEX gold futures (tracks spot XAUUSD with a small premium)",
    "SI=F": "COMEX silver futures",
    "PL=F": "NYMEX platinum futures",
    "CL=F": "NYMEX WTI futures",
    "BZ=F": "ICE Brent futures",
    "NG=F": "NYMEX natural gas futures",
    "HG=F": "COMEX copper futures",
    "YM=F": "Dow futures",
    "NQ=F": "Nasdaq 100 futures",
    "ES=F": "S&P 500 futures",
}


class ProviderError(RuntimeError):
    pass


def _get_json(url: str, timeout: float = 15.0) -> dict | list:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:  # noqa: S310 (fixed https hosts)
            return json.loads(res.read().decode())
    except Exception as exc:  # network errors, HTTP errors, bad JSON
        raise ProviderError(f"{urllib.parse.urlsplit(url).netloc}: {exc}") from exc


def _frame(times, opens, highs, lows, closes, volumes) -> pd.DataFrame:
    cols = {"open": opens, "high": highs, "low": lows, "close": closes, "volume": volumes}
    df = pd.DataFrame(
        {k: list(v) for k, v in cols.items()},  # plain lists: never align on a stray index
        index=pd.to_datetime(list(times), unit="s", utc=True),
    ).rename_axis("time")
    df = df.apply(pd.to_numeric, errors="coerce").dropna(subset=["open", "high", "low", "close"])
    df["volume"] = df["volume"].fillna(0.0)
    if len(df) and (df["volume"] == 0).all():
        # Spot forex has no central volume. A constant keeps the volume indicators
        # neutral instead of NaN (VWAP becomes a plain typical-price average).
        df["volume"] = 1.0
    if df.empty:
        raise ProviderError("no candles returned")
    return validate_ohlcv(df)


# ---------------------------------------------------------------------------- sources


def fetch_binance(ticker: str, interval: str = "15m", limit: int = 1000) -> pd.DataFrame:
    url = f"https://api.binance.com/api/v3/klines?symbol={ticker}&interval={interval}&limit={limit}"
    rows = _get_json(url)
    if not isinstance(rows, list):
        raise ProviderError(f"binance: {rows}")
    return _frame(
        [r[0] / 1000 for r in rows], [r[1] for r in rows], [r[2] for r in rows],
        [r[3] for r in rows], [r[4] for r in rows], [r[5] for r in rows],
    )  # fmt: skip


def fetch_yahoo(ticker: str, interval: str = "15m", range_: str = "60d") -> pd.DataFrame:
    q = urllib.parse.quote(ticker)
    data = _get_json(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{q}?interval={interval}&range={range_}"
    )
    chart = data.get("chart", {}) if isinstance(data, dict) else {}
    if chart.get("error") or not chart.get("result"):
        raise ProviderError(f"yahoo: {chart.get('error') or 'no result'}")
    result = chart["result"][0]
    quote = result["indicators"]["quote"][0]
    return _frame(
        result.get("timestamp", []),
        quote["open"],
        quote["high"],
        quote["low"],
        quote["close"],
        quote["volume"],
    )


def fetch_twelvedata(ticker: str, api_key: str, interval: str = "15min", size: int = 5000) -> pd.DataFrame:
    params = urllib.parse.urlencode(
        {"symbol": ticker, "interval": interval, "outputsize": size, "timezone": "UTC", "apikey": api_key}
    )
    data = _get_json(f"https://api.twelvedata.com/time_series?{params}")
    if not isinstance(data, dict) or data.get("status") != "ok":
        raise ProviderError(f"twelvedata: {data.get('message') if isinstance(data, dict) else data}")
    values = list(reversed(data["values"]))  # newest first -> oldest first
    times = [pd.Timestamp(v["datetime"], tz="UTC").timestamp() for v in values]
    return _frame(
        times, [v["open"] for v in values], [v["high"] for v in values], [v["low"] for v in values],
        [v["close"] for v in values], [v.get("volume", 0) for v in values],
    )  # fmt: skip


# Base candle size per source. APEX fetches the smallest configured timeframe and resamples upwards.
INTERVALS = {
    "1min": {"binance": "1m", "yahoo": "1m", "twelvedata": "1min", "mt5": "TIMEFRAME_M1"},
    "5min": {"binance": "5m", "yahoo": "5m", "twelvedata": "5min", "mt5": "TIMEFRAME_M5"},
    "15min": {"binance": "15m", "yahoo": "15m", "twelvedata": "15min", "mt5": "TIMEFRAME_M15"},
}
YAHOO_RANGE = {"1min": "7d", "5min": "60d", "15min": "60d"}

# Names some brokers use instead of the usual ticker (checked after exact and suffix matches).
MT5_ALIASES = {
    "NAS100": ("USTEC", "NDX100", "US100"),
    "SPX500": ("US500", "SPX"),
    "GER40": ("DE40", "DE30", "GER30"),
    "NATGAS": ("XNGUSD", "NGAS"),
    "COPPER": ("XCUUSD",),
    "USOIL": ("WTI", "XTIUSD"),
    "UKOIL": ("BRENT", "XBRUSD"),
}


def resolve_mt5_symbol(ticker: str, names: list[str]) -> str | None:
    """Find the broker's name for a ticker: exact, any case, or with a suffix (EURUSDm, XAUUSD.pro)."""
    by_upper = {n.upper(): n for n in names}
    for candidate in (ticker, *MT5_ALIASES.get(ticker, ())):
        c = candidate.upper()
        if c in by_upper:
            return by_upper[c]
        suffixed = sorted(
            (n for u, n in by_upper.items() if u.startswith(c) and len(u) - len(c) <= 4), key=len
        )
        if suffixed:
            return suffixed[0]
    return None


_mt5_names: dict[str, str | None] = {}


def fetch_mt5(ticker: str, bars: int = 5000, mt5=None, interval: str = "15min") -> pd.DataFrame:
    if mt5 is None:
        try:
            import MetaTrader5 as mt5  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ProviderError("MetaTrader5 package not installed (Windows only)") from exc
        if not mt5.initialize():
            raise ProviderError(
                f"MT5 initialize failed, is the terminal open and logged in? {mt5.last_error()}"
            )
    if ticker not in _mt5_names:
        symbols = (mt5.symbols_get() if hasattr(mt5, "symbols_get") else None) or []
        _mt5_names[ticker] = resolve_mt5_symbol(ticker, [s.name for s in symbols]) if symbols else ticker
    name = _mt5_names[ticker]
    if not name:
        raise ProviderError(f"mt5: your broker has no symbol like {ticker}")
    mt5.symbol_select(name, True)
    rates = mt5.copy_rates_from_pos(name, getattr(mt5, INTERVALS[interval]["mt5"]), 0, bars)
    if rates is None or len(rates) == 0:
        raise ProviderError(f"mt5: no data for {name} ({mt5.last_error()})")
    r = pd.DataFrame(rates)
    df = _frame(r["time"], r["open"], r["high"], r["low"], r["close"], r["tick_volume"])
    return _to_utc(df)


def _to_utc(df: pd.DataFrame, now: pd.Timestamp | None = None) -> pd.DataFrame:
    """MT5 stamps candles in the broker's server time, which is often UTC+2 or +3, not UTC.
    A newest candle that seems to start an hour or more in the future gives the offset away."""
    now = now or pd.Timestamp.now(tz="UTC")
    ahead_hours = round((df.index[-1] - now).total_seconds() / 3600)
    if ahead_hours >= 1:
        df = df.copy()
        df.index = df.index - pd.Timedelta(hours=ahead_hours)
    return df


def base_interval(timeframes: tuple[str, ...]) -> str:
    """Smallest supported candle size that every configured timeframe can be built from."""
    minutes = [pd.Timedelta(tf).total_seconds() / 60 for tf in timeframes]
    for name, size in (("15min", 15), ("5min", 5)):
        if all(m % size == 0 for m in minutes):
            return name
    return "1min"


def _env_base_interval() -> str:
    raw = os.getenv("APEX_TIMEFRAMES", "15min,1h,4h")
    tfs = tuple(t.strip() for t in raw.split(",") if t.strip())
    try:
        return base_interval(tfs)
    except ValueError:
        return "15min"


# ---------------------------------------------------------------------------- facade


@dataclass
class MarketData:
    """Picks the best available source per instrument and caches results."""

    data_source: str = field(default_factory=lambda: os.getenv("APEX_DATA_SOURCE", "auto").lower())
    twelvedata_key: str | None = field(default_factory=lambda: os.getenv("TWELVEDATA_API_KEY") or None)
    interval: str = field(default_factory=_env_base_interval)
    ttl_seconds: float = 30.0
    _cache: dict[str, tuple[float, pd.DataFrame, dict]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def sources_for(self, inst: Instrument) -> list[str]:
        order = []
        if self.data_source == "mt5":
            order.append("mt5")
        if self.twelvedata_key and "twelvedata" in inst.tickers and inst.category != "Crypto":
            order.append("twelvedata")
        order += ["binance", "yahoo"]
        return [s for s in order if s in inst.tickers]

    def fetch(self, symbol: str) -> tuple[pd.DataFrame, dict]:
        inst = CATALOGUE.get(symbol)
        if inst is None:
            raise KeyError(symbol)
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(symbol)
            if hit and now - hit[0] < self.ttl_seconds:
                return hit[1], hit[2]

        errors = []
        for source in self.sources_for(inst):
            ticker = inst.tickers[source]
            try:
                iv = INTERVALS[self.interval]
                if source == "binance":
                    df = fetch_binance(ticker, interval=iv["binance"])
                elif source == "yahoo":
                    df = fetch_yahoo(ticker, interval=iv["yahoo"], range_=YAHOO_RANGE[self.interval])
                elif source == "twelvedata":
                    df = fetch_twelvedata(ticker, self.twelvedata_key or "", interval=iv["twelvedata"])
                else:
                    df = fetch_mt5(ticker, interval=self.interval)
            except ProviderError as exc:
                errors.append(str(exc))
                continue
            meta = {
                "source": source,
                "ticker": _mt5_names.get(ticker) or ticker if source == "mt5" else ticker,
                "realtime": source in ("binance", "mt5", "twelvedata"),
                "note": YAHOO_NOTES.get(ticker, "") if source == "yahoo" else "",
            }
            with self._lock:
                self._cache[symbol] = (now, df, meta)
            return df, meta
        raise ProviderError(f"no data for {symbol}: " + "; ".join(errors))

    @staticmethod
    def catalogue() -> list[dict]:
        return [{"symbol": i.symbol, "name": i.name, "category": i.category} for i in CATALOGUE.values()]
