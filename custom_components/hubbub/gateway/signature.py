"""Request signatures with device keys (ECDSA P-256, see DESIGN.md 7.3).

The phone creates a non-extractable key pair with WebCrypto and sends only
the public key. Every request is signed over

    HUBBUB1 \\n host \\n METHOD \\n path \\n timestamp \\n nonce \\n sha256(body)

``host`` is the public address configured in Home Assistant, so a request
signed for one household's gateway cannot be replayed against another.
"""

from __future__ import annotations

import base64
import hashlib
import hmac

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.serialization import load_der_public_key

PREFIX = "HUBBUB1"
MAX_KEY_LEN = 200  # base64url of a P-256 SPKI is 122 characters


def b64url_decode(value: str) -> bytes:
    """Decode unpadded base64url; raises ValueError."""
    if not isinstance(value, str) or len(value) > 4096:
        raise ValueError("invalid_base64")
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (ValueError, TypeError) as err:
        raise ValueError("invalid_base64") from err


def b64url_encode(value: bytes) -> str:
    """Encode as unpadded base64url."""
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def load_public_key(spki_b64: str) -> ec.EllipticCurvePublicKey:
    """Parse and check a P-256 public key; raises ValueError."""
    if not isinstance(spki_b64, str) or len(spki_b64) > MAX_KEY_LEN:
        raise ValueError("invalid_key")
    try:
        key = load_der_public_key(b64url_decode(spki_b64))
    except (ValueError, TypeError, UnsupportedAlgorithm) as err:
        raise ValueError("invalid_key") from err
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("invalid_key")
    return key


def canonical(host: str, method: str, path: str, timestamp: str, nonce: str, body: bytes) -> bytes:
    """The exact bytes a device signs."""
    digest = hashlib.sha256(body).hexdigest()
    return "\n".join((PREFIX, host, method.upper(), path, timestamp, nonce, digest)).encode()


def verify(key: ec.EllipticCurvePublicKey, message: bytes, signature_b64: str) -> bool:
    """Check a raw r||s (IEEE P1363) signature as produced by WebCrypto."""
    try:
        raw = b64url_decode(signature_b64)
    except ValueError:
        return False
    if len(raw) != 64:
        return False
    der = encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:]))
    try:
        key.verify(der, message, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        return False
    return True


def check_digits(credential: str, spki_b64: str) -> str:
    """Four digits both phone and panel show; they differ if a key was swapped."""
    digest = hashlib.sha256(
        b"hubbub-check\0" + credential.encode() + b"\0" + b64url_decode(spki_b64)
    ).digest()
    return f"{int.from_bytes(digest[:4]) % 10000:04d}"


def constant_time_equal(a: str, b: str) -> bool:
    """Compare secrets without leaking timing."""
    return hmac.compare_digest(a.encode(), b.encode())
