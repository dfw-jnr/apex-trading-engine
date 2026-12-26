"""Through a tunnel APEX needs the Google sign-in; on the PC itself it doesn't."""

import pytest

from apex.api import create_app
from apex.config import Settings


@pytest.fixture
def client(tmp_path, monkeypatch):
    return create_app(Settings(data_dir=str(tmp_path))).test_client()


def test_on_this_pc_no_sign_in_is_needed(client):
    assert client.get("/api/health").status_code == 200


def test_through_a_tunnel_without_sign_in_is_refused(client):
    r = client.get("/api/health", headers={"Host": "something.ngrok-free.app", "X-Forwarded-For": "1.2.3.4"})
    assert r.status_code == 403 and "Sign in" in r.get_json()["error"]
    assert client.post("/api/orders", json={}, headers={"Host": "x.ngrok-free.app"}).status_code == 403
    assert client.get("/api/health", headers={"X-Forwarded-For": "1.2.3.4"}).status_code == 403


def test_through_a_tunnel_with_sign_in_works(client):
    r = client.get(
        "/api/health",
        headers={
            "Host": "x.ngrok-free.app",
            "X-Forwarded-For": "1.2.3.4",
            "ngrok-auth-user-email": "someone@example.com",
        },
    )
    assert r.status_code == 200
