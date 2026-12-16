"""A Python stand-in for the phone: key pair and signed requests."""

from __future__ import annotations

import base64
import secrets
import time
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from custom_components.hubbub.gateway.pairing import pairing_key, phone_proof, server_proof
from custom_components.hubbub.gateway.signature import b64url_decode, canonical


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class TestDevice:
    """Signs requests like the app does with WebCrypto."""

    __test__ = False

    def __init__(self, host: str) -> None:
        self.host = host
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.public_key = b64(
            self.key.public_key().public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        )
        self.device_id: str | None = None

    def pair_body(
        self, credential: str, via: str = "secret", name: str = "Anna's phone"
    ) -> dict[str, Any]:
        """What the app sends to /pair: a proof of the credential, not the credential."""
        key = pairing_key(credential, via, b64url_decode(self.public_key))
        proof = phone_proof(key, b64url_decode(self.public_key))
        return {"via": via, "proof": proof, "public_key": self.public_key, "name": name}

    def server_proof(self, credential: str, via: str, device_id: str) -> str:
        """What Home Assistant must answer."""
        key = pairing_key(credential, via, b64url_decode(self.public_key))
        return server_proof(key, device_id, b64url_decode(self.public_key))

    def sign(
        self,
        method: str,
        path: str,
        body: bytes = b"",
        *,
        timestamp: int | None = None,
        nonce: str | None = None,
        host: str | None = None,
        device_id: str | None = None,
    ) -> dict[str, Any]:
        ts = str(timestamp if timestamp is not None else int(time.time() * 1000))
        nonce = nonce or b64(secrets.token_bytes(16))
        message = canonical(host or self.host, method, path, ts, nonce, body)
        r, s = decode_dss_signature(self.key.sign(message, ec.ECDSA(hashes.SHA256())))
        return {
            "X-Hubbub-Device": device_id or self.device_id or "",
            "X-Hubbub-Timestamp": ts,
            "X-Hubbub-Nonce": nonce,
            "X-Hubbub-Signature": b64(r.to_bytes(32) + s.to_bytes(32)),
        }
