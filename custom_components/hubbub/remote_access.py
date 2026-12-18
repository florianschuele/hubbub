"""Glue between Home Assistant and the gateway: routes, persistence, app files.

This module may use ``hass``; the gateway package itself may not.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import mimetypes
from pathlib import Path
from typing import TYPE_CHECKING, Any

from aiohttp import web
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import feed, ics
from .const import DOMAIN, SAVE_DELAY, STORAGE_VERSION
from .domain import Change, Household
from .gateway.facade import GatewayFacade, HomeAccess
from .gateway.state import GatewayState
from .gateway.views import Gateway

if TYPE_CHECKING:
    from .selfcheck import SelfCheckResult

APP_URL = "/hubbub-app"
APP_DIR = Path(__file__).parent / "frontend" / "app"

# Served with the app when it comes from the Pi (DESIGN.md 9.4: the same header
# set as the central host).
APP_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; manifest-src 'self'; worker-src 'self'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Permissions-Policy": "camera=(self), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}

_HOLDER = f"{DOMAIN}_gateway_holder"


@dataclass
class RemoteAccess:
    """The gateway of the loaded household and what belongs to it."""

    state: GatewayState
    gateway: Gateway
    store: Store[dict[str, Any]]
    selfcheck: SelfCheckResult | None = None
    _unsubscribers: list[Callable[[], None]] = field(default_factory=list)

    def close(self) -> None:
        """Detach listeners."""
        for unsubscribe in self._unsubscribers:
            unsubscribe()
        self._unsubscribers.clear()
        self.gateway.wake_streams()


@dataclass
class _Holder:
    remote: RemoteAccess | None = None


def _holder(hass: HomeAssistant) -> _Holder:
    holder: _Holder | None = hass.data.get(_HOLDER)
    if holder is None:
        holder = hass.data[_HOLDER] = _Holder()
        _register_routes(hass, holder)
    return holder


def _register_routes(hass: HomeAssistant, holder: _Holder) -> None:
    """Add gateway routes once per HA run; they answer 404 while unloaded."""
    router = hass.http.app.router
    # Every method goes to one handler per path: a method without an endpoint
    # gets the same 404 as a path without one (aiohttp would answer 405, which
    # tells a scanner that something is there).
    by_path: dict[str, dict[str, str]] = {}
    for method, path, name in Gateway.routes():
        by_path.setdefault(path, {})[method] = name

    for path, names in by_path.items():

        async def handler(
            request: web.Request, names: dict[str, str] = names
        ) -> web.StreamResponse:
            remote = holder.remote
            name = names.get(request.method)
            if remote is None or name is None:
                return _not_found()
            return await remote.gateway.dispatch(name, request)

        router.add_route("*", path, handler)

    async def app_handler(request: web.Request) -> web.StreamResponse:
        remote = holder.remote
        settings = remote.state.settings if remote else None
        if request.method != "GET" or settings is None:
            return _not_found()
        if not (settings.enabled and settings.serve_local_app):
            return _not_found()
        if "path" not in request.match_info:
            return await _redirect_to_app(request)
        return await _serve_app_file(hass, request.match_info["path"])

    router.add_route("*", APP_URL, app_handler)
    router.add_route("*", APP_URL + "/{path:.*}", app_handler)


def _not_found() -> web.Response:
    return web.Response(status=404, text="404: Not Found")


async def _redirect_to_app(request: web.Request) -> web.StreamResponse:
    raise web.HTTPFound(APP_URL + "/")


async def _serve_app_file(hass: HomeAssistant, path: str) -> web.StreamResponse:
    """Serve one file of the app build, never anything outside it."""
    root = APP_DIR.resolve()
    try:
        target = (root / (path or "index.html")).resolve()
    except ValueError, OSError:  # a NUL byte, an over-long name
        return web.Response(status=404, text="404: Not Found")
    if not target.is_relative_to(root):
        return web.Response(status=404, text="404: Not Found")
    is_file = await hass.async_add_executor_job(target.is_file)
    if not is_file:
        # unknown paths inside the app fall back to the app shell
        target = root / "index.html"
        if not await hass.async_add_executor_job(target.is_file):
            return web.Response(status=404, text="404: Not Found")
    content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if target.name.endswith(".webmanifest"):
        content_type = "application/manifest+json"
    cache = "public, max-age=31536000, immutable" if "/assets/" in target.as_posix() else "no-cache"
    body = await hass.async_add_executor_job(target.read_bytes)
    return web.Response(
        body=body,
        content_type=content_type,
        headers={**APP_HEADERS, "Cache-Control": cache},
    )


async def async_setup_remote_access(
    hass: HomeAssistant,
    entry_id: str,
    household: Household,
    household_name: str,
    home: HomeAccess | None = None,
) -> RemoteAccess:
    """Load gateway state and start answering on the gateway routes."""
    store: Store[dict[str, Any]] = Store(
        hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.gateway", private=True, atomic_writes=True
    )
    state = GatewayState.from_data(await store.async_load())

    @callback
    def emit(event: str, data: dict[str, Any]) -> None:
        hass.bus.async_fire(event, data)

    async def read_ics(text: str) -> dict[str, Any]:
        return await hass.async_add_executor_job(ics.drafts, text)

    def write_feed(member_id: str, scope: str) -> str:
        return feed.build(
            household.records("events"),
            household.records("members"),
            member_id=member_id,
            scope=scope,
            tz_name=hass.config.time_zone,
            name=household_name,
            now=dt_util.utcnow(),
        )

    facade = GatewayFacade(household, household_name, emit, read_ics, write_feed, home)
    gateway = Gateway(facade, state)
    remote = RemoteAccess(state=state, gateway=gateway, store=store)

    @callback
    def on_state_change() -> None:
        store.async_delay_save(state.to_data, SAVE_DELAY)
        gateway.wake_streams()

    @callback
    def on_household_change(changes: list[Change]) -> None:
        for change in changes:
            if change.collection != "members":
                continue
            # A member changed from adult to child keeps their phones: the
            # gateway looks up what a phone may do with every request, so
            # from now on they act as the child.
            if household.get("members", change.record_id) is None:
                state.revoke_member_devices(change.record_id)
                state.revoke_member_feeds(change.record_id)

    remote._unsubscribers.append(state.subscribe(on_state_change))
    remote._unsubscribers.append(
        state.subscribe_saves(lambda: store.async_delay_save(state.to_data, SAVE_DELAY))
    )
    remote._unsubscribers.append(household.subscribe(on_household_change))
    _holder(hass).remote = remote
    return remote


async def async_unload_remote_access(hass: HomeAssistant, remote: RemoteAccess) -> None:
    """Stop answering and save."""
    holder = _holder(hass)
    if holder.remote is remote:
        holder.remote = None
    remote.close()
    await remote.store.async_save(remote.state.to_data())
