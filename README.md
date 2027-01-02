<img src="apex/web/icon-192.png" width="72" alt="APEX logo">

# APEX: multi-timeframe trading engine and signal terminal

[![CI](https://github.com/dfw-jnr/apex-trading-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/dfw-jnr/apex-trading-engine/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
![License](https://img.shields.io/badge/license-MIT-green)

APEX reads **30 technical indicators across three timeframes**, blends them into one score and turns that score into BUY, SELL or HOLD signals. It sizes every trade with **fractional Kelly**, protects the account with **loss limits**, and runs the same logic in a **backtester**, a **Flask API**, a **browser trading terminal** and a **MetaTrader 5** adapter.

![The Desk proposing a trade](docs/desk.png)

## Features

| | |
|---|---|
| **Signal engine** | 30 indicators written from scratch in pandas/numpy (MACD, RSI, ADX, Ichimoku, Supertrend, Parabolic SAR, Bollinger, Keltner, Donchian, OBV, MFI, VWAP and more). Each one votes +1, 0 or -1, and the votes are blended over 15m, 1h and 4h. |
| **No look-ahead** | Higher-timeframe bars only count once they have closed, trades fill at the *next* bar's open, and a test proves that adding future data never changes past signals. |
| **Risk management** | Half-Kelly sizing estimated from the last 50 trades, capped at 2% risk per trade. ATR-based stops with a 2R target. A daily loss limit, a max drawdown halt and a cool-down after a losing streak. |
| **The Desk** | Six analysts (Trend, Momentum, Volatility, Volume, Multi-timeframe, Risk Manager) each argue the current bar in plain English. The Risk Manager can veto. The Desk then draws a trade plan (entry, SL, TP, support and resistance) on the chart for you to accept or reject. |
| **Replay** | Pick any past day and trade it bar by bar. The future stays hidden and you get a score at the end. |
| **Auto-trader** | When it's switched on, APEX trades its own signals live in the practice account. It stays out of Replay, where only you trade. |
| **Backtester** | An event-driven backtester with spread and commission. It reports return, win rate, profit factor, max drawdown, Sharpe ratio and the equity curve. |
| **Brokers** | A `PaperBroker` for simulation (pessimistic fills: when stop and target fall inside the same bar, the stop wins, and a gap through the stop fills at the open). An `MT5Broker` for MetaTrader 5, tested against a fake terminal. |
| **31 live markets** | Forex majors and crosses, gold, silver, platinum, oil, gas, copper, US30/NAS100/SPX500/GER40, and 8 cryptocurrencies. Plus demo markets and any OHLCV CSV you drop into `data/`. |

| Replay | Backtest |
|---|---|
| ![Replay](docs/replay-autotrader.png) | ![Backtest](docs/backtest.png) |

## Markets and data sources

| Category | Symbols |
|---|---|
| Forex | EURUSD, GBPUSD, USDJPY, USDCHF, AUDUSD, USDCAD, NZDUSD, EURGBP, EURJPY, GBPJPY, AUDJPY, EURCHF |
| Commodities | XAUUSD (gold), XAGUSD (silver), XPTUSD (platinum), USOIL, UKOIL, NATGAS, COPPER |
| Indices | US30, NAS100, SPX500, GER40 |
| Crypto | BTCUSD, ETHUSD, SOLUSD, XRPUSD, BNBUSD, DOGEUSD, ADAUSD, LTCUSD |

For each symbol APEX picks the best source available and falls back to the next one if it fails:

| Source | Used for | Key needed | Notes |
|---|---|---|---|
| **MetaTrader 5** (`APEX_DATA_SOURCE=mt5`) | Everything your broker offers | No (needs the MT5 terminal on Windows) | Your broker's exact prices |
| **Twelve Data** (`TWELVEDATA_API_KEY`) | Spot gold and silver, forex | Free key at twelvedata.com | Real-time spot prices |
| **Binance** | Crypto | No | Real time, with WebSocket ticks in the browser |
| **Yahoo Finance** | Forex, commodity futures, index futures | No | About 15 minutes delayed. Without a key, gold and oil come from **futures** (GC=F, CL=F), which sit slightly above spot |

The badge in the top bar shows which source and ticker is in use, and whether the data is live or delayed. Non-crypto charts refresh every 30 seconds.

## Accuracy report: does it actually work?

No strategy predicts the market every time. The **Accuracy** panel (and `apex evaluate`) measures how APEX does on data it has not seen, after costs, so you know where it has an edge and where it doesn't:

- **Walk-forward windows.** History is cut into 5 consecutive windows, each traded on its own. "Tuned" picks the signal threshold on the previous window only, then trades the next, which is how it would work live.
- **Direction hit rate.** After each new BUY or SELL, was price higher or lower 4 and 16 bars later? Compared with how often price moves that way anyway, with a 95% confidence interval.
- **Random baseline.** The same number of trades and directions, entered at random times. Beating most random runs is the difference between skill and luck.
- Every trade risks the same amount (Kelly and loss limits off), so every signal is judged.

The verdict is *Possible edge*, *Mixed results*, *No reliable edge* or *Not enough trades*. A test proves a pure random walk never gets *Possible edge*.

```bash
apex evaluate --symbol XAUUSD --spread 0.3   # one market, with a 0.3 spread
apex evaluate --all                          # every market in the catalogue
apex evaluate --csv data/EURUSD.csv --json   # full report as JSON
```

## Architecture

```
apex/
├── indicators.py   30 indicators, pure functions over OHLCV DataFrames
├── signals.py      votes -> per-timeframe score -> blended BUY/SELL/HOLD (look-ahead safe)
├── risk.py         Kelly position sizer + LossProtection guard
├── desk.py         rule-based analyst panel, trade plan, key levels
├── providers.py    market catalogue + MT5 / Twelve Data / Binance / Yahoo feeds with fallback and caching
├── backtest.py     event loop reusing SignalEngine, PositionSizer, LossProtection, PaperBroker
├── broker/         Broker interface, PaperBroker, MT5Broker
├── api.py          Flask app factory, JSON API + web app
├── cli.py          apex serve | signal | backtest | sample-data
└── web/            vanilla JS terminal on TradingView Lightweight Charts (no build step)
```

The backtester, the API and the auto-trader share the same `SignalEngine` and risk classes, so a backtest exercises the code that would actually trade.

## Quick start

**Easiest:** double-click `start.bat` on Windows (or run `./start.sh` on Mac/Linux). The first run sets everything up, then the app opens at http://127.0.0.1:8000. You need [Python 3.11+](https://www.python.org/downloads/).

Manually:

```bash
git clone https://github.com/dfw-jnr/apex-trading-engine.git
cd apex-trading-engine
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
apex serve            # open http://127.0.0.1:8000
```

Or with Docker:

```bash
docker compose up --build   # http://localhost:8000
```

From the command line:

```bash
apex signal                         # latest signal with all 30 votes, as JSON
apex backtest --csv data/EURUSD.csv --spread 0.0001
apex sample-data --out data/SAMPLE.csv
```

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness and version |
| GET | `/api/config` | Timeframes, threshold, risk limits, indicator list |
| GET | `/api/symbols` | Demo markets and CSVs found in `data/` |
| GET | `/api/candles?symbol=&timeframe=&limit=` | OHLCV candles |
| POST | `/api/analyze` | Per-bar scores and signals, plus a breakdown of the latest bar. Send `symbol`, or your own `candles` |
| POST | `/api/desk` | The analyst debate, the verdict, a trade plan and key levels |
| POST | `/api/backtest` | Metrics, equity curve and trades |
| POST | `/api/risk/size` | Position size for an entry and stop |
| GET | `/api/account` | Paper or MT5 balance, positions, loss protection status |
| POST | `/api/orders` | Place an order (blocked while loss protection is active) |
| POST | `/api/positions/<id>/close` | Close a position |

Example:

```bash
curl -s -X POST localhost:8000/api/desk -H 'Content-Type: application/json' \
  -d '{"symbol": "DEMO:EURUSD"}' | jq '.verdict, .plan'
```

## Configuration

Settings are read from environment variables (see `.env.example`):

| Variable | Default | |
|---|---|---|
| `APEX_BROKER` | `paper` | `paper` or `mt5` |
| `APEX_DATA_SOURCE` | `auto` | `mt5` makes MetaTrader 5 the first data source |
| `TWELVEDATA_API_KEY` | | Optional. Enables real-time spot gold, silver and forex |
| `APEX_TIMEFRAMES` | `15min,1h,4h` | First entry is the base timeframe |
| `APEX_TIMEFRAME_WEIGHTS` | `0.5,0.3,0.2` | One per timeframe |
| `APEX_SIGNAL_THRESHOLD` | `0.25` | Minimum blended score for a trade |
| `APEX_DATA_DIR` | `data` | Folder of `SYMBOL.csv` files (`time,open,high,low,close,volume`) |
| `MT5_LOGIN` / `MT5_PASSWORD` / `MT5_SERVER` | | Only for `APEX_BROKER=mt5` |

### MetaTrader 5

The official `MetaTrader5` package only runs on Windows next to an installed MT5 terminal:

```bash
pip install -e ".[mt5]"
set APEX_BROKER=mt5
apex serve
```

Always start with a demo account.

## Testing

```bash
pytest --cov=apex     # 69 tests, ~93% coverage
ruff check . && ruff format --check .
```

CI runs lint and tests on Python 3.11 to 3.13, then builds the Docker image and smoke-tests it.

Highlights of the test suite:
- **Look-ahead tests.** Signals and Ichimoku spans don't change when later bars are added.
- **Broker edge cases.** Stop and target in the same bar, gaps through the stop, spread and commission.
- **Risk.** The Kelly formula, the risk cap, sizing to zero when there's no edge, daily loss, drawdown halt and streak cool-down.
- **API.** NaN never leaks into JSON responses (a past source of HTTP 500 errors), and bad input returns a clean 400.

## Disclaimer

This is an educational and portfolio project, not financial advice. The demo markets are **synthetic random walks**, so backtest numbers on them say nothing about real markets. Never trade money you can't afford to lose.

## Credits

Charts by [TradingView Lightweight Charts™](https://www.tradingview.com/lightweight-charts/) (Apache 2.0, see `apex/web/vendor/LIGHTWEIGHT-CHARTS-LICENSE`).

The killzones indicator in `apex/web/kzp.js` is a translation of [ICT Killzones & Pivots [TFO]](https://www.tradingview.com/) © tradeforopp and stays under the [Mozilla Public License 2.0](https://mozilla.org/MPL/2.0/). Everything else here is MIT.

## Learning model, market mood, news guard and the always-on bot

- **Market mood** (`apex/regime.py`): labels every candle trending, sideways or very volatile (ADX, efficiency ratio, ATR rank). The optional mood filter sits out everything but trends.
- **Learning model** (`apex/ml.py`): a gradient-boosted tree model (scikit-learn) that learns which indicator votes, timeframe scores and mood readings came before a move of more than half an ATR over the next 4 hours. It is retrained every Monday and every day for the current week, only on candles whose outcome was already known, so every score it shows is out of sample.
- **Smart-money checklist** (`apex/smart_money.py`): four price-action checks on the 15-minute candles, 25% each: break of structure (BOS), liquidity sweep, fair value gap (FVG) and OTE retracement (61.8% to 79% of the leg). 4/4 is a BUY or SELL. It is shown on the Signals panel and tested next to the other approaches, but only trades with `APEX_SMART_MONEY_TRADES=1`: on 2.5 years of candles (gold token, BTC, ETH; June 2024 to November 2026, after spread) it lost money on the last 30% of all three.
- **Strategy chooser** (`apex/strategy.py`): backtests the plain rules, rules + mood filter, the model, model + mood filter and the smart-money checklist on the same unseen candles, with the same stops and fixed risk. The plain rules stay in charge unless another approach clearly does better (profit factor at least 10% higher, a better return and at least 20 trades). Rechecked every 6 hours, per market. The Accuracy panel shows the comparison.
- **Live brake** (`apex/brake.py`): when the last 15 trades of a strategy on a market lose 8R or more, real accounts skip that pair for 30 days while the practice bot carries on. In tests it made drops about a third smaller; it did not add profit on the newest prices.
- **Trade diary and lessons** (`apex/diary.py`, `apex/lessons.py`): every closed trade (bot, trials, Telegram signals, linked broker accounts, your own practice trades) is kept for good in `data/trade_diary.jsonl`; bot trades also carry what the market looked like when they opened. Groups of trades (market, confidence, session, mood, direction) that keep losing or winning become a lesson only if the same strategy shows it on older prices too, in both the older 70% and the newest 30%. Lessons drive a second practice balance that is compared with the bot on the same trades. They never change the bot's own trades or what is copied.
- **News guard** (`apex/news.py`): reads the free weekly economic calendar and blocks new bot trades from 30 minutes before to 30 minutes after high-impact releases for the currencies a market depends on.
- **AI analyst** (`apex/ai_analyst.py`): with `ANTHROPIC_API_KEY` in `.env`, Claude reads the Desk's findings and adds a short second opinion. It explains and challenges; it never trades.
- **Always-on bot** (`apex/autobot.py`): runs inside `apex serve`, trades several markets on paper only, acts on closed candles, watches every stop and target each minute, respects the news guard and loss limits, and keeps its account in `data/bot_account.json`. Set `APEX_NTFY_TOPIC` and subscribe to that topic in the free ntfy app to get a phone notification for every trade.

Install the extras with `pip install -e ".[ml,ai]"` (start.bat does it for you).

## How the page stays fast and steady

- **Small downloads**: a market opens with its candles packed as whole-number steps (`pack_candles` in `apex/api.py`), about half the size over a phone link, and its signal is asked for at the same time.
- **Lost connection** (`apex/web/link.js`): says so with the time the prices are from, keeps asking, and refreshes everything once APEX answers. If the PC is off when APEX is opened, `apex/web/sw.js` shows a waiting page that opens APEX by itself.
- **Motion** (`apex/web/motion.js`, `motion.css`): only transform, opacity and colour move, and nothing moves for people who ask their device for less motion.
- **Search** (`apex/web/palette.js`): Ctrl+K finds any market, page, candle size or look.

## Page check (before putting page changes live)

Start a test copy with no broker on another port, then run:

```
node tools/pagecheck.mjs http://127.0.0.1:8011/
```

It opens every look (Light, Dark, Minimal), every chart layout and every candle size at PC and phone size, switches
markets, indicators and colours, takes a camera picture and reloads. It fails on any page error, a chart with no
size or no candles, or a camera picture that doesn't come out. It refuses to run against the live APEX on port 8000.
