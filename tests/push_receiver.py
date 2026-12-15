"""A Python stand-in for a browser's push subscription: decrypts what Hubbub sends."""

from __future__ import annotations

import json
import os
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from custom_components.hubbub.gateway.webpush import b64url, unb64url


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def _raw(key: ec.EllipticCurvePublicKey) -> bytes:
    n = key.public_numbers()
    return b"\x04" + n.x.to_bytes(32, "big") + n.y.to_bytes(32, "big")


class PushReceiver:
    """Holds the private half of a subscription, like the browser does."""

    def __init__(
        self,
        endpoint: str = "https://fcm.googleapis.com/fcm/send/abc123",
        key: ec.EllipticCurvePrivateKey | None = None,
        auth: bytes | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.key = key or ec.generate_private_key(ec.SECP256R1())
        self.auth = auth or os.urandom(16)

    def subscription(self) -> dict[str, Any]:
        """What PushSubscription.toJSON() gives the app."""
        return {
            "endpoint": self.endpoint,
            "expirationTime": None,
            "keys": {"p256dh": b64url(_raw(self.key.public_key())), "auth": b64url(self.auth)},
        }

    def decrypt(self, body: bytes) -> bytes:
        """Undo RFC 8291/8188 encryption of one single-record message."""
        salt, idlen = body[:16], body[20]
        as_public_raw = body[21 : 21 + idlen]
        ciphertext = body[21 + idlen :]
        as_public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public_raw)
        ecdh = self.key.exchange(ec.ECDH(), as_public)
        key_info = b"WebPush: info\x00" + _raw(self.key.public_key()) + as_public_raw
        ikm = _hkdf(self.auth, ecdh, key_info, 32)
        cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
        nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
        record = AESGCM(cek).decrypt(nonce, ciphertext, None)
        assert record.endswith(b"\x02"), "the single record must be marked as the last"
        return record[:-1]

    def message(self, body: bytes) -> dict[str, Any]:
        """The decrypted JSON message."""
        return json.loads(self.decrypt(body))


def receiver_from_private(private: str, auth: str, endpoint: str) -> PushReceiver:
    """A receiver with fixed keys (the RFC's example)."""
    key = ec.derive_private_key(int.from_bytes(unb64url(private), "big"), ec.SECP256R1())
    return PushReceiver(endpoint, key, unb64url(auth))
