"""Crash 1000's prices come from Deriv's public feed (none of these tests touch the network)."""

import json
import socket
import struct
import time

import pandas as pd
import pytest

from apex import deriv, providers
from apex.hours import closed_reason, market_open


def frame(data: bytes, kind: int = 1, last: bool = True) -> bytes:
    n = len(data)
    size = bytes([n]) if n < 126 else bytes([126]) + struct.pack(">H", n)
    return bytes([(0x80 if last else 0) | kind]) + size + data


def test_the_small_websocket_client_reads_pieces_and_answers_pings():
    ours, theirs = socket.socketpair()
    link = deriv.Socket.__new__(deriv.Socket)
    link.sock, link.buffer = ours, b""
    answer = json.dumps({"req_id": 7, "candles": [1] * 100}).encode()
    theirs.sendall(frame(b"hi", 9) + frame(b'{"req_id": 6}') + frame(answer[:150], 1, last=False) + frame(answer[150:], 0))  # fmt: skip
    assert link.ask({"req_id": 7})["candles"] == [1] * 100
    sent = theirs.recv(4096)
    n = sent[1] & 0x7F
    assert (
        sent[1] & 0x80
        and bytes(b ^ sent[2 + i % 4] for i, b in enumerate(sent[6 : 6 + n])) == b'{"req_id": 7}'
    )
    assert sent[6 + n] == 0x80 | 10  # the ping got its pong
    theirs.sendall(frame(b"", 8))
    with pytest.raises(deriv.DerivError):
        link.receive()


class Link:
    """Stands in for Deriv: candles up to now, asked for by count."""

    asked: list = []
    broken = False

    def ask(self, q):
        if self.broken:
            self.broken = False
            raise OSError("dropped")
        self.asked.append(q["count"])
        step, now = q["granularity"], int(time.time()) if q["end"] == "latest" else int(q["end"])
        end = now - now % step
        rows = [{"epoch": end - step * k, "open": 5000 + k, "high": 5002 + k, "low": 4990, "close": 5001 + k}
                for k in reversed(range(min(q["count"], 2000)))]  # fmt: skip
        return {"req_id": q["req_id"], "candles": rows}

    def close(self):
        pass


@pytest.fixture
def link(monkeypatch):
    one = Link()
    one.asked = []
    monkeypatch.setattr(providers, "_deriv_kept", {})
    monkeypatch.setattr(deriv, "FEED", deriv.Feed(lambda: one))
    return one


def test_only_new_candles_are_asked_after_the_first_time(link):
    first = providers.fetch_deriv("CRASH1000")
    link.broken = True  # a dropped connection is made again
    second = providers.fetch_deriv("CRASH1000")
    assert link.asked[:3] == [6000, 4000, 2000] and link.asked[3] <= 4
    assert len(second) == 6000 and second.index.is_unique and second.index.is_monotonic_increasing
    assert second.index[-1] >= first.index[-1]


def test_crash_1000_is_a_market_that_never_closes(link):
    m = providers.MarketData(data_source="mt5")
    df, meta = m.fetch("CRASH1000")
    assert meta["source"] == "deriv" and meta["realtime"] and len(df) == 6000
    assert m.fetch_view("CRASH1000", "1d")[0].index[-1].hour == 0
    assert len(m.fetch_view("CRASH1000", "1w")[0]) > 100
    q = m.quote("CRASH1000")
    assert q["bid"] < df["close"].iloc[-1] < q["ask"]
    saturday = pd.Timestamp("2027-01-02 12:00", tz="UTC")
    assert market_open("CRASH1000", saturday) and closed_reason("CRASH1000", saturday) is None


def test_an_error_from_deriv_is_said_plainly(monkeypatch):
    class No:
        def ask(self, q):
            return {"req_id": q["req_id"], "error": {"message": "Symbol is invalid."}}

        def close(self): ...

    monkeypatch.setattr(providers, "_deriv_kept", {})
    monkeypatch.setattr(deriv, "FEED", deriv.Feed(No))
    with pytest.raises(providers.ProviderError, match="Symbol is invalid"):
        providers.fetch_deriv("CRASH1000")
