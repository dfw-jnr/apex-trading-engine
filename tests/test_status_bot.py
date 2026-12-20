import time

import pandas as pd
import pytest

from apex import status_bot
from apex.api import create_app
from apex.config import Settings

OWNER, OTHER, GROUP = 11, 22, -100


@pytest.fixture
def bot(monkeypatch):
    monkeypatch.setenv("APEX_TELEGRAM_TOKEN", "x")
    monkeypatch.setenv("APEX_TELEGRAM_CHAT", str(GROUP))
    monkeypatch.delenv("APEX_TELEGRAM_OWNER", raising=False)
    b = status_bot.StatusBot(lambda: "all good")
    b.calls, b.updates = [], []

    def api(token, method, params=None):
        b.calls.append((method, params))
        if method == "getChatAdministrators":
            return {"result": [{"status": "administrator", "user": {"id": OTHER}},
                               {"status": "creator", "user": {"id": OWNER}}]}  # fmt: skip
        if method == "getUpdates":
            return {"result": [u for u in b.updates if u["update_id"] >= params["offset"]]}
        return {"ok": True, "result": {"message_id": 1}}

    monkeypatch.setattr(status_bot.tg, "_api", api)
    b.sent = lambda: [p for m, p in b.calls if m == "sendMessage"]
    return b


def msg(text="/status", sender=OWNER, chat=None, kind="private", age=0):
    return {"text": text, "from": {"id": sender}, "chat": {"id": chat or sender, "type": kind},
            "date": time.time() - age}  # fmt: skip


@pytest.mark.parametrize("text", ["/status", "Status", "/start", "/status@ProfitPulseX_bot"])
def test_the_owner_gets_the_status_in_private(bot, text):
    assert bot.answer(msg(text))
    assert [(p["chat_id"], p["text"]) for p in bot.sent()] == [(OWNER, "all good")]


@pytest.mark.parametrize("m", [
    msg(sender=OTHER),  # somebody else, also an administrator of the group
    msg(chat=GROUP, kind="supergroup"),  # the owner, but where everybody reads along
    msg(chat=OTHER),
    msg("buy gold"), msg(""), msg(age=3600), {},
])  # fmt: skip
def test_nobody_else_and_nowhere_else(bot, m):
    assert not bot.answer(m) and bot.sent() == []


def test_unknown_owner_means_no_answer(bot, monkeypatch):
    monkeypatch.setattr(status_bot.tg, "_api", lambda *a: {"result": []})
    assert not bot.answer(msg())
    monkeypatch.setenv("APEX_TELEGRAM_OWNER", "me")
    assert bot.owner() is None
    monkeypatch.setenv("APEX_TELEGRAM_OWNER", "22")
    assert bot.owner() == OTHER


def test_each_question_is_answered_once(bot):
    bot.updates = [{"update_id": 5, "message": msg(sender=OTHER)}, {"update_id": 6, "message": msg()}]
    assert bot.step() and bot.step()
    assert len(bot.sent()) == 1 and bot.offset == 7


def test_off_without_a_set_group_or_on_standby(bot, monkeypatch):
    bot.active = lambda: False
    assert not bot.step()
    bot.active = None
    monkeypatch.delenv("APEX_TELEGRAM_CHAT")
    assert not bot.step() and bot.calls == []


def test_a_broken_status_says_so(bot):
    bot.report = lambda: 1 / 0
    assert bot.answer(msg()) and "couldn't" in bot.sent()[0]["text"]


def test_what_the_status_says():
    now = pd.Timestamp("2026-12-20T11:00Z")
    acct = {"broker": "Exness", "login": 1, "kind": "real", "connected": True, "balance": 352.57, "equity": 352.39,
            "today": -0.18, "copy": True,
            "positions": [{"symbol": "US30", "side": "BUY", "lots": 0.05, "pnl": -0.45}]}  # fmt: skip
    posts = [{"at": now.isoformat(), "text": "🟢 Ξ ETHUSD - BUY\n@1546.05\n\n💰 TP1"},
             {"at": now.isoformat(), "text": "ETHUSD BUY @1546.05\n✅ TP1 hit"}]  # fmt: skip
    text = status_bot.format_status([acct, {"login": 2, "connected": False}], {"enabled": True, "open": [1, 2]},
                                    {"active": True, "machine": "PC"}, now, posts, now)  # fmt: skip
    for part in ("Balance $352.57, equity $352.39", "Today -$0.18", "• US30 BUY 0.05 lots -$0.45", "Bot ON, 2",
                 "Running on PC", "Weekend pause until", "ETHUSD - BUY @1546.05", "Not connected"):  # fmt: skip
        assert part in text
    assert "TP1" not in text and len(text) < 4096


def test_the_app_can_make_a_status(tmp_path):
    app = create_app(Settings(data_dir=str(tmp_path)))
    assert "APEX status" in app.config["STATUS_BOT"].report()
