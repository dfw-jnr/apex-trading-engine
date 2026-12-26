"""Command line entry point: `apex serve | signal | backtest | sample-data`."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from apex.backtest import Backtester
from apex.config import Settings
from apex.data import generate_sample, load_csv
from apex.signals import SignalEngine


def load_dotenv(path: str = ".env") -> None:
    """Minimal .env reader (KEY=VALUE lines) so start.bat users can configure APEX without exporting vars."""
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.split(" #", 1)[0].strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                if value.strip():
                    os.environ.setdefault(key.strip(), value.strip())


def _load(path: str | None):
    return load_csv(path) if path else generate_sample()


def _evaluate(args, settings: Settings, engine: SignalEngine) -> None:
    from apex.evaluate import Evaluator
    from apex.providers import CATALOGUE, MarketData, ProviderError

    evaluator = Evaluator(
        engine, settings.risk, settings.starting_balance, args.spread, folds=args.folds, random_runs=args.runs
    )
    if args.symbol or args.all:
        market = MarketData()
        symbols = list(CATALOGUE) if args.all else [args.symbol.upper()]
        jobs = []
        for sym in symbols:
            try:
                jobs.append((sym, market.fetch(sym)[0]))
            except (ProviderError, KeyError) as exc:
                print(f"{sym:<8} skipped: {exc}")
    else:
        jobs = [(args.csv or "SAMPLE", _load(args.csv))]

    reports = [evaluator.run(df, sym) for sym, df in jobs]
    if args.json:
        print(json.dumps(reports if len(reports) > 1 else reports[0], indent=2, default=str))
        return
    print(
        f"{'market':<9}{'verdict':<20}{'trades':>7}{'return%':>9}{'PF':>7}"
        f"{'windows+':>10}{'vs random':>11}{'hit rate':>10}"
    )
    for r in reports:
        o = r["overall"]
        wins = sum(1 for w in r["walk_forward"] if w["fixed"]["total_return_pct"] > 0)
        hit = r["hit_rates"][0]
        windows = f"{wins}/{len(r['walk_forward'])}"
        print(
            f"{r['symbol']:<9}{r['verdict']['label']:<20}{o['trades']:>7}{o['total_return_pct']:>9}"
            f"{o['profit_factor'] or '-':>7}{windows:>10}"
            f"{str(r['random_baseline']['beats_pct']) + '%':>11}{str(hit['hit_rate_pct']) + '%':>10}"
        )
    if len(reports) == 1:
        print("\n" + reports[0]["verdict"]["detail"])


def _setup_logging() -> None:
    """Warnings and errors to the log with a time on each line, and without the web server's line for
    every successful request (the page asks several times a second, which grew the log by ~25 MB a
    week). Failed requests (4xx/5xx) are still written."""
    import logging
    import re

    root = logging.getLogger()
    if not any(type(h) is logging.StreamHandler for h in root.handlers):
        h = logging.StreamHandler()
        h.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
        )
        root.addHandler(h)
    if root.level == logging.NOTSET or root.level > logging.WARNING:
        root.setLevel(logging.WARNING)
    ok = re.compile(r'" [23]\d\d ')

    class _Drop(logging.Filter):
        def filter(self, record):
            return not ok.search(record.getMessage())

    web = logging.getLogger("werkzeug")
    web.setLevel(logging.INFO)  # "Running on ..." and failed requests
    web.addFilter(_Drop())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="apex", description="APEX trading engine")
    sub = parser.add_subparsers(dest="cmd", required=True)

    serve = sub.add_parser("serve", help="run the web app and API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--debug", action="store_true")

    sig = sub.add_parser("signal", help="print the latest signal breakdown")
    sig.add_argument("--csv", help="OHLCV CSV (default: synthetic sample)")

    bt = sub.add_parser("backtest", help="backtest the strategy")
    bt.add_argument("--csv", help="OHLCV CSV (default: synthetic sample)")
    bt.add_argument("--symbol", default="SAMPLE")
    bt.add_argument("--balance", type=float, default=10_000)
    bt.add_argument("--spread", type=float, default=0.0)

    ev = sub.add_parser("evaluate", help="honest accuracy report on unseen data (walk-forward)")
    src = ev.add_mutually_exclusive_group()
    src.add_argument("--csv", help="OHLCV CSV (default: synthetic sample)")
    src.add_argument("--symbol", help="a market from the catalogue, e.g. XAUUSD (uses live data sources)")
    src.add_argument("--all", action="store_true", help="every market in the catalogue")
    ev.add_argument("--spread", type=float, default=0.0, help="cost per trade in price units")
    ev.add_argument("--folds", type=int, default=5)
    ev.add_argument("--runs", type=int, default=20, help="random-entry baseline runs")
    ev.add_argument("--json", action="store_true", help="print the full report as JSON")

    sample = sub.add_parser("sample-data", help="write a synthetic OHLCV CSV")
    sample.add_argument("--out", default="data/SAMPLE.csv")
    sample.add_argument("--bars", type=int, default=6000)
    sample.add_argument("--seed", type=int, default=42)

    args = parser.parse_args(argv)
    load_dotenv()
    settings = Settings.from_env()
    engine = SignalEngine(settings.timeframes, settings.timeframe_weights, settings.signal_threshold)

    if args.cmd == "serve":
        _setup_logging()
        from apex.api import create_app
        from apex.ml import FORECASTER

        # Trained models are kept on this PC (not in OneDrive) so a restart doesn't train them all again.
        cache = os.getenv("APEX_MODEL_CACHE") or str(
            Path(os.getenv("LOCALAPPDATA") or Path.home() / ".cache") / "apex" / "models"
        )
        FORECASTER.cache_dir = Path(cache)
        for old in FORECASTER.cache_dir.glob("*.pkl"):  # models for weeks long gone
            if time.time() - old.stat().st_mtime > 90 * 86400:
                old.unlink(missing_ok=True)

        create_app(settings, start_bot=True).run(
            host=args.host, port=args.port, debug=args.debug, use_reloader=False, threaded=True
        )
    elif args.cmd == "signal":
        print(json.dumps(engine.latest(_load(args.csv)), indent=2))
    elif args.cmd == "backtest":
        result = Backtester(engine, settings.risk, args.balance, args.spread).run(
            _load(args.csv), args.symbol
        )
        print(json.dumps(result.metrics(), indent=2))
    elif args.cmd == "evaluate":
        _evaluate(args, settings, engine)
    elif args.cmd == "sample-data":
        generate_sample(bars=args.bars, seed=args.seed).to_csv(args.out)
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
