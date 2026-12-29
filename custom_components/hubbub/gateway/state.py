"""Gateway state: settings, paired devices, calendar feeds and the audit log.

Persisted separately from planner data. The server keeps only public keys
and the hashes of feed addresses, so a leaked backup cannot be used to
impersonate a device or to read a feed.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, fields
from datetime import UTC, datetime, timedelta
import hashlib
import logging
import secrets
from typing import Any
from urllib.parse import urlsplit

from ..domain.ids import new_ulid
from .pairing import PENDING_FOR

_LOGGER = logging.getLogger(__name__)

CENTRAL_APP_ORIGIN = "https://hubbub.schuele-embedded.de"
_NOISE = frozenset({"auth_failed", "replay", "pairing_failed", "lockout", "feed_unknown"})
AUDIT_LIMIT = 500
INACTIVE_AFTER = timedelta(days=180)

# what a phone can choose to be notified about; messages from hubbub.notify always come
PUSH_TOPICS = ("reminders", "digest", "tasks", "approvals", "shopping")
# topics added later: an app that does not name one is too old to show its messages
PUSH_TOPICS_OFF_UNLESS_ASKED = ("shopping",)
PUSH_FAILURES_BEFORE_PAUSE = 10

DEVICE_PENDING = "pending"
DEVICE_ACTIVE = "active"
DEVICE_REVOKED = "revoked"


def iso(value: datetime) -> str:
    """UTC ISO timestamp with milliseconds."""
    return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def normalize_public_url(value: str) -> str:
    """Return scheme://host[:port] or raise ValueError.

    HTTPS is required, except for loopback addresses (development).
    """
    parts = urlsplit(value.strip())
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise ValueError("invalid_url")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("invalid_url")
    if parts.path not in ("", "/"):
        raise ValueError("invalid_url")
    if parts.scheme == "http" and parts.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("https_required")
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    # the default port is left out, as browsers do: requests are signed for the host
    default = 443 if parts.scheme == "https" else 80
    port = f":{parts.port}" if parts.port and parts.port != default else ""
    url = f"{parts.scheme}://{host}{port}"
    if url == CENTRAL_APP_ORIGIN:
        # the phone app's own address, not this Home Assistant's: an easy mix-up
        raise ValueError("app_address")
    return url


@dataclass
class Settings:
    """What the admin configured."""

    enabled: bool = False  # the kill switch; off until the admin turns it on
    public_url: str | None = None
    allow_central_app: bool = True
    serve_local_app: bool = False

    @property
    def public_host(self) -> str | None:
        """Host (with port) that devices sign requests for."""
        return urlsplit(self.public_url).netloc if self.public_url else None

    @property
    def public_origin(self) -> str | None:
        """Origin of the user's own endpoint."""
        return self.public_url

    def allowed_origins(self) -> set[str]:
        """Origins whose browsers may call the gateway cross-origin."""
        origins = set()
        if self.allow_central_app:
            origins.add(CENTRAL_APP_ORIGIN)
        return origins

    def app_url(self) -> str | None:
        """Where the pairing link sends phones."""
        if self.allow_central_app:
            return f"{CENTRAL_APP_ORIGIN}/"
        if self.serve_local_app and self.public_url:
            return f"{self.public_url}/hubbub-app/"
        return None


@dataclass
class Device:
    """A paired phone."""

    id: str
    member_id: str
    name: str
    public_key: str  # base64url SPKI DER
    status: str
    created_at: str
    app_origin: str | None = None
    check: str | None = None  # check digits shown while pending
    last_seen: str | None = None
    last_ip: str | None = None
    confirmed_at: str | None = None
    # newest timestamp (ms) of a request accepted from this phone; after a
    # restart, when the nonces seen before are forgotten, nothing older counts
    last_timestamp: int | None = None
    # the browser's push subscription: endpoint, p256dh, auth, topics,
    # since, last_ok, failures, last_error (see set_push)
    push: dict[str, Any] | None = None

    def public(self) -> dict[str, Any]:
        """Representation for the admin panel (no keys, no push endpoint)."""
        data = asdict(self)
        del data["public_key"]
        del data["last_timestamp"]
        data["push"] = (
            {
                key: self.push.get(key)
                for key in ("topics", "since", "last_ok", "failures", "last_error")
            }
            | {"service": push_service(self.push["endpoint"])}
            if self.push
            else None
        )
        return data

    def wants(self, topic: str | None) -> bool:
        """Whether this device should get a message of that topic."""
        if self.status != DEVICE_ACTIVE or not self.push:
            return False
        if self.push.get("failures", 0) >= PUSH_FAILURES_BEFORE_PAUSE:
            return False
        return topic is None or bool(self.push.get("topics", {}).get(topic))


def push_service(endpoint: str) -> str:
    """Which company runs a push endpoint (shown to admins)."""
    host = urlsplit(endpoint).hostname or ""
    for suffix, name in (
        ("googleapis.com", "Google"),
        ("apple.com", "Apple"),
        ("mozilla.com", "Mozilla"),
        ("windows.com", "Microsoft"),
    ):
        if host.endswith(suffix):
            return name
    return host


FEED_SCOPES = ("mine", "family")
FEEDS_PER_MEMBER = 5
FEED_SEEN_EVERY = timedelta(hours=1)  # how often last_used is saved


def feed_hash(token: str) -> str:
    """What is stored of a feed address's secret."""
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class Feed:
    """A calendar subscription address: a phone's calendar app reads it.

    The address carries a secret (it is the only credential a calendar app
    can send); only its hash is stored, so the address is shown once.
    """

    id: str
    member_id: str
    scope: str  # "mine": their events and the family's; "family": everyone's
    token_hash: str
    created_at: str
    device_id: str | None = None  # the phone that asked for it; None: the panel
    name: str | None = None
    last_used: str | None = None

    def public(self) -> dict[str, Any]:
        """Representation for the panel and the phone (no hash)."""
        data = asdict(self)
        del data["token_hash"]
        return data


@dataclass
class AuditEntry:
    """Something security-relevant happened."""

    id: str
    at: str
    kind: str
    device_id: str | None = None
    source_ip: str | None = None
    detail: str | None = None


def _known[T](cls: type[T], values: Mapping[str, Any]) -> T:
    """Build a dataclass from saved values, skipping fields a newer version added."""
    names = {f.name for f in fields(cls)}  # type: ignore[arg-type]
    return cls(**{k: v for k, v in values.items() if k in names})


@dataclass
class GatewayState:
    """Everything the gateway persists."""

    settings: Settings = field(default_factory=Settings)
    devices: dict[str, Device] = field(default_factory=dict)
    feeds: dict[str, Feed] = field(default_factory=dict)
    audit: list[AuditEntry] = field(default_factory=list)
    # the application server key for Web Push (private value, base64url)
    vapid_key: str | None = None
    now: Callable[[], datetime] = field(default=lambda: datetime.now(UTC), repr=False)
    _listeners: list[Callable[[], None]] = field(default_factory=list, repr=False)
    _savers: list[Callable[[], None]] = field(default_factory=list, repr=False)

    @classmethod
    def from_data(
        cls, data: Mapping[str, Any] | None, now: Callable[[], datetime] | None = None
    ) -> GatewayState:
        """Restore from persisted data."""
        data = data or {}
        state = cls(
            settings=_known(Settings, data.get("settings", {})),
            devices={d["id"]: _known(Device, d) for d in data.get("devices", [])},
            feeds={f["id"]: _known(Feed, f) for f in data.get("feeds", [])},
            audit=[_known(AuditEntry, a) for a in data.get("audit", [])],
            vapid_key=data.get("vapid_key"),
        )
        if now is not None:
            state.now = now
        return state

    def to_data(self) -> dict[str, Any]:
        """Persistable form."""
        return {
            "settings": asdict(self.settings),
            "devices": [asdict(d) for d in self.devices.values()],
            "feeds": [asdict(f) for f in self.feeds.values()],
            "audit": [asdict(a) for a in self.audit],
            "vapid_key": self.vapid_key,
        }

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call listener after every change."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def subscribe_saves(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call listener when only persisted data changed, nothing anyone sees."""
        self._savers.append(listener)
        return lambda: self._savers.remove(listener)

    def accepted(self, device: Device, timestamp_ms: int) -> None:
        """A request from this device passed every check."""
        if device.last_timestamp is None or timestamp_ms > device.last_timestamp:
            device.last_timestamp = timestamp_ms
            for saver in list(self._savers):
                saver()

    def changed(self) -> None:
        """Notify listeners (persistence, entities, panel)."""
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:
                _LOGGER.exception("Error in gateway listener")

    # --------------------------------------------------------------- settings

    def update_settings(self, **values: Any) -> None:
        """Change settings; validates the public URL."""
        if "public_url" in values and values["public_url"] is not None:
            values["public_url"] = normalize_public_url(values["public_url"])
        before = self.settings.enabled
        for key, value in values.items():
            if not hasattr(self.settings, key):
                raise ValueError(f"unknown_setting:{key}")
            setattr(self.settings, key, value)
        if self.settings.enabled and not self.settings.public_url:
            self.settings.enabled = False
            raise ValueError("public_url_required")
        if before != self.settings.enabled:
            self.log("gateway_enabled" if self.settings.enabled else "gateway_disabled")
        self.changed()

    # ---------------------------------------------------------------- devices

    def add_device(
        self, member_id: str, name: str, public_key: str, check: str, app_origin: str | None
    ) -> Device:
        """Register a pending device."""
        device = Device(
            id=new_ulid(),
            member_id=member_id,
            name=name,
            public_key=public_key,
            status=DEVICE_PENDING,
            created_at=iso(self.now()),
            app_origin=app_origin,
            check=check,
        )
        self.devices[device.id] = device
        self.log("paired", device_id=device.id, detail=name)
        self.changed()
        return device

    def expire_pending(self) -> None:
        """Forget phones that paired but were not confirmed in time.

        Not by last use: a waiting phone asks for its status all the time.
        """
        horizon = iso(self.now() - PENDING_FOR)
        for device in list(self.devices.values()):
            if device.status == DEVICE_PENDING and device.created_at < horizon:
                # revoked, not deleted: its last status requests do not count
                # as failed logins
                self.revoke_device(device.id, reason="pairing_expired")

    def confirm_device(self, device_id: str) -> Device:
        """Admin compared the check digits: activate."""
        self.expire_pending()
        device = self.devices[device_id]
        if device.status != DEVICE_PENDING:
            raise ValueError("not_pending")
        device.status = DEVICE_ACTIVE
        device.check = None
        device.confirmed_at = iso(self.now())
        self.log("confirmed", device_id=device_id)
        self.changed()
        return device

    def revoke_device(self, device_id: str, reason: str = "revoked") -> None:
        """Revoke a device; it can never sync again."""
        device = self.devices[device_id]
        if device.status == DEVICE_REVOKED:
            return
        device.status = DEVICE_REVOKED
        device.check = None
        device.push = None
        self.log(reason, device_id=device_id)
        self.changed()

    def remove_device(self, device_id: str) -> None:
        """Forget a revoked device entirely."""
        device = self.devices[device_id]
        if device.status != DEVICE_REVOKED:
            raise ValueError("not_revoked")
        del self.devices[device_id]
        self.changed()

    def rename_device(self, device_id: str, name: str) -> None:
        """Change the display name of a device."""
        self.devices[device_id].name = name
        self.changed()

    def seen(self, device: Device, ip: str | None) -> None:
        """Record activity (persisted at most once a minute per device)."""
        now = self.now()
        previous = device.last_seen
        device.last_seen = iso(now)
        device.last_ip = ip
        if previous is None or previous < iso(now - timedelta(minutes=1)):
            self.changed()

    # ------------------------------------------------------------------- push

    def set_push(
        self, device_id: str, subscription: Mapping[str, str] | None, topics: Mapping[str, bool]
    ) -> None:
        """Store (or with None, drop) the push subscription of a device."""
        device = self.devices[device_id]
        if subscription is None:
            if device.push is not None:
                device.push = None
                self.changed()
            return
        previous = device.push or {}
        same = previous.get("endpoint") == subscription["endpoint"]
        device.push = {
            **subscription,
            "topics": {
                topic: bool(topics.get(topic, topic not in PUSH_TOPICS_OFF_UNLESS_ASKED))
                for topic in PUSH_TOPICS
            },
            "since": previous.get("since") if same else iso(self.now()),
            "last_ok": previous.get("last_ok") if same else None,
            # the phone just said it is there: try again even after failures
            "failures": 0,
            "last_error": None,
        }
        self.changed()

    def push_result(self, device_id: str, ok: bool, error: str | None = None) -> None:
        """Record how delivering to a device went."""
        device = self.devices.get(device_id)
        if device is None or device.push is None:
            return
        if ok:
            device.push["last_ok"] = iso(self.now())
            device.push["failures"] = 0
            device.push["last_error"] = None
        else:
            device.push["failures"] = device.push.get("failures", 0) + 1
            device.push["last_error"] = error
        self.changed()

    def push_gone(self, device_id: str) -> None:
        """The push service says the subscription no longer exists."""
        device = self.devices.get(device_id)
        if device is None or device.push is None:
            return
        device.push = None
        self.log("push_expired", device_id=device_id)
        self.changed()

    def active_count(self) -> int:
        """Number of active devices."""
        return sum(1 for d in self.devices.values() if d.status == DEVICE_ACTIVE)

    def deactivate_unused(self) -> list[str]:
        """Revoke devices that have not synced for INACTIVE_AFTER."""
        horizon = iso(self.now() - INACTIVE_AFTER)
        stale = [
            d.id
            for d in self.devices.values()
            if d.status != DEVICE_REVOKED and (d.last_seen or d.created_at) < horizon
        ]
        for device_id in stale:
            self.revoke_device(device_id, reason="deactivated")
        return stale

    def revoke_member_devices(self, member_id: str, reason: str = "revoked") -> None:
        """Revoke all devices of a member (the member was deleted)."""
        for device in list(self.devices.values()):
            if device.member_id == member_id and device.status != DEVICE_REVOKED:
                self.revoke_device(device.id, reason=reason)

    # ------------------------------------------------------------------ feeds

    def add_feed(
        self,
        member_id: str,
        scope: str,
        device_id: str | None = None,
        name: str | None = None,
    ) -> tuple[Feed, str]:
        """A new feed and the secret for its address (shown once, then only hashed)."""
        if scope not in FEED_SCOPES:
            raise ValueError("invalid_scope")
        if sum(f.member_id == member_id for f in self.feeds.values()) >= FEEDS_PER_MEMBER:
            raise ValueError("too_many_feeds")
        token = secrets.token_urlsafe(32)
        feed = Feed(
            id=new_ulid(),
            member_id=member_id,
            scope=scope,
            token_hash=feed_hash(token),
            created_at=iso(self.now()),
            device_id=device_id,
            name=name[:60] if name else None,
        )
        self.feeds[feed.id] = feed
        self.log("feed_created", device_id=device_id, detail=feed.id)
        self.changed()
        return feed, token

    def feed_for(self, token: str) -> Feed | None:
        """The feed whose address carries this secret."""
        wanted = feed_hash(token)
        return next(
            (f for f in self.feeds.values() if secrets.compare_digest(f.token_hash, wanted)),
            None,
        )

    def feed_used(self, feed: Feed) -> None:
        """A calendar app read the feed (saved at most hourly)."""
        now = self.now()
        if feed.last_used is None or now - datetime.fromisoformat(feed.last_used) >= (
            FEED_SEEN_EVERY
        ):
            feed.last_used = iso(now)
            for saver in list(self._savers):
                saver()

    def revoke_feed(self, feed_id: str, device_id: str | None = None) -> None:
        """Forget a feed: its address stops working at once."""
        if self.feeds.pop(feed_id, None) is None:
            raise KeyError("unknown_feed")
        self.log("feed_revoked", device_id=device_id, detail=feed_id)
        self.changed()

    def revoke_member_feeds(self, member_id: str) -> None:
        """A member was deleted: their feeds go too."""
        for feed in [f for f in self.feeds.values() if f.member_id == member_id]:
            self.revoke_feed(feed.id)

    # ------------------------------------------------------------------ audit

    def log(
        self,
        kind: str,
        device_id: str | None = None,
        source_ip: str | None = None,
        detail: str | None = None,
    ) -> AuditEntry:
        """Append to the audit log (bounded)."""
        entry = AuditEntry(new_ulid(), iso(self.now()), kind, device_id, source_ip, detail)
        self.audit.append(entry)
        if len(self.audit) > AUDIT_LIMIT:
            # Failed attempts go first, so a flood of them cannot push out who
            # paired, confirmed or revoked a phone.
            index = next((n for n, e in enumerate(self.audit) if e.kind in _NOISE), 0)
            del self.audit[index]
        return entry
