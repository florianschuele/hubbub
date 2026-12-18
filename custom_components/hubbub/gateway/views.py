"""HTTP handlers of the sync gateway (DESIGN.md 7.2 and 9.2).

Everything that is not a valid, signed request from a known device (or a
pairing request during an open window) gets the same bare 404 that any
unknown path gets. Generic scanners see nothing; someone probing for Hubbub
specifically can tell that something answers (docs/security-model.md), but
not which devices exist, whether a signature was nearly right, or whether a
pairing window is open.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
import ipaddress
import json
import logging
import re
import time
from typing import Any

from aiohttp import web
from cryptography.hazmat.primitives.asymmetric import ec

from ..domain import RequestError
from .facade import CAPABILITIES, GatewayFacade
from .pairing import Pairing, pairing_key, server_proof
from .ratelimit import Lockout, RateLimiter
from .signature import b64url_decode, canonical, check_digits, load_public_key, verify
from .state import DEVICE_ACTIVE, DEVICE_PENDING, PUSH_TOPICS, Device, GatewayState
from .webpush import Subscription, generate_vapid_key, vapid_public_key

_LOGGER = logging.getLogger(__name__)

PREFIX = "/api/hubbub/v1"
MAX_BODY = 256 * 1024
CLOCK_SKEW_MS = 5 * 60 * 1000
NONCE_TTL_MS = 2 * CLOCK_SKEW_MS
MAX_STREAMS_PER_DEVICE = 2
STREAM_KEEPALIVE = 25.0
STREAM_LIFETIME = 300.0

H_DEVICE = "X-Hubbub-Device"
H_TIMESTAMP = "X-Hubbub-Timestamp"
H_NONCE = "X-Hubbub-Nonce"
H_SIGNATURE = "X-Hubbub-Signature"
ALLOWED_HEADERS = ", ".join(("Content-Type", H_DEVICE, H_TIMESTAMP, H_NONCE, H_SIGNATURE))
ALLOWED_METHODS = "GET, POST, DELETE"

_NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
_ID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_FEED_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_BASE_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


class NotFound(Exception):
    """Answer with the uniform 404."""


def _not_found() -> web.Response:
    # Same body and type as aiohttp's own 404 for unknown routes.
    return web.Response(status=404, text="404: Not Found")


class Gateway:
    """The gateway endpoints for one household."""

    def __init__(
        self,
        facade: GatewayFacade,
        state: GatewayState,
        wall_clock: Callable[[], float] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        """Wire up the gateway."""
        if wall_clock is None:
            wall_clock = time.time  # looked up now, so a frozen test clock applies
        self.facade = facade
        self.state = state
        self.pairing = Pairing(lambda: datetime.fromtimestamp(wall_clock(), UTC))
        self._wall_clock = wall_clock
        self._started_ms = int(wall_clock() * 1000)
        # Before this start, phones may have sent requests stamped later than
        # it (a clock running fast); the newest each phone had sent is the floor.
        self._replay_floor = {d.id: d.last_timestamp or 0 for d in state.devices.values()}
        self._nonces: dict[str, dict[str, float]] = {}
        self._streams: dict[str, int] = {}
        self._stream_tasks: set[asyncio.Event] = set()
        self._global = RateLimiter(rate=600, per=60, burst=200, clock=monotonic)
        self._per_ip = RateLimiter(rate=120, per=60, burst=60, clock=monotonic)
        self._per_device = RateLimiter(rate=120, per=60, burst=60, clock=monotonic)
        # CORS preflights carry no device ID; they are cheap and must keep working
        # for phones while strangers use up the shared limits
        self._preflight_per_ip = RateLimiter(rate=120, per=60, burst=60, clock=monotonic)
        self._pair_per_ip = RateLimiter(rate=5, per=60, burst=5, clock=monotonic)
        # reading a file is work for Home Assistant: a few files at a time
        self._imports_per_device = RateLimiter(rate=10, per=600, burst=5, clock=monotonic)
        # calendar apps read a feed every 15 minutes to a few hours
        self._reads_per_feed = RateLimiter(rate=30, per=3600, burst=10, clock=monotonic)
        self._feed_changes_per_device = RateLimiter(rate=5, per=3600, burst=5, clock=monotonic)
        # a tap on a light, or a few on a thermostat's + (the app waits for the last one)
        self._home_actions_per_device = RateLimiter(rate=30, per=60, burst=15, clock=monotonic)
        self._lockout = Lockout(max_failures=20, period=600, duration=900, clock=monotonic)
        self._failure_logged: RateLimiter = RateLimiter(rate=1, per=60, burst=1, clock=monotonic)

    # ----------------------------------------------------------------- routes

    @staticmethod
    def routes() -> list[tuple[str, str, str]]:
        """(method, path, handler name) for every endpoint."""
        return [
            ("POST", f"{PREFIX}/pair", "pair"),
            ("GET", f"{PREFIX}/pair/status", "pair_status"),
            ("POST", f"{PREFIX}/sync", "sync"),
            ("POST", f"{PREFIX}/calendar/read", "read_ics"),
            ("GET", f"{PREFIX}/feed/{{name}}", "feed"),
            ("GET", f"{PREFIX}/feeds", "feeds_list"),
            ("POST", f"{PREFIX}/feeds", "feeds_create"),
            ("DELETE", f"{PREFIX}/feeds", "feeds_revoke"),
            ("GET", f"{PREFIX}/stream", "stream"),
            ("DELETE", f"{PREFIX}/device", "sign_out"),
            ("GET", f"{PREFIX}/push/subscribe", "push_get"),
            ("POST", f"{PREFIX}/push/subscribe", "push_set"),
            ("GET", f"{PREFIX}/home", "home"),
            ("POST", f"{PREFIX}/home", "home_act"),
            ("OPTIONS", f"{PREFIX}/pair", "preflight"),
            ("OPTIONS", f"{PREFIX}/pair/status", "preflight"),
            ("OPTIONS", f"{PREFIX}/sync", "preflight"),
            ("OPTIONS", f"{PREFIX}/calendar/read", "preflight"),
            ("OPTIONS", f"{PREFIX}/feeds", "preflight"),
            ("OPTIONS", f"{PREFIX}/stream", "preflight"),
            ("OPTIONS", f"{PREFIX}/device", "preflight"),
            ("OPTIONS", f"{PREFIX}/push/subscribe", "preflight"),
            ("OPTIONS", f"{PREFIX}/home", "preflight"),
        ]

    async def dispatch(self, name: str, request: web.Request) -> web.StreamResponse:
        """Run a handler; turn every NotFound into the uniform 404."""
        try:
            handler: Handler = getattr(self, f"_handle_{name}")
            response = await handler(request)
        except NotFound:
            return _not_found()
        except Exception:
            _LOGGER.exception("Unexpected error in gateway handler %s", name)
            return _not_found()
        return response

    # --------------------------------------------------------------- handlers

    async def _handle_preflight(self, request: web.Request) -> web.StreamResponse:
        self._check_enabled(request)
        origin = request.headers.get("Origin")
        if origin is None or origin not in self.state.settings.allowed_origins():
            raise NotFound
        if request.headers.get("Access-Control-Request-Method") not in ALLOWED_METHODS.split(", "):
            raise NotFound
        if not self._preflight_per_ip.allow(client_key(request.remote)):
            raise NotFound
        return web.Response(
            status=204,
            headers={
                **_BASE_HEADERS,
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Methods": ALLOWED_METHODS,
                "Access-Control-Allow-Headers": ALLOWED_HEADERS,
                "Access-Control-Max-Age": "600",
                "Vary": "Origin",
            },
        )

    async def _handle_pair(self, request: web.Request) -> web.StreamResponse:
        self._check_enabled(request)
        origin = self._check_origin(request)
        ip = self._check_ip(request)
        if self.pairing.current() is None or not self._pair_per_ip.allow(ip):
            raise NotFound
        payload = _json_object(await _read_body(request))
        # Taken after the body arrived. A code attempt is counted before the
        # key derivation waits, and the window is checked again after it, so
        # two requests cannot both use one window or one attempt.
        window = self.pairing.current()
        if window is None:
            raise NotFound
        via, proof = payload.get("via"), payload.get("proof")
        public_key, name = payload.get("public_key"), payload.get("name")
        if via not in ("secret", "code") or not isinstance(proof, str) or len(proof) > 64:
            raise NotFound
        if not isinstance(public_key, str) or len(public_key) > 512:
            raise NotFound
        try:
            load_public_key(public_key)
            key_bytes = b64url_decode(public_key)
        except ValueError:
            raise NotFound from None
        if not isinstance(name, str) or not 0 < len(name.strip()) <= 60:
            raise NotFound
        credential = window.credential(via)
        if credential is None:  # the code is used up
            self._failure(request, ip, None, "pairing_failed")
            raise NotFound
        if via == "code":
            window.attempts_left -= 1  # before waiting, so parallel guesses count too
            key = await asyncio.get_running_loop().run_in_executor(
                None, pairing_key, credential, via, key_bytes
            )
            if self.pairing.current() is not window:  # closed or replaced meanwhile
                raise NotFound
        else:
            key = pairing_key(credential, via, key_bytes)
        if not window.check(proof, key, key_bytes):
            self._failure(request, ip, None, "pairing_failed")
            if via == "code" and window.attempts_left <= 0:
                self.state.log("pairing_code_closed", source_ip=ip, detail="too many attempts")
                self.state.changed()
            raise NotFound
        if not self.facade.member_exists(window.member_id):
            raise NotFound  # deleted while the window was open
        self.pairing.close()
        device = self.state.add_device(
            member_id=window.member_id,
            name=name.strip(),
            public_key=public_key,
            check=check_digits(credential, public_key),
            app_origin=origin,
        )
        self.facade.emit("hubbub_device_paired", {"device_id": device.id, "name": device.name})
        body = {
            "device_id": device.id,
            "status": device.status,
            "proof": server_proof(key, device.id, key_bytes),
        }
        return self._json(request, body, status=201)

    async def _handle_pair_status(self, request: web.Request) -> web.StreamResponse:
        device, _ = await self._authenticate(request, {DEVICE_PENDING, DEVICE_ACTIVE})
        body: dict[str, Any] = {"status": device.status}
        if device.status == DEVICE_ACTIVE:
            body |= {
                "member_id": device.member_id,
                "household_name": self.facade.household_name,
                "capabilities": CAPABILITIES,
            }
        return self._json(request, body)

    async def _handle_sync(self, request: web.Request) -> web.StreamResponse:
        device, body = await self._authenticate(request, {DEVICE_ACTIVE})
        try:
            payload = json.loads(body)
        except ValueError, RecursionError:  # RecursionError: nested too deeply
            return self._json(request, {"error": "invalid_json"}, status=400)
        # Fields a newer app may send are ignored, so apps and servers can be
        # updated independently (the central app serves every version).
        if not isinstance(payload, dict):
            return self._json(request, {"error": "invalid_request"}, status=400)
        ops = payload.get("ops", [])
        if not isinstance(ops, list) or payload.get("pull", True) not in (True, False):
            return self._json(request, {"error": "invalid_request"}, status=400)
        try:
            if payload.get("pull", True) is False:
                # only push operations (a notification action): no changes back
                response = self.facade.apply(device.member_id, ops)
            else:
                response = self.facade.sync(device.member_id, payload.get("cursor"), ops)
        except RequestError as err:
            return self._json(request, {"error": str(err)}, status=400)
        return self._json(request, response)

    async def _handle_read_ics(self, request: web.Request) -> web.StreamResponse:
        """The events of an .ics file the phone is about to import (nothing is written)."""
        device, body = await self._authenticate(request, {DEVICE_ACTIVE})
        if not self._imports_per_device.allow(device.id):
            return self._json(request, {"error": "too_many_requests"}, status=429)
        try:
            payload = json.loads(body)
        except ValueError, RecursionError:
            return self._json(request, {"error": "invalid_json"}, status=400)
        text = payload.get("text") if isinstance(payload, dict) else None
        if not isinstance(text, str):
            return self._json(request, {"error": "invalid_request"}, status=400)
        try:
            return self._json(request, await self.facade.read_ics(text))
        except ValueError as err:
            return self._json(request, {"error": str(err)}, status=400)

    # ------------------------------------------------------------------ feeds

    async def _handle_feed(self, request: web.Request) -> web.StreamResponse:
        """A calendar app reads a feed: the secret in the address is the credential.

        Calendar apps cannot sign requests or send headers, so this is the one
        endpoint without a signature: unknown addresses count as failures
        against the address they come from, like a bad signature.
        """
        self._check_enabled(request)
        ip = self._check_ip(request)
        name = request.match_info.get("name", "")
        token = name.removesuffix(".ics")
        feed = (
            self.state.feed_for(token)
            if name.endswith(".ics") and _FEED_TOKEN_RE.fullmatch(token)
            else None
        )
        if feed is None or not self.facade.member_exists(feed.member_id):
            # the path holds the secret (or a guess at one): not into the log
            self._failure(request, ip, None, "feed_unknown", detail=f"{PREFIX}/feed")
            raise NotFound
        if not self._reads_per_feed.allow(feed.id):
            return web.Response(status=429, headers={**_BASE_HEADERS, "Retry-After": "600"})
        self.state.feed_used(feed)
        return web.Response(
            body=self.facade.feed_ics(feed.member_id, feed.scope).encode(),
            content_type="text/calendar",
            charset="utf-8",
            headers={
                **_BASE_HEADERS,
                "Content-Disposition": 'inline; filename="hubbub.ics"',
                "Referrer-Policy": "no-referrer",
            },
        )

    def feed_url(self, token: str) -> str:
        """The address of a feed (with its secret)."""
        return f"{self.state.settings.public_url}{PREFIX}/feed/{token}.ics"

    async def _handle_feeds_list(self, request: web.Request) -> web.StreamResponse:
        device, _ = await self._authenticate(request, {DEVICE_ACTIVE})
        feeds = [f.public() for f in self.state.feeds.values() if f.member_id == device.member_id]
        return self._json(request, {"feeds": feeds})

    async def _handle_feeds_create(self, request: web.Request) -> web.StreamResponse:
        """A feed for the phone's own member; its address is in this answer only.

        Not from a child's phone: the address opens the family's calendar to
        whoever gets it, so an adult makes a child's feed in the panel. A
        child's phone may still list and end its own.
        """
        device, body = await self._authenticate(request, {DEVICE_ACTIVE})
        if not self.facade.is_adult(device.member_id):
            return self._json(request, {"error": "adults_only"}, status=400)
        payload = _json_object(body)
        scope, name = payload.get("scope", "mine"), payload.get("name")
        if not isinstance(scope, str) or not (name is None or isinstance(name, str)):
            return self._json(request, {"error": "invalid_request"}, status=400)
        if not self._feed_changes_per_device.allow(device.id):
            return self._json(request, {"error": "too_many_requests"}, status=429)
        try:
            feed, token = self.state.add_feed(device.member_id, scope, device.id, name)
        except ValueError as err:
            return self._json(request, {"error": str(err)}, status=400)
        return self._json(request, {"feed": feed.public(), "url": self.feed_url(token)})

    async def _handle_feeds_revoke(self, request: web.Request) -> web.StreamResponse:
        device, body = await self._authenticate(request, {DEVICE_ACTIVE})
        feed_id = _json_object(body).get("id")
        feed = self.state.feeds.get(feed_id) if isinstance(feed_id, str) else None
        if feed is None or feed.member_id != device.member_id:
            return self._json(request, {"error": "unknown_feed"}, status=400)
        self.state.revoke_feed(feed.id, device_id=device.id)
        return web.Response(status=204, headers={**_BASE_HEADERS, **self._cors(request)})

    async def _handle_stream(self, request: web.Request) -> web.StreamResponse:
        device, _ = await self._authenticate(request, {DEVICE_ACTIVE})
        if self._streams.get(device.id, 0) >= MAX_STREAMS_PER_DEVICE:
            return self._json(request, {"error": "too_many_streams"}, status=429)
        self._streams[device.id] = self._streams.get(device.id, 0) + 1
        wake = asyncio.Event()
        self._stream_tasks.add(wake)
        unsubscribe = self.facade.subscribe(lambda _cursor: wake.set())
        # a picked light or thermostat changed: {"home": true}, and the app asks
        # for the states if it shows them (older apps ignore the line)
        home_changed = False

        def on_home() -> None:
            nonlocal home_changed
            home_changed = True
            wake.set()

        unsubscribe_home = self.facade.subscribe_home(on_home)
        response = web.StreamResponse(
            headers={**_BASE_HEADERS, **self._cors(request), "Content-Type": "application/x-ndjson"}
        )
        try:
            await response.prepare(request)
            deadline = asyncio.get_running_loop().time() + STREAM_LIFETIME
            cursor = self.facade.cursor
            await response.write(json.dumps({"cursor": cursor}).encode() + b"\n")
            while asyncio.get_running_loop().time() < deadline:
                try:
                    await asyncio.wait_for(wake.wait(), STREAM_KEEPALIVE)
                except TimeoutError:
                    await response.write(b"\n")
                    continue
                wake.clear()
                if not self._still_allowed(device):
                    break
                if home_changed:
                    home_changed = False
                    await response.write(b'{"home":true}\n')
                    if self.facade.cursor == cursor:
                        continue
                cursor = self.facade.cursor
                await response.write(json.dumps({"cursor": cursor}).encode() + b"\n")
            await response.write_eof()
        except ConnectionResetError, asyncio.CancelledError:
            pass
        finally:
            unsubscribe()
            unsubscribe_home()
            self._stream_tasks.discard(wake)
            self._streams[device.id] -= 1
            if not self._streams[device.id]:
                del self._streams[device.id]
        return response

    # ------------------------------------------------------------------- home

    async def _handle_home(self, request: web.Request) -> web.StreamResponse:
        """The lights and thermostats an admin picked for the phones, with their states."""
        await self._authenticate(request, {DEVICE_ACTIVE})
        return self._json(request, {"things": self.facade.home_things()})

    async def _handle_home_act(self, request: web.Request) -> web.StreamResponse:
        """Switch a picked light, or set a picked thermostat; answers with the states."""
        device, body = await self._authenticate(request, {DEVICE_ACTIVE})
        payload = _json_object(body)
        entity_id, on, temperature = (
            payload.get("entity_id"),
            payload.get("on"),
            payload.get("temperature"),
        )
        valid = (
            isinstance(entity_id, str)
            and len(entity_id) <= 255
            and (on is None) != (temperature is None)
            and (on is None or isinstance(on, bool))
            and (
                temperature is None
                or (isinstance(temperature, int | float) and not isinstance(temperature, bool))
            )
        )
        if not valid or not isinstance(entity_id, str):
            return self._json(request, {"error": "invalid_request"}, status=400)
        if not self._home_actions_per_device.allow(device.id):
            return self._json(request, {"error": "too_many_requests"}, status=429)
        try:
            await self.facade.home_act(
                device.member_id,
                device.id,
                entity_id,
                on=on,
                temperature=None if temperature is None else float(temperature),
            )
        except ValueError as err:
            return self._json(request, {"error": str(err)}, status=400)
        return self._json(request, {"things": self.facade.home_things()})

    async def _handle_sign_out(self, request: web.Request) -> web.StreamResponse:
        device, _ = await self._authenticate(request, {DEVICE_PENDING, DEVICE_ACTIVE})
        self.state.revoke_device(device.id, reason="signed_out")
        return web.Response(status=204, headers={**_BASE_HEADERS, **self._cors(request)})

    async def _handle_push_get(self, request: web.Request) -> web.StreamResponse:
        device, _ = await self._authenticate(request, {DEVICE_ACTIVE})
        return self._json(request, self._push_state(device))

    async def _handle_push_set(self, request: web.Request) -> web.StreamResponse:
        device, body = await self._authenticate(request, {DEVICE_ACTIVE})
        payload = _json_object(body)
        topics = payload.get("topics", {})
        if (
            set(payload) - {"subscription", "topics"}
            or not isinstance(topics, dict)
            or set(topics) - set(PUSH_TOPICS)
            or not all(isinstance(v, bool) for v in topics.values())
        ):
            return self._json(request, {"error": "invalid_request"}, status=400)
        raw = payload.get("subscription")
        if raw is None:
            self.state.set_push(device.id, None, {})
        else:
            try:
                subscription = Subscription.parse(raw)
            except ValueError as err:
                return self._json(request, {"error": str(err)}, status=400)
            self.state.set_push(
                device.id,
                {
                    "endpoint": subscription.endpoint,
                    "p256dh": subscription.p256dh,
                    "auth": subscription.auth,
                },
                topics,
            )
        return self._json(request, self._push_state(device))

    def _push_state(self, device: Device) -> dict[str, Any]:
        if self.state.vapid_key is None:
            self.state.vapid_key = generate_vapid_key()
            self.state.changed()
        push = device.push
        return {
            "public_key": vapid_public_key(self.state.vapid_key),
            "endpoint": push["endpoint"] if push else None,
            "topics": push["topics"] if push else None,
        }

    # ---------------------------------------------------------- for the panel

    def wake_streams(self) -> None:
        """Make open streams re-check whether they may continue."""
        for wake in list(self._stream_tasks):
            wake.set()

    # ------------------------------------------------------------- the checks

    def _check_enabled(self, request: web.Request) -> None:
        if not self.state.settings.enabled or not self.state.settings.public_host:
            raise NotFound
        if request.query_string:
            raise NotFound  # not signed, and nothing reads one

    def _check_ip(self, request: web.Request) -> str:
        ip = client_key(request.remote)
        if self._lockout.locked(ip):
            raise NotFound
        # per address first, so one flooding address cannot use up everyone's share
        if not self._per_ip.allow(ip) or not self._global.allow("all"):
            raise NotFound
        return ip

    def _check_origin(self, request: web.Request) -> str | None:
        """Browsers send Origin; it must be ours or an allowed app origin."""
        origin = request.headers.get("Origin")
        if origin is None:
            return None
        settings = self.state.settings
        if origin == settings.public_origin or origin in settings.allowed_origins():
            return origin
        raise NotFound

    def _cors(self, request: web.Request) -> dict[str, str]:
        origin = request.headers.get("Origin")
        if origin and origin in self.state.settings.allowed_origins():
            return {"Access-Control-Allow-Origin": origin, "Vary": "Origin"}
        return {}

    def _json(self, request: web.Request, body: Any, status: int = 200) -> web.Response:
        return web.Response(
            status=status,
            body=json.dumps(body, separators=(",", ":")).encode(),
            content_type="application/json",
            headers={**_BASE_HEADERS, **self._cors(request)},
        )

    def _still_allowed(self, device: Device) -> bool:
        current = self.state.devices.get(device.id)
        return (
            self.state.settings.enabled and current is not None and current.status == DEVICE_ACTIVE
        )

    async def _authenticate(self, request: web.Request, statuses: set[str]) -> tuple[Device, bytes]:
        """Verify the request signature; return the device and body, or raise NotFound."""
        self._check_enabled(request)
        self._check_origin(request)
        headers = request.headers
        device_id = headers.get(H_DEVICE, "")
        if DEVICE_PENDING in statuses:
            self.state.expire_pending()
        known = self.state.devices.get(device_id) if _ID_RE.fullmatch(device_id) else None
        if known is not None:
            # A real device ID (unguessable): only that device's own budget
            # applies, not its address's or everyone's, so strangers on the same
            # address (carrier NAT) or a flood from elsewhere cannot stop a
            # phone. Bad signatures still count against the address.
            ip = client_key(request.remote)
            if not self._per_device.allow(known.id):
                raise NotFound
        else:
            ip = self._check_ip(request)
        body = await _read_body(request)  # only after the limits
        host = self.state.settings.public_host
        assert host is not None
        timestamp = headers.get(H_TIMESTAMP, "")
        nonce = headers.get(H_NONCE, "")
        signature = headers.get(H_SIGNATURE, "")
        if not (
            _ID_RE.fullmatch(device_id)
            and timestamp.isascii()
            and timestamp.isdigit()
            and len(timestamp) <= 15
            and _NONCE_RE.fullmatch(nonce)
            and 0 < len(signature) <= 100
        ):
            self._failure(request, ip, None, "auth_failed")
            raise NotFound
        device = self.state.devices.get(device_id)
        now_ms = int(self._wall_clock() * 1000)
        message = canonical(host, request.method, request.path, timestamp, nonce, body)
        if device is None:
            # Do the same work as for a real device, so timing does not reveal IDs.
            verify(_DUMMY_KEY, message, signature)
            self._failure(request, ip, None, "auth_failed")
            raise NotFound
        if device.status not in statuses:
            # A revoked (or not yet confirmed) phone that signs correctly is its
            # owner's phone retrying, not an attacker: refuse it, but do not let it
            # lock out the household's shared address.
            if not verify(load_public_key(device.public_key), message, signature):
                self._failure(request, ip, device.id, "auth_failed")
            raise NotFound
        if abs(now_ms - int(timestamp)) > CLOCK_SKEW_MS:
            self._failure(request, ip, device.id, "auth_failed")
            raise NotFound
        if int(timestamp) < self._started_ms or int(timestamp) <= self._replay_floor.get(
            device.id, 0
        ):
            # Signed before this start: the nonces it might repeat are forgotten.
            # The phone's next request is newer.
            raise NotFound
        seen = self._nonces.setdefault(device.id, {})
        for old, expiry in list(seen.items()):
            if expiry < now_ms:
                del seen[old]
        if nonce in seen:
            self._failure(request, ip, device.id, "replay")
            raise NotFound
        if not verify(load_public_key(device.public_key), message, signature):
            self._failure(request, ip, device.id, "auth_failed")
            raise NotFound
        seen[nonce] = now_ms + NONCE_TTL_MS
        if not self.facade.member_exists(device.member_id):
            raise NotFound  # revoked when the member was deleted; this is the second line
        self.state.seen(device, ip)
        self.state.accepted(device, int(timestamp))
        return device, body

    def _failure(
        self,
        request: web.Request,
        ip: str,
        device_id: str | None,
        kind: str,
        detail: str | None = None,
    ) -> None:
        # Behind a proxy that does not pass on the client's address, every phone
        # shares one address: locking it out would lock out the family. Guessing
        # gains nothing there anyway (signatures, five codes per pairing window).
        if shared_address(request.remote):
            if self._failure_logged.allow(ip):
                self.state.log(
                    kind, device_id=device_id, source_ip=ip, detail=detail or request.path
                )
                self.state.changed()
            return
        if self._lockout.fail(ip):
            self.state.log("lockout", device_id=device_id, source_ip=ip)
            self.state.changed()
            self.facade.emit("hubbub_auth_lockout", {"source_ip": ip})
        elif self._failure_logged.allow(ip):
            self.state.log(kind, device_id=device_id, source_ip=ip, detail=detail or request.path)
            self.state.changed()


def shared_address(remote: str | None) -> bool:
    """Whether an address may stand for many clients.

    A proxy that does not pass on who is asking (Home Assistant's
    trusted_proxies not set up) connects from loopback or a private address;
    so does everyone at home.
    """
    try:
        address = ipaddress.ip_address(remote or "")
    except ValueError:
        return True
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_private or address.is_loopback


def client_key(remote: str | None) -> str:
    """The address limits apply to; IPv6 by /64, which one household usually has."""
    if not remote:
        return "unknown"
    try:
        address = ipaddress.ip_address(remote)
    except ValueError:
        return remote
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        if address.is_loopback:
            return "::1"
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)


async def _read_body(request: web.Request) -> bytes:
    """Read at most MAX_BODY bytes; larger bodies are refused."""
    if request.content_length is not None and request.content_length > MAX_BODY:
        raise NotFound
    chunks: list[bytes] = []
    size = 0
    while chunk := await request.content.readany():
        size += len(chunk)
        if size > MAX_BODY:
            raise NotFound
        chunks.append(chunk)
    return b"".join(chunks)


def _json_object(body: bytes) -> dict[str, Any]:
    try:
        payload = json.loads(body)
    except ValueError, RecursionError:  # RecursionError: nested too deeply
        raise NotFound from None
    if not isinstance(payload, dict):
        raise NotFound
    return payload


# A throwaway key used to spend the same time on unknown device IDs.
_DUMMY_KEY = ec.generate_private_key(ec.SECP256R1()).public_key()
