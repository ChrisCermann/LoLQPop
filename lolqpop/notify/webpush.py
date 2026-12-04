"""Web Push: notifications straight to the phone's browser / home screen app.

The phone subscribes in the app (only possible over HTTPS) and gets an endpoint
at its push service (Apple, Google, Mozilla). LoLQPop encrypts each message for
that subscription (RFC 8291, aes128gcm) and signs the request with its own
VAPID key (RFC 8292). No account or extra app is needed.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import struct
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from cryptography.hazmat.primitives import hashes, hmac, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .ntfy import EventNotifier
from .tls import client_ssl_context

log = logging.getLogger(__name__)

VAPID_KEY_FILE = "vapid.key"
SUBSCRIPTIONS_FILE = "push-subscriptions.json"
# Contact for the push services (required by Apple); the public project page, no personal address
VAPID_SUBJECT = "https://github.com/ChrisCermann/LoLQPop"
# Only real push services, so the PC never posts to arbitrary addresses
PUSH_HOSTS = ("web.push.apple.com", "fcm.googleapis.com", "updates.push.services.mozilla.com")
PUSH_HOST_SUFFIXES = (".push.apple.com", ".googleapis.com", ".notify.windows.com", ".push.services.mozilla.com")
MAX_SUBSCRIPTIONS = 10
RECORD_SIZE = 4096


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _hmac(key: bytes, data: bytes) -> bytes:
    h = hmac.HMAC(key, hashes.SHA256())
    h.update(data)
    return h.finalize()


def encrypt(payload: bytes, ua_public: bytes, auth_secret: bytes, salt: bytes | None = None,
            server_key: ec.EllipticCurvePrivateKey | None = None) -> bytes:
    """Encrypt one message for a subscription (RFC 8291 with RFC 8188 aes128gcm, single record)."""
    salt = salt or os.urandom(16)
    server_key = server_key or ec.generate_private_key(ec.SECP256R1())
    as_public = server_key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    shared = server_key.exchange(ec.ECDH(), ua_key)
    prk_key = _hmac(auth_secret, shared)
    ikm = _hmac(prk_key, b"WebPush: info\x00" + ua_public + as_public + b"\x01")
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]
    ciphertext = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)  # 0x02: last (only) record
    header = salt + struct.pack("!IB", RECORD_SIZE, len(as_public)) + as_public
    return header + ciphertext


def valid_endpoint(endpoint: Any) -> bool:
    if not isinstance(endpoint, str) or len(endpoint) > 1000:
        return False
    parts = urlsplit(endpoint)
    host = parts.hostname or ""
    return parts.scheme == "https" and (host in PUSH_HOSTS or host.endswith(PUSH_HOST_SUFFIXES))


def parse_subscription(data: Any) -> dict[str, Any] | None:
    """The browser's PushSubscription.toJSON(), checked."""
    if not isinstance(data, dict) or not valid_endpoint(data.get("endpoint")):
        return None
    keys = data.get("keys")
    if not isinstance(keys, dict):
        return None
    try:
        p256dh, auth = b64url_decode(str(keys.get("p256dh", ""))), b64url_decode(str(keys.get("auth", "")))
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p256dh)
    except (ValueError, TypeError):
        return None
    if len(auth) != 16:
        return None
    return {"endpoint": data["endpoint"], "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]}}


class WebPush:
    """VAPID key, stored subscriptions and sending."""

    def __init__(self, folder: Path, click_url: str = "/") -> None:
        self._folder = folder
        self._click_url = click_url
        self._lock = threading.Lock()
        self._key = self._load_or_create_key()
        self._subs: list[dict[str, Any]] = self._load_subscriptions()

    # --- storage ------------------------------------------------------------

    def _load_or_create_key(self) -> ec.EllipticCurvePrivateKey:
        path = self._folder / VAPID_KEY_FILE
        if path.exists():
            try:
                key = serialization.load_pem_private_key(path.read_bytes(), password=None)
                if isinstance(key, ec.EllipticCurvePrivateKey):
                    return key
            except ValueError:
                pass
            log.warning("VAPID key is broken, creating a new one (phones have to subscribe again)")
        self._folder.mkdir(parents=True, exist_ok=True)
        key = ec.generate_private_key(ec.SECP256R1())
        path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        return key

    def _load_subscriptions(self) -> list[dict[str, Any]]:
        try:
            data = json.loads((self._folder / SUBSCRIPTIONS_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(data, list):
            return []
        return [s for s in (parse_subscription(d) for d in data) if s]

    def _save(self) -> None:
        path = self._folder / SUBSCRIPTIONS_FILE
        try:
            path.write_text(json.dumps(self._subs, indent=1), encoding="utf-8")
        except OSError as exc:
            log.warning("Could not save push subscriptions: %s", exc)

    @property
    def public_key(self) -> str:
        """applicationServerKey for pushManager.subscribe()."""
        raw = self._key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        return b64url(raw)

    @property
    def count(self) -> int:
        return len(self._subs)

    def has(self, endpoint: str) -> bool:
        return any(s["endpoint"] == endpoint for s in self._subs)

    def subscribe(self, data: Any) -> bool:
        sub = parse_subscription(data)
        if sub is None:
            return False
        with self._lock:
            self._subs = [s for s in self._subs if s["endpoint"] != sub["endpoint"]] + [sub]
            del self._subs[:-MAX_SUBSCRIPTIONS]  # oldest devices drop out
            self._save()
        log.info("Push subscription added (%d devices)", len(self._subs))
        return True

    def unsubscribe(self, endpoint: str) -> None:
        with self._lock:
            before = len(self._subs)
            self._subs = [s for s in self._subs if s["endpoint"] != endpoint]
            if len(self._subs) != before:
                self._save()
                log.info("Push subscription removed (%d devices)", len(self._subs))

    # --- sending --------------------------------------------------------------

    def vapid_header(self, endpoint: str, now: float | None = None) -> str:
        parts = urlsplit(endpoint)
        claims = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int((now or time.time()) + 12 * 3600), "sub": VAPID_SUBJECT}
        header = b64url(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
        body = b64url(json.dumps(claims, separators=(",", ":")).encode())
        signing_input = f"{header}.{body}".encode()
        r, s = decode_dss_signature(self._key.sign(signing_input, ec.ECDSA(hashes.SHA256())))
        token = f"{header}.{body}.{b64url(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
        return f"vapid t={token}, k={self.public_key}"

    async def send(self, title: str, body: str, urgent: bool = False, tag: str = "") -> int:
        """Send to all subscribed devices; returns how many accepted it."""
        if not self._subs:
            return 0
        message = json.dumps({"title": title, "body": body, "url": self._click_url, "tag": tag}).encode()
        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=client_ssl_context())) as session:
            results = await asyncio.gather(*(self._send_one(session, sub, message, urgent) for sub in list(self._subs)))
        return sum(results)

    async def _send_one(self, session: aiohttp.ClientSession, sub: dict[str, Any], message: bytes, urgent: bool) -> bool:
        endpoint = sub["endpoint"]
        data = encrypt(message, b64url_decode(sub["keys"]["p256dh"]), b64url_decode(sub["keys"]["auth"]))
        headers = {
            "Authorization": self.vapid_header(endpoint),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": "60",  # a match found 2 minutes ago is no news anymore
            "Urgency": "high" if urgent else "normal",
        }
        try:
            async with session.post(endpoint, data=data, headers=headers, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status in (404, 410):  # subscription expired or revoked on the phone
                    self.unsubscribe(endpoint)
                    return False
                if resp.status >= 400:
                    log.warning("Push service answered HTTP %s: %s", resp.status, (await resp.text())[:200])
                    return False
                return True
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            log.warning("Web push failed: %s", exc)
            return False


class WebPushNotifier(EventNotifier):
    """Same texts as ntfy, delivered as web push to the subscribed phones."""

    def __init__(self, push: WebPush, enabled: bool = True) -> None:
        self.push = push
        self.enabled = enabled

    async def send(self, title: str, message: str, priority: int = 3, tags: list[str] | None = None) -> bool:
        if not self.enabled:
            return False
        # the same tag replaces an older notification of that kind on the phone
        return await self.push.send(title, message, urgent=priority >= 4, tag=(tags or [""])[0]) > 0
