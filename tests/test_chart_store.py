"""Drawings, indicator picks and their settings are kept per person, the same on all their devices."""

import json

import pytest

from apex.api import create_app
from apex.chart_store import MAX_VALUE, ChartError, ChartStore
from apex.config import Settings

OWNER = "owner@example.com"
PHONE = {"Host": "x.ngrok-free.app", "X-Forwarded-For": "1.2.3.4", "ngrok-auth-user-email": OWNER}
GUEST = {
    "Host": "x.ngrok-free.app",
    "X-Forwarded-For": "1.2.3.4",
    "ngrok-auth-user-email": "guest@example.com",
}
LINES = json.dumps([{"id": "d1", "type": "hline", "a": {"t": 1, "p": 3505.35}}])


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("APEX_OWNER_EMAIL", OWNER)
    return create_app(Settings(data_dir=str(tmp_path))).test_client()


def test_the_laptop_and_the_phone_see_the_same_chart(client):
    r = client.put(
        "/api/my/chart", json={"changes": {"apex-drawings:XAUUSD": LINES, "apex-indicators": '["kzp"]'}}
    )
    assert r.status_code == 200 and r.get_json()["rev"] == 1
    phone = client.get("/api/my/chart", headers=PHONE).get_json()
    assert phone == {"rev": 1, "items": {"apex-drawings:XAUUSD": LINES, "apex-indicators": '["kzp"]'}}


def test_a_guest_keeps_their_own_chart(client):
    client.put("/api/my/chart", json={"changes": {"apex-drawings:XAUUSD": LINES}})
    assert client.get("/api/my/chart", headers=GUEST).get_json() == {"rev": 0, "items": {}}
    client.put("/api/my/chart", json={"changes": {"apex-indicators": '["rsi"]'}}, headers=GUEST)
    assert client.get("/api/my/chart").get_json()["items"] == {"apex-drawings:XAUUSD": LINES}


def test_only_what_changed_since_is_sent_and_deletes_reach_other_devices(tmp_path):
    s = ChartStore(tmp_path)
    s.put(None, {"apex-drawings:EURUSD": "[]", "apex-indicators": "[]"})
    s.put(None, {"apex-drawings:EURUSD": None})
    assert s.read(None, since=1) == {"rev": 2, "items": {"apex-drawings:EURUSD": None}}
    assert s.read(None, since=2) == {"rev": 2, "items": {}}


def test_only_chart_settings_and_sensible_sizes_are_kept(client, tmp_path):
    s = ChartStore(tmp_path)
    for bad in (
        {"apex-account": "{}"},
        {"../x": "1"},
        {"apex-drawings:XAUUSD": 5},
        {"apex-drawings:X": "x" * (MAX_VALUE + 1)},
        {},
    ):
        with pytest.raises(ChartError):
            s.put(None, bad)
    assert client.put("/api/my/chart", json={"changes": {"apex-account": "{}"}}).status_code == 400
