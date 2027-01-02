"""Flask API and web app server."""

from __future__ import annotations

import gzip
import json
import logging
import math
import os
import threading
import time
import zlib
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from flask import Flask, Response, jsonify, request, send_from_directory
from flask.json.provider import DefaultJSONProvider
from werkzeug.exceptions import HTTPException

from apex import __version__, ai_analyst, money
from apex.active import ActiveLock
from apex.autobot import TRIALS, AutoBot, BotBook
from apex.backtest import Backtester
from apex.broker import BrokerError, Side, create_broker
from apex.config import Settings
from apex.data import from_records, generate_sample, load_csv, resample
from apex.desk import convene
from apex.heartbeat import Heartbeat
from apex.hours import is_stock, is_synthetic, next_open
from apex.lessons import Learner
from apex.live import MAGIC, LiveAccount
from apex.maps import MapBook
from apex.money import Fx, contract_size, quote_currency
from apex.news import GUARD as NEWS
from apex.odds import Odds
from apex.overview import Watchlist, dollar_and_gold
from apex.practice import PracticeBook, account_id
from apex.profiles import filter_signals, risk_for
from apex.providers import (
    VIEW_INTERVALS,
    MarketData,
    ProviderError,
    fetch_mt5_older,
    practice_only,
    typical_spread,
    watch_only,
)
from apex.regime import describe as describe_regime
from apex.risk import LossProtection, PositionSizer
from apex.signals import VOTES, SignalEngine
from apex.smart_money import card as smart_card
from apex.status_bot import StatusBot, format_status
from apex.strategy import CHOOSER, NAMES, smart_money_may_trade
from apex.telegram import TelegramSignals

STATIC_DIR = Path(__file__).parent / "web"

# Built-in demo markets: synthetic data so the app works offline and in CI.
DEMO_MARKETS = {
    "DEMO:EURUSD": {"start_price": 1.0850, "seed": 7},
    "DEMO:GBPUSD": {"start_price": 1.2700, "seed": 11},
    "DEMO:XAUUSD": {"start_price": 2650.0, "seed": 23},
}


class MissingField(KeyError):
    """A field the request needs isn't there (other KeyErrors are unknown markets)."""


class NumpyJSONProvider(DefaultJSONProvider):
    """numpy scalars, NaN and Timestamps are not JSON by default (a classic source of HTTP 500s)."""

    @staticmethod
    def default(o):
        if isinstance(o, np.integer):
            return int(o)
        if isinstance(o, np.floating):
            return None if math.isnan(o) else float(o)
        if isinstance(o, np.ndarray):
            return o.tolist()
        if isinstance(o, pd.Timestamp):
            return o.isoformat()
        return DefaultJSONProvider.default(o)


def _clean(value: float) -> float | None:
    return None if value is None or (isinstance(value, float) and math.isnan(value)) else float(value)


class SystemStatus(logging.Handler):
    """When APEX started and the last problem it logged, for the Home screen and /api/health."""

    def __init__(self):
        super().__init__(level=logging.ERROR)
        self.started = time.time()
        self.last: dict | None = None

    def emit(self, record):
        try:
            text = record.getMessage().splitlines()[0][:200]
            if record.exc_info and record.exc_info[1] is not None:
                text = f"{text} ({type(record.exc_info[1]).__name__}: {str(record.exc_info[1])[:120]})"
            self.last = {"time": int(record.created), "text": text, "where": record.name}
        except Exception:  # noqa: S110 - a status line must never break logging
            pass

    def status(self) -> dict:
        return {
            "started": int(self.started),
            "uptime_s": int(time.time() - self.started),
            "last_error": self.last,
        }


SYSTEM = SystemStatus()
if SYSTEM not in logging.getLogger().handlers:
    logging.getLogger().addHandler(SYSTEM)


def pack_candles(df: pd.DataFrame) -> dict:
    """Candles as whole-number steps from the candle before, about a third of the usual JSON after compression:
    opening a market over the phone link is mostly this download. Exact: the page (unpack in app.js) gets the
    same numbers back. Each column is sent as it is when its numbers have more than 6 decimals."""
    out: dict = {"n": len(df)}
    columns = {"time": np.array([int(t.timestamp()) for t in df.index], dtype=float)}
    columns |= {k: df[k].to_numpy(dtype=float) for k in df.columns}
    for name, values in columns.items():
        for digits in range(7):
            whole = np.round(values * 10**digits)
            if np.all(np.abs(whole) < 2**53) and np.array_equal(whole / 10**digits, values):
                out[name] = {"d": digits, "v": np.diff(whole, prepend=0).astype("int64").tolist()}
                break
        else:
            out[name] = {"v": values.tolist()}
    return out


def create_app(settings: Settings | None = None, start_bot: bool = False) -> Flask:
    settings = settings or Settings.from_env()
    app = Flask(__name__, static_folder=None)
    app.json = NumpyJSONProvider(app)
    app.config["SETTINGS"] = settings
    # Only one laptop trades and posts at a time when the data folder is shared (apex/active.py).
    active = ActiveLock(Path(settings.data_dir) / "active.json")
    app.config["ACTIVE"] = active

    broker = create_broker(settings.broker, settings.starting_balance)
    guard = LossProtection(settings.risk)
    sizer = PositionSizer(settings.risk)

    market = MarketData()

    def _market(symbol: str) -> pd.DataFrame:
        return _market_meta(symbol)[0]

    def _market_meta(symbol: str) -> tuple[pd.DataFrame, dict]:
        if symbol in DEMO_MARKETS or symbol not in {i["symbol"] for i in market.catalogue()}:
            return _local(symbol), {"source": "demo" if symbol in DEMO_MARKETS else "csv", "realtime": False}
        return market.fetch(symbol)

    @lru_cache(maxsize=16)
    def _local(symbol: str) -> pd.DataFrame:
        if symbol in DEMO_MARKETS:
            cfg = DEMO_MARKETS[symbol]
            # End the sample "now" so the demo looks current.
            end = pd.Timestamp.now(tz="UTC").floor("15min")
            df = generate_sample(bars=6000, start_price=cfg["start_price"], seed=cfg["seed"])
            df.index = df.index - df.index[-1] + end
            return df
        path = Path(settings.data_dir) / f"{symbol}.csv"
        if not path.is_file():
            raise KeyError(symbol)
        return load_csv(path)

    def _csvs() -> list[str]:
        folder = Path(settings.data_dir)
        return sorted(p.stem for p in folder.glob("*.csv")) if folder.is_dir() else []

    def _symbols() -> list[str]:
        return list(DEMO_MARKETS) + _csvs()

    def _symbol_list() -> list[dict]:
        demo = [{"symbol": s, "name": f"{s[5:]} (synthetic)", "category": "Demo"} for s in DEMO_MARKETS]
        files = [{"symbol": s, "name": f"{s} (CSV)", "category": "Your files"} for s in _csvs()]
        return market.catalogue() + demo + files

    def _engine(body: dict) -> SignalEngine:
        tfs = tuple(body.get("timeframes") or settings.timeframes)
        weights = tuple(
            body.get("weights")
            or (settings.timeframe_weights if len(tfs) == len(settings.timeframes) else (1.0,) * len(tfs))
        )
        return SignalEngine(tfs, weights, float(body.get("threshold", settings.signal_threshold)))

    def _frame(body: dict) -> tuple[str, pd.DataFrame]:
        if body.get("candles"):
            df = from_records(body["candles"])
            df.attrs["own"] = True
            return body.get("symbol") or "CUSTOM", df
        symbol = body.get("symbol") or request.args.get("symbol") or _symbols()[0]
        return symbol, _market(symbol)

    def _need(body: dict, *fields: str) -> None:
        for field in fields:
            if body.get(field) in (None, ""):
                raise MissingField(field)

    # ------------------------------------------------------------------ errors

    @app.errorhandler(ValueError)
    @app.errorhandler(BrokerError)
    def _bad_request(exc):
        return jsonify(error=str(exc)), 400

    @app.errorhandler(ProviderError)
    def _upstream(exc):
        return jsonify(error=str(exc)), 502

    @app.errorhandler(Exception)
    def _unexpected(exc):
        if isinstance(exc, HTTPException):  # 404, 405...: Flask's own answer, as JSON
            return jsonify(error=exc.description), exc.code
        app.logger.exception("request %s %s failed", request.method, request.path)
        return jsonify(error=f"APEX hit an unexpected error ({type(exc).__name__}: {str(exc)[:200]})"), 500

    @app.errorhandler(KeyError)
    def _not_found(exc):
        if isinstance(exc, MissingField):
            return jsonify(error=f"{exc.args[0]} is missing"), 400
        return jsonify(error=f"unknown symbol {exc.args[0]}"), 404

    # Candles and signals are big JSON (hundreds of KB); compressed they are about a sixth of that,
    # which is what makes the phone over ngrok load quickly.
    packed: dict[tuple, bytes] = {}  # the page's own files, compressed once instead of on every visit

    @app.after_request
    def _compress(resp):
        # The page asks for the same answers every few seconds (the bot, the challenge, the practice account):
        # when nothing changed, a short "not modified" goes back instead of the whole answer again.
        if (request.method == "GET" and resp.status_code == 200 and resp.mimetype == "application/json"
                and request.path.startswith("/api/") and not resp.headers.get("Content-Encoding")):  # fmt: skip
            resp.direct_passthrough = False
            tag = f'W/"{zlib.crc32(resp.get_data()):08x}"'
            resp.headers["ETag"] = tag
            resp.headers.setdefault("Cache-Control", "no-cache")
            if tag in (request.headers.get("If-None-Match") or ""):
                resp.status_code = 304
                resp.set_data(b"")
                return resp
        if (resp.status_code < 200 or resp.status_code >= 300
                or "gzip" not in request.headers.get("Accept-Encoding", "")
                or resp.headers.get("Content-Encoding") or resp.mimetype not in ("application/json", "application/javascript", "text/javascript", "text/css", "text/html")):  # fmt: skip
            return resp
        resp.direct_passthrough = False  # files are small enough to read and compress in memory
        data = resp.get_data()
        if len(data) < 1024:
            return resp
        if request.endpoint == "static_files" and resp.status_code == 200:
            key = (request.path, resp.headers.get("ETag"))
            if key not in packed:
                for old in [k for k in list(packed) if k[0] == request.path]:
                    packed.pop(old, None)
                packed[key] = gzip.compress(data, compresslevel=9)
            resp.set_data(packed[key])
        else:
            resp.set_data(gzip.compress(data, compresslevel=5))
        resp.headers["Content-Encoding"] = "gzip"
        resp.headers["Vary"] = "Accept-Encoding"
        if request.endpoint == "static_files":
            resp.headers.pop("ETag", None)
        return resp

    # ------------------------------------------------------------------ web app

    @app.get("/")
    def index():
        return send_from_directory(STATIC_DIR, "index.html", max_age=0)

    @app.get("/sw.js")
    def service_worker():
        # Shows the phone notifications (apex.webpush), and a waiting page when APEX doesn't answer. It keeps no
        # copy of the app, so the page is always fresh. Served from the root so it covers the whole app.
        resp = send_from_directory(STATIC_DIR, "sw.js", max_age=0)
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Service-Worker-Allowed"] = "/"
        return resp

    # A file asked for with ?v=... (index.html stamps every one) never changes under that name: a new
    # version gets a new ?v=, so the phone keeps it for a year and asks nothing on the next visit. Over
    # the phone link each question costs about half a second. Anything without a ?v= is checked on
    # every visit, so a fix still reaches it.
    @app.get("/static/<path:name>")
    def static_files(name: str):
        if request.args.get("v"):
            resp = send_from_directory(STATIC_DIR, name, max_age=31_536_000)
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            return resp
        return send_from_directory(STATIC_DIR, name, max_age=0)

    # ------------------------------------------------------------------ meta

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": __version__, "broker": settings.broker, "active": active.is_active(),
                "machine": active.machine, **SYSTEM.status()}  # fmt: skip

    @app.get("/api/config")
    def config():
        r = settings.risk
        return {
            "timeframes": settings.timeframes,
            "weights": settings.timeframe_weights,
            "threshold": settings.signal_threshold,
            "indicators": list(VOTES),
            "risk": {
                "max_risk_per_trade": r.max_risk_per_trade,
                "stop_atr_multiple": r.stop_atr_multiple,
                "reward_risk_ratio": r.reward_risk_ratio,
                "daily_loss_limit": r.daily_loss_limit,
                "max_drawdown": r.max_drawdown,
            },
        }

    @app.get("/api/symbols")
    def symbols():
        return {"symbols": _symbol_list()}

    @app.get("/api/candles")
    def candles():
        symbol = request.args.get("symbol") or _symbols()[0]
        tf = request.args.get("timeframe", settings.timeframes[0])
        if tf in VIEW_INTERVALS:
            if symbol in DEMO_MARKETS or symbol not in {i["symbol"] for i in market.catalogue()}:
                raw, meta = _market_meta(symbol)
                df = resample(raw, {"5min": "15min", "1d": "1D", "1w": "W-MON"}[tf])
            else:
                df, meta = market.fetch_view(symbol, tf)
        else:
            raw, meta = _market_meta(symbol)
            df = resample(raw, tf)
        limit = int(request.args.get("limit", 2000))
        df = df.iloc[-limit:]
        if request.args.get("cols"):
            return {"symbol": symbol, "timeframe": tf, "meta": meta, "cols": pack_candles(df)}
        return {"symbol": symbol, "timeframe": tf, "meta": meta, "candles": _rows(df)}

    @app.get("/api/candles/older")
    def candles_older():
        """Older 15-minute candles for scrolling back on the chart: a read of its own from MetaTrader, which
        the bot, the signals and their caches never see. `skip` is how many candles the page already has."""
        symbol = request.args.get("symbol") or ""
        skip, count = (
            int(request.args.get("skip", 0)),
            max(1, min(int(request.args.get("count", 2000)), 5000)),
        )
        none = {"symbol": symbol, "cols": None, "done": True}
        if symbol in DEMO_MARKETS or symbol not in {i["symbol"] for i in market.catalogue()} or skip <= 0:
            return none
        try:
            if _market_meta(symbol)[1].get("source") != "mt5":
                return none  # only MetaTrader keeps a long history to scroll back through
            df = fetch_mt5_older(symbol, skip, count)
        except ProviderError as exc:
            return {**none, "error": str(exc)}
        return {
            "symbol": symbol,
            "cols": pack_candles(df) if len(df) else None,
            "done": len(df) < count * 9 // 10,
        }

    def _rows(df: pd.DataFrame) -> list[dict]:
        """Candles as JSON rows, column by column (iterrows took ~0.3 s for 6,000 candles)."""
        times = [int(t.timestamp()) for t in df.index]
        cols = {k: df[k].astype(float).tolist() for k in df.columns}
        return [{"time": t, **{k: v[i] for k, v in cols.items()}} for i, t in enumerate(times)]

    def _quote(symbol: str) -> dict:
        if symbol in DEMO_MARKETS or symbol not in {i["symbol"] for i in market.catalogue()}:
            last = float(_local(symbol)["close"].iloc[-1])
            half = typical_spread(symbol, last) / 2
            return {"symbol": symbol, "bid": last - half, "ask": last + half, "source": "typical"}
        return {"symbol": symbol, **market.quote(symbol)}

    @app.get("/api/quote")
    def quote():
        return _quote(request.args.get("symbol") or "XAUUSD")

    # ------------------------------------------------------------------ analysis

    def _strategy(symbol: str, df: pd.DataFrame, engine: SignalEngine):
        sigs, choice, parts = CHOOSER.analyse(df, engine, symbol)
        smart = smart_card(parts["checks"])
        info = {
            "variant": choice.variant, "name": NAMES[choice.variant], "reason": choice.reason,
            "table": choice.table, "tested_from": choice.tested_from,
            "smart_money": {**smart, "trades": smart_money_may_trade()} if smart else None,
        }  # fmt: skip
        return sigs, info

    def _news(symbol: str) -> dict:
        return {
            "upcoming": [NEWS.to_json(e) for e in NEWS.upcoming(symbol)],
            "blocked": NEWS.to_json(b) if (b := NEWS.blocked(symbol)) else None,
        }

    def _no_orders(symbol) -> None:
        _no_trading(symbol)
        if practice_only(str(symbol or "")):
            raise ValueError(f"{symbol} is for practice only: no broker here has it")

    def _no_trading(symbol) -> None:
        if watch_only(str(symbol or "")):
            raise ValueError(f"{symbol} is for watching only: it can't be traded")

    @app.post("/api/analyze")
    def analyze():
        body = request.get_json(silent=True) or {}
        symbol, df = _frame(body)
        engine = _engine(body)
        # The same market asked again within the same candle (another device, a refresh): reuse the answer.
        key = (
            symbol,
            engine.timeframes,
            engine.weights,
            engine.threshold,
            len(df),
            df.index[-1],
        )
        own = bool(
            body.get("candles")
        )  # candles sent along: another set can have the same length and last time
        hit = None if own else analysis_cache.get(symbol)
        if hit and hit[0] == key and time.time() - hit[2] < 60:
            return {**hit[1], "news": _news(symbol)}
        plain = not any(k in body for k in ("candles", "timeframes", "weights", "threshold"))
        out = _analysis(symbol, df, engine, plain)
        if not own:
            analysis_cache[symbol] = (key, out, time.time())
        return {**out, "news": _news(symbol)}

    analysis_cache: dict = {}
    watchlist = Watchlist(
        market.catalogue,
        lambda s: _market_meta(s)[0],
        lambda s, df: _analysis(s, df, _engine({})),
    )

    def _analysis(symbol, df, engine, plain: bool = True) -> dict:
        sigs, info = _strategy(symbol, df, engine)
        series = [
            {
                "time": int(t.timestamp()),
                "score": _clean(round(sc, 4)),
                "signal": sg,
                "atr": _clean(float(f"{at:.7g}")),
            }
            for t, sc, sg, at in zip(
                sigs.index, sigs["score"].tolist(), sigs["signal"].tolist(), sigs["atr"].tolist(), strict=True
            )
        ]
        latest = engine.latest(df)
        last = sigs.iloc[-1]
        latest.update(
            {
                "signal": last["signal"],
                "score": round(float(last["score"]), 4) if not pd.isna(last["score"]) else 0.0,
            }
        )
        mood = last.get("regime")
        if plain:  # the market's own candles and the normal settings: what the watchlist shows
            watchlist.note(symbol, str(last["signal"]), _clean(last["score"]))
        return {
            "symbol": symbol,
            "latest": latest,
            "series": series,
            "strategy": info,
            "regime": {"now": mood, "text": describe_regime(mood) if isinstance(mood, str) else ""},
            "ml_score": _clean(last.get("ml_score")),
            "risk": {
                "stop_atr_multiple": (r := risk_for(settings.risk, symbol)).stop_atr_multiple,
                "reward_risk_ratio": r.reward_risk_ratio,
            },
        }

    @app.post("/api/desk")
    def desk():
        body = request.get_json(silent=True) or {}
        symbol, df = _frame(body)
        engine = _engine(body)
        equity = float(body.get("equity", broker.equity()))
        sigs, info = _strategy(symbol, df, engine)
        out = {
            "symbol": symbol,
            "strategy": info,
            **convene(
                df,
                engine,
                settings.risk,
                equity,
                guard,
                signals=sigs,
                strategy=info,
                symbol=symbol,
                news_events=NEWS.upcoming(symbol),
                news_block=NEWS.blocked(symbol),
                ai=ai_analyst.enabled(),
            ),
        }
        if watch_only(symbol):  # the analysts' view only: no trade plan to accept
            out.pop("plan", None)
        return out

    def _history(symbol: str) -> pd.DataFrame:
        if symbol in DEMO_MARKETS or symbol not in {i["symbol"] for i in market.catalogue()}:
            return _market(symbol)
        return market.history(symbol)

    odds = Odds(
        _history,
        typical_spread,
        lambda s: risk_for(settings.risk, s).stop_atr_multiple,
        dxy=lambda: _history("DXY"),
    )

    @app.get("/api/odds")
    def market_odds():
        """Honest odds from past prices for one market (apex.odds). Information only: never traded on."""
        symbol = request.args.get("symbol") or _symbols()[0]
        if symbol not in {i["symbol"] for i in market.catalogue()} and symbol not in DEMO_MARKETS:
            return jsonify(error=f"unknown market {symbol}"), 404
        return odds.get(symbol)

    @app.get("/api/correlation")
    def correlation():
        """How gold and the dollar index have been moving together, for the gold and DXY panels."""
        return dollar_and_gold(_market("XAUUSD"), _market("DXY"))

    @app.post("/api/backtest")
    def backtest():
        body = request.get_json(silent=True) or {}
        symbol, df = _frame(body)
        bt = Backtester(
            engine=_engine(body),
            risk=risk_for(settings.risk, symbol),
            starting_balance=float(body.get("starting_balance", settings.starting_balance)),
            spread=float(body.get("spread", 0.0)),
            commission=float(body.get("commission", 0.0)),
            jumps=is_synthetic(symbol),
        )
        result = bt.run(df, symbol, filter_signals(bt.engine.evaluate(df), symbol, bt.engine.timeframes))
        return {
            "metrics": result.metrics(),
            "equity": [
                {"time": int(t.timestamp()), "value": round(float(v), 2)}
                for t, v in result.equity_curve.items()
            ],
            "trades": [t.to_dict() for t in result.trades],
        }

    @app.post("/api/evaluate")
    def evaluate():
        from apex.evaluate import Evaluator

        body = request.get_json(silent=True) or {}
        symbol, df = _frame(body)
        ev = Evaluator(
            engine=_engine(body),
            risk=settings.risk,
            starting_balance=settings.starting_balance,
            spread=float(body.get("spread", 0.0)),
            commission=float(body.get("commission", 0.0)),
            folds=int(body.get("folds", 5)),
            random_runs=min(int(body.get("random_runs", 20)), 50),
        )
        return ev.run(df, symbol)

    @app.post("/api/risk/size")
    def risk_size():
        body = request.get_json(silent=True) or {}
        _no_trading(body.get("symbol"))
        _need(body, "equity", "entry", "stop")
        equity, entry, stop = float(body["equity"]), float(body["entry"]), float(body["stop"])
        if body.get("symbol"):
            pct = min(
                float(body.get("risk_pct", 100 * settings.risk.max_risk_per_trade)),
                100 * settings.risk.max_risk_per_trade,
            )
            return money.size(equity, pct, entry, stop, body["symbol"], fx.usd_per_unit(body["symbol"]))
        if "risk_pct" in body:
            risk_cash = equity * min(float(body["risk_pct"]) / 100, settings.risk.max_risk_per_trade)
            volume = risk_cash / abs(entry - stop) if entry != stop else 0.0
        else:
            volume = sizer.volume(equity, entry, stop, body.get("trade_pnls"))
            risk_cash = abs(entry - stop) * volume
        return {"volume": volume, "risk_cash": round(risk_cash, 2)}

    # ------------------------------------------------------------------ paper account

    @app.get("/api/account")
    def account():
        if no := _owner_only():  # the laptop's own paper broker: the owner's
            return no
        _guard_now()
        return {
            "broker": settings.broker,
            "balance": round(broker.balance(), 2),
            "equity": round(broker.equity(), 2),
            "positions": [p.to_dict() for p in broker.positions()],
            "protection": guard.status(),
        }

    guard_bar: list = [None]  # the 15-minute candle the loss protection last counted

    def _guard_now() -> None:
        """Keep the loss protection's clock going: it counts candles, and nothing else here calls it. Without
        this a losing streak paused the account for good and the daily limit never applied."""
        now = pd.Timestamp.now(tz="UTC")
        bar = now.floor("15min")
        gone = 1 if guard_bar[0] is None else int((bar - guard_bar[0]) / pd.Timedelta("15min"))
        for _ in range(min(gone, settings.risk.cooldown_bars + 1)):
            guard.on_bar(now, broker.equity())
        guard_bar[0] = bar

    @app.post("/api/orders")
    def place_order():
        if (
            no := _owner_only()
        ):  # the shared paper broker: other phone-link users have their own practice account
            return no
        body = request.get_json(silent=True) or {}
        _no_orders(body.get("symbol"))
        _need(body, "symbol", "side", "volume")
        _guard_now()
        ok, why = guard.can_trade(broker.equity())
        if not ok:
            return jsonify(error=f"blocked by loss protection: {why}"), 409
        position = broker.place_order(
            symbol=body["symbol"],
            side=Side(str(body["side"]).upper()),
            volume=float(body["volume"]),
            price=_clean(body.get("price")),
            stop_loss=_clean(body.get("stop_loss")),
            take_profit=_clean(body.get("take_profit")),
        )
        return position.to_dict(), 201

    @app.post("/api/positions/<position_id>/close")
    def close_position(position_id: str):
        if no := _owner_only():
            return no
        body = request.get_json(silent=True) or {}
        trade = broker.close_position(position_id, _clean(body.get("price")))
        guard.on_trade_closed(trade.pnl)
        return trade.to_dict()

    # ------------------------------------------------------------------ practice account (shared by your devices)

    owner_email = (os.getenv("APEX_OWNER_EMAIL") or "").strip().lower() or None

    def _who() -> str | None:
        # Behind the ngrok Google sign-in every request carries the signed-in email, so each person
        # gets their own account on all their devices. Opened directly on the laptop there is no
        # email: that is the owner, so the laptop and the owner's phone share one account.
        return request.headers.get("ngrok-auth-user-email") or owner_email

    LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}

    @app.before_request
    def _tunnel_needs_sign_in():
        # Opened on this PC there's no sign-in header and that's the owner. Anything that arrives through a
        # tunnel (another host name, or a forwarded request) must carry ngrok's Google sign-in, or it is
        # refused: a tunnel started without the sign-in must never hand out the owner's controls.
        host = (
            (request.host or "").rsplit(":", 1)[0].lower()
            if not (request.host or "").startswith("[")
            else "[::1]"
        )
        forwarded = request.headers.get("X-Forwarded-For") or request.headers.get("X-Forwarded-Host")
        if (host not in LOCAL_HOSTS or forwarded) and not request.headers.get("ngrok-auth-user-email"):
            return {"error": "Sign in first: open APEX through its phone link with your Google account."}, 403
        return None

    @app.before_request
    def _no_other_sites():
        # Another website open in the same browser can post here, and on this PC no sign-in is needed: a page
        # somewhere could reset the bot or close its trades. Browsers say where a request comes from.
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return None
        if request.headers.get("Sec-Fetch-Site") == "cross-site":
            return {"error": "That request came from another website, so APEX refused it."}, 403
        return None

    def _is_owner() -> bool:
        who = (_who() or "").strip().lower()
        return not who or (owner_email is not None and who == owner_email)

    def _guest() -> str | None:
        """The signed-in email of anyone but the owner: they get a space of their own, never the owner's."""
        return None if _is_owner() else (_who() or "").strip().lower()

    @app.after_request
    def _say_guest(resp):
        # The page hides what only the owner can use; the server refuses it anyway.
        if request.path == "/api/config" and resp.is_json and resp.status_code == 200:
            doc = resp.get_json()
            doc["guest"] = _guest() is not None
            resp.set_data(json.dumps(doc))
        return resp

    # The owner's important alerts: to their private chat with the Telegram bot (never the group).
    from apex import telegram as _tg
    from apex.owner_alerts import OwnerAlerts, telegram_dm

    alerts = OwnerAlerts(
        Path(settings.data_dir) / "owner_alerts.json",
        telegram_dm(
            lambda: os.getenv("APEX_TELEGRAM_TOKEN") or None,
            lambda: app.config["STATUS_BOT"].owner() if app.config.get("STATUS_BOT") else None,
            _tg._api,
        ),
    )
    app.config["ALERTS"] = alerts

    # Phone notifications through the Home Screen app, even with APEX closed (apex.webpush).
    from apex.webpush import WebPush, kind_of, link_for

    push = WebPush(Path(settings.data_dir) / "push.json")
    app.config["PUSH"] = push
    owner_ids = [account_id(None)] + ([account_id(owner_email)] if owner_email else [])

    def _push_owner(text: str, title: str, urgent: bool) -> bool:
        if not any(push.subs.get(i) for i in owner_ids):
            return False
        push.send_later(owner_ids, title, text, kind=kind_of(title), urgent=urgent, url=link_for(title, text))
        return True

    alerts.push = _push_owner

    def _push_body() -> dict:
        return request.get_json(silent=True) or {}

    @app.get("/api/push")
    def push_state():
        return push.mine(account_id(_who()), request.args.get("endpoint"))

    @app.post("/api/push/subscribe")
    def push_subscribe():
        b = _push_body()
        try:
            return push.subscribe(account_id(_who()), b.get("subscription") or {}, b.get("kinds"),
                                  request.headers.get("User-Agent", "")[:60])  # fmt: skip
        except ValueError as e:
            return {"error": str(e)}, 400

    @app.post("/api/push/unsubscribe")
    def push_unsubscribe():
        b = _push_body()
        push.unsubscribe(account_id(_who()), str(b.get("endpoint") or ""))
        return push.mine(account_id(_who()))

    @app.post("/api/push/kinds")
    def push_kinds():
        b = _push_body()
        return push.set_kinds(account_id(_who()), str(b.get("endpoint") or ""), b.get("kinds") or {})

    @app.post("/api/push/test")
    def push_test():
        b = _push_body()
        n = push.send(account_id(_who()), "APEX test", "Phone notifications from APEX work.", kind="warn",
                      only=str(b.get("endpoint") or "") or None)  # fmt: skip
        answer = ", ".join(str(c) if c else "no answer" for c in push.last) or "no device"
        if not n:
            return {
                "error": f"The test didn't go through (push service: {answer}). Turn phone notifications off and on again."
            }, 502
        return {"sent": n, "answer": answer}

    @app.route("/api/alerts", methods=["GET", "POST"])
    def owner_alert_settings():
        if no := _owner_only():
            return no
        if request.method == "POST":
            alerts.set_telegram(bool((request.get_json(silent=True) or {}).get("telegram")))
        return {"telegram": alerts.telegram, "ready": bool(os.getenv("APEX_TELEGRAM_TOKEN"))}

    practice = PracticeBook(Path(settings.data_dir) / "accounts", _market_meta,
                            owner_topic=os.getenv("APEX_NTFY_TOPIC") or None, owner_email=owner_email)  # fmt: skip
    app.config["PRACTICE"] = practice
    practice.push = lambda stem, m: push.send_later(
        stem, "APEX price alert", m, kind="alert", url=link_for("APEX price alert", m)
    )  # guests' own
    practice.owner_tell = lambda m: alerts.tell(
        m, "APEX price alert" if " reached " in m else "APEX practice"
    )

    @app.get("/api/practice")
    def account_get():
        doc = practice.read(_who())
        return {**doc, "owner_notifications": bool(practice.topic(practice.path(_who()), doc))}

    @app.put("/api/practice")
    def account_put():
        doc, status = practice.put(_who(), request.get_json(silent=True) or {})
        return doc, status

    # Each person's drawings, indicator picks and settings, the same on all their devices (apex.chart_store).
    from apex.chart_store import ChartError, ChartStore

    charts = ChartStore(Path(settings.data_dir) / "charts")

    @app.get("/api/my/chart")
    def my_chart_get():
        return charts.read(_who(), request.args.get("since", 0, type=int) or 0)

    @app.put("/api/my/chart")
    def my_chart_put():
        try:
            return charts.put(_who(), (request.get_json(silent=True) or {}).get("changes"))
        except ChartError as e:
            return {"error": str(e)}, 400

    fx = Fx(_market_meta)

    @app.get("/api/fx")
    def fx_rates():
        symbol = request.args.get("symbol") or "XAUUSD"
        return {"symbol": symbol, "currency": quote_currency(symbol), "usd_per_unit": fx.usd_per_unit(symbol),
                "contract": contract_size(symbol)}  # fmt: skip

    # ------------------------------------------------------------------ always-on bot

    live = LiveAccount(Path(settings.data_dir) / "live_account.json", start=True)

    # Guests' own broker accounts (apex.guest_broker): off until the owner allows it.
    from apex.guest_broker import GuestBrokers, GuestError

    guest_brokers = GuestBrokers(Path(settings.data_dir))
    app.config["GUEST_BROKERS"] = guest_brokers

    @app.route("/api/my/broker", methods=["GET", "POST"])
    def my_broker():
        email = _guest()
        if not email:
            return {"error": "Your own broker accounts are in the Account tab."}, 403
        gid = account_id(email)
        body = request.get_json(silent=True) or {}
        try:
            if request.method == "GET":
                return guest_brokers.status(gid, start=request.args.get("start") == "1")
            act = body.get("action")
            if act == "link":
                return guest_brokers.link(gid, email, body.get("server", ""), body.get("login", ""),
                                          body.get("password", ""), bool(body.get("real_ack")))  # fmt: skip
            if act == "unlink":
                return guest_brokers.unlink(gid)
            if act == "order":
                return guest_brokers.order(gid, body.get("symbol", ""), body.get("side", ""), body.get("volume"),
                                           body.get("sl"), body.get("tp"), bool(body.get("confirm")),
                                           body.get("kind") or "market", body.get("price"), body.get("expiry") or "gtc")  # fmt: skip
            if act == "cancel":
                return guest_brokers.cancel(gid, int(body.get("ticket") or 0))
            if act == "modify":
                return guest_brokers.modify(
                    gid, int(body.get("ticket") or 0), body.get("price"), body.get("sl"), body.get("tp")
                )
            if act == "close":
                return guest_brokers.close(gid, int(body.get("ticket") or 0))
            if act == "bot":
                return guest_brokers.set_bot(gid, body.get("on"), body.get("risk_pct"), body.get("daily_loss_pct"),
                                             bool(body.get("accept")))  # fmt: skip
            return {"error": "Unknown action."}, 400
        except (GuestError, ValueError) as e:
            return {"error": str(e)}, 400

    @app.route("/api/guest-brokers", methods=["GET", "POST"])
    def guest_broker_switches():
        if _guest():
            return {"error": "Only the owner can do this."}, 403
        body = request.get_json(silent=True) or {}
        if request.method == "POST":
            if body.get("action") == "unlink_all":
                guest_brokers.unlink_all()
            else:
                guest_brokers.set_owner(allow_link=body.get("allow_link"), allow_real=body.get("allow_real"),
                                        stopped=body.get("stopped"))  # fmt: skip
        return {**guest_brokers.owner, "guests": guest_brokers.overview()}

    app.config["LIVE"] = live

    # Orders you place by hand on your own MetaTrader accounts (apex.owner_orders).
    from apex.owner_orders import OrderError, OwnerOrders

    owner_orders = OwnerOrders(live)

    @app.route("/api/mt5/orders", methods=["GET", "POST"])
    def mt5_orders():
        if no := _owner_only():
            return no
        try:
            if request.method == "GET":
                if not request.args.get("login"):
                    return {"accounts": owner_orders.accounts()}
                return owner_orders.orders(request.args.get("login"), request.args.get("symbol") or "")
            b = request.get_json(silent=True) or {}
            act = b.get("action")
            if act == "place":
                return owner_orders.place(b.get("login"), str(b.get("symbol") or ""), b.get("side", ""), b.get("kind"),
                                          b.get("price"), b.get("sl"), b.get("tp"), b.get("risk_pct"),
                                          b.get("expiry") or "gtc", bool(b.get("confirm")))  # fmt: skip
            if act == "modify":
                return owner_orders.modify(
                    b.get("login"), b.get("ticket"), b.get("price"), b.get("sl"), b.get("tp")
                )
            if act == "cancel":
                return owner_orders.cancel(b.get("login"), b.get("ticket"))
            return {"error": "Unknown action."}, 400
        except OrderError as e:
            return {"error": str(e)}, 400

    def _owner_only():
        return None if _is_owner() else ({"error": "Only the owner can use the broker account."}, 403)

    @app.get("/api/live")
    def live_get():
        return _owner_only() or live.status()

    @app.get("/api/dashboard")
    def dashboard():
        if no := _owner_only():
            return no
        opens = next_open()
        return {
            # Reading a broker account's whole history takes a while and holds MetaTrader up: only if asked.
            "accounts": [] if request.args.get("accounts") == "0" else live.overview(),
            "active": active.status(),
            "next_open": int(opens.timestamp()) if opens is not None else None,
            "system": SYSTEM.status(),
        }

    @app.get("/api/watchlist")
    def watchlist_get():
        return watchlist.get()

    @app.post("/api/live")
    def live_post():
        if no := _owner_only():
            return no
        b = request.get_json(silent=True) or {}
        try:
            if b.get("forget"):
                return live.forget(b.get("account"))
            if "login" in b:
                return live.connect(
                    b.get("broker", ""), b.get("server", ""), b.get("login", ""), b.get("password") or None
                )
            if b.get("copy_open"):
                return live.copy_open(b["copy_open"], list(app.config["BOT"].state["open"]))
            out = live.configure(b.get("account"), b.get("copy"), b.get("allow_real"), b.get("risk_pct"),
                                 b.get("top_only"), b.get("smart"), b.get("max_risk_pct"),
                                 b.get("daily_loss_pct"), b.get("crypto_copy"), b.get("crypto_min"))  # fmt: skip
            if b.get("copy"):
                app.config["BOT"].mirror_open_trades()  # the bot's trades already open are copied too
            return out
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}, 400

    bot_engine = SignalEngine(settings.timeframes, settings.timeframe_weights, settings.signal_threshold)

    def _make_bot(path: Path, account: str) -> AutoBot:
        owner_bot = account == account_id(owner_email)

        def topic():
            # The owner's notifications use the laptop's topic; everyone else uses the topic they
            # typed in their Account tab.
            if owner_bot:  # the owner's go to the private Telegram chat; ntfy only when set in .env
                return os.getenv("APEX_NTFY_TOPIC") or None
            return practice.read_path(practice.folder / f"{account}.json").get("ntfy")

        b = AutoBot(fetch=_market_meta, engine=bot_engine, risk=settings.risk, path=path,
                    notify_topic=topic, fx=fx, quote=lambda sym: _quote(sym))  # fmt: skip

        # The bot's trades also go into the person's own practice account, so they show up on the chart
        # and in the Account tab.
        def mirror(event, t, **kw):
            practice.mirror_bot(account, event, t, **kw)
            if owner_bot:  # the owner's bot also trades their connected broker account, when switched on
                threading.Thread(target=live.on_bot, args=(event, t), kwargs=kw, daemon=True).start()
                # ...and the guests who let the bot trade their own account (each in its own terminal)
                threading.Thread(target=guest_brokers.on_bot, args=(event, t), daemon=True).start()

        b.trial = owner_bot
        if owner_bot:  # a trade closed (stop loss, take profit...) is worth a private message; the rest isn't
            b.tell = lambda msg: (
                ": closed " in msg and alerts.tell(msg, "APEX bot", urgent="stop loss" in msg)
            )
        b.telegram = owner_bot and bool(os.getenv("APEX_TELEGRAM_TOKEN"))
        b.mirror = mirror
        b.mirror_open_trades()
        return b

    bots = BotBook(Path(settings.data_dir) / "bots", Path(settings.data_dir) / "bot_account.json",
                   account_id(owner_email), _make_bot)  # fmt: skip
    bot = bots.owner  # the owner's bot: its markets are the ones the maps follow
    # A running bot closes its own trades in the practice account, at its own exit price.
    practice.bot_open = lambda acc: (
        [t["id"] for t in bots.bots[acc].state["open"]] if acc in bots.bots else []
    )
    app.config["BOTS"] = bots
    app.config["BOT"] = bot

    def _map_analyse(symbol, df):
        sigs, choice, _ = CHOOSER.analyse(df, bot.engine, symbol)
        return sigs, NAMES[choice.variant]

    maps = MapBook(
        fetch=_market_meta, analyse=_map_analyse, path=Path(settings.data_dir) / "maps.json",
        symbols=lambda: list(dict.fromkeys(["XAUUSD", *bot.state["symbols"]])),
        notify=lambda text: bot._notify("Map: " + text),
    )  # fmt: skip
    app.config["MAPS"] = maps
    telegram = TelegramSignals(_market_meta, bot_engine, settings.risk, Path(settings.data_dir) / "telegram.json",
                               quote=lambda sym: _quote(sym), markets=lambda: list(bot.state["symbols"]))  # fmt: skip

    status_bot = StatusBot(lambda: format_status(live.overview(), bot.snapshot(), active.status(), next_open(),
                                                 list(telegram.state.get("posts", [])), pd.Timestamp.now(tz="UTC")))  # fmt: skip
    app.config["STATUS_BOT"] = status_bot

    @app.post("/api/telegram/test")
    def telegram_test():
        if not _is_owner():
            return {"error": "only the owner can do this"}, 403
        if not telegram.token:
            return {"ok": False, "error": "APEX_TELEGRAM_TOKEN is not set in .env"}
        ok = telegram.send("✅ APEX is connected. APEX signals will arrive here.")
        return {"ok": bool(ok), "chat": telegram.chat()}

    def _healthy():
        # No heartbeat (so the phone hears about it) while MetaTrader prices are missing on a MetaTrader setup.
        uses_mt5 = any(
            (os.getenv(k) or "").split("#")[0].strip().lower() == "mt5"
            for k in ("APEX_BROKER", "APEX_DATA_SOURCE")
        )
        if not uses_mt5:
            return True, None
        try:
            return (_quote("XAUUSD").get("source") == "mt5", "MetaTrader is not giving prices")
        except Exception as e:  # noqa: BLE001
            return False, f"MetaTrader is not giving prices ({e})"

    heartbeat = Heartbeat(lambda: os.getenv("APEX_NTFY_TOPIC") or None, Path(settings.data_dir) / "heartbeat.json",
                          healthy=_healthy)  # fmt: skip
    heartbeat.active = active  # only the active laptop books the offline alert
    app.config["HEARTBEAT"] = heartbeat

    # Every closed trade in one diary, and what the bot learns from it. Practice only: it reads, and writes
    # its opinion on the bot's trades, but never decides which trades open or are copied (apex.lessons).
    learner = Learner(
        Path(settings.data_dir), bot_engine, settings.risk, bot=bot,
        practice=lambda: [practice.read_path(practice.folder / f"{i}.json") for i in sorted(practice.owner_ids)],
        telegram=lambda: telegram.state,
        brokers=lambda: live.history(time.time() - 365 * 86400),
        history=_history, spread=typical_spread, trials=tuple(TRIALS), magic=MAGIC,
    )  # fmt: skip
    bot.learner = learner
    app.config["LEARNER"] = learner

    @app.get("/api/diary.csv")
    def diary_csv():
        """Every recorded trade, as a table to open in Excel."""
        if no := _owner_only():
            return no
        cols = ["source", "symbol", "side", "open", "close", "entry", "exit", "pnl", "r", "reason", "strategy",
                "score", "mood", "account"]  # fmt: skip
        rows = [{**r, "mood": r.get("mood") or (r.get("seen") or {}).get("mood")} for r in learner.diary.rows]
        text = pd.DataFrame(rows, columns=cols).to_csv(index=False)
        return Response(text, mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=apex-trade-diary.csv"})  # fmt: skip

    for part in (telegram, status_bot, bots, maps, practice, live, guest_brokers, learner):
        part.active = active
    active.on_activate += [live.reload, bots.reload, telegram.reload, maps.reload, push.reload, alerts.reload]

    from apex.features_api import register as register_my_trading

    register_my_trading(app, settings=settings, live=live, bot=bot, fetch=_market_meta, engine=bot_engine,
                        owner_only=_owner_only, active=active, start=start_bot,
                        guest=_guest, guest_bot=lambda: bots.get(account_id(_who())), guest_practice=lambda: practice.read(_who()))  # fmt: skip

    @app.get("/api/active")
    def active_get():
        return _owner_only() or active.status()

    @app.post("/api/active")
    def active_take_over():
        if no := _owner_only():
            return no
        try:
            return active.take_over()
        except OSError:  # OneDrive holds the file
            return {"error": "The shared folder is busy. Try again in a few seconds."}, 503

    if start_bot:
        active.start()
        heartbeat.start()
        telegram.start()
        status_bot.start()
        learner.start()
        bots.start()
        maps.start()
        practice.start()
        live.start()
        guest_brokers.start()

        watchlist.get()  # Home's boxes are filled right after a start, before anyone opens it

        def warm_up():
            # The first look at a market takes 15-30 s (its approaches are tested and its learning
            # model trained). Do that for every market once in the background after a start, so
            # opening one on the phone shows its signal at once.
            for i in market.catalogue():
                if is_stock(i["symbol"]) or is_synthetic(
                    i["symbol"]
                ):  # only there to watch: not worth the start-up time
                    continue
                try:
                    df, _ = _market_meta(i["symbol"])
                    _analysis(i["symbol"], df, _engine({}))
                except Exception:  # noqa: BLE001 - a market without data is skipped
                    continue

        threading.Thread(target=warm_up, name="apex-warm-up", daemon=True).start()

    def _my_bot() -> AutoBot:
        return bots.get(account_id(_who()))

    @app.get("/api/maps")
    def maps_list():
        symbol = request.args.get("symbol") or None
        items = maps.latest(symbol)
        graded = [m["outcome"]["status"] for m in maps.latest(symbol, 400) if m.get("outcome")]
        reached = [s for s in graded if s != "not reached"]
        return {
            "maps": items,
            "score": {"graded": len(graded), "reached": len(reached), "held": graded.count("held"),
                      "broke": graded.count("broke")},
        }  # fmt: skip

    @app.post("/api/maps/now")
    def maps_now():
        if no := _owner_only():  # a new map is sent to the owner's phone
            return no
        symbol = (request.get_json(silent=True) or {}).get("symbol", "XAUUSD")
        m = maps.make(symbol)
        if m is None:
            raise ValueError("not enough history to draw a map")
        return m

    @app.get("/api/bot")
    def bot_state():
        return {**_my_bot().snapshot(), "can_control": True}

    @app.post("/api/bot")
    def bot_configure():
        body = request.get_json(silent=True) or {}
        symbols = body.get("symbols")
        if symbols is not None:
            known = {i["symbol"] for i in _symbol_list()}
            bad = [s for s in symbols if s not in known]
            if bad:
                raise ValueError(f"unknown market: {', '.join(bad)}")
            for s in symbols:
                _no_trading(s)
        return _my_bot().configure(body.get("enabled"), symbols, body.get("risk_pct"), body.get("protect"))

    @app.post("/api/bot/positions/<position_id>/close")
    def bot_close(position_id: str):
        return _my_bot().close(position_id)

    @app.post("/api/bot/reset")
    def bot_reset():
        return _my_bot().reset()

    @app.get("/api/news")
    def news():
        symbol = request.args.get("symbol", "XAUUSD")
        return _news(symbol)

    return app
