"""Anyone signed in who isn't the owner gets a space of their own: never the owner's accounts, trades or settings."""

import pytest

from apex.api import create_app
from apex.config import Settings

OWNER = "owner@example.com"
GUEST = {
    "Host": "x.ngrok-free.app",
    "X-Forwarded-For": "1.2.3.4",
    "ngrok-auth-user-email": "guest@example.com",
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("APEX_OWNER_EMAIL", OWNER)
    return create_app(Settings(data_dir=str(tmp_path))).test_client()


OWNER_ONLY = [
    ("get", "/api/live"), ("post", "/api/live"), ("get", "/api/dashboard"), ("get", "/api/account"),
    ("post", "/api/orders"), ("post", "/api/positions/x/close"), ("get", "/api/prop"), ("post", "/api/prop"),
    ("get", "/api/prop/live"), ("get", "/api/my/guard"), ("post", "/api/my/guard"), ("get", "/api/setups"),
    ("post", "/api/setups"), ("delete", "/api/setups"), ("post", "/api/telegram/test"), ("get", "/api/active"),
    ("post", "/api/active"), ("post", "/api/maps/now"), ("get", "/api/alerts"), ("post", "/api/alerts"),
    ("get", "/api/guest-brokers"), ("post", "/api/guest-brokers"),
]  # fmt: skip


@pytest.mark.parametrize(("method", "path"), OWNER_ONLY)
def test_a_guest_cannot_reach_the_owners_things(client, method, path):
    r = getattr(client, method)(path, json={}, headers=GUEST)
    assert r.status_code == 403, (method, path, r.status_code)


def test_a_guest_has_their_own_journal_and_challenge(client, tmp_path):
    # the owner's (opened on the PC: no sign-in header)
    client.post("/api/my/checklist", json={"items": ["owner rule"]})
    client.post("/api/my/challenge", json={"preset": "ftmo-2step", "start_balance": 100000, "who": "bot"})
    # the guest's own
    assert client.get("/api/my/checklist", headers=GUEST).get_json()["items"] != ["owner rule"]
    assert client.get("/api/my/challenge", headers=GUEST).get_json()["running"] is None
    client.post("/api/my/checklist", json={"items": ["guest rule"]}, headers=GUEST)
    r = client.post("/api/my/challenge", json={"preset": "ftmo-2step", "start_balance": 5000, "who": "you"},
                    headers=GUEST)  # fmt: skip
    assert r.status_code == 200 and r.get_json()["running"]["preset"] == "ftmo-2step"
    assert client.get("/api/my/checklist").get_json()["items"] == ["owner rule"]  # the owner's is untouched
    assert client.get("/api/my/challenge").get_json()["running"]["who"] == "bot"
    assert list((tmp_path / "users").glob("*/my_trading.json"))  # kept in a folder of its own


def test_a_guests_results_are_their_own_practice_trades(client):
    put = client.put("/api/practice", json={"rev": 0, "balance": 10_100, "open": [], "alerts": [], "closed": [
        {"id": "g1", "symbol": "EURUSD", "dir": 1, "entry": 1.1, "exit": 1.11, "volume": 10_000, "time": 1798500000,
         "exitTime": 1798503600, "pnl": 100.0, "reason": "take profit"}]}, headers=GUEST)  # fmt: skip
    assert put.status_code == 200
    r = client.get("/api/my/results?who=you&days=0", headers=GUEST).get_json()
    assert [t["id"] for t in r["trades"]] == ["g1"] and r["summary"]["result"] == 100
    assert client.get("/api/my/results?who=bot&days=0", headers=GUEST).get_json()["trades"] == []
    client.post("/api/my/note", json={"key": r["trades"][0]["key"], "text": "guest note"}, headers=GUEST)
    assert client.get("/api/my/results?who=you&days=0", headers=GUEST).get_json()["trades"][0]["note"]


def test_the_page_knows_a_guest(client):
    assert client.get("/api/config", headers=GUEST).get_json()["guest"] is True
    assert client.get("/api/config").get_json()["guest"] is False
    # a guest's practice account and bot are their own, not the owner's
    assert client.get("/api/practice", headers=GUEST).status_code == 200
    assert client.get("/api/bot", headers=GUEST).status_code == 200
