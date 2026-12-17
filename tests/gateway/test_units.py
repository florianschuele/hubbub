"""Unit tests for gateway building blocks (no Home Assistant)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hubbub.gateway.pairing import Pairing
from custom_components.hubbub.gateway.ratelimit import Lockout, RateLimiter
from custom_components.hubbub.gateway.signature import (
    canonical,
    check_digits,
    load_public_key,
    verify,
)
from custom_components.hubbub.gateway.state import (
    AUDIT_LIMIT,
    DEVICE_ACTIVE,
    DEVICE_PENDING,
    DEVICE_REVOKED,
    GatewayState,
    normalize_public_url,
)
from custom_components.hubbub.gateway.views import client_key, shared_address
from tests.device_signer import TestDevice, b64


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def test_signature_round_trip() -> None:
    device = TestDevice("home.example.org")
    headers = device.sign("POST", "/api/hubbub/v1/sync", b"{}", device_id="X" * 26)
    message = canonical(
        "home.example.org",
        "POST",
        "/api/hubbub/v1/sync",
        headers["X-Hubbub-Timestamp"],
        headers["X-Hubbub-Nonce"],
        b"{}",
    )
    key = load_public_key(device.public_key)
    assert verify(key, message, headers["X-Hubbub-Signature"])
    assert not verify(key, message + b"x", headers["X-Hubbub-Signature"])
    assert not verify(key, message, "AAAA")
    assert not verify(key, message, "!!")


# a P-256 key whose curve OID was changed to one nobody supports (review F15)
UNKNOWN_CURVE = (
    "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQkDQgAENilTm7_eoll3w4oxpkb6UgZEVGKTdDSBSe64QAFVM-F4PMBvCisRnhAQ"
    "vlB6Aq14vdSCIaDC6KKkba_UShM_Gw"
)


@pytest.mark.parametrize("bad", ["", "AAAA", "x" * 300, b64(b"\x30\x00"), UNKNOWN_CURVE])
def test_bad_keys_rejected(bad: str) -> None:
    with pytest.raises(ValueError):
        load_public_key(bad)


def test_check_digits_depend_on_key_and_secret() -> None:
    a, b = TestDevice("h"), TestDevice("h")
    digits = check_digits("secret", a.public_key)
    assert len(digits) == 4 and digits.isdigit()
    assert digits == check_digits("secret", a.public_key)
    assert {check_digits("secret", b.public_key), check_digits("other", a.public_key)} != {digits}


def test_pairing_window_code_attempts() -> None:
    now = datetime(2026, 12, 14, tzinfo=UTC)
    pairing = Pairing(lambda: now)
    window = pairing.open("M")
    assert window.credential("code") == window.code
    window.attempts_left = 0
    assert window.credential("code") is None
    assert window.credential("secret") == window.secret
    assert pairing.current() is window  # the QR code still works


def test_pairing_window_expires() -> None:
    now = [datetime(2026, 12, 14, tzinfo=UTC)]
    pairing = Pairing(lambda: now[0])
    pairing.open("M")
    now[0] += timedelta(minutes=11)
    assert pairing.current() is None


def test_unconfirmed_phones_expire() -> None:
    """A waiting phone polls all the time; it still goes away (review F4)."""
    now = [datetime(2026, 1, 1, tzinfo=UTC)]
    state = GatewayState.from_data(None, now=lambda: now[0])
    device = state.add_device("M", "Phone", TestDevice("h").public_key, "1234", None)
    now[0] += timedelta(minutes=29)
    state.seen(device, "93.184.215.14")
    state.expire_pending()
    assert device.status == DEVICE_PENDING
    now[0] += timedelta(minutes=2)
    with pytest.raises(ValueError, match="not_pending"):
        state.confirm_device(device.id)
    assert device.status == DEVICE_REVOKED
    assert state.audit[-1].kind == "pairing_expired"


def test_rate_limiter() -> None:
    clock = Clock()
    limiter = RateLimiter(rate=1, per=1, burst=2, clock=clock)
    assert limiter.allow("a") and limiter.allow("a")
    assert not limiter.allow("a")
    assert limiter.allow("b")
    clock.t += 1
    assert limiter.allow("a")


def test_lockout() -> None:
    clock = Clock()
    lockout = Lockout(max_failures=3, period=10, duration=60, clock=clock)
    assert not lockout.fail("ip") and not lockout.fail("ip")
    assert lockout.fail("ip")
    assert lockout.locked("ip")
    clock.t += 61
    assert not lockout.locked("ip")


def test_lockouts_are_forgotten_when_many() -> None:
    """Review F15: expired lockouts of addresses that never come back are pruned."""
    clock = Clock()
    lockout = Lockout(max_failures=1, period=10, duration=60, clock=clock)
    for n in range(10_001):
        lockout.fail(f"a{n}")
    clock.t += 61
    lockout.fail("new")
    assert len(lockout._locked_until) == 1


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://Home.Example.org/", "https://home.example.org"),
        ("https://home.example.org:8443", "https://home.example.org:8443"),
        ("https://home.example.org:443/", "https://home.example.org"),  # as browsers sign it
        ("http://localhost:80", "http://localhost"),
        ("http://127.0.0.1:8123", "http://127.0.0.1:8123"),
    ],
)
def test_public_url_normalized(value: str, expected: str) -> None:
    assert normalize_public_url(value) == expected


@pytest.mark.parametrize(
    "value",
    ["http://home.example.org", "ftp://x", "https://x/path", "https://u:p@x", "https://x?q=1", ""],
)
def test_public_url_rejected(value: str) -> None:
    with pytest.raises(ValueError):
        normalize_public_url(value)


@pytest.mark.parametrize(
    "value", ["https://hubbub.schuele-embedded.de", "https://HUBBUB.schuele-embedded.de:443/"]
)
def test_public_url_is_not_the_apps_address(value: str) -> None:
    with pytest.raises(ValueError, match="app_address"):
        normalize_public_url(value)


def test_state_round_trip_and_hygiene() -> None:
    now = [datetime(2026, 1, 1, tzinfo=UTC)]
    state = GatewayState.from_data(None, now=lambda: now[0])
    with pytest.raises(ValueError, match="public_url_required"):
        state.update_settings(enabled=True)
    state.update_settings(public_url="https://home.example.org", enabled=True)
    device = state.add_device("M", "Phone", TestDevice("h").public_key, "1234", None)
    state.confirm_device(device.id)
    assert state.active_count() == 1
    restored = GatewayState.from_data(state.to_data())
    assert restored.devices[device.id].status == DEVICE_ACTIVE
    assert "public_key" not in restored.devices[device.id].public()
    now[0] += timedelta(days=181)
    assert state.deactivate_unused() == [device.id]
    assert state.devices[device.id].status == DEVICE_REVOKED
    assert [a.kind for a in state.audit] == [
        "gateway_enabled",
        "paired",
        "confirmed",
        "deactivated",
    ]


@pytest.mark.parametrize(
    ("remote", "key", "shared"),
    [
        ("93.184.215.14", "93.184.215.14", False),
        ("::ffff:93.184.215.14", "93.184.215.14", False),
        ("2a00:1450:4001:82a:3:4:5:6", "2a00:1450:4001:82a::/64", False),
        ("2a00:1450:4001:82a:aaaa::1", "2a00:1450:4001:82a::/64", False),
        ("127.0.0.1", "127.0.0.1", True),
        ("::1", "::1", True),
        ("192.168.1.20", "192.168.1.20", True),
        ("172.30.32.1", "172.30.32.1", True),
        ("fd00::5", "fd00::/64", True),
        (None, "unknown", True),
    ],
)
def test_client_addresses(remote: str | None, key: str, shared: bool) -> None:
    assert client_key(remote) == key
    assert shared_address(remote) is shared


def test_failed_attempts_cannot_flush_the_audit_log() -> None:
    state = GatewayState.from_data(None, now=lambda: datetime(2026, 12, 15, tzinfo=UTC))
    state.log("paired", device_id="D1")
    state.log("revoked", device_id="D1")
    for n in range(AUDIT_LIMIT * 2):
        # lockouts too: a botnet from many addresses would log one for each
        state.log("lockout" if n % 2 else "auth_failed", source_ip="198.51.100.1")
    assert len(state.audit) == AUDIT_LIMIT
    assert [e.kind for e in state.audit[:2]] == ["paired", "revoked"]
