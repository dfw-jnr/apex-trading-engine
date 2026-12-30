from apex.owner_alerts import OwnerAlerts, telegram_dm


def make(tmp_path, clock):
    sent = []
    a = OwnerAlerts(tmp_path / "owner_alerts.json", lambda text: sent.append(text) or True, topic=lambda: None,
                    clock=lambda: clock[0])  # fmt: skip
    return a, sent


def test_on_by_default_and_each_alert_once(tmp_path):
    clock = [1000.0]
    a, sent = make(tmp_path, clock)
    assert a.telegram
    assert a.tell("XAUUSD reached 3,500.", "APEX price alert")
    assert not a.tell("XAUUSD reached 3,500.", "APEX price alert")  # the same alert again: dropped
    clock[0] += 7 * 3600
    assert a.tell("XAUUSD reached 3,500.", "APEX price alert")  # hours later it may be said again
    assert len(sent) == 2 and sent[0].startswith("🔔 APEX price alert")


def test_a_loop_cant_flood_the_chat(tmp_path):
    clock = [0.0]
    a, sent = make(tmp_path, clock)
    for i in range(900):  # e.g. a close tried every few seconds, each with a new text
        clock[0] += 4
        a.tell(f"Could not close #{i}", "APEX challenge account", urgent=True)
    assert len(sent) <= 20 * 2  # at most 20 an hour (one hour of tries here)


def test_switched_off_sends_nothing_and_is_remembered(tmp_path):
    clock = [0.0]
    a, sent = make(tmp_path, clock)
    a.set_telegram(False)
    a.tell("x", "APEX")
    assert sent == []
    b, _ = make(tmp_path, clock)
    assert not b.telegram


def test_dm_goes_to_the_owner_private_chat_not_the_group():
    calls = []
    send = telegram_dm(
        lambda: "T", lambda: 42, lambda tok, method, p: calls.append((method, p)) or {"ok": True}
    )
    assert send("hi")
    assert calls == [("sendMessage", {"chat_id": 42, "text": "hi"})]
    assert not telegram_dm(lambda: "T", lambda: None, lambda *a: {"ok": True})("hi")  # owner unknown: nothing
