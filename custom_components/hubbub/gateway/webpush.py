"""Web Push: message encryption (RFC 8291) and VAPID (RFC 8292).

Hubbub sends notifications to paired phones through the push service of
their browser (Google, Apple, Mozilla, Microsoft). The payload is encrypted
for the phone, so the push service learns only when and how much, never what.

Kept free of Home Assistant imports, like the rest of the gateway. Sending
the HTTP request is left to the caller.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import os
import re
import time
from typing import Any
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

# The push services of the browsers Hubbub supports. Subscriptions pointing
# anywhere else are refused, so a device cannot make Home Assistant send
# requests into the home network (or anywhere else).
PUSH_HOSTS = ("fcm.googleapis.com",)
PUSH_HOST_SUFFIXES = (".push.services.mozilla.com", ".push.apple.com", ".notify.windows.com")

# Push services accept 4096 octets; the encryption adds 103.
MAX_PAYLOAD = 3800
RECORD_SIZE = 4096
VAPID_LIFETIME = 12 * 3600  # at most 24 hours (RFC 8292, section 2)
# A contact for push services, as RFC 8292 asks for. Points to the project,
# never to a household.
VAPID_SUBJECT = "https://github.com/florianschuele/hubbub"


def b64url(data: bytes) -> str:
    """Base64url without padding."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64url(text: str) -> bytes:
    """Decode base64url with or without padding."""
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _raw_public(key: ec.EllipticCurvePublicKey) -> bytes:
    numbers = key.public_numbers()
    return b"\x04" + numbers.x.to_bytes(32, "big") + numbers.y.to_bytes(32, "big")


def _load_raw_public(data: bytes) -> ec.EllipticCurvePublicKey:
    if len(data) != 65 or data[0] != 4:
        raise ValueError("invalid_key")
    return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), data)


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


# ------------------------------------------------------------------ the keys


def generate_vapid_key() -> str:
    """A new application server key: the private value, base64url."""
    key = ec.generate_private_key(ec.SECP256R1())
    return b64url(key.private_numbers().private_value.to_bytes(32, "big"))


def _vapid_private(private: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(unb64url(private), "big"), ec.SECP256R1())


def vapid_public_key(private: str) -> str:
    """The public half, as browsers want it for ``applicationServerKey``."""
    return b64url(_raw_public(_vapid_private(private).public_key()))


# ------------------------------------------------------------ subscriptions


@dataclass(frozen=True)
class Subscription:
    """Where and for whom to encrypt: what the browser's PushSubscription says."""

    endpoint: str
    p256dh: str  # the browser's public key, base64url, uncompressed point
    auth: str  # 16 random octets, base64url

    @classmethod
    def parse(cls, data: Any) -> Subscription:
        """Validate a subscription a device sent (PushSubscription.toJSON())."""
        if not isinstance(data, dict) or set(data) - {"endpoint", "keys", "expirationTime"}:
            raise ValueError("invalid_subscription")
        keys = data.get("keys")
        endpoint = data.get("endpoint")
        if not isinstance(endpoint, str) or not isinstance(keys, dict):
            raise ValueError("invalid_subscription")
        p256dh, auth = keys.get("p256dh"), keys.get("auth")
        if not isinstance(p256dh, str) or not isinstance(auth, str):
            raise ValueError("invalid_subscription")
        check_endpoint(endpoint)
        try:
            _load_raw_public(unb64url(p256dh))
            secret = unb64url(auth)
        except (ValueError, TypeError) as err:
            raise ValueError("invalid_subscription") from err
        if len(secret) != 16:
            raise ValueError("invalid_subscription")
        return cls(endpoint, b64url(unb64url(p256dh)), b64url(secret))


_HOST_RE = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+")


def check_endpoint(url: str) -> str:
    """Accept only HTTPS URLs of the known push services."""
    if len(url) > 1024:
        raise ValueError("invalid_endpoint")
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if (
        not _HOST_RE.fullmatch(host)
        or parts.scheme != "https"
        or parts.username
        or parts.password
        or parts.port not in (None, 443)
        or not (host in PUSH_HOSTS or host.endswith(PUSH_HOST_SUFFIXES))
    ):
        raise ValueError("invalid_endpoint")
    return url


# -------------------------------------------------------------- encryption


def encrypt(
    plaintext: bytes,
    subscription: Subscription,
    *,
    salt: bytes | None = None,
    sender: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    """The aes128gcm body for one push message (RFC 8291, RFC 8188).

    ``salt`` and ``sender`` are random for every message; tests pass them in
    to reproduce the RFC's example.
    """
    if len(plaintext) > MAX_PAYLOAD:
        raise ValueError("payload_too_large")
    salt = salt if salt is not None else os.urandom(16)
    sender = sender if sender is not None else ec.generate_private_key(ec.SECP256R1())
    ua_public_raw = unb64url(subscription.p256dh)
    ua_public = _load_raw_public(ua_public_raw)
    as_public_raw = _raw_public(sender.public_key())

    ecdh_secret = sender.exchange(ec.ECDH(), ua_public)
    key_info = b"WebPush: info\x00" + ua_public_raw + as_public_raw
    ikm = _hkdf(unb64url(subscription.auth), ecdh_secret, key_info, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)

    # one record; 0x02 marks it as the last one
    ciphertext = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
    header = salt + RECORD_SIZE.to_bytes(4, "big") + bytes([len(as_public_raw)]) + as_public_raw
    return header + ciphertext


# ------------------------------------------------------------------- VAPID


def vapid_authorization(endpoint: str, private: str, now: float | None = None) -> str:
    """The ``Authorization`` header value that identifies Hubbub to the push service."""
    parts = urlsplit(endpoint)
    claims = {
        "aud": f"{parts.scheme}://{parts.netloc}",
        "exp": int((now if now is not None else time.time()) + VAPID_LIFETIME),
        "sub": VAPID_SUBJECT,
    }
    header = {"typ": "JWT", "alg": "ES256"}
    signing_input = (
        b64url(json.dumps(header, separators=(",", ":")).encode())
        + "."
        + b64url(json.dumps(claims, separators=(",", ":")).encode())
    )
    key = _vapid_private(private)
    r, s = decode_dss_signature(key.sign(signing_input.encode(), ec.ECDSA(hashes.SHA256())))
    signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    token = f"{signing_input}.{b64url(signature)}"
    return f"vapid t={token}, k={vapid_public_key(private)}"


@dataclass(frozen=True)
class PushRequest:
    """An HTTP request for the caller to send."""

    url: str
    headers: dict[str, str]
    body: bytes


def build_request(
    subscription: Subscription,
    message: dict[str, Any],
    private: str,
    *,
    ttl: int,
    urgency: str = "normal",
    topic: str | None = None,
    now: float | None = None,
) -> PushRequest:
    """Encrypt ``message`` (as JSON) for one subscription."""
    payload = json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode()
    headers = {
        "TTL": str(ttl),
        "Urgency": urgency,
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "Authorization": vapid_authorization(subscription.endpoint, private, now),
    }
    if topic := re.sub(r"[^A-Za-z0-9_-]", "", topic or "")[:32]:
        # replaces a not yet delivered message with the same topic
        headers["Topic"] = topic
    return PushRequest(subscription.endpoint, headers, encrypt(payload, subscription))
