"""Prices of Deriv's own indices (Crash 1000), from its public price feed: no account and no key.

Those indices exist only at Deriv, so MetaTrader at another broker doesn't have them. The feed is a
WebSocket (https://developers.deriv.com/docs/data/ticks-history/); the few lines of that protocol APEX needs
are here, so nothing extra has to be installed.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import socket
import ssl
import struct
import threading
import time

HOST, PATH = "api.derivws.com", "/trading/v1/options/ws/public"
MOST = 6000  # candles kept per market; Deriv sends about 2,000 in one answer, so the first look takes a few
TEXT, CLOSE, PING, PONG = 1, 8, 9, 10


class DerivError(RuntimeError):
    pass


class Socket:
    """A small WebSocket client: one question, one answer."""

    def __init__(self, timeout: float = 12.0):
        raw = socket.create_connection((HOST, 443), timeout=timeout)
        try:
            self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=HOST)
        except Exception:
            raw.close()
            raise
        self.buffer = b""
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(
            f"GET {PATH} HTTP/1.1\r\nHost: {HOST}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode()
        )
        while b"\r\n\r\n" not in self.buffer:
            if len(self.buffer) > 65536:
                raise DerivError("Deriv sent an answer APEX doesn't understand")
            self._more()
        head, self.buffer = self.buffer.split(b"\r\n\r\n", 1)
        status = head.split(b"\r\n", 1)[0].decode("latin-1")
        if " 101" not in status:
            raise DerivError(f"Deriv refused the connection ({status})")

    def _more(self) -> None:
        got = self.sock.recv(65536)
        if not got:
            raise DerivError("Deriv closed the connection")
        self.buffer += got

    def _take(self, n: int) -> bytes:
        while len(self.buffer) < n:
            self._more()
        out, self.buffer = self.buffer[:n], self.buffer[n:]
        return out

    def send(self, data: bytes, kind: int = TEXT) -> None:
        n, mask = len(data), os.urandom(4)
        size = (
            bytes([0x80 | n])
            if n < 126
            else bytes([0x80 | 126]) + struct.pack(">H", n)
            if n < 65536
            else bytes([0x80 | 127]) + struct.pack(">Q", n)
        )
        self.sock.sendall(
            bytes([0x80 | kind]) + size + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        )

    def receive(self) -> bytes:
        """The next whole message. Pings are answered on the way."""
        whole = b""
        while True:
            first, second = self._take(2)
            n = second & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._take(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._take(8))[0]
            data = self._take(n)
            kind = first & 0x0F
            if kind == PING:
                self.send(data, PONG)
            elif kind == CLOSE:
                raise DerivError("Deriv closed the connection")
            elif kind != PONG:
                whole += data
                if first & 0x80:
                    return whole

    def ask(self, question: dict) -> dict:
        self.send(json.dumps(question).encode())
        for _ in range(20):
            answer = json.loads(self.receive())
            if answer.get("req_id") == question.get("req_id"):
                return answer
        raise DerivError("Deriv didn't answer")

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self.sock.close()


class Feed:
    """Candles of one market. The connection stays open between questions, and is made again if it dropped."""

    def __init__(self, connect=Socket):
        self._connect = connect
        self._link = None
        self._n = 0
        self._lock = threading.Lock()

    def candles(self, ticker: str, seconds: int, count: int = MOST) -> list[dict]:
        """The newest `count` candles, oldest first (fewer when Deriv has no more)."""
        rows = self._part(ticker, seconds, count, "latest")
        while len(rows) < count:
            try:
                older = self._part(ticker, seconds, count - len(rows), str(int(rows[0]["epoch"]) - 1))
            except DerivError:  # no more history: what there is, is enough
                break
            older = [r for r in older if r["epoch"] < rows[0]["epoch"]]
            if not older:
                break
            rows = older + rows
        return rows

    def _part(self, ticker: str, seconds: int, count: int, end: str) -> list[dict]:
        with self._lock:
            for again in (True, False):
                fresh = self._link is None
                try:
                    if fresh:
                        self._link = self._connect()
                    self._n += 1
                    answer = self._link.ask({
                        "ticks_history": ticker, "style": "candles", "granularity": seconds,
                        "end": end, "count": min(count, MOST), "req_id": self._n,
                    })  # fmt: skip
                    break
                except (OSError, ValueError, DerivError) as exc:
                    if self._link is not None:
                        self._link.close()
                    self._link = None
                    if fresh or not again:  # a new connection failed too: Deriv can't be reached now
                        raise DerivError(f"Deriv: {exc}") from exc
        if answer.get("error"):
            raise DerivError(f"Deriv: {answer['error'].get('message') or 'no prices'}")
        rows = answer.get("candles") or []
        if not rows:
            raise DerivError(f"Deriv: no candles for {ticker}")
        return rows

    def fill(self, ticker: str, stop: float, start: int, end: int) -> float | None:
        """What a sell order waiting at `stop` really gets: Crash 1000 falls many points in one tick, so the
        first price at or below the stop is often well past it. Read from the one-minute candles from `start`
        to `end` (epoch seconds); None when Deriv can't say."""
        last = "latest" if end >= time.time() else str(end - 1)
        try:
            rows = self._part(
                ticker, 60, int((max(end, time.time()) if last == "latest" else end) - start) // 60 + 1, last
            )
        except DerivError:
            return None
        for r in rows:
            if start <= r["epoch"] < end and float(r["low"]) <= stop:
                return float(r["low"])
        return None


FEED = Feed()
