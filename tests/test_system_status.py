"""Start time and last problem on the Home screen; quiet access logs; the shared paper broker is the owner's."""

import logging

from apex import api
from apex.api import create_app
from apex.cli import _setup_logging
from apex.config import Settings


def test_last_error_is_recorded_and_shown(tmp_path):
    c = create_app(Settings(data_dir=str(tmp_path))).test_client()
    logging.getLogger("apex.test").error("feed fell over")
    h = c.get("/api/health").json
    assert h["uptime_s"] >= 0 and h["last_error"]["text"] == "feed fell over"
    assert c.get("/api/dashboard").json["system"]["last_error"]["where"] == "apex.test"


def test_errors_with_a_traceback_keep_the_reason():
    try:
        raise ValueError("bad candle")
    except ValueError:
        logging.getLogger("apex.test").exception("round failed")
    assert "ValueError: bad candle" in api.SYSTEM.last["text"]


def test_successful_requests_are_not_logged_but_failures_are():
    _setup_logging()
    web = logging.getLogger("werkzeug")
    ok = logging.LogRecord(
        "werkzeug", logging.INFO, "", 0, '127.0.0.1 - - [x] "GET /api/quote HTTP/1.1" 200 -', None, None
    )
    bad = logging.LogRecord(
        "werkzeug", logging.INFO, "", 0, '127.0.0.1 - - [x] "POST /api/orders HTTP/1.1" 400 -', None, None
    )
    assert not web.filter(ok) and web.filter(bad)


def test_phone_link_guests_cannot_use_the_shared_paper_broker(tmp_path, monkeypatch):
    monkeypatch.setenv("APEX_OWNER_EMAIL", "boss@example.com")
    c = create_app(Settings(data_dir=str(tmp_path))).test_client()
    guest = {"ngrok-auth-user-email": "someone@example.com"}
    r = c.post("/api/orders", json={"symbol": "EURUSD", "side": "BUY", "volume": 1}, headers=guest)
    assert r.status_code == 403
    assert c.post("/api/positions/x/close", json={}, headers=guest).status_code == 403
