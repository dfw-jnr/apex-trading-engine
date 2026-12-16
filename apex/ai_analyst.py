"""AI analyst on the Desk: Claude reads what the other analysts found and gives a second opinion.

It explains and challenges; it never places trades. It is switched on by putting an Anthropic API key
in .env (ANTHROPIC_API_KEY=...). Without a key, or if the call fails, the Desk works as before.
Answers are cached per market and bar, so reopening the Desk does not cost another call.
"""

from __future__ import annotations

import json
import os
import threading

MODEL = os.getenv("APEX_AI_MODEL", "claude-opus-5-5")

SYSTEM = """You are the AI analyst on a trading desk for a practice (paper) trading app. \
Other analysts are rule-based; you get their findings, the market mood, the learning model's \
reading, key levels and upcoming high-impact economic releases.

Write a short second opinion for the trader:
- First line: exactly one word, BULLISH, BEARISH or NEUTRAL.
- Then 2 to 4 plain sentences: what the evidence agrees on, what argues against it, and the \
single biggest risk (for example an upcoming release, a nearby level, or a sideways market).
Base every claim only on the data given. No price predictions, no certainty, no advice to \
risk real money."""

_cache: dict[tuple, dict] = {}
_lock = threading.Lock()


def enabled() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY"))


def opinion(symbol: str, bar_time: str, context: dict) -> dict | None:
    """An opinion dict for the Desk (same shape as the other analysts), or None when unavailable."""
    if not enabled():
        return None
    key = (symbol, bar_time)
    with _lock:
        if key in _cache:
            return _cache[key]
    try:
        import anthropic

        client = anthropic.Anthropic(timeout=60.0)
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=2000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low"},
            system=SYSTEM,
            messages=[{"role": "user", "content": f"Market: {symbol}\n\n{json.dumps(context, default=str)}"}],
        )
    except Exception as exc:  # noqa: BLE001 - the Desk must keep working without the AI analyst
        return {"analyst": "AI analyst", "stance": "neutral", "confidence": 0.0,
                "argument": f"Unavailable right now ({type(exc).__name__}).", "evidence": []}  # fmt: skip
    if response.stop_reason == "refusal":
        return None
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    if not text:
        return None
    first, _, rest = text.partition("\n")
    word = first.strip().strip("*").upper()
    stance = {"BULLISH": "bullish", "BEARISH": "bearish"}.get(word, "neutral")
    result = {
        "analyst": "AI analyst",
        "stance": stance,
        "confidence": 0.0,  # an opinion, not a measured score
        "argument": rest.strip() or text,
        "evidence": [f"Written by {response.model}. It explains and challenges, it never trades."],
    }
    with _lock:
        _cache[key] = result
        if len(_cache) > 500:
            _cache.pop(next(iter(_cache)))
    return result
