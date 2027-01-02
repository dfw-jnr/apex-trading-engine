"""The web side of "your own trading": results, guardrails, journal, weekly report, challenge mode,
the pre-trade checklist, plain-words news and remembered setups (apex/mytrades.py, apex/plainnews.py,
apex/setupmemory.py).

All of it reads. Guardrails, news heads-ups and setup alerts only send a notification to the owner's
phone; nothing here places, changes or closes a trade.
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from pathlib import Path

import pandas as pd
from flask import has_request_context, request

from apex import ntfy
from apex.headlines import HEADLINES
from apex.live import MAGIC
from apex.mytrades import (
    CHALLENGES,
    GUARD_DEFAULTS,
    Store,
    bot_trades,
    challenge_check,
    guard_check,
    practice_trades,
    summary,
    trades_from_deals,
    turned,
    weekly_report,
)
from apex.news import GUARD as NEWS
from apex.news import currencies_for
from apex.plainnews import calendar, heads_up, week
from apex.practice import account_id
from apex.propwatch import PropWatch, programs
from apex.setupmemory import MATCH_PCT, fingerprint, likeness

log = logging.getLogger("apex.features")
HISTORY_DAYS = 365


def register(
    app,
    *,
    settings,
    live,
    bot,
    fetch,
    engine,
    owner_only,
    active=None,
    start: bool = False,
    guest=lambda: None,
    guest_bot=None,
    guest_practice=None,
) -> Store:
    store = Store(Path(settings.data_dir) / "my_trading.json")
    stores: dict[str, Store] = {}

    def who_guest() -> str | None:
        # The background watcher runs outside any request: that is always the owner's work.
        return guest() if has_request_context() else None

    def mine() -> Store:
        """The owner's journal, or a signed-in guest's own one (data/users/<id>/), never the owner's."""
        email = who_guest()
        if email is None:
            return store
        uid = account_id(email)
        if uid not in stores:
            stores[uid] = Store(Path(settings.data_dir) / "users" / uid / "my_trading.json")
        return stores[uid]

    cache: dict = {}
    topic = lambda: os.getenv("APEX_NTFY_TOPIC") or None  # noqa: E731

    def broker_trades() -> list[dict]:
        hit = cache.get("broker")
        if hit and time.monotonic() - hit[0] < 20:
            return hit[1]
        out = []
        for acc in live.history(time.time() - HISTORY_DAYS * 86400):
            for t in trades_from_deals(acc["deals"], MAGIC):
                out.append({**t, "account": acc["login"]})
        out.sort(key=lambda t: t["close"])
        cache["broker"] = (time.monotonic(), out)
        return out

    def trades_for(who: str) -> list[dict]:
        if who_guest() is not None:  # a guest's own practice account and own practice bot only
            if who == "bot":
                return bot_trades(list(guest_bot().state.get("closed", [])))
            rows = practice_trades((guest_practice() or {}).get("closed") or [])
            return [t for t in rows if t["by"] == who] if who in ("you", "bot") else rows
        if who == "bot":
            return bot_trades(list(bot.state.get("closed", [])))
        rows = broker_trades()
        if who == "you":
            return [t for t in rows if t["by"] == "you"]
        if who == "apex":
            return [t for t in rows if t["by"] == "APEX"]
        return rows

    def key_of(t: dict) -> str:
        return f"{t['by']}:{t.get('account', '')}:{t['id']}"

    def since(days: int) -> float:
        return time.time() - days * 86400 if days > 0 else 0

    @app.get("/api/my/results")
    def my_results():
        store = mine()
        who = request.args.get("who", "you")
        days = int(request.args.get("days", 90) or 0)
        try:
            rows = [t for t in trades_for(who) if t["close"] >= since(days)]
        except Exception as e:  # noqa: BLE001
            return {"error": f"Couldn't read the account's history: {e}"}, 503
        notes = store.state["notes"]
        listed = [{**t, "key": key_of(t), "note": notes.get(key_of(t))} for t in rows[-300:]][::-1]
        return {"who": who, "days": days, "summary": summary(rows), "trades": listed,
                "accounts": sorted({t.get("account") for t in rows if t.get("account")})}  # fmt: skip

    @app.get("/api/my/turned")
    def my_turned():
        """Losing trades that were winning first. Apart from the results, because it needs price history."""
        who, days = request.args.get("who", "you"), int(request.args.get("days", 90) or 0)

        def candles(symbol: str) -> pd.DataFrame:
            try:
                return fetch(symbol)[0]
            except Exception:  # noqa: BLE001 - the account's own name for it (XAUUSDm)
                return fetch(symbol.rstrip("m"))[0]

        try:
            rows = [t for t in trades_for(who) if t["close"] >= since(days)]
        except Exception as e:  # noqa: BLE001
            return {"error": f"Couldn't read the account's history: {e}"}, 503
        return turned(rows[-300:], candles)

    @app.post("/api/my/note")
    def my_note():
        store = mine()
        b = request.get_json(silent=True) or {}
        if not b.get("key"):
            return {"error": "Which trade?"}, 400
        return store.note(b["key"], b.get("text"), b.get("mood"), b.get("tags"))

    @app.get("/api/my/report")
    def my_report():
        who = request.args.get("who", "you")
        days = int(request.args.get("days", 7) or 7)
        try:
            return weekly_report(trades_for(who), time.time(), days)
        except Exception as e:  # noqa: BLE001
            return {"error": f"Couldn't read the account's history: {e}"}, 503

    @app.get("/api/my/guard")
    def my_guard():
        if no := owner_only():
            return no
        rules = {**GUARD_DEFAULTS, **store.state["guard"]}
        try:
            warnings = guard_check(trades_for("you"), rules, time.time())
        except Exception:  # noqa: BLE001 - no account to read: no warnings
            warnings = []
        return {"rules": rules, "warnings": warnings}

    @app.post("/api/my/guard")
    def my_guard_set():
        if no := owner_only():
            return no
        b = request.get_json(silent=True) or {}
        rules = store.state["guard"]
        for k, v in b.items():
            if k == "on":
                rules["on"] = bool(v)
            elif k in GUARD_DEFAULTS:
                try:
                    rules[k] = max(0.0, float(v)) if k == "daily_loss" else max(0, int(v))
                except (TypeError, ValueError):
                    return {"error": f"{k} must be a number"}, 400
        store.save()
        return my_guard()

    @app.get("/api/my/checklist")
    def my_checklist():
        return {"items": mine().state["checklist"]}

    @app.post("/api/my/checklist")
    def my_checklist_set():
        store = mine()
        items = [
            str(x).strip()[:120]
            for x in (request.get_json(silent=True) or {}).get("items", [])
            if str(x).strip()
        ]
        store.state["checklist"] = items[:12]
        store.save()
        return my_checklist()

    @app.get("/api/my/challenge")
    def my_challenge():
        c = mine().state.get("challenge")
        out = {
            "presets": {k: v["name"] for k, v in CHALLENGES.items()},
            "programs": programs(),
            "running": None,
        }
        if c:
            try:
                rows = trades_for(c["who"])
                if c["who"] != "bot" and c.get("account"):
                    rows = [t for t in rows if t.get("account") == c["account"]]
                out["running"] = {**challenge_check(rows, CHALLENGES[c["preset"]], c["start_balance"], c["start"],
                                                    time.time()), "who": c["who"], "preset": c["preset"]}  # fmt: skip
            except Exception as e:  # noqa: BLE001
                out["error"] = str(e)
        return out

    @app.post("/api/my/challenge")
    def my_challenge_set():
        store = mine()
        b = request.get_json(silent=True) or {}
        if b.get("stop"):
            store.state["challenge"] = None
        else:
            if str(b.get("preset")) not in CHALLENGES:
                return {"error": "Pick a challenge"}, 400
            try:
                start_balance = float(b.get("start_balance") or 10000)
            except (TypeError, ValueError):
                return {"error": "The starting balance must be a number"}, 400
            if not start_balance > 0:
                return {"error": "The starting balance must be above 0"}, 400
            who = b.get("who") if b.get("who") in ("bot", "you") else "bot"
            store.state["challenge"] = {"preset": b["preset"], "who": who, "account": b.get("account"),
                                        "start_balance": start_balance, "start": time.time()}  # fmt: skip
        store.save()
        return my_challenge()

    @app.get("/api/news/plain")
    def news_plain():
        try:
            return {"events": calendar(NEWS.events(), pd.Timestamp.now(tz="UTC"))}
        except Exception as e:  # noqa: BLE001
            return {"events": [], "error": str(e)}

    @app.get("/api/news/week")
    def news_week():
        """The economic calendar, and the currencies that move the markets this person's bot follows."""
        its = bot if who_guest() is None else guest_bot() if guest_bot else None
        symbols = list(its.state.get("symbols", [])) if its is not None else []
        mine = sorted({c for s in symbols for c in currencies_for(s)})
        events = week(NEWS.events(), pd.Timestamp.now(tz="UTC"))
        return {"events": events, "failed": NEWS.failed, "symbols": symbols, "currencies": mine,
                "guard": [NEWS.before_min, NEWS.after_min]}  # fmt: skip

    @app.get("/api/news/headlines")
    def news_headlines():
        return HEADLINES.get()

    @app.get("/api/setups")
    def setups_get():
        if no := owner_only():
            return no
        return {"setups": [{k: v for k, v in s.items() if k not in ("features", "scale")} for s in store.state["setups"]],
                "match_pct": MATCH_PCT}  # fmt: skip

    @app.post("/api/setups")
    def setups_add():
        if no := owner_only():
            return no
        b = request.get_json(silent=True) or {}
        symbol = str(b.get("symbol") or "")
        try:
            at = pd.Timestamp(int(b["time"]), unit="s", tz="UTC")
            df, _ = fetch(symbol)
            used, feats, scale = fingerprint(df, engine, at)
        except Exception as e:  # noqa: BLE001
            return {"error": f"Couldn't read that candle: {e}"}, 400
        s = {"id": uuid.uuid4().hex[:8], "symbol": symbol, "time": int(used.timestamp()),
             "name": (str(b.get("name") or "") or f"{symbol} {used:%d %b %H:%M}")[:60], "saved": int(time.time()),
             "features": feats, "scale": scale, "last_alert": 0, "last_match": None}  # fmt: skip
        store.state["setups"] = (store.state["setups"] + [s])[-30:]
        store.save()
        return setups_get()

    @app.delete("/api/setups")
    def setups_delete():
        if no := owner_only():
            return no
        sid = request.args.get("id")
        store.state["setups"] = [s for s in store.state["setups"] if s["id"] != sid]
        store.save()
        return setups_get()

    # ------------------------------------------------------------------ the watcher: phone notices only

    def owner_alert(text: str, title: str) -> None:
        """To the owner's private Telegram chat and phone, like every other important alert."""
        alerts = app.config.get("ALERTS")
        if alerts is None:
            ntfy.post(topic(), text, title=title, tags="warning")
        else:
            alerts.tell(text, title)

    def warn_once(key: str, text: str, title: str, tags: str) -> None:
        day = time.strftime("%Y-%m-%d", time.gmtime())
        warned = store.state["warned"]
        if warned.get(key) == day:
            return
        warned[key] = day
        if len(warned) > 300:
            for k in list(warned)[:100]:
                del warned[k]
        store.save()
        if tags == "warning":
            owner_alert(text, title)
        else:  # the daily news notes stay off Telegram: several a day, and the page shows them
            ntfy.post(topic(), text, title=title, tags=tags)

    def check_setups(now: float) -> None:
        by_symbol: dict[str, list[dict]] = {}
        for s in store.state["setups"]:
            by_symbol.setdefault(s["symbol"], []).append(s)
        for symbol, items in by_symbol.items():
            try:
                df, _ = fetch(symbol)
                used, feats, _ = fingerprint(df, engine)
            except Exception:  # noqa: BLE001 - try again next round
                continue
            for s in items:
                pct = likeness(feats, s["features"], s["scale"])
                s["last_match"] = pct
                if (
                    pct >= MATCH_PCT
                    and now - s.get("last_alert", 0) > 12 * 3600
                    and int(used.timestamp()) != s["time"]
                ):
                    s["last_alert"] = now
                    owner_alert(f"{s['name']} is back: the {symbol} chart looks {pct:.0f}% like your saved setup. "
                                "Have a look; it's not a signal.", "APEX: your setup")  # fmt: skip
        store.save()

    def watch() -> None:
        last_setups = 0.0
        while True:
            time.sleep(60)
            if active is not None and not active.is_active():
                continue
            now = time.time()
            try:
                for w in guard_check(trades_for("you"), {**GUARD_DEFAULTS, **store.state["guard"]}, now):
                    warn_once(f"guard:{w['rule']}", w["text"], "APEX guardrail", "warning")
            except Exception:  # noqa: BLE001 - no broker to read
                pass
            try:
                cur = set()
                for s in bot.state.get("symbols", []):
                    cur |= set(currencies_for(s))
                for e in heads_up(NEWS.events(), pd.Timestamp.now(tz="UTC"), cur):
                    warn_once(f"news:{e['title']}:{e['time']}", f"In {e['minutes']} min: {e['currency']} {e['title']}. "
                              f"{e['what']} {e['move']}", "APEX: big news soon", "newspaper")  # fmt: skip
            except Exception:  # noqa: BLE001
                log.debug("news heads-up failed", exc_info=True)
            if now - last_setups > 900 and store.state["setups"]:
                last_setups = now
                try:
                    check_setups(now)
                except Exception:  # noqa: BLE001
                    log.warning("setup check failed", exc_info=True)

    # ---- a prop-firm account in its own MetaTrader: read and warned about, never traded or closed

    def _challenge_alert(text: str) -> None:
        alerts = app.config.get("ALERTS")
        if alerts is None:
            ntfy.post(topic(), text, title="APEX challenge account", tags="warning")
            return
        urgent = any(
            w in text for w in ("failed", "Algo Trading", "Could not close", "isn't the linked demo")
        )
        alerts.tell(text, "APEX challenge account", urgent=urgent)

    prop = PropWatch(
        Path(settings.data_dir),
        live=live,
        notify=_challenge_alert,
        news=NEWS.events,
    )
    if active is not None:
        active.on_activate += [store.reload, stores.clear, prop.reload]

    @app.get("/api/prop")
    def prop_status():
        if no := owner_only():
            return no
        return prop.status()

    @app.post("/api/prop")
    def prop_setup():
        if no := owner_only():
            return no
        b = request.get_json(silent=True) or {}
        if b.get("unlink"):
            prop.unlink()
            return prop.status()
        try:
            if b.get("action") == "next_phase":
                prop.next_phase(b.get("start_balance"))
                return prop.status()
            if b.get("action") == "new_try":
                prop.new_try(b.get("start_balance"))
                return prop.status()
            if b.get("action") == "change_firm":
                prop.change_firm(str(b.get("preset") or ""))
                return prop.status()
            if b.get("action") == "settings":
                prop.settings(b.get("safety_pct"), b.get("enforce"))
                return prop.status()
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}, 400
        if "copy" in b:
            try:
                if not isinstance(b["copy"], bool):
                    raise ValueError("copy must be true or false")
                prop.set_copy(b["copy"])
            except Exception as e:  # noqa: BLE001
                return {"error": str(e)}, 400
            return prop.status()
        if b.get("open_terminal"):
            try:
                return {"opened": prop.open_terminal()}
            except Exception as e:  # noqa: BLE001
                return {"error": str(e)}, 400
        try:
            bal = float(b.get("start_balance") or 0)
        except ValueError:
            return {"error": "The starting balance must be a number."}, 400
        if bal <= 0:
            return {"error": "Type the account's starting balance."}, 400
        try:
            prop.setup(b.get("preset") or "ftmo-2step", bal, b.get("custom"))
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}, 400
        return prop.status()

    @app.get("/api/prop/live")
    def prop_live():
        return owner_only() or prop.live_view()

    def prop_tick() -> None:
        if prop.state.get("rule"):
            prop.status()

    def watch_prop() -> None:
        """The fast check every 2 seconds (a breach closes everything at once), the full one every 30."""
        last = 0.0
        while True:
            time.sleep(2)
            if active is not None and not active.is_active():
                continue
            try:
                if not prop.state.get("rule"):
                    continue
                if time.time() - last >= 30:
                    last = time.time()
                    prop_tick()
                else:
                    prop.tick()
            except Exception:  # noqa: BLE001
                log.debug("prop check failed", exc_info=True)

    if start:
        threading.Thread(target=watch, name="apex-my-trading", daemon=True).start()
        threading.Thread(target=watch_prop, name="apex-prop", daemon=True).start()
    app.config["MY_TRADING"] = store
    app.config["PROP"] = prop
    return store
