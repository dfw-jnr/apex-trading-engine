"""The Desk: a panel of rule-based analysts who argue a setup before a trade.

Each analyst looks at one family of indicators, takes a stance and explains it in
plain words using the engine's numbers. A Risk Manager can veto. The chair then
gives the verdict. Everything is deterministic, so it is testable and explainable;
an LLM could later be plugged in to rephrase or challenge the arguments.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import pandas as pd

from apex import indicators as ind
from apex.config import RiskSettings
from apex.data import resample
from apex.risk import LossProtection, PositionSizer
from apex.signals import BUY, LABELS, SELL, SignalEngine, indicator_votes

GROUPS: dict[str, list[str]] = {
    "Trend": [
        "sma_20_50_cross",
        "ema_9_21_cross",
        "price_vs_ema_200",
        "price_vs_wma_20",
        "hma_21_slope",
        "dema_21_slope",
        "tema_21_slope",
        "adx_di_14",
        "aroon_25",
        "ichimoku_cloud",
        "ichimoku_tk_cross",
        "parabolic_sar",
        "supertrend_10_3",
    ],
    "Momentum": [
        "macd_signal_cross",
        "macd_zero_line",
        "rsi_14",
        "stochastic_14_3",
        "stoch_rsi_14",
        "cci_20",
        "williams_r_14",
        "roc_12",
        "momentum_10",
        "awesome_oscillator",
    ],
    "Volatility": ["bollinger_20_2", "keltner_20_2", "donchian_20_breakout"],
    "Volume": ["obv_vs_ema_20", "mfi_14", "cmf_20", "price_vs_vwap"],
}


@dataclass
class Opinion:
    analyst: str
    stance: str  # bullish | bearish | neutral | veto | approve
    confidence: float  # 0..1
    argument: str
    evidence: list[str]


def _stance(score: float, dead_zone: float = 0.15) -> str:
    if score > dead_zone:
        return "bullish"
    if score < -dead_zone:
        return "bearish"
    return "neutral"


def _pretty(name: str) -> str:
    return LABELS.get(name, name)


def _group_opinion(name: str, votes: pd.Series) -> Opinion:
    subset = votes[GROUPS[name]]
    score = float(subset.mean())
    stance = _stance(score)
    bulls = [_pretty(k) for k, v in subset.items() if v > 0]
    bears = [_pretty(k) for k, v in subset.items() if v < 0]
    flat = len(subset) - len(bulls) - len(bears)
    lead, other = (bulls, bears) if stance == "bullish" else (bears, bulls)
    if stance == "neutral":
        argument = (
            f"{len(bulls)} of my {len(subset)} indicators lean up and {len(bears)} lean down. "
            "No edge here, I'd wait."
        )
    else:
        argument = (
            f"{len(lead)} of {len(subset)} {name.lower()} indicators are {stance}"
            + (f", led by {', '.join(lead[:3])}" if lead else "")
            + "."
            + (f" Against: {', '.join(other[:2])}." if other else " Nothing disagrees.")
        )
    evidence = [f"{_pretty(k)}: {'+1' if v > 0 else '-1' if v < 0 else '0'}" for k, v in subset.items()]
    if flat == len(subset):
        argument = "All my indicators are flat or still warming up. I have no view."
    return Opinion(name, stance, round(abs(score), 3), argument, evidence)


def _mtf_opinion(row: pd.Series, timeframes: tuple[str, ...]) -> Opinion:
    scores = {tf: row.get(f"score_{tf}") for tf in timeframes}
    clean = {tf: (0.0 if pd.isna(s) else float(s)) for tf, s in scores.items()}
    stances = {tf: _stance(s) for tf, s in clean.items()}
    agree = len(set(stances.values())) == 1 and stances[timeframes[0]] != "neutral"
    top = timeframes[-1]
    stance = _stance(float(row["score"]))
    if agree:
        argument = f"Every timeframe agrees: {stance}. That's the cleanest kind of setup."
    elif stances[top] != "neutral" and stances[top] != stances[timeframes[0]]:
        argument = (
            f"The {timeframes[0]} chart says {stances[timeframes[0]]} but the {top} trend is "
            f"{stances[top]}. Trading against the bigger trend is how accounts bleed."
        )
        stance = "neutral"
    else:
        argument = "Timeframes are mixed. " + ", ".join(f"{tf} {stances[tf]}" for tf in timeframes) + "."
    return Opinion(
        "Multi-timeframe",
        stance,
        round(abs(float(row["score"])), 3),
        argument,
        [f"{tf}: {clean[tf]:+.2f}" for tf in timeframes],
    )


def _risk_opinion(
    df_base: pd.DataFrame, row: pd.Series, equity: float, risk: RiskSettings, guard: LossProtection | None
) -> Opinion:
    price = float(df_base["close"].iloc[-1])
    atr_now = float(row["atr"]) if not pd.isna(row["atr"]) else None
    if atr_now is None:
        return Opinion("Risk Manager", "veto", 1.0, "Not enough history to measure volatility. No trade.", [])

    atr_series = ind.atr(df_base).dropna()
    pct_rank = float((atr_series <= atr_now).mean()) if len(atr_series) else 0.5
    stop_dist = atr_now * risk.stop_atr_multiple
    sizer = PositionSizer(risk)
    frac = sizer.risk_fraction([])
    volume = sizer.volume(equity, price, price - stop_dist)
    evidence = [
        f"ATR: {atr_now:.5g} (higher than {pct_rank:.0%} of recent bars)",
        f"Stop distance: {stop_dist:.5g} ({risk.stop_atr_multiple}x ATR)",
        f"Target: {risk.reward_risk_ratio}R",
        f"Risk per trade: {frac:.2%} of equity (half Kelly, capped)",
        f"Size at {equity:,.0f} equity: {volume:,.2f} units",
    ]
    if guard is not None:
        ok, why = guard.can_trade(equity)
        if not ok:
            return Opinion("Risk Manager", "veto", 1.0, f"Trading is blocked: {why}.", evidence)
    if pct_rank > 0.95:
        return Opinion(
            "Risk Manager",
            "veto",
            round(pct_rank, 3),
            "Volatility is in the top 5% of recent bars. Stops get skipped in markets like this. I veto.",
            evidence,
        )
    return Opinion(
        "Risk Manager",
        "approve",
        round(1 - pct_rank, 3),
        f"Volatility is normal. Risk {frac:.1%} with a {risk.stop_atr_multiple}x ATR stop "
        f"and a {risk.reward_risk_ratio}R target.",
        evidence,
    )


def key_levels(df: pd.DataFrame, lookback: int = 300, window: int = 5, count: int = 2) -> dict:
    """Nearest swing highs above and swing lows below the last close (pivot points)."""
    recent = df.iloc[-lookback:]
    span = 2 * window + 1
    highs = recent["high"][recent["high"] == recent["high"].rolling(span, center=True).max()]
    lows = recent["low"][recent["low"] == recent["low"].rolling(span, center=True).min()]
    price = float(recent["close"].iloc[-1])
    atr_now = ind.atr(recent).iloc[-1]
    tol = 0.5 * float(atr_now) if not pd.isna(atr_now) else 0.0

    def distinct(values: list[float]) -> list[float]:
        """Keep the nearest levels, skipping any within half an ATR of one already kept."""
        kept: list[float] = []
        for v in values:
            if all(abs(v - k) > tol for k in kept):
                kept.append(v)
            if len(kept) == count:
                break
        return kept

    above = distinct(sorted(float(v) for v in highs if v > price))
    below = distinct(sorted((float(v) for v in lows if v < price), reverse=True))
    return {"resistance": above, "support": below}


def trade_plan(side: str, price: float, atr_now: float, equity: float, risk: RiskSettings) -> dict:
    direction = 1 if side == BUY else -1
    stop_dist = atr_now * risk.stop_atr_multiple
    stop = price - direction * stop_dist
    target = price + direction * stop_dist * risk.reward_risk_ratio
    sizer = PositionSizer(risk)
    volume = sizer.volume(equity, price, stop)
    return {
        "side": side,
        "entry": price,
        "stop_loss": stop,
        "take_profit": target,
        "volume": volume,
        "risk_cash": round(volume * stop_dist, 2),
        "reward_risk": risk.reward_risk_ratio,
    }


def convene(
    df: pd.DataFrame,
    engine: SignalEngine | None = None,
    risk: RiskSettings | None = None,
    equity: float = 10_000.0,
    guard: LossProtection | None = None,
) -> dict:
    """Run the whole desk on the latest bar and return a JSON-friendly transcript."""
    engine = engine or SignalEngine()
    risk = risk or RiskSettings()
    base = resample(df, engine.timeframes[0])
    evaluated = engine.evaluate(df)
    row = evaluated.iloc[-1]
    votes = indicator_votes(base).iloc[-1]

    opinions = [_group_opinion(name, votes) for name in GROUPS]
    opinions.append(_mtf_opinion(row, engine.timeframes))
    risk_view = _risk_opinion(base, row, equity, risk, guard)
    opinions.append(risk_view)

    signal = row["signal"]
    bulls = sum(o.stance == "bullish" for o in opinions)
    bears = sum(o.stance == "bearish" for o in opinions)
    if risk_view.stance == "veto":
        verdict, summary = "STAND ASIDE", f"Risk Manager vetoed. {risk_view.argument}"
    elif signal == BUY:
        verdict, summary = (
            "BUY",
            f"{bulls} analysts bullish vs {bears} bearish, and the blended score clears the bar.",
        )
    elif signal == SELL:
        verdict, summary = (
            "SELL",
            f"{bears} analysts bearish vs {bulls} bullish, and the blended score clears the bar.",
        )
    else:
        verdict, summary = "WAIT", f"{bulls} bullish, {bears} bearish. Not enough agreement to act."

    price = float(base["close"].iloc[-1])
    plan = None
    if verdict in (BUY, SELL) and not pd.isna(row["atr"]):
        plan = trade_plan(verdict, price, float(row["atr"]), equity, risk)

    return {
        "time": evaluated.index[-1].isoformat(),
        "plan": plan,
        "levels": key_levels(base),
        "price": price,
        "score": round(float(row["score"]), 4),
        "verdict": verdict,
        "summary": summary,
        "opinions": [asdict(o) for o in opinions],
    }
