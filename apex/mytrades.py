"""Your own trading, looked at: results, guardrails, journal notes, a weekly report and challenge mode.

Everything here reads. Nothing in this file opens, changes or closes a trade at the broker:
- results come from MetaTrader's own history of the account (the deals), split into the trades you
  placed yourself and the ones APEX copied;
- guardrails only warn (on the page and on your phone): they never block or close anything;
- challenge mode measures an account against a prop firm's published rules, for practice.
"""

from __future__ import annotations

import json
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from apex.files import read_json, save_text

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _money(d: Any) -> float:
    return float(d.profit) + float(d.commission) + float(d.swap) + float(getattr(d, "fee", 0) or 0)


def trades_from_deals(deals: list, magic: int) -> list[dict]:
    """MetaTrader's deals joined into trades (one per position), oldest first. Only closed trades, and
    the part of a trade that was closed: deposits and withdrawals are left out."""
    pos: dict[int, dict] = {}
    for d in sorted(deals, key=lambda d: d.time):
        if int(d.type) not in (0, 1):  # 0 buy, 1 sell; 2 is money paid in or taken out
            continue
        t = pos.setdefault(int(d.position_id), {
            "id": int(d.position_id), "symbol": str(d.symbol), "side": None, "open": None, "close": None,
            "entry": None, "exit": None, "volume": 0.0, "pnl": 0.0, "by": "you", "closed": False,
        })  # fmt: skip
        t["pnl"] += _money(d)
        if int(d.magic) == magic:
            t["by"] = "APEX"
        if int(d.entry) == 0:  # in
            t["side"] = "BUY" if int(d.type) == 0 else "SELL"
            t["open"], t["entry"] = int(d.time), float(d.price)
            t["volume"] += float(d.volume)
            note = str(getattr(d, "comment", "") or "")
            if t["by"] == "APEX" and note.startswith("APEX bot "):  # the bot trade this is a copy of
                t["copy_of"] = note.removeprefix("APEX bot ").strip()
        else:  # out, or in/out
            t["close"], t["exit"], t["closed"] = int(d.time), float(d.price), True
            if t["side"] is None:  # opened before the history we were given
                t["side"] = "SELL" if int(d.type) == 0 else "BUY"
                t["open"] = t["open"] or int(d.time)
    out = [t for t in pos.values() if t["closed"]]
    for t in out:
        t["pnl"] = round(t["pnl"], 2)
        t["minutes"] = round(((t["close"] or 0) - (t["open"] or 0)) / 60, 1)
        del t["closed"]
    return sorted(out, key=lambda t: t["close"])


def _group(trades: list[dict], key) -> list[dict]:
    g: dict[Any, list[float]] = defaultdict(list)
    for t in trades:
        g[key(t)].append(t["pnl"])
    rows = []
    for k, pnl in g.items():
        wins = sum(p > 0 for p in pnl)
        rows.append({"key": k, "trades": len(pnl), "wins": wins, "win_rate_pct": round(100 * wins / len(pnl)),
                     "result": round(sum(pnl), 2)})  # fmt: skip
    return rows


HOLDS = (
    (15, "Under 15 min"),
    (60, "15 to 60 min"),
    (240, "1 to 4 hours"),
    (1440, "4 to 24 hours"),
    (float("inf"), "Over a day"),
)
SESSIONS = ((7, "Asia"), (13, "London"), (21, "New York"), (24, "Late evening"))  # until this GMT hour


def _band(value: float, bands: tuple) -> str:
    return next(name for top, name in bands if value < top)


def habits(trades: list[dict]) -> dict:
    """The same trades split by how you trade: the session, how long you hold, which trade of the day it
    was and what came just before it. The groups keep their natural order."""
    placed = sorted((t for t in trades if t.get("open")), key=lambda t: t["open"])
    ended = sorted(placed, key=lambda t: t["close"])
    before, number, today, n, i, last = {}, {}, None, 0, 0, None
    for t in placed:
        day = t["open"] // 86400
        n = n + 1 if day == today else 1
        today = day
        while i < len(ended) and ended[i]["close"] <= t["open"]:  # the newest trade that had closed by then
            last, i = ended[i], i + 1
        number[id(t)] = min(n, 4)
        if last is None or last["close"] // 86400 != day:
            before[id(t)] = "First of the day"
        elif last["pnl"] >= 0:
            before[id(t)] = "After a win"
        else:
            quick = t["open"] - last["close"] < 15 * 60
            before[id(t)] = "Within 15 min of a loss" if quick else "Later after a loss"

    def split(key, order) -> list[dict]:
        return sorted(_group(placed, key), key=lambda g: order.index(g["key"]))

    return {
        "session": split(lambda t: _band(time.gmtime(t["open"]).tm_hour, SESSIONS), [x[1] for x in SESSIONS]),
        "hold": split(lambda t: _band((t["close"] - t["open"]) / 60, HOLDS), [x[1] for x in HOLDS]),
        "before": split(lambda t: before[id(t)],
                        ["First of the day", "After a win", "Within 15 min of a loss", "Later after a loss"]),
        "number": [{**g, "key": ("1st", "2nd", "3rd", "4th and later")[g["key"] - 1]}
                   for g in sorted(_group(placed, lambda t: number[id(t)]), key=lambda g: g["key"])],
    }  # fmt: skip


def turned(trades: list[dict], candles) -> dict:
    """Losing trades that were winning first: at some point ahead by at least what they lost in the end.
    `candles(symbol)` gives a market's price history; trades older than it can't be looked at."""
    seen, cost, frames = [], 0.0, {}
    for t in trades:
        if t["pnl"] >= 0 or not t.get("open") or not t.get("entry") or not t.get("exit"):
            continue
        symbol = t["symbol"]
        if symbol not in frames:
            try:
                frames[symbol] = candles(symbol)
            except Exception:  # noqa: BLE001 - no prices for this market: its trades are left out
                frames[symbol] = None
        df = frames[symbol]
        if df is None or df.empty or df.index[0].timestamp() > t["open"]:
            continue
        # Only whole candles after the one it opened in: that one's high may have come before the entry.
        while_open = df[(df.index.map(lambda x: x.timestamp()) > t["open"])
                        & (df.index.map(lambda x: x.timestamp()) < t["close"])].iloc[:-1]  # fmt: skip
        up = t["side"] == "BUY"
        lost = (t["entry"] - t["exit"]) * (1 if up else -1)
        if lost <= 0:  # the price was on its side; only costs made it a loss
            continue
        ahead = 0.0
        if len(while_open):
            ahead = (
                float(while_open["high"].max()) - t["entry"]
                if up
                else t["entry"] - float(while_open["low"].min())
            )
        seen.append(ahead >= lost)
        cost += -t["pnl"] if ahead >= lost else 0.0
    return {
        "losers": sum(t["pnl"] < 0 for t in trades),
        "seen": len(seen),
        "turned": sum(seen),
        "cost": round(cost, 2),
    }


def summary(trades: list[dict]) -> dict:
    """The numbers that say how the trading went, and where it leaks."""
    pnl = [t["pnl"] for t in trades]
    wins = [p for p in pnl if p > 0]
    losses = [p for p in pnl if p < 0]
    total = peak = drop = 0.0
    curve = []
    for t in trades:
        total += t["pnl"]
        peak = max(peak, total)
        drop = max(drop, peak - total)
        curve.append([t["close"], round(total, 2)])
    streak = worst_streak = 0
    for p in pnl:
        streak = streak + 1 if p < 0 else 0
        worst_streak = max(worst_streak, streak)
    by_symbol = sorted(_group(trades, lambda t: t["symbol"]), key=lambda r: r["result"])
    by_hour = sorted(_group(trades, lambda t: time.gmtime(t["open"]).tm_hour), key=lambda r: r["key"])
    by_day = sorted(_group(trades, lambda t: time.gmtime(t["open"]).tm_wday), key=lambda r: r["key"])
    for r in by_day:
        r["key"] = DAYS[r["key"]]
    by_side = _group(trades, lambda t: t["side"])
    after_loss = [trades[i]["pnl"] for i in range(1, len(trades)) if trades[i - 1]["pnl"] < 0
                  and trades[i]["open"] - trades[i - 1]["close"] < 15 * 60]  # fmt: skip
    leaks = []
    named = {
        "session": "Trades opened in the {} session",
        "hold": "Trades held {}",
        "number": "Your {} trade of the day",
    }
    split = habits(trades)
    worst = [(g["result"], k, g) for k in named for g in split[k] if g["trades"] >= 5 and g["result"] < 0]
    if worst and len(split[min(worst, key=lambda w: w[0])[1]]) > 1:
        _, k, g = min(worst, key=lambda w: w[0])
        name = g["key"] if k == "session" else g["key"][0].lower() + g["key"][1:]
        leaks.append(f"{named[k].format(name)} cost {-g['result']:.2f} over {g['trades']} trades.")
    if by_symbol and by_symbol[0]["result"] < 0:
        leaks.append(f"{by_symbol[0]['key']} cost the most: {-by_symbol[0]['result']:.2f} lost over "
                     f"{by_symbol[0]['trades']} trades.")  # fmt: skip
    hours = [r for r in by_hour if r["trades"] >= 3]
    if hours:
        bad = min(hours, key=lambda r: r["result"])
        if bad["result"] < 0:
            leaks.append(f"Trades opened at {bad['key']:02d}:00 GMT lost {-bad['result']:.2f} in total.")
    if len(after_loss) >= 3 and sum(after_loss) < 0:
        leaks.append(f"Trades opened within 15 minutes of a loss lost {-sum(after_loss):.2f} "
                     f"({len(after_loss)} trades): that's revenge trading.")  # fmt: skip
    if wins and losses and abs(sum(losses) / len(losses)) > 1.5 * (sum(wins) / len(wins)):
        leaks.append(
            "Your average loss is much bigger than your average win: let winners run or cut losers sooner."
        )
    best = by_symbol[-1] if by_symbol and by_symbol[-1]["result"] > 0 else None
    return {
        "trades": len(pnl), "wins": len(wins), "losses": len(losses),
        "win_rate_pct": round(100 * len(wins) / len(pnl)) if pnl else None,
        "result": round(sum(pnl), 2),
        "avg_win": round(sum(wins) / len(wins), 2) if wins else None,
        "avg_loss": round(sum(losses) / len(losses), 2) if losses else None,
        "profit_factor": round(sum(wins) / -sum(losses), 2) if losses else None,
        "biggest_win": round(max(wins), 2) if wins else None, "biggest_loss": round(min(losses), 2) if losses else None,
        "worst_drop": round(drop, 2), "worst_losing_streak": worst_streak,
        "best_market": best["key"] if best else None,
        "by_symbol": by_symbol[::-1], "by_hour": by_hour, "by_day": by_day, "by_side": by_side,
        "leaks": leaks, "curve": curve[-400:], "habits": split,
        "closes": [[t["close"], t["pnl"]] for t in trades[-5000:]],
    }  # fmt: skip


# ---------------------------------------------------------------------- guardrails (warnings only)

GUARD_DEFAULTS = {"on": True, "daily_loss": 20.0, "max_trades": 8, "cool_minutes": 15, "max_losses_in_row": 3}


def guard_check(trades: list[dict], rules: dict, now: float) -> list[dict]:
    """Which of your own rules today's trading has broken. Warnings only: nothing is blocked or closed."""
    r = {**GUARD_DEFAULTS, **(rules or {})}
    if not r.get("on"):
        return []
    day0 = now - now % 86400
    today = [t for t in trades if t["by"] == "you" and (t["close"] or 0) >= day0]
    out = []
    lost = -sum(t["pnl"] for t in today)
    if r["daily_loss"] and lost >= r["daily_loss"]:
        out.append({"rule": "daily_loss", "text": f"You're down {lost:.2f} today, past your {r['daily_loss']:g} limit. "
                    "Stop for today: tomorrow is a new day."})  # fmt: skip
    if r["max_trades"] and len(today) >= r["max_trades"]:
        out.append({"rule": "max_trades", "text": f"{len(today)} trades today, your limit is {r['max_trades']}. "
                    "Overtrading turns good days into bad ones."})  # fmt: skip
    if (
        today
        and today[-1]["pnl"] < 0
        and r["cool_minutes"]
        and now - today[-1]["close"] < r["cool_minutes"] * 60
    ):
        left = int((r["cool_minutes"] * 60 - (now - today[-1]["close"])) // 60) + 1
        out.append({"rule": "cool_down", "text": f"Your last trade lost. Take {left} more minute(s) before the "
                    "next one: no revenge trades."})  # fmt: skip
    streak = 0
    for t in reversed(today):
        if t["pnl"] >= 0:
            break
        streak += 1
    if r["max_losses_in_row"] and streak >= r["max_losses_in_row"]:
        out.append({"rule": "losses_in_row", "text": f"{streak} losses in a row today. Step away and look at "
                    "your journal before trading again."})  # fmt: skip
    return out


# ---------------------------------------------------------------------- challenge mode (practice)

# Each firm's published challenge rules (read on the firms' own pages on 2026-12-30: ftmo.com/en/trading-objectives,
# ftmo.com/en/faq, fundednext.com/cfds/stellar-2-step, /stellar-1-step, /general-rules/cfds/trading-objectives).
# day_rule: what counts as a trading day ("open": a position opened that day, FTMO; "pnl": a trade closed with a
# profit or loss, FundedNext). consistency: the best day may be at most this % of the total profit.
# trailing: False (static), True (follows the highest balance) or "eod" (follows the balance at each day's
# start, up to the starting balance). news/weekend: False where the challenge forbids it. tz: where the firm's
# trading day starts at midnight (FTMO: CE(S)T; FundedNext: server time GMT+2, GMT+3 in summer, help article 8394309).
# day_from "higher": the day's loss counts from the balance or the equity at the day's start, whichever is higher,
# and the limit is a % of that (FundingPips); without it, from the balance.
# FundingPips: its own pages don't open for programs, so these come from two rule trackers that cite its help
# center and agree (consistry.com and pipster.io, checked Nov-Dec 2026, read 2027-01-02), for accounts bought from
# 28 Sep 2026. 2 Step Flex is the 80% split. Left out: Zero (no challenge to pass) and the Labs trial model.
# The firm doesn't say what makes a trading day; a position opened is how others describe it.
FUNDINGPIPS = {"trailing": False, "day_rule": "open", "day_from": "higher", "consistency": None, "inactivity_days": 30,
               "news": True, "weekend": True, "leverage": "1:100 forex", "tz": "Europe/Athens",
               "source": "FundingPips' help center, as listed by consistry.com and pipster.io", "read": "2 Jan 2027"}  # fmt: skip
CHALLENGES = {
    "ftmo-2step": {"name": "FTMO 2-step (phase 1)", "target_pct": 10.0, "daily_loss_pct": 5.0, "max_loss_pct": 10.0,
                   "min_days": 4, "trailing": False, "day_rule": "open", "consistency": None, "inactivity_days": None,
                   "news": True, "weekend": True, "leverage": "1:100", "tz": "Europe/Prague", "source": "ftmo.com/en/trading-objectives"},
    "ftmo-2step-p2": {"name": "FTMO 2-step (phase 2)", "target_pct": 5.0, "daily_loss_pct": 5.0,
                      "max_loss_pct": 10.0, "min_days": 4, "trailing": False, "day_rule": "open", "consistency": None,
                      "inactivity_days": None, "news": True, "weekend": True, "leverage": "1:100",
                      "tz": "Europe/Prague", "source": "ftmo.com/en/trading-objectives"},
    "ftmo-1step": {"name": "FTMO 1-step", "target_pct": 10.0, "daily_loss_pct": 3.0, "max_loss_pct": 10.0,
                   "min_days": 0, "trailing": "eod", "day_rule": "open", "consistency": 50.0, "inactivity_days": None,
                   "news": True, "weekend": True, "leverage": "1:100", "tz": "Europe/Prague", "source": "ftmo.com/en/trading-objectives"},
    "fundednext-stellar-2": {"name": "FundedNext Stellar 2-step (phase 1)", "target_pct": 8.0, "daily_loss_pct": 5.0,
                             "max_loss_pct": 10.0, "min_days": 5, "trailing": False, "day_rule": "pnl",
                             "consistency": None, "inactivity_days": 60, "news": True, "weekend": True,
                             "leverage": "1:100 forex", "tz": "Europe/Athens", "source": "fundednext.com/cfds/stellar-2-step"},
    "fundednext-stellar-1": {"name": "FundedNext Stellar 1-step", "target_pct": 10.0, "daily_loss_pct": 3.0,
                             "max_loss_pct": 6.0, "min_days": 2, "trailing": False, "day_rule": "pnl",
                             "consistency": None, "inactivity_days": 60, "news": True, "weekend": True,
                             "leverage": "1:30 forex", "tz": "Europe/Athens", "source": "fundednext.com/cfds/stellar-1-step"},
    "fundingpips-2step": {"name": "FundingPips 2 Step Standard, 5% daily loss (phase 1)", "target_pct": 8.0, "daily_loss_pct": 5.0, "max_loss_pct": 10.0,
            "min_days": 3, **FUNDINGPIPS},
    "fundingpips-2step-3": {"name": "FundingPips 2 Step Standard, 3% daily loss (phase 1)", "target_pct": 8.0, "daily_loss_pct": 3.0, "max_loss_pct": 10.0,
            "min_days": 0, **FUNDINGPIPS},
    "fundingpips-pro": {"name": "FundingPips 2 Step Pro (phase 1)", "target_pct": 6.0, "daily_loss_pct": 3.0, "max_loss_pct": 6.0,
            "min_days": 0, **FUNDINGPIPS},
    "fundingpips-flex": {"name": "FundingPips 2 Step Flex (phase 1)", "target_pct": 10.0, "daily_loss_pct": 4.0, "max_loss_pct": 12.0,
            "min_days": 1, **FUNDINGPIPS},
    "fundingpips-1step": {"name": "FundingPips 1 Step Flex, 3% daily loss", "target_pct": 12.0, "daily_loss_pct": 3.0, "max_loss_pct": 12.0,
            "min_days": 0, **FUNDINGPIPS},
    "fundingpips-1step-2": {"name": "FundingPips 1 Step Flex, 2% daily loss", "target_pct": 12.0, "daily_loss_pct": 2.0, "max_loss_pct": 12.0,
            "min_days": 0, **FUNDINGPIPS},
    "one-step-trailing": {"name": "1-step with trailing loss", "target_pct": 10.0, "daily_loss_pct": 4.0,
                          "max_loss_pct": 6.0, "min_days": 2, "trailing": True, "day_rule": "open",
                          "consistency": None, "inactivity_days": None, "news": True, "weekend": True,
                          "leverage": None, "tz": "Europe/Prague", "source": None},
}  # fmt: skip


def challenge_check(trades: list[dict], rule: dict, start_balance: float, start: float, now: float) -> dict:
    """An account's closed trades since `start`, measured against a challenge's rules. Days are GMT days.
    Practice only: the firm's own rules can differ in detail (equity vs balance, server time)."""
    mine = [t for t in trades if (t["close"] or 0) >= start]
    balance, peak, failed, day_pnl = start_balance, start_balance, None, defaultdict(float)
    worst_day = 0.0
    for t in mine:
        day = int(t["close"] // 86400)
        day_pnl[day] += t["pnl"]
        balance += t["pnl"]
        peak = max(peak, balance)
        worst_day = min(worst_day, day_pnl[day])
        floor = (peak if rule["trailing"] else start_balance) * (1 - rule["max_loss_pct"] / 100)
        if failed is None and -day_pnl[day] >= start_balance * rule["daily_loss_pct"] / 100:
            failed = f"daily loss limit broken on {time.strftime('%d %b', time.gmtime(t['close']))}"
        if failed is None and balance <= floor:
            failed = f"maximum loss broken on {time.strftime('%d %b', time.gmtime(t['close']))}"
    gain_pct = (balance / start_balance - 1) * 100 if start_balance else 0.0
    days = len(day_pnl)
    passed = failed is None and gain_pct >= rule["target_pct"] and days >= rule["min_days"]
    floor = (peak if rule["trailing"] else start_balance) * (1 - rule["max_loss_pct"] / 100)
    return {
        "name": rule["name"], "balance": round(balance, 2), "gain_pct": round(gain_pct, 2),
        "target_pct": rule["target_pct"], "progress_pct": round(max(0.0, min(100.0, 100 * gain_pct / rule["target_pct"])), 1),
        "days": days, "min_days": rule["min_days"], "trades": len(mine),
        "room_to_max_loss": round(balance - floor, 2), "worst_day": round(worst_day, 2),
        "daily_limit": round(start_balance * rule["daily_loss_pct"] / 100, 2),
        "status": "failed" if failed else ("passed" if passed else "running"), "why": failed,
        "started": int(start), "elapsed_days": round((now - start) / 86400, 1),
    }  # fmt: skip


def bot_trades(closed: list[dict]) -> list[dict]:
    """The practice bot's closed trades in the same shape as the broker's."""
    import pandas as pd

    out = []
    for t in closed:
        try:
            o, c = pd.Timestamp(t["time"]).timestamp(), pd.Timestamp(t["exit_time"]).timestamp()
        except Exception:  # noqa: BLE001 - an odd record is left out, not a reason to fail
            continue
        out.append({"id": t.get("id"), "symbol": t["symbol"], "side": t["side"], "open": int(o), "close": int(c),
                    "entry": t["entry"], "exit": t.get("exit"), "volume": t.get("volume"), "pnl": round(float(t.get("pnl") or 0), 2),
                    "by": "bot", "strategy": t.get("strategy"), "minutes": round((c - o) / 60, 1)})  # fmt: skip
    return sorted(out, key=lambda t: t["close"])


def practice_trades(closed: list[dict]) -> list[dict]:
    """A practice (paper) account's closed trades in the same shape as the broker's: a guest's own results."""
    out = []
    for t in closed:
        try:
            o, c = float(t["time"]), float(t.get("exitTime") or t["time"])
            o, c = (
                (o / 1000 if o > 1e11 else o),
                (c / 1000 if c > 1e11 else c),
            )  # seconds, also from older pages
            side = t.get("side") or ("BUY" if float(t.get("dir", 1)) > 0 else "SELL")
        except (KeyError, TypeError, ValueError):
            continue  # an odd record is left out, not a reason to fail
        if t.get("voided"):
            continue
        out.append({"id": t.get("id"), "symbol": t.get("symbol"), "side": str(side).upper(), "open": int(o),
                    "close": int(c), "entry": t.get("entry"), "exit": t.get("exit"), "volume": t.get("volume"),
                    "pnl": round(float(t.get("pnl") or 0), 2), "by": "bot" if t.get("by") == "bot" else "you",
                    "strategy": t.get("strategy"), "minutes": round((c - o) / 60, 1)})  # fmt: skip
    return sorted(out, key=lambda t: t["close"])


def weekly_report(trades: list[dict], now: float, days: int = 7) -> dict:
    """The last week in plain words: what worked, what didn't, one thing to do next week."""
    recent = [t for t in trades if (t["close"] or 0) >= now - days * 86400]
    s = summary(recent)
    lines = []
    if not recent:
        lines.append("No closed trades this week.")
    else:
        lines.append(f"{s['trades']} trades, {s['win_rate_pct']}% won, result {s['result']:+.2f}.")
        if s["best_market"]:
            lines.append(f"Best market: {s['best_market']}.")
        lines += s["leaks"][:2]
        if s["profit_factor"] is not None:
            lines.append(
                f"Every 1.00 lost brought back {s['profit_factor']:.2f}." if s["profit_factor"] else ""
            )
        tip = ("Next week: trade less and only your best market." if s["result"] < 0 else
               "Next week: keep the same rules and the same size; don't get bigger after a good week.")  # fmt: skip
        lines.append(tip)
    return {**s, "lines": [x for x in lines if x], "days": days}


# ---------------------------------------------------------------------- the store (notes, rules, challenge)


class Store:
    """Journal notes, guardrail rules, the checklist and the running challenge, in one small file."""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.RLock()
        self.reload()

    def reload(self) -> None:
        """Read the file (again: another laptop may have changed it while this one stood by)."""
        doc = read_json(self.path, {})
        self.state = doc if isinstance(doc, dict) else {}
        self.state.setdefault("notes", {})
        self.state.setdefault("guard", dict(GUARD_DEFAULTS))
        self.state.setdefault("checklist", ["The higher timeframe agrees", "My stop is set before I enter",
                                            "I risk 1% or less", "No big news in the next 30 minutes",
                                            "I'm calm: not chasing a loss"])  # fmt: skip
        self.state.setdefault("challenge", None)
        self.state.setdefault("setups", [])
        self.state.setdefault("warned", {})

    def save(self) -> None:
        with self.lock:
            save_text(self.path, json.dumps(self.state, indent=1))

    def note(self, key: str, text: str | None, mood: str | None, tags: list[str] | None) -> dict:
        key = str(key)[:80]
        with self.lock:
            if not text and not mood and not tags:
                self.state["notes"].pop(key, None)
            else:
                self.state["notes"][key] = {"text": (text or "")[:2000], "mood": (mood or "")[:20],
                                            "tags": [str(t)[:24] for t in (tags or [])][:8], "at": int(time.time())}  # fmt: skip
        self.save()
        return self.state["notes"].get(key) or {}
