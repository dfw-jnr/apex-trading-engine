"""Flask API and web app server."""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from flask import Flask, jsonify, request, send_from_directory
from flask.json.provider import DefaultJSONProvider

from apex import __version__
from apex.backtest import Backtester
from apex.broker import BrokerError, Side, create_broker
from apex.config import Settings
from apex.data import from_records, generate_sample, load_csv, resample
from apex.desk import convene
from apex.providers import MarketData, ProviderError
from apex.risk import LossProtection, PositionSizer
from apex.signals import VOTES, SignalEngine

STATIC_DIR = Path(__file__).parent / "web"

# Built-in demo markets: synthetic data so the app works offline and in CI.
DEMO_MARKETS = {
    "DEMO:EURUSD": {"start_price": 1.0850, "seed": 7},
    "DEMO:GBPUSD": {"start_price": 1.2700, "seed": 11},
    "DEMO:XAUUSD": {"start_price": 2650.0, "seed": 23},
}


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


def create_app(settings: Settings | None = None) -> Flask:
    settings = settings or Settings.from_env()
    app = Flask(__name__, static_folder=None)
    app.json = NumpyJSONProvider(app)
    app.config["SETTINGS"] = settings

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
            return body.get("symbol", "CUSTOM"), from_records(body["candles"])
        symbol = body.get("symbol") or request.args.get("symbol") or _symbols()[0]
        return symbol, _market(symbol)

    # ------------------------------------------------------------------ errors

    @app.errorhandler(ValueError)
    @app.errorhandler(BrokerError)
    def _bad_request(exc):
        return jsonify(error=str(exc)), 400

    @app.errorhandler(ProviderError)
    def _upstream(exc):
        return jsonify(error=str(exc)), 502

    @app.errorhandler(KeyError)
    def _not_found(exc):
        return jsonify(error=f"unknown symbol {exc.args[0]}"), 404

    # ------------------------------------------------------------------ web app

    @app.get("/")
    def index():
        return send_from_directory(STATIC_DIR, "index.html", max_age=0)

    # max_age=0: browsers (phones especially) must check for a newer app.js on every visit,
    # so a fix to the app reaches them instead of an old cached copy running on.
    @app.get("/static/<path:name>")
    def static_files(name: str):
        return send_from_directory(STATIC_DIR, name, max_age=0)

    # ------------------------------------------------------------------ meta

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": __version__, "broker": settings.broker}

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
        raw, meta = _market_meta(symbol)
        df = resample(raw, tf)
        limit = int(request.args.get("limit", 2000))
        df = df.iloc[-limit:]
        return {
            "symbol": symbol,
            "timeframe": tf,
            "meta": meta,
            "candles": [
                {"time": int(t.timestamp()), **{k: float(v) for k, v in row.items()}}
                for t, row in df.iterrows()
            ],
        }

    # ------------------------------------------------------------------ analysis

    @app.post("/api/analyze")
    def analyze():
        body = request.get_json(silent=True) or {}
        symbol, df = _frame(body)
        engine = _engine(body)
        evaluated = engine.evaluate(df)
        series = [
            {
                "time": int(t.timestamp()),
                "score": _clean(row["score"]),
                "signal": row["signal"],
                "atr": _clean(row["atr"]),
            }
            for t, row in evaluated.iterrows()
        ]
        return {"symbol": symbol, "latest": engine.latest(df), "series": series}

    @app.post("/api/desk")
    def desk():
        body = request.get_json(silent=True) or {}
        symbol, df = _frame(body)
        equity = float(body.get("equity", broker.equity()))
        return {"symbol": symbol, **convene(df, _engine(body), settings.risk, equity, guard)}

    @app.post("/api/backtest")
    def backtest():
        body = request.get_json(silent=True) or {}
        symbol, df = _frame(body)
        bt = Backtester(
            engine=_engine(body),
            risk=settings.risk,
            starting_balance=float(body.get("starting_balance", settings.starting_balance)),
            spread=float(body.get("spread", 0.0)),
            commission=float(body.get("commission", 0.0)),
        )
        result = bt.run(df, symbol)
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
        equity, entry, stop = float(body["equity"]), float(body["entry"]), float(body["stop"])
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
        return {
            "broker": settings.broker,
            "balance": round(broker.balance(), 2),
            "equity": round(broker.equity(), 2),
            "positions": [p.to_dict() for p in broker.positions()],
            "protection": guard.status(),
        }

    @app.post("/api/orders")
    def place_order():
        body = request.get_json(silent=True) or {}
        ok, why = guard.can_trade(broker.equity())
        if not ok:
            return jsonify(error=f"blocked by loss protection: {why}"), 409
        position = broker.place_order(
            symbol=body["symbol"],
            side=Side(body["side"].upper()),
            volume=float(body["volume"]),
            price=_clean(body.get("price")),
            stop_loss=_clean(body.get("stop_loss")),
            take_profit=_clean(body.get("take_profit")),
        )
        return position.to_dict(), 201

    @app.post("/api/positions/<position_id>/close")
    def close_position(position_id: str):
        body = request.get_json(silent=True) or {}
        trade = broker.close_position(position_id, _clean(body.get("price")))
        guard.on_trade_closed(trade.pnl)
        return trade.to_dict()

    return app
