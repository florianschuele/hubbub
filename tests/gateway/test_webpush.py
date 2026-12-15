"""Web Push encryption and VAPID, checked against RFC 8291 and RFC 8292."""

from __future__ import annotations

import json

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
import pytest

from custom_components.hubbub.gateway import webpush
from custom_components.hubbub.gateway.webpush import (
    Subscription,
    b64url,
    build_request,
    check_endpoint,
    encrypt,
    generate_vapid_key,
    unb64url,
    vapid_authorization,
    vapid_public_key,
)
from tests.push_receiver import PushReceiver, receiver_from_private

# RFC 8291, section 5 and appendix A
RFC_PLAINTEXT = b"When I grow up, I want to be a watermelon"
RFC_UA_PRIVATE = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"
RFC_UA_PUBLIC = (
    "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
)
RFC_AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
RFC_AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
RFC_SALT = "DGv6ra1nlYgDCS1FRnbzlw"
RFC_BODY = (
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27ml"
    "mlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPT"
    "pK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
)


def test_encryption_matches_rfc_8291_example() -> None:
    subscription = Subscription("https://push.example.net/push/x", RFC_UA_PUBLIC, RFC_AUTH)
    sender = ec.derive_private_key(int.from_bytes(unb64url(RFC_AS_PRIVATE)), ec.SECP256R1())
    body = encrypt(RFC_PLAINTEXT, subscription, salt=unb64url(RFC_SALT), sender=sender)
    assert b64url(body) == RFC_BODY
    receiver = receiver_from_private(RFC_UA_PRIVATE, RFC_AUTH, subscription.endpoint)
    assert receiver.decrypt(unb64url(RFC_BODY)) == RFC_PLAINTEXT


def test_every_message_is_encrypted_afresh() -> None:
    receiver = PushReceiver()
    subscription = Subscription.parse(receiver.subscription())
    first, second = encrypt(b"hello", subscription), encrypt(b"hello", subscription)
    assert first != second
    assert receiver.decrypt(first) == receiver.decrypt(second) == b"hello"
    other = PushReceiver()
    with pytest.raises(InvalidTag):
        other.decrypt(first)
    with pytest.raises(ValueError, match="payload_too_large"):
        encrypt(b"x" * 4000, subscription)


def _verify_jwt(token: str, public: str) -> dict[str, object]:
    header, claims, signature = token.split(".")
    raw = unb64url(signature)
    key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64url(public))
    key.verify(
        encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:])),
        f"{header}.{claims}".encode(),
        ec.ECDSA(hashes.SHA256()),
    )
    assert json.loads(unb64url(header)) == {"typ": "JWT", "alg": "ES256"}
    return json.loads(unb64url(claims))


def test_vapid_header_is_a_valid_es256_token() -> None:
    private = generate_vapid_key()
    public = vapid_public_key(private)
    assert len(unb64url(public)) == 65 and unb64url(public)[0] == 4
    value = vapid_authorization("https://fcm.googleapis.com/fcm/send/abc", private, now=1000)
    assert value.startswith("vapid t=")
    token, key = value.removeprefix("vapid t=").split(", k=")
    assert key == public
    claims = _verify_jwt(token, public)
    assert claims == {
        "aud": "https://fcm.googleapis.com",
        "exp": 1000 + 12 * 3600,
        "sub": webpush.VAPID_SUBJECT,
    }
    with pytest.raises(InvalidSignature):
        _verify_jwt(token, vapid_public_key(generate_vapid_key()))


@pytest.mark.parametrize(
    "url",
    [
        "https://fcm.googleapis.com/fcm/send/abc",
        "https://updates.push.services.mozilla.com/wpush/v2/abc",
        "https://web.push.apple.com/QH4",
        "https://wns2-par02p.notify.windows.com/w/?token=abc",
    ],
)
def test_push_services_are_accepted(url: str) -> None:
    assert check_endpoint(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "http://fcm.googleapis.com/fcm/send/abc",
        "https://192.168.1.1/fcm/send",
        "https://homeassistant.local:8123/api/",
        "https://fcm.googleapis.com.evil.example/x",
        "https://evilpush.apple.com/x",
        "https://user:pw@fcm.googleapis.com/x",
        "https://fcm.googleapis.com:8443/x",
        "https://fcm.googleapis.com/" + "a" * 1100,
        "javascript:alert(1)",
        "https://evil.example\\.push.apple.com/x",
        "https://evil.example%2f.push.apple.com/x",
        "https://evil_host.push.apple.com/x",
        "https://.push.apple.com/x",
    ],
)
def test_other_endpoints_are_refused(url: str) -> None:
    with pytest.raises(ValueError, match="invalid_endpoint"):
        check_endpoint(url)


def test_subscriptions_are_validated() -> None:
    good = PushReceiver().subscription()
    assert Subscription.parse(good).endpoint == good["endpoint"]
    for broken in (
        None,
        {**good, "extra": 1},
        {**good, "keys": {"p256dh": good["keys"]["p256dh"]}},
        {**good, "keys": {**good["keys"], "auth": b64url(b"short")}},
        {**good, "keys": {**good["keys"], "p256dh": b64url(b"\x04" + b"\x01" * 64)}},
        {**good, "endpoint": "https://example.com/push"},
    ):
        with pytest.raises(ValueError):
            Subscription.parse(broken)


def test_request_carries_ttl_urgency_and_a_safe_topic() -> None:
    receiver = PushReceiver()
    private = generate_vapid_key()
    request = build_request(
        Subscription.parse(receiver.subscription()),
        {"title": "Zahnarzt", "body": "in 30 Minuten"},
        private,
        ttl=3600,
        urgency="high",
        topic="event:01ABC/2026-12-15T08:00",
    )
    assert request.url == receiver.endpoint
    assert request.headers["TTL"] == "3600"
    assert request.headers["Urgency"] == "high"
    assert request.headers["Content-Encoding"] == "aes128gcm"
    assert request.headers["Topic"] == "event01ABC2026-12-15T0800"
    assert receiver.message(request.body) == {"title": "Zahnarzt", "body": "in 30 Minuten"}
