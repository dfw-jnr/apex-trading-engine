"""Command line entry point: `apex serve | signal | backtest | sample-data`."""

from __future__ import annotations

import argparse
import json
import os
import sys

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

    sample = sub.add_parser("sample-data", help="write a synthetic OHLCV CSV")
    sample.add_argument("--out", default="data/SAMPLE.csv")
    sample.add_argument("--bars", type=int, default=6000)
    sample.add_argument("--seed", type=int, default=42)

    args = parser.parse_args(argv)
    load_dotenv()
    settings = Settings.from_env()
    engine = SignalEngine(settings.timeframes, settings.timeframe_weights, settings.signal_threshold)

    if args.cmd == "serve":
        from apex.api import create_app

        create_app(settings).run(host=args.host, port=args.port, debug=args.debug)
    elif args.cmd == "signal":
        print(json.dumps(engine.latest(_load(args.csv)), indent=2))
    elif args.cmd == "backtest":
        result = Backtester(engine, settings.risk, args.balance, args.spread).run(
            _load(args.csv), args.symbol
        )
        print(json.dumps(result.metrics(), indent=2))
    elif args.cmd == "sample-data":
        generate_sample(bars=args.bars, seed=args.seed).to_csv(args.out)
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
