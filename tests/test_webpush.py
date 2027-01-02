import json

import pytest

from apex import webpush as wp

# The worked example in RFC 8291, section 5 (Message Encryption for Web Push).
RFC = {
    "plaintext": b"When I grow up, I want to be a watermelon",
    "as_private": "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw",
    "as_public": "BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8",
    "ua_public": "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
    "auth": "BTBZMqHH6r4Tts7J_aSIgg",
    "salt": "DGv6ra1nlYgDCS1FRnbzlw",
    "body": "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wE"
    "qKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN",
}


def test_aes_gcm_matches_the_standard_test_vectors():
    # NIST GCM test cases 2 and 3 (McGrew & Viega)
    assert wp.aes_gcm_encrypt(bytes(16), bytes(12), bytes(16)).hex() == (
        "0388dace60b6a392f328c2b971b2fe78" + "ab6e47d42cec13bdf53a67b21257bddf"
    )
    key = bytes.fromhex("feffe9928665731c6d6a8f9467308308")
    iv = bytes.fromhex("cafebabefacedbaddecaf888")
    pt = bytes.fromhex(
        "d9313225f88406e5a55909c5aff5269a86a7a9531534f7da2e4c303d8a318a721c3c0c95956809532fcf0e2449a6b525"
        "b16aedf5aa0de657ba637b391aafd255"
    )
    assert wp.aes_gcm_encrypt(key, iv, pt).hex() == (
        "42831ec2217774244b7221b784d0d49ce3aa212f2c02a4e035c17e2329aca12e21d514b25466931c7d8f6a5aac84aa05"
        "1ba30b396a0aac973d58e091473f5985" + "4d5c2af327cd64a62cf35abd2ba6fab4"
    )


def test_the_message_is_encrypted_exactly_as_rfc_8291_shows():
    private = int.from_bytes(wp.unb64u(RFC["as_private"]), "big")
    assert wp.b64u(wp.public_bytes(private)) == RFC["as_public"]
    body = wp.encrypt(RFC["plaintext"], wp.unb64u(RFC["ua_public"]), wp.unb64u(RFC["auth"]), private,
                      wp.unb64u(RFC["salt"]))  # fmt: skip
    assert wp.b64u(body) == RFC["body"]


def test_the_signature_verifies_and_a_changed_message_does_not():
    k = wp.new_private()
    pub = wp.public_bytes(k)
    sig = wp.sign(k, b"hello")
    assert len(sig) == 64 and wp.verify(pub, b"hello", sig) and not wp.verify(pub, b"hellp", sig)


def _sub(n=1):
    ua = wp.public_bytes(wp.new_private())
    return {"endpoint": f"https://web.push.apple.com/QGuQyavXutnMH{n}", "keys": {"p256dh": wp.b64u(ua),
            "auth": wp.b64u(bytes(range(16)))}}  # fmt: skip


def test_each_person_gets_only_their_own_and_gone_devices_are_forgotten(tmp_path):
    sent = []
    codes = {"https://web.push.apple.com/QGuQyavXutnMH2": 410}

    def post(url, data, headers):
        sent.append((url, headers))
        return codes.get(url, 201)

    push = wp.WebPush(tmp_path / "push.json", tmp_path / "keys" / "vapid.json", post=post)
    push.subscribe("owner", _sub(1))
    push.subscribe("owner", _sub(2), kinds={"trade": False})
    push.subscribe("guest", _sub(3))
    assert push.send("owner", "APEX", "Challenge: daily loss close", kind="warn", urgent=True) == 1
    assert [u[-1] for u, _ in sent] == ["1", "2"]  # never the guest's phone
    assert len(push.subs["owner"]) == 1 and push.last == [201, 410]  # the 410 one was dropped
    assert sent[0][1]["Urgency"] == "high" and sent[0][1]["Content-Encoding"] == "aes128gcm"
    auth = sent[0][1]["Authorization"]
    token, k = auth.removeprefix("vapid t=").split(", k=")
    head, claims, sig = token.split(".")
    assert json.loads(wp.unb64u(claims))["aud"] == "https://web.push.apple.com"
    assert wp.verify(wp.unb64u(k), f"{head}.{claims}".encode(), wp.unb64u(sig))
    sent.clear()
    push.subscribe("owner", _sub(4), kinds={"trade": False})
    assert push.send("owner", "APEX bot", "XAUUSD closed", kind="trade") == 1 and len(sent) == 1
    assert json.loads((tmp_path / "keys" / "vapid.json").read_text())["private"]  # kept for the next start
    assert wp.WebPush(tmp_path / "push.json", tmp_path / "keys" / "vapid.json").public_key == push.public_key


def test_a_subscription_must_point_at_a_real_push_service(tmp_path):
    push = wp.WebPush(tmp_path / "push.json", tmp_path / "vapid.json", post=lambda *a: 201)
    bad = _sub() | {"endpoint": "https://127.0.0.1:8000/api/bot"}
    with pytest.raises(ValueError):
        push.subscribe("guest", bad)
    with pytest.raises(ValueError):
        push.subscribe("guest", _sub() | {"keys": {"p256dh": "AAAA", "auth": "AAAA"}})
    assert push.subs == {}


def test_owner_alerts_reach_the_owners_phone_too(tmp_path):
    from apex.owner_alerts import OwnerAlerts

    pushed = []
    a = OwnerAlerts(tmp_path / "oa.json", send_dm=lambda t: False, topic=lambda: None)
    a.push = lambda text, title, urgent: pushed.append((text, title, urgent)) or True
    a.set_telegram(False)  # the phone gets it even with the Telegram copy off
    assert a.tell("Algo Trading is off", "APEX challenge account", urgent=True)
    assert pushed == [("Algo Trading is off", "APEX challenge account", True)]
    assert wp.kind_of("APEX challenge account") == "warn" and wp.kind_of("APEX bot") == "trade"
    assert wp.kind_of("APEX price alert") == "alert"


def _phone_reads(body: bytes, ua_private: int, auth: bytes) -> bytes:
    """What the phone does with a push (RFC 8291 in reverse): the test's own reader, tag checked."""
    import hashlib
    import hmac

    salt, as_public, data = body[:16], body[21:86], body[86:]
    h = lambda k, d: hmac.new(k, d, hashlib.sha256).digest()  # noqa: E731
    ua_public = wp.public_bytes(ua_private)
    ikm = h(h(auth, wp.ecdh(ua_private, as_public)), b"WebPush: info\0" + ua_public + as_public + b"\1")
    prk = h(salt, ikm)
    cek, nonce = h(prk, b"Content-Encoding: aes128gcm\0\1")[:16], h(prk, b"Content-Encoding: nonce\0\1")[:12]
    ct = data[:-16]
    # CTR is its own inverse: encrypting the ciphertext gives the plaintext back, and the tag must match
    plain = wp.aes_gcm_encrypt(cek, nonce, ct)[:-16]
    assert wp.aes_gcm_encrypt(cek, nonce, plain)[-16:] == data[-16:]
    assert plain.endswith(b"\2")
    return plain[:-1]


def test_a_phone_can_read_what_apex_sends_it(tmp_path):
    ua_private, auth = wp.new_private(), bytes(range(16))
    sub = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {
        "p256dh": wp.b64u(wp.public_bytes(ua_private)), "auth": wp.b64u(auth)}}  # fmt: skip
    got = []
    push = wp.WebPush(
        tmp_path / "push.json", tmp_path / "vapid.json", post=lambda u, d, h: got.append(d) or 201
    )
    push.subscribe("me", sub)
    assert push.send("me", "APEX price alert", "XAUUSD reached 4,100", kind="alert", url="/") == 1
    msg = json.loads(_phone_reads(got[0], ua_private, auth))
    assert msg["title"] == "APEX price alert" and msg["body"] == "XAUUSD reached 4,100"


def test_a_missing_windows_root_is_fetched_once_then_the_push_is_sent_again(monkeypatch):
    import urllib.error

    calls = []

    class Ok:
        status = 201

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(req, timeout, context=None):
        calls.append("post")
        if len(calls) == 1:
            raise urllib.error.URLError(
                "[SSL: CERTIFICATE_VERIFY_FAILED] unable to get local issuer certificate"
            )
        return Ok()

    monkeypatch.setattr(wp.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(wp, "_warm_windows_roots", lambda host: calls.append(host) or True)
    assert wp._post("https://web.push.apple.com/x", b"", {}) == 201
    assert calls == ["post", "web.push.apple.com", "post"]


def test_tapping_a_notification_opens_the_right_place():
    assert (
        wp.link_for("APEX price alert", "CRASH1000 reached 5,436.32. Now 5,440.1.")
        == "/?sym=CRASH1000&view=chart"
    )
    assert wp.link_for("APEX bot", "XAUUSD: closed BUY (stop loss), -12.50.") == "/?sym=XAUUSD&view=chart"
    assert wp.link_for("APEX challenge account", "Daily loss 80% used") == "/?view=challenge"
    assert wp.link_for("APEX challenge account", "Algo Trading is off in its MetaTrader") == "/?view=account"
    assert wp.link_for("APEX test", "Phone notifications from APEX work.") == "/"
