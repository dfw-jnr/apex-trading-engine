"""Notifications to the phone through the Home Screen app (Web Push), even with APEX closed.

The phone's browser gives the page a "subscription" (an address at Apple's, Google's or Mozilla's push
service, plus two keys). APEX keeps it per person and, when an alert is due, sends the push service a
message only that phone can read, signed with APEX's own key (VAPID). No app store and no account with
anyone: the push service just passes on what it can't read.

Standard Web Push (RFC 8030 sending, RFC 8291 encryption, RFC 8292 VAPID), done with the standard library
only: P-256 for the keys and the signature, HKDF-SHA256, and AES-128-GCM. A push message is a few hundred
bytes, so plain Python is fast enough.

APEX's key pair is made on first use and kept outside the project and its data folder
(%LOCALAPPDATA%\\apex\\vapid.json, or APEX_VAPID_FILE), never in the repository. The subscriptions live in
the data folder (push.json), each under the person's own account id, so a guest only ever gets their own
alerts.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import ssl
import struct
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from apex.files import read_json, save_text

log = logging.getLogger("apex.webpush")

# The push services browsers use. A subscription pointing anywhere else is refused, so nobody can make
# APEX send requests to an address of their choosing.
PUSH_HOSTS = ("web.push.apple.com", "fcm.googleapis.com", "updates.push.services.mozilla.com",
              "push.services.mozilla.com", "notify.windows.com")  # fmt: skip
KINDS = {"warn": "Challenge and Algo Trading warnings", "trade": "The bot's trades closed (stop loss / take profit)",
         "alert": "Price alerts"}  # fmt: skip
MAX_PER_PERSON = 10  # devices a person can have switched on


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# ---------------------------------------------------------------- P-256 (NIST curve secp256r1)
P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
A = P - 3
B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
     0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)  # fmt: skip


def _add(p1, p2):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    (x1, y1), (x2, y2) = p1, p2
    if x1 == x2 and (y1 + y2) % P == 0:
        return None
    m = (3 * x1 * x1 + A) * pow(2 * y1, -1, P) if p1 == p2 else (y2 - y1) * pow(x2 - x1, -1, P)
    m %= P
    x3 = (m * m - x1 - x2) % P
    return x3, (m * (x1 - x3) - y1) % P


def _mul(k: int, point):
    out = None
    while k:
        if k & 1:
            out = _add(out, point)
        point = _add(point, point)
        k >>= 1
    return out


def _on_curve(pt) -> bool:
    x, y = pt
    return 0 <= x < P and 0 <= y < P and (y * y - x * x * x - A * x - B) % P == 0


def public_bytes(private: int) -> bytes:
    x, y = _mul(private, G)
    return b"\x04" + x.to_bytes(32, "big") + y.to_bytes(32, "big")


def _point(raw: bytes):
    if len(raw) != 65 or raw[0] != 4:
        raise ValueError("not an uncompressed P-256 key")
    pt = int.from_bytes(raw[1:33], "big"), int.from_bytes(raw[33:], "big")
    if not _on_curve(pt):
        raise ValueError("key is not on the curve")
    return pt


def new_private() -> int:
    return secrets.randbelow(N - 1) + 1


def ecdh(private: int, peer_public: bytes) -> bytes:
    shared = _mul(private, _point(peer_public))
    if shared is None:
        raise ValueError("bad shared point")
    return shared[0].to_bytes(32, "big")


def sign(private: int, message: bytes) -> bytes:
    """ECDSA P-256 with SHA-256, as JOSE wants it: r and s, 32 bytes each."""
    z = int.from_bytes(hashlib.sha256(message).digest(), "big")
    while True:
        k = new_private()
        r = _mul(k, G)[0] % N
        s = pow(k, -1, N) * (z + r * private) % N
        if r and s:
            return r.to_bytes(32, "big") + s.to_bytes(32, "big")


def verify(public: bytes, message: bytes, sig: bytes) -> bool:
    r, s = int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big")
    if not (0 < r < N and 0 < s < N):
        return False
    z = int.from_bytes(hashlib.sha256(message).digest(), "big")
    w = pow(s, -1, N)
    pt = _add(_mul(z * w % N, G), _mul(r * w % N, _point(public)))
    return pt is not None and pt[0] % N == r


# ---------------------------------------------------------------- AES-128-GCM
def _sbox() -> list[int]:
    box, p, q = [0] * 256, 1, 1
    while True:  # walk the multiplicative group with 3 and its inverse, as the AES spec builds it
        p ^= ((p << 1) ^ (0x1B if p & 0x80 else 0)) & 0xFF
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q ^ (q << 1 | q >> 7) ^ (q << 2 | q >> 6) ^ (q << 3 | q >> 5) ^ (q << 4 | q >> 4)
        box[p] = (x ^ 0x63) & 0xFF
        if p == 1:
            break
    box[0] = 0x63
    return box


SBOX = _sbox()


def _xt(b: int) -> int:
    return ((b << 1) ^ (0x1B if b & 0x80 else 0)) & 0xFF


def _expand(key: bytes) -> list[list[int]]:
    w = [list(key[i : i + 4]) for i in range(0, 16, 4)]
    rcon = 1
    for i in range(4, 44):
        t = list(w[i - 1])
        if i % 4 == 0:
            t = [SBOX[t[1]] ^ rcon, SBOX[t[2]], SBOX[t[3]], SBOX[t[0]]]
            rcon = _xt(rcon)
        w.append([a ^ b for a, b in zip(w[i - 4], t, strict=True)])
    return [sum(w[r * 4 : r * 4 + 4], []) for r in range(11)]


def _encrypt_block(rounds: list[list[int]], block: bytes) -> bytes:
    s = [b ^ k for b, k in zip(block, rounds[0], strict=True)]
    for r in range(1, 11):
        s = [SBOX[b] for b in s]
        s = [s[(i + 4 * (i % 4)) % 16] for i in range(16)]  # shift rows (column-major state)
        if r != 10:
            m = []
            for c in range(4):
                a = s[c * 4 : c * 4 + 4]
                t = a[0] ^ a[1] ^ a[2] ^ a[3]
                m += [a[i] ^ t ^ _xt(a[i] ^ a[(i + 1) % 4]) for i in range(4)]
            s = m
        s = [b ^ k for b, k in zip(s, rounds[r], strict=True)]
    return bytes(s)


def _gmul(x: int, y: int) -> int:
    z, v = 0, y
    for i in range(127, -1, -1):
        if x >> i & 1:
            z ^= v
        v = (v >> 1) ^ (0xE1 << 120) if v & 1 else v >> 1
    return z


def aes_gcm_encrypt(key: bytes, nonce: bytes, plaintext: bytes) -> bytes:
    """AES-128-GCM with a 12-byte nonce and no extra data: ciphertext followed by the 16-byte tag."""
    rounds = _expand(key)
    h = int.from_bytes(_encrypt_block(rounds, bytes(16)), "big")
    out = bytearray()
    for i in range(0, len(plaintext), 16):
        ks = _encrypt_block(rounds, nonce + struct.pack(">I", 2 + i // 16))
        out += bytes(a ^ b for a, b in zip(plaintext[i : i + 16], ks, strict=False))
    y = 0
    padded = bytes(out) + bytes(-len(out) % 16)
    for i in range(0, len(padded), 16):
        y = _gmul(y ^ int.from_bytes(padded[i : i + 16], "big"), h)
    y = _gmul(y ^ (len(out) * 8), h)
    tag = y ^ int.from_bytes(_encrypt_block(rounds, nonce + b"\0\0\0\1"), "big")
    return bytes(out) + tag.to_bytes(16, "big")


# ---------------------------------------------------------------- RFC 8291 message encryption
def _hmac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def encrypt(plaintext: bytes, ua_public: bytes, auth: bytes, as_private: int | None = None,
            salt: bytes | None = None) -> bytes:  # fmt: skip
    """The body of one push message, readable only by the phone that owns `ua_public` and `auth`."""
    as_private = as_private or new_private()
    salt = salt or secrets.token_bytes(16)
    as_public = public_bytes(as_private)
    prk_key = _hmac(auth, ecdh(as_private, ua_public))
    ikm = _hmac(prk_key, b"WebPush: info\0" + ua_public + as_public + b"\1")
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\0\1")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\0\1")[:12]
    return salt + struct.pack(">IB", 4096, 65) + as_public + aes_gcm_encrypt(cek, nonce, plaintext + b"\2")


# ---------------------------------------------------------------- sending
def key_file() -> Path:
    if os.getenv("APEX_VAPID_FILE"):
        return Path(os.environ["APEX_VAPID_FILE"])
    return Path(os.getenv("LOCALAPPDATA") or Path.home()) / "apex" / "vapid.json"


def allowed(endpoint: str) -> bool:
    u = urlsplit(endpoint or "")
    host = (u.hostname or "").lower()
    return u.scheme == "https" and any(host == h or host.endswith("." + h) for h in PUSH_HOSTS)


class WebPush:
    def __init__(self, path: Path, keys: Path | None = None, post: Callable | None = None,
                 clock: Callable[[], float] = time.time):  # fmt: skip
        self.path = Path(path)  # data/push.json: {account id: [subscription, ...]}
        self.keys = Path(keys) if keys else key_file()
        self._post = post or _post
        self.clock = clock
        self._lock = threading.Lock()
        self.subs: dict[str, list[dict]] = {}
        self.reload()
        self._private: int | None = None
        self.last: list[int] = []  # what the push services answered the last send (for the test button)

    def reload(self) -> None:
        """Read the phones (again: another laptop may have added one while this one stood by)."""
        doc = read_json(self.path, None)
        with self._lock:
            self.subs = doc if isinstance(doc, dict) else {}

    # -- the key pair
    def _key(self) -> int:
        if self._private is None:
            doc = read_json(self.keys, None) if self.keys.exists() else None
            if isinstance(doc, dict) and doc.get("private"):
                self._private = int(doc["private"], 16)
            else:
                self._private = new_private()
                self.keys.parent.mkdir(parents=True, exist_ok=True)
                save_text(
                    self.keys, json.dumps({"private": f"{self._private:064x}", "made": int(self.clock())})
                )
        return self._private

    @property
    def public_key(self) -> str:
        return b64u(public_bytes(self._key()))

    def _save(self) -> None:
        save_text(self.path, json.dumps(self.subs))

    # -- subscriptions
    def subscribe(self, who: str, sub: dict, kinds: dict | None = None, device: str = "") -> dict:
        endpoint = str(sub.get("endpoint") or "")
        keys = sub.get("keys") or {}
        if not allowed(endpoint):
            raise ValueError("That isn't a push address a browser gives out.")
        try:
            if len(unb64u(str(keys.get("auth") or ""))) != 16:
                raise ValueError
            _point(unb64u(str(keys.get("p256dh") or "")))
        except Exception as e:  # noqa: BLE001
            raise ValueError("The phone's push keys are missing or wrong.") from e
        with self._lock:
            mine = [s for s in self.subs.get(who, []) if s["endpoint"] != endpoint]
            entry = {"endpoint": endpoint, "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]},
                     "kinds": {k: bool((kinds or {}).get(k, True)) for k in KINDS},
                     "device": str(device)[:60], "added": int(self.clock())}  # fmt: skip
            self.subs[who] = (mine + [entry])[-MAX_PER_PERSON:]
            self._save()
        return self.mine(who, endpoint)

    def unsubscribe(self, who: str, endpoint: str) -> None:
        with self._lock:
            self.subs[who] = [s for s in self.subs.get(who, []) if s["endpoint"] != endpoint]
            if not self.subs[who]:
                del self.subs[who]
            self._save()

    def set_kinds(self, who: str, endpoint: str, kinds: dict) -> dict:
        with self._lock:
            for s in self.subs.get(who, []):
                if s["endpoint"] == endpoint:
                    s["kinds"] = {k: bool(kinds.get(k, s["kinds"].get(k, True))) for k in KINDS}
            self._save()
        return self.mine(who, endpoint)

    def mine(self, who: str, endpoint: str | None = None) -> dict:
        subs = self.subs.get(who, [])
        this = next((s for s in subs if endpoint and s["endpoint"] == endpoint), None)
        return {"key": self.public_key, "kinds": KINDS, "devices": len(subs),
                "on": this is not None, "this": this and this["kinds"]}  # fmt: skip

    # -- sending
    def _vapid(self, endpoint: str) -> str:
        u = urlsplit(endpoint)
        head = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
        claims = {"aud": f"{u.scheme}://{u.netloc}", "exp": int(self.clock()) + 12 * 3600,
                  "sub": os.getenv("APEX_VAPID_SUB") or "mailto:apex@example.com"}  # fmt: skip
        body = b64u(json.dumps(claims, separators=(",", ":")).encode())
        token = f"{head}.{body}"
        return f"vapid t={token}.{b64u(sign(self._key(), token.encode()))}, k={self.public_key}"

    def send_one(self, sub: dict, message: dict, urgent: bool = False) -> int:
        """Send to one device: the push service's status code, 0 when it couldn't be reached."""
        data = encrypt(
            json.dumps(message).encode(), unb64u(sub["keys"]["p256dh"]), unb64u(sub["keys"]["auth"])
        )
        headers = {"Authorization": self._vapid(sub["endpoint"]), "Content-Encoding": "aes128gcm",
                   "Content-Type": "application/octet-stream", "TTL": str(24 * 3600),
                   "Urgency": "high" if urgent else "normal"}  # fmt: skip
        return self._post(sub["endpoint"], data, headers)

    def send(self, who: str | list[str], title: str, text: str, kind: str = "alert", urgent: bool = False,
             url: str = "/", only: str | None = None) -> int:  # fmt: skip
        """Send to every device of these people that wants this kind (or to the one device `only`).
        How many took it. Devices the push service says are gone are forgotten."""
        people = [who] if isinstance(who, str) else list(who)
        targets = [(p, s) for p in people for s in list(self.subs.get(p, []))
                   if (s["endpoint"] == only if only else s["kinds"].get(kind, True))]  # fmt: skip
        msg = {
            "title": title,
            "body": text,
            "url": url,
            "tag": f"apex-{kind}-{int(self.clock())}",
            "urgent": urgent,
        }
        ok, self.last = 0, []
        for p, s in targets:
            try:
                code = self.send_one(s, msg, urgent)
            except Exception:  # noqa: BLE001 - a lost notification must not stop anything
                log.warning("push failed", exc_info=True)
                continue
            self.last.append(code)
            if code in (404, 410):  # the phone unsubscribed or the app was removed
                self.unsubscribe(p, s["endpoint"])
            elif 200 <= code < 300:
                ok += 1
            else:
                log.warning("push refused (%s) by %s", code, urlsplit(s["endpoint"]).hostname)
        return ok

    def send_later(self, *args, **kw) -> None:
        """The same as send, on its own thread, so a slow push service never holds up APEX."""
        threading.Thread(target=self.send, args=args, kwargs=kw, daemon=True).start()


_warmed: set[str] = set()


def _warm_windows_roots(host: str) -> bool:
    """Windows adds a root certificate to its store only when one of its own programs first needs it, and
    Python reads that store as it is. Apple's push service was refused as "unable to get local issuer
    certificate" until Windows itself had connected there once, so let Windows connect once, then retry."""
    if os.name != "nt" or host in _warmed:
        return False
    _warmed.add(host)
    import subprocess

    cmd = f"try {{ Invoke-WebRequest -UseBasicParsing -Method Head 'https://{host}/' -TimeoutSec 15 | Out-Null }} catch {{}}"
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], timeout=30,
                       capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # fmt: skip
    except Exception:  # noqa: BLE001
        return False
    return True


def _post(url: str, data: bytes, headers: dict, retry: bool = True) -> int:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        # A fresh TLS context each time: urllib's shared one reads Windows' certificates once, at the first
        # request, so a root Windows added later (see _warm_windows_roots) would never be seen.
        with urllib.request.urlopen(req, timeout=15, context=ssl.create_default_context()) as r:  # noqa: S310
            return r.status
    except urllib.error.HTTPError as e:
        log.warning("push service answered %s: %s", e.code, e.read()[:200])
        return e.code
    except urllib.error.URLError as e:
        if (
            retry
            and "CERTIFICATE_VERIFY_FAILED" in str(e.reason)
            and _warm_windows_roots(urlsplit(url).hostname or "")
        ):
            return _post(url, data, headers, retry=False)
        log.warning("push service unreachable: %s", e.reason)
        return 0
    except OSError as e:
        log.warning("push service unreachable: %s", e)
        return 0


def link_for(title: str, text: str) -> str:
    """Where tapping the notification opens APEX: the market's chart, the Challenge page or the Account page."""
    t = f"{title} {text}".lower()
    if "algo trading" in t:
        return "/?view=account"
    if "challenge" in title.lower():
        return "/?view=challenge"
    m = re.match(r"\s*([A-Z][A-Z0-9]{2,11})\b", text or "")
    return f"/?sym={m.group(1)}&view=chart" if m else "/"


def kind_of(title: str) -> str:
    """Which switch an owner alert falls under, from its title (apex.owner_alerts)."""
    if "bot" in title.lower():
        return "trade"
    if "price alert" in title.lower() or "practice" in title.lower():
        return "alert"
    return "warn"
