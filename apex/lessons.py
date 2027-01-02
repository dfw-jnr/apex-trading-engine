"""What the bot learns from its own wins and losses, and the practice account that trades by it.

Every closed bot trade goes in the diary (apex.diary) with what the market looked like when it opened. This
groups those trades by market, confidence, session, market mood and direction, and looks for groups that keep
losing or keep winning. A group becomes a lesson only when both agree:

- the bot's own trades: at least 20 in the group, with an average clearly away from zero;
- older prices, from before the bot's first trade: the same strategy over about 20 months, where the group must
  point the same way, and stand out from the other trades, in the older 70% and again in the newest 30%.

A losing group is then skipped, a winning one gets 1.5 times the size. Lessons are worked out again after every
trade and disappear when the trades stop supporting them.

Practice only. The bot itself, and so everything copied to a broker account, trades exactly as before: a lesson
is only written on the trade when it opens, and a second practice balance is counted from that. So the bot with
lessons and the bot without them are compared on the very same trades, skipped ones included.
"""

from __future__ import annotations

import json
import logging
import math
import threading
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from apex import regime, smart_money
from apex.data import resample
from apex.diary import Diary, bot_rows, broker_rows, practice_rows, telegram_rows
from apex.files import read_json, save_text
from apex.hours import is_synthetic
from apex.mytrades import SESSIONS
from apex.profiles import filter_signals, risk_for
from apex.signals import BUY, SELL, indicator_votes

log = logging.getLogger("apex.lessons")

MIN_TRADES = 20  # the bot's own trades a group needs
MIN_T = 1.0  # how far its average must be from zero, in standard errors
MIN_OLD = 100  # trades on older prices it must also be seen on
MORE = 1.5
START, RISK_PCT = 10_000.0, 1.0
OLD_DAYS = 7  # the older prices are gone through again after this long
FAMILIES = {"rules": "Indicator rules", "model": "Learning model", "smart": "Smart-money checklist"}
BANDS = ((0.5, "under 50%"), (0.6, "50% to 60%"), (float("inf"), "60% or more"))
MOODS = {
    regime.TRENDING: "a trending market",
    regime.RANGING: "a sideways market",
    regime.VOLATILE: "a very volatile market",
}


def family(strategy: str | None) -> str | None:
    return next((k for k, name in FAMILIES.items() if (strategy or "").startswith(name)), None)


def session(when) -> str:
    hour = pd.Timestamp(when).hour
    return next(name for until, name in SESSIONS if hour < until)


def groups(fam: str, symbol: str, side: str, score: float | None, when, mood: str | None) -> list[tuple]:
    """The groups a trade belongs to, known the moment it opens."""
    out = [(fam, "market", symbol), (fam, "session", session(when)), (fam, "side", side)]
    if score is not None and fam != "smart":  # the checklist's score is always 100%
        out.append((fam, "confidence", next(name for top, name in BANDS if abs(score) < top)))
    if mood in MOODS:
        out.append((fam, "mood", mood))
    return out


def groups_of(row: dict) -> list[tuple]:
    fam = family(row.get("strategy"))
    if fam is None:
        return []
    mood = (row.get("seen") or {}).get("mood")
    return groups(fam, row["symbol"], row["side"], row.get("score"), row["open"], mood)


def words(group: tuple) -> str:
    fam, kind, value = group
    say = {
        "market": f"on {value}",
        "session": f"opened in the {value} session",
        "side": f"that {'buy' if value == BUY else 'sell'}",
        "confidence": f"with confidence {value}",
        "mood": f"in {MOODS.get(value, value)}",
    }[kind]
    return f"{FAMILIES[fam]} trades {say}"


def look(sig_row: pd.Series, bars: pd.DataFrame, minutes_to_news: int | None = None) -> dict:
    """What the market looked like on the candle a trade is opened on (the last of these closed `bars`)."""

    def num(x) -> float | None:
        return round(float(x), 4) if x is not None and pd.notna(x) else None

    atr, close = num(sig_row.get("atr")), float(bars["close"].iloc[-1])
    votes = indicator_votes(bars.iloc[-1500:]).iloc[-1]
    mood = sig_row.get("regime")
    return {
        "mood": mood if isinstance(mood, str) else None,
        "scores": {str(k)[6:]: num(v) for k, v in sig_row.items() if str(k).startswith("score_")},
        "model": num(sig_row.get("ml_score")),
        "atr_pct": round(100 * atr / close, 4) if atr and close else None,
        "for": [k for k, v in votes.items() if v == 1],
        "against": [k for k, v in votes.items() if v == -1],
        "news_in_min": minutes_to_news,
    }


# ------------------------------------------------------------------ the same strategy on older prices


def replay(bars: pd.DataFrame, sigs: pd.DataFrame, risk, spread: float, jumps: bool = False) -> list[tuple]:
    """The bot's trades on past candles: [(signal candle, side, score, result in R)]. In at the next open, one
    trade at a time, out at the stop, the target, the trailing stop or the opposite signal, spread paid."""
    o, h, lo, c = (bars[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    sigs = sigs.reindex(bars.index)
    side = sigs["signal"].map({BUY: 1, SELL: -1}).fillna(0).to_numpy(int)
    score, atr = sigs["score"].to_numpy(float), sigs["atr"].to_numpy(float)
    out: list[tuple] = []
    t = None  # the running trade: [signal candle, direction, entry, risk, stop, target, best price]

    def done(price: float) -> None:
        i, d, entry, dist = t[:4]
        out.append((i, d, score[i], ((price - entry) * d) / dist))

    for i in range(1, len(c)):
        s = side[i - 1]
        if s and s != (side[i - 2] if i > 1 else 0) and (t is None or t[1] != s):
            if t is not None:
                done(o[i] + (spread if t[1] < 0 else 0))
                t = None
            dist = atr[i - 1] * risk.stop_atr_multiple
            if dist > 0:
                entry = o[i] + (spread if s > 0 else 0)
                t = [
                    i - 1,
                    s,
                    entry,
                    dist,
                    entry - s * dist,
                    entry + s * dist * risk.reward_risk_ratio,
                    entry,
                ]
        if t is None:
            continue
        d, stop, target = t[1], t[4], t[5]
        pay = spread if d < 0 else 0.0
        worst, best = (lo[i], h[i]) if d > 0 else (h[i] + pay, lo[i] + pay)
        if (worst - stop) * d <= 0:
            fill = o[i] + pay if (o[i] + pay - stop) * d < 0 else stop
            done(min(fill, lo[i]) if jumps and d > 0 else fill)
            t = None
        elif (best - target) * d >= 0:
            done(target)
            t = None
        else:
            t[6] = max(t[6], h[i]) if d > 0 else min(t[6], lo[i])
            if (t[6] - t[2]) * d >= 1.5 * t[3] and atr[i] > 0:  # profit protection, as AutoBot._protect
                new = t[6] - d * 1.5 * atr[i]
                if (new - stop) * d > 0 and (c[i] - new) * d > 0:
                    t[4] = new
    return out


def old_trades(
    df: pd.DataFrame, symbol: str, engine, risk, spread: float, before: pd.Timestamp
) -> list[list]:
    """[family, side, score, candle time, mood, R] for the strategies that can be replayed on old prices. The
    learning model can't be: it would have to be trained again for each of those weeks."""
    df = df[df.index < before]
    if len(df) < 2000:
        return []
    evaluated = engine.evaluate(df)
    bars = resample(df, engine.timeframes[0])
    moods = regime.classify(bars)
    smart = smart_money.smart_signals(evaluated, smart_money.checklist(bars))
    out = []
    for fam, sigs in (("rules", evaluated), ("smart", smart)):
        sigs = filter_signals(sigs, symbol, engine.timeframes)
        for i, d, score, r in replay(bars, sigs, risk_for(risk, symbol), spread, is_synthetic(symbol)):
            out.append([fam, BUY if d > 0 else SELL, round(float(score), 3), bars.index[i].isoformat(),
                        str(moods.iloc[i]), round(float(r), 3)])  # fmt: skip
    return out


class Older:
    """The older prices' trades as arrays, so each group is a quick look-up."""

    def __init__(self, by_market: dict[str, list[list]]):
        rows = []
        for symbol, trades in by_market.items():
            # The two parts are split by time within each market and family, so every market is in both.
            for fam in FAMILIES:
                mine = [t for t in trades if t[0] == fam]
                cut = int(len(mine) * 0.7)
                rows += [(t, symbol, i >= cut) for i, t in enumerate(mine)]
        self.r = np.array([t[5] for t, _, _ in rows], float)
        self.new = np.array([new for _, _, new in rows], bool)
        self.fam = np.array([t[0] for t, _, _ in rows])
        self.index: dict[tuple, list[int]] = {}
        for n, (t, symbol, _) in enumerate(rows):
            for g in groups(t[0], symbol, t[1], t[2], t[3], t[4]):
                self.index.setdefault(g, []).append(n)

    def check(self, group: tuple) -> dict | None:
        """The group's average R on the older and the newer part, and everyone else's."""
        mine = self.index.get(group)
        if not mine:
            return None
        inside = np.zeros(len(self.r), bool)
        inside[mine] = True
        rest = ~inside & (self.fam == group[0])

        def avg(mask) -> float | None:
            return round(float(self.r[mask].mean()), 3) if mask.any() else None

        return {"trades": len(mine), "older": avg(inside & ~self.new), "newer": avg(inside & self.new),
                "rest_older": avg(rest & ~self.new), "rest_newer": avg(rest & self.new)}  # fmt: skip

    def agrees(self, old: dict | None, way: int) -> bool:
        if not old or old["trades"] < MIN_OLD:
            return False
        parts = ((old["older"], old["rest_older"]), (old["newer"], old["rest_newer"]))
        return all(a is not None and a * way > 0 and (b is None or (a - b) * way > 0) for a, b in parts)


def work_out(rows: list[dict], older: Older) -> list[dict]:
    """Every group with enough of the bot's own trades, the ones that became lessons first."""
    own: dict[tuple, list[float]] = {}
    for row in rows:
        if row["source"] == "bot" and row.get("r") is not None:
            for g in groups_of(row):
                own.setdefault(g, []).append(float(row["r"]))
    out = []
    for g, r in own.items():
        n = len(r)
        if n < MIN_TRADES:
            continue
        mean, sd = float(np.mean(r)), float(np.std(r, ddof=1))
        t = mean / (sd / math.sqrt(n)) if sd > 0 else math.copysign(99.0, mean) if mean else 0.0
        way = 0 if abs(t) < MIN_T else 1 if mean > 0 else -1
        old = older.check(g)
        action = None
        if way and older.agrees(old, way):
            action = "more" if way > 0 else "skip"
        out.append({
            "group": list(g), "text": words(g), "trades": n, "wins": sum(x > 0 for x in r), "total_r": round(sum(r), 1),
            "way": way, "old": old, "action": action,
        })  # fmt: skip
    return sorted(out, key=lambda x: (x["action"] is None, x["way"] == 0, -abs(x["total_r"])))


def decide(lessons: list[dict], trade: dict, seen: dict | None, now) -> dict:
    """What the lessons say about a trade about to open: {"size": 0, 1 or 1.5, "why": [...]}."""
    mine = set(groups_of({**trade, "open": now, "seen": seen}))
    hit = [x for x in lessons if x["action"] and tuple(x["group"]) in mine]
    skip = [x["text"] for x in hit if x["action"] == "skip"]
    if skip:
        return {"size": 0, "why": skip}
    more = [x["text"] for x in hit]
    return {"size": MORE if more else 1, "why": more}


def compare(rows: list[dict]) -> dict:
    """The same trades on two practice balances: as the bot took them, and with the lessons."""
    mine = sorted((r for r in rows if r["source"] == "bot" and r.get("lesson") and r.get("r") is not None),
                  key=lambda r: r["close"])  # fmt: skip

    def account(size) -> dict:
        balance, total, n, wins = START, 0.0, 0, 0
        for r in mine:
            x = size(r)
            if not x:
                continue
            balance += balance * RISK_PCT / 100 * x * r["r"]
            total += x * r["r"]
            n += 1
            wins += r["r"] > 0
        return {"trades": n, "wins": wins, "total_r": round(total, 1), "balance": round(balance, 2)}

    return {
        "plain": account(lambda r: 1),
        "learned": account(lambda r: float(r["lesson"].get("size", 1))),
        "skipped": sum(r["lesson"].get("size") == 0 for r in mine),
    }


class Learner:
    """Fills the diary and keeps the lessons up to date, in the background."""

    def __init__(self, folder: Path, engine, risk, bot=None, practice=None, telegram=None, brokers=None, history=None,
                 spread=None, trials: tuple[str, ...] = (), magic: int = 0, interval: float = 120.0):  # fmt: skip
        self.diary = Diary(Path(folder) / "trade_diary.jsonl")
        self.old_path = Path(folder) / "old_price_trades.json"
        self.engine = engine
        self.risk = replace(risk)
        self.bot = bot  # the owner's AutoBot
        self.practice = practice  # () -> the owner's practice accounts
        self.telegram = telegram  # () -> the Telegram signals' state
        self.brokers = brokers  # () -> LiveAccount.history's answer
        self.history = history  # symbol -> a long stretch of past candles
        self.spread = spread  # (symbol, price) -> the usual spread
        self.trials = trials
        self.magic = magic
        self.interval = interval
        self.active = None  # () -> bool: False while another laptop is the active one (apex.active)
        self.lessons: list[dict] = []
        self._old: dict | None = None
        self._tried: dict[str, float] = {}
        self._summary: dict = {"ready": False}
        self._stop = threading.Event()

    # -------------------------------------------------------------- asked by the bot, when a trade opens

    def stamp(self, t: dict, sig_row: pd.Series, bars: pd.DataFrame, now, minutes_to_news=None) -> None:
        """Write on the trade what the market looks like and what the lessons say. Changes nothing else."""
        t["seen"] = look(sig_row, bars, minutes_to_news)
        t["lesson"] = decide(self.lessons, t, t["seen"], now)

    def summary(self) -> dict:
        return self._summary

    # -------------------------------------------------------------- the background round

    def collect(self) -> int:
        """Add the newly closed trades to the diary. One source that can't be read doesn't stop the others."""
        rows: list[dict] = []
        running: set[str] = set()

        def from_bot():
            nonlocal running
            with self.bot.lock:
                running = {t["id"] for t in self.bot.state["open"]}
                return bot_rows(self.bot.state, self.trials)

        for what, get in (
            ("bot", from_bot if self.bot else None),
            ("practice", self.practice and (lambda: [r for d in self.practice() for r in practice_rows(d, running)])),
            ("telegram", self.telegram and (lambda: telegram_rows(self.telegram()))),
            ("broker", self.brokers and (lambda: broker_rows(self.brokers(), self.magic))),
        ):  # fmt: skip
            if not get:
                continue
            try:
                rows += get()
            except Exception:  # noqa: BLE001
                log.warning("couldn't read the %s trades for the diary", what, exc_info=True)
                if what == "bot":
                    break  # without it, a trade still running could be taken for a closed one
        return self.diary.add(rows)

    def _first(self) -> pd.Timestamp | None:
        opened = [r["open"] for r in self.diary.rows if r["source"] == "bot"]
        return pd.Timestamp(min(opened)) if opened else None

    def _older_prices(self) -> bool:
        """Go through one market's older prices, if one is due. One a round: this is work beside a live bot."""
        if self._old is None:
            self._old = read_json(self.old_path, {})
        first = self._first()
        if first is None or not self.history:
            return False
        now = time.time()
        for symbol in sorted({r["symbol"] for r in self.diary.rows if r["source"] == "bot"}):
            have = self._old.get(symbol)
            if (have and now - have["at"] < OLD_DAYS * 86400) or now - self._tried.get(symbol, 0) < 6 * 3600:
                continue
            self._tried[symbol] = now
            try:
                df = self.history(symbol)
                spread = self.spread(symbol, float(df["close"].iloc[-1])) if self.spread else 0.0
                trades = old_trades(df, symbol, self.engine, self.risk, spread, first)
            except Exception:  # noqa: BLE001 - tried again in a few hours
                log.warning("couldn't go through %s's older prices", symbol, exc_info=True)
                return False
            self._old = {**self._old, symbol: {"at": now, "since": str(df.index[0])[:10], "trades": trades}}
            save_text(self.old_path, json.dumps(self._old, separators=(",", ":")))
            return True
        return False

    def step(self) -> None:
        if self.active and not self.active():
            return
        new = self.collect()
        checked = self._older_prices()
        if not new and not checked and self._summary.get("ready"):
            return
        self.lessons = work_out(self.diary.rows, Older({s: v["trades"] for s, v in self._old.items()}))
        self._summary = self._tell()

    def _tell(self) -> dict:
        rows = self.diary.rows
        count = {
            s: sum(r["source"] == s for r in rows) for s in ("bot", "trial", "telegram", "broker", "you")
        }
        return {
            "ready": True,
            "recorded": {"total": len(rows), **count},
            "lessons": [x for x in self.lessons if x["action"]],
            "watching": [x for x in self.lessons if not x["action"] and x["way"]][:5],
            "markets_checked": len(self._old or {}),
            **compare(rows),
        }

    def start(self) -> None:
        def run():
            self._stop.wait(60)  # after the start-up rush
            while not self._stop.is_set():
                try:
                    self.step()
                except Exception:  # noqa: BLE001 - tried again next round
                    log.warning("learning round failed", exc_info=True)
                self._stop.wait(self.interval)

        threading.Thread(target=run, name="apex-lessons", daemon=True).start()
