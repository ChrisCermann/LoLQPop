import base64
import json
import os
import struct

from cryptography.hazmat.primitives import hashes, hmac, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from lolqpop.features.push import PushFeature
from lolqpop.notify import MultiNotifier, WebPush, WebPushNotifier
from lolqpop.notify.webpush import b64url, b64url_decode, encrypt, parse_subscription, valid_endpoint

from .fakes import make_controller

APPLE = "https://web.push.apple.com/QGxvbHFwb3A"


def _hmac(key, data):
    h = hmac.HMAC(key, hashes.SHA256())
    h.update(data)
    return h.finalize()


def browser_keys():
    """What the phone's browser creates for a subscription."""
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return key, public, os.urandom(16)


def browser_decrypt(body, ua_key, ua_public, auth):
    """Decryption as the receiving browser does it (RFC 8291 / 8188)."""
    salt, rs, idlen = body[:16], struct.unpack("!I", body[16:20])[0], body[20]
    as_public = body[21 : 21 + idlen]
    assert rs == 4096
    shared = ua_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public))
    ikm = _hmac(_hmac(auth, shared), b"WebPush: info\x00" + ua_public + as_public + b"\x01")
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]
    plain = AESGCM(cek).decrypt(nonce, body[21 + idlen :], None)
    assert plain.endswith(b"\x02")
    return plain[:-1]


def subscription(endpoint=APPLE):
    key, public, auth = browser_keys()
    return {"endpoint": endpoint, "keys": {"p256dh": b64url(public), "auth": b64url(auth)}}, key


def test_encrypted_message_can_be_read_by_the_browser():
    key, public, auth = browser_keys()
    body = encrypt(b'{"title":"Match gefunden!"}', public, auth)
    assert browser_decrypt(body, key, public, auth) == b'{"title":"Match gefunden!"}'


def test_vapid_header_is_signed_with_the_public_key(tmp_path):
    push = WebPush(tmp_path)
    header = push.vapid_header(APPLE, now=1_000_000)
    token, k = header.removeprefix("vapid t=").split(", k=")
    assert k == push.public_key
    head, claims, sig = token.split(".")
    assert json.loads(b64url_decode(claims)) == {"aud": "https://web.push.apple.com", "exp": 1_000_000 + 12 * 3600,
                                                 "sub": "https://github.com/ChrisCermann/LoLQPop"}
    raw = b64url_decode(sig)
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b64url_decode(k))
    public.verify(der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))  # raises if wrong


def test_only_real_push_services_are_accepted():
    assert valid_endpoint(APPLE)
    assert valid_endpoint("https://fcm.googleapis.com/fcm/send/abc")
    for bad in ("http://web.push.apple.com/x", "https://192.168.0.1/x", "https://evil.example/web.push.apple.com", 5):
        assert not valid_endpoint(bad)
    sub, _ = subscription()
    assert parse_subscription(sub) == sub
    assert parse_subscription({**sub, "keys": {"p256dh": "AAAA", "auth": sub["keys"]["auth"]}}) is None


def test_subscriptions_are_stored_and_key_kept(tmp_path):
    push = WebPush(tmp_path)
    sub, _ = subscription()
    assert push.subscribe(sub) and push.subscribe(sub) and push.count == 1
    again = WebPush(tmp_path)  # restart of LoLQPop
    assert again.count == 1 and again.public_key == push.public_key and again.has(APPLE)
    again.unsubscribe(APPLE)
    assert WebPush(tmp_path).count == 0


class FakeResponse:
    def __init__(self, status):
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def text(self):
        return ""


class FakeSession:
    def __init__(self, status):
        self.status = status
        self.posts = []

    def post(self, url, data, headers, timeout):
        self.posts.append((url, data, headers))
        return FakeResponse(self.status)


async def test_send_one_and_expired_subscription(tmp_path):
    push = WebPush(tmp_path)
    sub, key = subscription()
    push.subscribe(sub)
    session = FakeSession(201)
    assert await push._send_one(session, push._subs[0], b'{"title":"x"}', urgent=True)
    url, body, headers = session.posts[0]
    assert url == APPLE and headers["Content-Encoding"] == "aes128gcm" and headers["Urgency"] == "high"
    assert browser_decrypt(body, key, b64url_decode(sub["keys"]["p256dh"]), b64url_decode(sub["keys"]["auth"])) == b'{"title":"x"}'
    # 410 Gone: the phone dropped the subscription, so does LoLQPop
    assert not await push._send_one(FakeSession(410), push._subs[0], b"{}", urgent=False)
    assert push.count == 0


async def test_push_feature_actions(tmp_path):
    push = WebPush(tmp_path)
    sent = []

    async def fake_send(title, body, urgent=False, tag=""):
        sent.append((title, body))
        return push.count

    push.send = fake_send
    controller, _, _ = make_controller()
    controller.context.notifier = MultiNotifier(WebPushNotifier(push))
    feature = controller.features.get("push") or controller.add_feature(PushFeature)
    assert feature.state()["available"] is False  # no HTTPS server yet
    feature.https_url = "https://192.168.0.2:8767"
    state = feature.state()
    assert state["available"] and state["public_key"] == push.public_key and state["devices"] == 0

    sub, _ = subscription()
    assert (await controller.run_action("push", "subscribe", {"subscription": sub}))["ok"] is True
    assert (await controller.run_action("push", "subscribe", {"subscription": {"endpoint": "https://evil.example/"}}))["ok"] is False
    assert (await controller.run_action("push", "status", {"endpoint": APPLE})) == {"ok": True, "data": True}
    assert (await controller.run_action("push", "test", {})) == {"ok": True, "data": 1}
    assert (await controller.run_action("push", "unsubscribe", {"endpoint": APPLE}))["ok"] is True
    assert (await controller.run_action("push", "test", {}))["ok"] is False  # nobody left
    assert len(sent) == 2


async def test_notifications_go_to_all_channels(tmp_path):
    calls = []

    class Channel:
        async def ready_check(self, auto_accept):
            calls.append(auto_accept)

    class Broken:
        async def ready_check(self, auto_accept):
            raise RuntimeError("down")

    await MultiNotifier(Broken(), Channel()).ready_check(False)
    assert calls == [False]  # one failing channel does not stop the others


def test_b64url_roundtrip():
    data = os.urandom(65)
    assert b64url_decode(b64url(data)) == data
    assert "=" not in b64url(data) and base64.urlsafe_b64encode(data).rstrip(b"=").decode() == b64url(data)
