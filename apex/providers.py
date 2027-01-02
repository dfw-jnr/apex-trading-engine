"""Market data providers: forex, commodities, indices and crypto.

Each instrument has a friendly name (XAUUSD, BTCUSD...) and a ticker per source.
Sources are tried in order of quality, and results are cached briefly so the web
app can poll without hammering anyone:

1. MetaTrader 5   (APEX_DATA_SOURCE=mt5) - your broker's exact prices, Windows only
2. Twelve Data    (TWELVEDATA_API_KEY set) - spot gold/silver, forex and crypto, free key
3. Binance        - crypto, real time, no key
4. Yahoo Finance  - forex, commodity futures and index futures, no key, ~15 min delay

Deriv's own index (Crash 1000) exists only there, so its prices come from Deriv's public feed (apex.deriv).
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

import pandas as pd

from apex import deriv
from apex.data import resample, validate_ohlcv
from apex.hours import STOCKS, is_crypto, note_tick

log = logging.getLogger("apex.providers")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


@dataclass(frozen=True)
class Instrument:
    symbol: str
    name: str
    category: str  # Forex | Commodities | Indices | Crypto | Stocks
    tickers: dict[str, str] = field(default_factory=dict)  # source -> ticker
    watch_only: bool = False  # analysed and charted, but never traded (no orders, bot, copying or Telegram)
    practice: bool = (
        False  # practice accounts, the bot and Telegram only: a broker never gets an order for it
    )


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


def _stock(ticker: str, name: str) -> Instrument:
    """A US share: there to watch, so nothing trades it or posts it to Telegram."""
    return Instrument(ticker, name, "Stocks", {"mt5": ticker, "yahoo": ticker}, watch_only=True)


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
        Instrument("DXY", "US Dollar Index", "Indices", {"mt5": "DXY", "yahoo": "DX-Y.NYB"}, watch_only=True),
        Instrument(
            "CRASH1000",
            "Crash 1000 (Deriv)",
            "Indices",
            {"deriv": "CRASH1000"},
            practice=True,
        ),
        _crypto("BTC", "Bitcoin"),
        _crypto("ETH", "Ethereum"),
        _crypto("SOL", "Solana"),
        _crypto("XRP", "XRP"),
        _crypto("BNB", "BNB"),
        _crypto("DOGE", "Dogecoin"),
        _crypto("ADA", "Cardano"),
        _crypto("LTC", "Litecoin"),
        *(_stock(ticker, name) for ticker, name in STOCKS.items()),
    ]
}


def watch_only(symbol: str) -> bool:
    """A market that is only there to watch (the dollar index): its analysis shows, nothing trades it."""
    inst = CATALOGUE.get(symbol.strip().upper())
    return inst is not None and inst.watch_only


def practice_only(symbol: str) -> bool:
    """A market for practice trades, the bot and Telegram: never an order or a copy at a real broker (Exness
    doesn't have Deriv's indices)."""
    inst = CATALOGUE.get(symbol.strip().upper())
    return inst is not None and inst.practice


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


_deriv_at: dict[tuple, float] = {}  # when Deriv last answered
_deriv_kept: dict[
    tuple[str, int], pd.DataFrame
] = {}  # what was fetched before, so only new candles are asked


def fetch_deriv(ticker: str, minutes: int = 15) -> pd.DataFrame:
    key, seconds = (ticker, minutes), minutes * 60
    kept = _deriv_kept.get(key)
    behind = (time.time() - kept.index[-1].timestamp()) / seconds if kept is not None else deriv.MOST
    count = min(deriv.MOST, int(behind) + 3)
    try:
        rows = deriv.FEED.candles(ticker, seconds, count)
    except deriv.DerivError as exc:
        # Deriv allows only so many questions a minute: a price a few seconds old is fine meanwhile.
        if kept is not None and time.time() - _deriv_at.get(key, 0) < 30:
            return kept
        raise ProviderError(str(exc)) from exc
    _deriv_at[key] = time.time()
    df = _frame([r["epoch"] for r in rows], *([r[k] for r in rows] for k in ("open", "high", "low", "close")),
                [1.0] * len(rows))  # fmt: skip
    if kept is not None and df.index[0] <= kept.index[-1]:
        df = pd.concat([kept[kept.index < df.index[0]], df]).iloc[-deriv.MOST :]
    _deriv_kept[key] = df
    return df


# Base candle size per source. APEX fetches the smallest configured timeframe and resamples upwards.
INTERVALS = {
    "1min": {"binance": "1m", "yahoo": "1m", "twelvedata": "1min", "mt5": "TIMEFRAME_M1"},
    "5min": {"binance": "5m", "yahoo": "5m", "twelvedata": "5min", "mt5": "TIMEFRAME_M5"},
    "15min": {"binance": "15m", "yahoo": "15m", "twelvedata": "15min", "mt5": "TIMEFRAME_M15"},
}
# Candle sizes only for looking at the chart (signals stay on the engine's own timeframes).
VIEW_INTERVALS = {
    "5min": {"binance": "5m", "yahoo": ("5m", "60d"), "twelvedata": "5min", "mt5": "TIMEFRAME_M5", "ttl": 2},
    "1d": {"binance": "1d", "yahoo": ("1d", "10y"), "twelvedata": "1day", "mt5": "TIMEFRAME_D1", "ttl": 30},
    "1w": {"binance": "1w", "yahoo": ("1wk", "10y"), "twelvedata": "1week", "mt5": "TIMEFRAME_W1", "ttl": 60},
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


def _drop_broken_stretch(name: str, r: pd.DataFrame, tick, days: int = 7) -> pd.DataFrame:
    """Cut the candles from the first recent one that is wildly off the live price.

    MetaTrader on the laptop has twice corrupted USOIL's candles while its ticks stayed right
    (2026-12-16: every candle from 09:00 showed ~1,990 while oil traded at 76-78). A run of broken
    candles is too long for the neighbour check below, so everything from the first broken candle in
    the last `days` days is dropped, and _fill_from_ticks rebuilds those candles from the ticks."""
    bid = float(getattr(tick, "bid", 0) or 0)
    if bid <= 0 or r.empty:
        return r
    far = (r[["open", "high", "low", "close"]].div(bid).sub(1).abs() > 0.5).any(axis=1)
    recent = r["time"] >= int(getattr(tick, "time", 0) or 0) - days * 86400
    bad = far & recent
    if not bad.any():
        return r
    first = int(r.loc[bad, "time"].min())
    if _warned.get(name) != first:  # once per broken stretch, not on every fetch
        _warned[name] = first
        log.warning("mt5: %s candles from %s are broken (far from the live %g): rebuilt from ticks",
                    name, pd.Timestamp(first, unit="s"), bid)  # fmt: skip
    return r[r["time"] < first]


_warned: dict[str, int] = {}


def _fill_from_ticks(mt5, name: str, r: pd.DataFrame, tick, interval: str) -> pd.DataFrame:
    """MetaTrader sometimes stops building a symbol's candles while its prices keep coming (USTEC on the
    real account, 2026-12-16: candles stuck at 01:30 while ticks ran on). Rebuild the newest candles
    from the ticks (from the start of the newest candle on)."""
    step = int(pd.Timedelta(interval).total_seconds())
    last = int(r["time"].iloc[-1])
    if tick is None or not hasattr(mt5, "copy_ticks_range") or int(getattr(tick, "time", 0) or 0) < last + 60:
        return r
    try:
        ticks = mt5.copy_ticks_range(name, last, int(tick.time) + 1, mt5.COPY_TICKS_ALL)
    except Exception:  # noqa: BLE001
        return r
    if ticks is None or len(ticks) == 0:
        return r
    t = pd.DataFrame(ticks)
    t = t[t["bid"] > 0]
    if t.empty:
        return r
    t["slot"] = t["time"] // step * step
    bars = t.groupby("slot")["bid"].agg(open="first", high="max", low="min", close="last")
    bars["tick_volume"] = t.groupby("slot").size()
    bars = bars.reset_index().rename(columns={"slot": "time"})
    keep = r[r["time"] < bars["time"].iloc[0]]
    return pd.concat([keep, bars[keep.columns.intersection(bars.columns)]], ignore_index=True)


# The MetaTrader5 package is one connection per process and is not safe to call from several threads
# at once: the charts, the bot, Telegram (21 markets) and the broker-account copier all share this lock.
MT5_LOCK = threading.RLock()


def fetch_mt5(ticker: str, bars: int = 5000, mt5=None, interval: str = "15min") -> pd.DataFrame:
    with MT5_LOCK:
        return _fetch_mt5(ticker, bars, mt5, interval)


def _fetch_mt5(ticker: str, bars: int = 5000, mt5=None, interval: str = "15min") -> pd.DataFrame:
    if mt5 is None:
        try:
            import MetaTrader5 as mt5  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ProviderError("MetaTrader5 package not installed (Windows only)") from exc
        from apex.mt5remote import init_main

        if not init_main(mt5):
            raise ProviderError(
                f"MT5 initialize failed, is the terminal open and logged in? {mt5.last_error()}"
            )
    name = _mt5_names.get(ticker)
    if not name:
        symbols = (mt5.symbols_get() if hasattr(mt5, "symbols_get") else None) or []
        name = resolve_mt5_symbol(ticker, [s.name for s in symbols]) if symbols else ticker
        if (
            name and symbols
        ):  # only an answer from the broker's own list is kept: that list can still be loading
            _mt5_names[ticker] = name
    if not name:
        raise ProviderError(f"mt5: your broker has no symbol like {ticker}")
    mt5.symbol_select(name, True)
    rates = mt5.copy_rates_from_pos(name, getattr(mt5, INTERVALS[interval]["mt5"]), 0, bars)
    if rates is None or len(rates) == 0:
        raise ProviderError(f"mt5: no data for {name} ({mt5.last_error()})")
    r = pd.DataFrame(rates)
    tick = mt5.symbol_info_tick(name) if hasattr(mt5, "symbol_info_tick") else None
    note_tick(ticker, getattr(tick, "time", None))  # lets APEX spot holiday closes (apex.hours)
    r = _drop_broken_stretch(name, r, tick)
    if r.empty:
        raise ProviderError(f"mt5: no usable candles for {name}")
    r = _fill_from_ticks(mt5, name, r, tick, interval)
    bid = float(getattr(tick, "bid", 0) or 0)
    # Single candles with a stray price far from their neighbours (USOIL on 2026-12-16 had a candle
    # whose high was 1990.8 among 75.5s) are broken ticks: drop them rather than trade on them.
    ref = r["close"].rolling(21, min_periods=1, center=True).median()
    ok = (r[["open", "high", "low", "close"]].div(ref, axis=0).sub(1).abs() <= 0.5).all(axis=1)
    if bid > 0:
        ok.iloc[-1] = all(
            abs(float(r[c].iloc[-1]) / bid - 1) <= 0.5 for c in ("open", "high", "low", "close")
        )
    if (~ok).any():
        log.warning("mt5: dropped %d broken %s candle(s)", int((~ok).sum()), name)
        r = r[ok]
    if r.empty:
        raise ProviderError(f"mt5: no usable candles for {name}")
    last = float(r["close"].iloc[-1])
    if bid > 0 and abs(last / bid - 1) > 0.1:
        # Seen 2026-12-16: after the terminal switched accounts, its whole USOIL history showed 5.08
        # while the live price was 75.5. History that far from the live price is broken.
        raise ProviderError(f"mt5: {name} candles ({last:g}) don't match the live price ({bid:g})")
    df = _frame(r["time"], r["open"], r["high"], r["low"], r["close"], r["tick_volume"])
    return _to_utc(df)


def fetch_mt5_older(
    ticker: str, skip: int, count: int = 2000, mt5=None, interval: str = "15min"
) -> pd.DataFrame:
    """Older candles for the chart alone: `count` candles that end `skip` candles before the newest.

    A read of its own, for scrolling back on the chart. Nothing the bot, the signals or their caches use
    goes through here, and nothing here is kept: the page asks again if it needs the candles again."""
    with MT5_LOCK:
        if mt5 is None:
            try:
                import MetaTrader5 as mt5  # type: ignore[import-not-found]
            except ImportError as exc:
                raise ProviderError("MetaTrader5 package not installed (Windows only)") from exc
            from apex.mt5remote import init_main

            if not init_main(mt5):
                raise ProviderError(f"MT5 initialize failed: {mt5.last_error()}")
        name = _mt5_names.get(ticker)
        if not name:
            symbols = (mt5.symbols_get() if hasattr(mt5, "symbols_get") else None) or []
            name = resolve_mt5_symbol(ticker, [s.name for s in symbols]) if symbols else None
        if not name:
            raise ProviderError(f"mt5: your broker has no symbol like {ticker}")
        tf = getattr(mt5, INTERVALS[interval]["mt5"])
        newest = mt5.copy_rates_from_pos(name, tf, 0, 1)
        rates = mt5.copy_rates_from_pos(name, tf, max(0, int(skip)), int(count))
    if rates is None or len(rates) == 0 or newest is None or len(newest) == 0:
        return pd.DataFrame()
    r = pd.DataFrame(rates)
    ref = r["close"].rolling(21, min_periods=1, center=True).median()
    ok = (r[["open", "high", "low", "close"]].div(ref, axis=0).sub(1).abs() <= 0.5).all(axis=1)
    r = r[ok]
    if r.empty:
        return pd.DataFrame()
    df = _frame(r["time"], r["open"], r["high"], r["low"], r["close"], r["tick_volume"])
    # the broker's clock, worked out from the newest candle the same way as for the live candles
    ahead = round(
        (
            pd.Timestamp(int(newest[-1]["time"]), unit="s", tz="UTC") - pd.Timestamp.now(tz="UTC")
        ).total_seconds()
        / 3600
    )
    if ahead >= 1:
        df.index = df.index - pd.Timedelta(hours=ahead)
    return df


def _to_utc(df: pd.DataFrame, now: pd.Timestamp | None = None) -> pd.DataFrame:
    """MT5 stamps candles in the broker's server time, which is often UTC+2 or +3, not UTC.
    A newest candle that seems to start an hour or more in the future gives the offset away."""
    now = now or pd.Timestamp.now(tz="UTC")
    ahead_hours = round((df.index[-1] - now).total_seconds() / 3600)
    if ahead_hours >= 1:
        df = df.copy()
        df.index = df.index - pd.Timedelta(hours=ahead_hours)
    return df


# Typical spreads at a retail broker in calm hours, in price units (used when the feed has no bid/ask).
TYPICAL_SPREAD = {"DXY": 0.02, "CRASH1000": 0.06, "XAUUSD": 0.20, "XAGUSD": 0.025, "NAS100": 1.5, "US30": 2.5, "SPX500": 0.5, "GER40": 1.5,
                  "UK100": 1.2, "JP225": 8.0, "USOIL": 0.03, "UKOIL": 0.03, "NATGAS": 0.004, "BTCUSD": 15.0,
                  "ETHUSD": 1.5}  # fmt: skip


def typical_spread(symbol: str, price: float) -> float:
    s = symbol.replace("DEMO:", "").upper()
    if s in TYPICAL_SPREAD:
        return TYPICAL_SPREAD[s]
    if len(s) == 6 and s.isalpha() and not is_crypto(s):  # forex: about 1 pip (0.01 for yen pairs)
        return 0.012 if s.endswith("JPY") else 0.00012
    return price * 0.0005  # other crypto and anything else: 0.05%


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

    def history(self, symbol: str, bars: int = 40000) -> pd.DataFrame:
        """A long stretch of past candles for the odds (apex.odds): ~40,000 from MetaTrader when it is
        the source, otherwise the usual candles. Not cached here: the odds keep their own answers."""
        inst = CATALOGUE.get(symbol)
        if inst is None:
            raise KeyError(symbol)
        if "mt5" in self.sources_for(inst) and "mt5" in inst.tickers:
            try:
                return fetch_mt5(inst.tickers["mt5"], bars=bars, interval=self.interval)
            except ProviderError as exc:
                log.warning("long history from mt5 for %s failed, using the usual candles: %s", symbol, exc)
        return self.fetch(symbol)[0]

    def sources_for(self, inst: Instrument) -> list[str]:
        order = []
        if self.data_source == "mt5":
            order.append("mt5")
        if self.twelvedata_key and "twelvedata" in inst.tickers and inst.category != "Crypto":
            order.append("twelvedata")
        order += ["binance", "yahoo", "deriv"]
        return [s for s in order if s in inst.tickers]

    def fetch(self, symbol: str) -> tuple[pd.DataFrame, dict]:
        inst = CATALOGUE.get(symbol)
        if inst is None:
            raise KeyError(symbol)
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(symbol)
            # MetaTrader is on this laptop and answers in milliseconds, so keep its prices nearly live;
            # web sources are rate-limited, so those stay cached for longer.
            ttl = (
                {"mt5": 2.0, "deriv": 2.0, "binance": 10.0}.get(hit[2]["source"], self.ttl_seconds)
                if hit
                else 0
            )
            if hit and now - hit[0] < ttl:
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
                elif source == "deriv":
                    df = fetch_deriv(ticker, int(self.interval.removesuffix("min")))
                else:
                    df = fetch_mt5(ticker, interval=self.interval)
            except ProviderError as exc:
                errors.append(str(exc))
                if source == "mt5" and hit and hit[2]["source"] == "mt5":
                    # MetaTrader stopped answering (market break, reconnect, terminal closed). Keep its
                    # last prices instead of switching feeds: a backup feed can be a different
                    # instrument (gold futures sit ~$20 above spot) and would trigger stops falsely.
                    log.warning("mt5 unavailable for %s, keeping its last prices: %s", symbol, exc)
                    return hit[1], {**hit[2], "stale": True}
                continue
            meta = {
                "source": source,
                "ticker": _mt5_names.get(ticker) or ticker if source == "mt5" else ticker,
                "realtime": source in ("binance", "mt5", "twelvedata", "deriv"),
                "note": YAHOO_NOTES.get(ticker, "") if source == "yahoo" else "",
            }
            with self._lock:
                self._cache[symbol] = (now, df, meta)
            return df, meta
        raise ProviderError(f"no data for {symbol}: " + "; ".join(errors))

    def quote(self, symbol: str) -> dict:
        """Live bid and ask. From MetaTrader when that is the source (the broker's real spread),
        otherwise the last price with a typical spread for the market."""
        with self._lock:
            hit = self._cache.get(symbol)
        # MetaTrader's tick is all a quote needs: no fresh 5,000 candles behind it (that made it 0.5-1.4 s)
        df, meta = (hit[1], hit[2]) if hit and hit[2]["source"] == "mt5" else self.fetch(symbol)
        last = float(df["close"].iloc[-1])
        if meta["source"] == "mt5":
            try:
                import MetaTrader5 as mt5  # type: ignore[import-not-found]

                with MT5_LOCK:
                    tick = mt5.symbol_info_tick(meta["ticker"])
                note_tick(symbol, getattr(tick, "time", None))
                if tick and tick.bid > 0 and tick.ask > tick.bid:
                    return {"bid": float(tick.bid), "ask": float(tick.ask), "source": "mt5"}
            except Exception:  # noqa: BLE001 - fall back to the typical spread below
                pass
        half = typical_spread(symbol, last) / 2
        return {"bid": last - half, "ask": last + half, "source": "typical"}

    def fetch_view(self, symbol: str, interval: str) -> tuple[pd.DataFrame, dict]:
        """Candles of another size for the chart: 5-minute, daily or weekly, from the same source."""
        spec = VIEW_INTERVALS[interval]
        _, meta = self.fetch(symbol)  # the market's usual source
        key = f"{symbol}|{interval}"
        now = time.monotonic()
        ttl = spec["ttl"] if meta["source"] in ("mt5", "deriv") else max(spec["ttl"], 30)
        with self._lock:
            hit = self._cache.get(key)
            if hit and now - hit[0] < ttl:
                return hit[1], hit[2]
        inst = CATALOGUE[symbol]
        ticker = inst.tickers[meta["source"]]
        if meta["source"] == "mt5":
            import MetaTrader5 as mt5  # type: ignore[import-not-found]

            name = _mt5_names.get(ticker) or ticker
            with MT5_LOCK:
                rates = mt5.copy_rates_from_pos(name, getattr(mt5, spec["mt5"]), 0, 3000)
                if rates is None or len(rates) == 0:
                    raise ProviderError(f"mt5: no {interval} data for {name}")
                r = pd.DataFrame(rates)
                tick = mt5.symbol_info_tick(name)
                cut = _drop_broken_stretch(name, r, tick, days=21)
                if len(cut) < len(r) and not cut.empty:
                    r = _fill_from_ticks(
                        mt5, name, cut, tick, {"1d": "1D", "1w": "7D"}.get(interval, interval)
                    )
            df = _frame(r["time"], r["open"], r["high"], r["low"], r["close"], r["tick_volume"])
            # Daily and weekly candles are stamped at the broker's midnight: keep the date, not the hour.
            df = _to_utc(df) if interval == "5min" else df
        elif meta["source"] == "binance":
            df = fetch_binance(ticker, interval=spec["binance"])
        elif meta["source"] == "deriv":
            df = fetch_deriv(ticker, 5 if interval == "5min" else 1440)
            if interval == "1w":
                df = resample(df, "W-MON")
        elif meta["source"] == "yahoo":
            iv, rng = spec["yahoo"]
            df = fetch_yahoo(ticker, interval=iv, range_=rng)
        elif meta["source"] == "twelvedata":
            df = fetch_twelvedata(ticker, self.twelvedata_key or "", interval=spec["twelvedata"])
        else:
            raise ProviderError(f"{meta['source']} has no {interval} candles here")
        with self._lock:
            self._cache[key] = (now, df, meta)
        return df, meta

    @staticmethod
    def catalogue() -> list[dict]:
        return [
            {"symbol": i.symbol, "name": i.name, "category": i.category}
            | ({"watch_only": True} if i.watch_only else {})
            | ({"practice": True} if i.practice else {})
            for i in CATALOGUE.values()
        ]
