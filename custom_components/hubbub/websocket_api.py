"""WebSocket commands for the HA panel and the wall tablet (HA-authenticated).

The sync command speaks exactly the same protocol as the phone gateway will:
push operations, pull changes since a cursor. Only the transport and the
authentication differ.
"""

from __future__ import annotations

import contextlib
from dataclasses import asdict
import json
from typing import TYPE_CHECKING, Any

from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_connect
import voluptuous as vol

from .callers import principal_for_user
from .const import CONF_HOUSEHOLD_NAME, DOMAIN, SIGNAL_CHANGED, SIGNAL_HOME_CHANGED
from .domain import (
    MAX_OPS_PER_REQUEST,
    Principal,
    Rejected,
    RequestError,
    Role,
    is_adult,
    new_ulid,
)
from .domain import display as display_format
from .domain.pin import hash_pin, valid_pin, verify_pin
from .domain.schema import MODULES
from .events import EVENT_HOME_ACTION, EVENT_PIN_LOCKED
from .gateway.signature import b64url_encode
from .gateway.state import CENTRAL_APP_ORIGIN, FEED_SCOPES
from .home import HomeControl, HomeError
from .ics import MAX_IMPORT, IcsError, calendar_name, drafts, parse
from .sources import MAX_URL, SourceError, fetch_ics, fetch_regions, normalize_ics_url

if TYPE_CHECKING:
    from homeassistant.auth.models import User

    from . import HubbubConfigEntry

API_VERSION = 1
MAX_WALL_ITEM_NAME = 120  # as the app's field (the schema's limit)


@callback
def async_setup(hass: HomeAssistant) -> None:
    """Register WebSocket commands."""
    websocket_api.async_register_command(hass, ws_info)
    websocket_api.async_register_command(hass, ws_sync)
    websocket_api.async_register_command(hass, ws_subscribe)
    websocket_api.async_register_command(hass, ws_users)
    websocket_api.async_register_command(hass, ws_read_ics)
    websocket_api.async_register_command(hass, ws_gateway_subscribe)
    websocket_api.async_register_command(hass, ws_wall_unlock)
    websocket_api.async_register_command(hass, ws_wall_act)
    websocket_api.async_register_command(hass, ws_wall_add_item)
    websocket_api.async_register_command(hass, ws_wall_lock)
    websocket_api.async_register_command(hass, ws_home_subscribe)
    websocket_api.async_register_command(hass, ws_home_act)
    for command in _ADMIN_COMMANDS:
        websocket_api.async_register_command(hass, command)


def _entry(hass: HomeAssistant) -> HubbubConfigEntry | None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return entries[0] if entries else None


def _not_loaded(connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_error(msg["id"], "not_loaded", "Hubbub is not set up")


@websocket_api.websocket_command({vol.Required("type"): "hubbub/info"})
@callback
def ws_info(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return household name, API version and who the caller is."""
    entry = _entry(hass)
    if entry is None:
        _not_loaded(connection, msg)
        return
    principal = principal_for_user(entry.runtime_data.household, connection.user)
    connection.send_result(
        msg["id"],
        {
            "household_name": entry.data[CONF_HOUSEHOLD_NAME],
            "api_version": API_VERSION,
            "capabilities": entry.runtime_data.household.capabilities(),
            "is_admin": principal.role is Role.ADMIN,
            "is_adult": is_adult(entry.runtime_data.household, principal),
            "member_id": principal.member_id,
            "user_id": connection.user.id,
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "hubbub/sync",
        vol.Required("cursor"): vol.Any(None, vol.All(int, vol.Range(min=0))),
        vol.Optional("ops", default=[]): vol.All(list, vol.Length(max=MAX_OPS_PER_REQUEST)),
    }
)
@callback
def ws_sync(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Push operations and pull changes since the cursor."""
    entry = _entry(hass)
    if entry is None:
        _not_loaded(connection, msg)
        return
    household = entry.runtime_data.household
    try:
        response = household.sync(
            msg["cursor"], msg["ops"], principal_for_user(household, connection.user)
        )
    except RequestError as err:
        connection.send_error(msg["id"], "invalid_request", str(err))
        return
    response["capabilities"] = household.capabilities()
    connection.send_result(msg["id"], response)


@websocket_api.websocket_command({vol.Required("type"): "hubbub/subscribe"})
@callback
def ws_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Send a nudge with the new cursor whenever something changes.

    The subscription outlives reloads of the integration, so panels and wall
    tablets that stay open for weeks keep getting updates.
    """
    entry = _entry(hass)
    if entry is None:
        _not_loaded(connection, msg)
        return

    @callback
    def nudge(cursor: int) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], {"cursor": cursor}))

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL_CHANGED, nudge)
    connection.send_result(msg["id"])
    nudge(entry.runtime_data.household.seq)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "hubbub/calendar/read_ics",
        vol.Required("text"): vol.All(str, vol.Length(max=MAX_IMPORT)),
    }
)
@websocket_api.async_response
async def ws_read_ics(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The events of an .ics file, to import; nothing is written here.

    The client shows them, the user picks, and the client writes them as
    ordinary events, with the same checks as every other change.
    """
    if (entry := _entry(hass)) is None:
        _not_loaded(connection, msg)
        return
    household = entry.runtime_data.household
    try:
        result = await hass.async_add_executor_job(drafts, msg["text"])
    except IcsError as err:
        connection.send_error(msg["id"], "invalid", err.code)
        return
    for draft in result["events"]:  # back on the loop: the household is not thread-safe
        draft["known"] = household.known("events", draft["id"])
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): "hubbub/users"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_users(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """List HA users, so an admin can link members to them."""
    users = await hass.auth.async_get_users()
    connection.send_result(
        msg["id"],
        [
            {"id": u.id, "name": u.name, "is_admin": u.is_admin}
            for u in users
            if not u.system_generated and u.is_active
        ],
    )


# ---------------------------------------------------------------- administration
#
# Everything about remote access is admin-only and exists only over the
# HA-authenticated WebSocket, never through the gateway.

_ADMIN_COMMANDS: list[Any] = []


def _admin(schema: dict[Any, Any], *, with_user: bool = False) -> Any:
    """Register an admin-only command that receives the loaded entry."""

    def decorator(func: Any) -> Any:
        @websocket_api.websocket_command(schema)
        @websocket_api.require_admin
        @websocket_api.async_response
        async def handler(
            hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
        ) -> None:
            entry = _entry(hass)
            if entry is None:
                _not_loaded(connection, msg)
                return
            try:
                if with_user:
                    result = await func(hass, entry, msg, connection.user)
                else:
                    result = await func(hass, entry, msg)
            except (ValueError, KeyError) as err:
                code = str(err).strip("'")
                connection.send_error(msg["id"], "invalid", code)
                return
            connection.send_result(msg["id"], result)

        _ADMIN_COMMANDS.append(handler)
        return handler

    return decorator


def _pairing_link(entry: HubbubConfigEntry, secret: str) -> str | None:
    settings = entry.runtime_data.remote.state.settings
    app_url = settings.app_url()
    if app_url is None or settings.public_url is None:
        return None
    payload = json.dumps({"v": 1, "u": settings.public_url, "s": secret}, separators=(",", ":"))
    return f"{app_url}#pair={b64url_encode(payload.encode())}"


def _gateway_snapshot(entry: HubbubConfigEntry) -> dict[str, Any]:
    remote = entry.runtime_data.remote
    state = remote.state
    state.expire_pending()
    window = remote.gateway.pairing.current()
    return {
        "settings": asdict(state.settings),
        "app_url": state.settings.app_url(),
        "central_app_origin": CENTRAL_APP_ORIGIN,
        "devices": [d.public() for d in state.devices.values()],
        "pairing": None
        if window is None
        else {
            "member_id": window.member_id,
            "code": window.credential("code"),  # None once used up
            "expires_at": window.expires_at.isoformat(),
            "attempts_left": window.attempts_left,
            "link": _pairing_link(entry, window.secret),
        },
        "selfcheck": remote.selfcheck.as_dict() if remote.selfcheck else None,
    }


@_admin({vol.Required("type"): "hubbub/gateway/get"})
async def ws_gateway_get(hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]) -> Any:
    """Settings, devices, open pairing window, self-check."""
    return _gateway_snapshot(entry)


@_admin(
    {
        vol.Required("type"): "hubbub/gateway/update",
        vol.Optional("enabled"): bool,
        vol.Optional("public_url"): vol.Any(None, vol.All(str, vol.Length(max=255))),
        vol.Optional("allow_central_app"): bool,
        vol.Optional("serve_local_app"): bool,
    }
)
async def ws_gateway_update(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """Change remote access settings; re-runs the self-check."""
    from . import async_run_entry_selfcheck

    values = {k: v for k, v in msg.items() if k not in ("type", "id")}
    if values.get("public_url") == "":
        values["public_url"] = None
    state = entry.runtime_data.remote.state
    if values.get("public_url") is None and "public_url" in values:
        values.setdefault("enabled", False)
    state.update_settings(**values)
    if {"public_url", "enabled"} & set(values):
        await async_run_entry_selfcheck(hass, entry)
    return _gateway_snapshot(entry)


@_admin({vol.Required("type"): "hubbub/gateway/selfcheck"})
async def ws_gateway_selfcheck(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """Run the exposure self-check now."""
    from . import async_run_entry_selfcheck

    await async_run_entry_selfcheck(hass, entry)
    return _gateway_snapshot(entry)


@_admin(
    {
        vol.Required("type"): "hubbub/pairing/open",
        vol.Required("member_id"): str,
    }
)
async def ws_pairing_open(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """Open a 10-minute pairing window for a member, adult or child.

    Admins only: a child's phone is paired by an adult, and it acts as the
    child (never as an adult).
    """
    remote = entry.runtime_data.remote
    if not remote.state.settings.enabled:
        raise ValueError("remote_access_off")
    if not remote.gateway.facade.member_exists(msg["member_id"]):
        raise ValueError("unknown_member")
    remote.gateway.pairing.open(msg["member_id"])
    remote.state.log("pairing_opened", detail=msg["member_id"])
    remote.state.changed()
    return _gateway_snapshot(entry)


@_admin({vol.Required("type"): "hubbub/pairing/close"})
async def ws_pairing_close(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """Close the pairing window."""
    entry.runtime_data.remote.gateway.pairing.close()
    entry.runtime_data.remote.state.changed()
    return _gateway_snapshot(entry)


@_admin(
    {
        vol.Required("type"): "hubbub/device/update",
        vol.Required("device_id"): str,
        vol.Required("action"): vol.In(["confirm", "revoke", "remove", "rename"]),
        vol.Optional("name"): vol.All(str, vol.Length(min=1, max=60)),
    }
)
async def ws_device_update(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """Confirm (after comparing check digits), revoke, remove or rename a device."""
    state = entry.runtime_data.remote.state
    device_id = msg["device_id"]
    if device_id not in state.devices:
        raise KeyError("unknown_device")
    match msg["action"]:
        case "confirm":
            state.confirm_device(device_id)
        case "revoke":
            state.revoke_device(device_id)
        case "remove":
            state.remove_device(device_id)
        case "rename":
            state.rename_device(device_id, msg.get("name") or state.devices[device_id].name)
    return _gateway_snapshot(entry)


@_admin({vol.Required("type"): "hubbub/audit"})
async def ws_audit(hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]) -> Any:
    """The audit log, newest first."""
    return [asdict(a) for a in reversed(entry.runtime_data.remote.state.audit)]


@websocket_api.websocket_command({vol.Required("type"): "hubbub/gateway/subscribe"})
@websocket_api.require_admin
@callback
def ws_gateway_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Nudge the admin panel whenever devices, settings or the audit log change."""
    entry = _entry(hass)
    if entry is None:
        _not_loaded(connection, msg)
        return

    @callback
    def on_change() -> None:
        connection.send_message(websocket_api.event_message(msg["id"], {}))

    unsubscribe = entry.runtime_data.remote.state.subscribe(on_change)

    @callback
    def close() -> None:
        with contextlib.suppress(ValueError):
            unsubscribe()

    connection.subscriptions[msg["id"]] = close
    connection.send_result(msg["id"])


# ------------------------------------------------------------------ the wall


@websocket_api.websocket_command(
    {
        vol.Required("type"): "hubbub/wall/unlock",
        vol.Required("member_id"): str,
        vol.Optional("pin"): vol.All(str, vol.Length(max=16)),
    }
)
@websocket_api.async_response
async def ws_wall_unlock(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Select a member on the wall tablet (with their PIN, if they have one)."""
    entry = _entry(hass)
    if entry is None:
        _not_loaded(connection, msg)
        return
    household = entry.runtime_data.household
    wall = entry.runtime_data.wall
    member_id = msg["member_id"]
    member = household.get("members", member_id)
    if member is None:
        connection.send_error(msg["id"], "invalid", "unknown_member")
        return
    if (retry := wall.guard.retry_after(member_id)) > 0:
        connection.send_error(msg["id"], "locked", f"retry_after:{int(retry) + 1}")
        return
    pin_hash = member.get("pin_hash")
    caller = principal_for_user(household, connection.user)
    if (
        not pin_hash
        and caller.role is Role.MEMBER
        and caller.member_id not in (None, member_id)
        and not is_adult(household, caller)
    ):
        # A child's own login (on their own device) is not a wall tablet: it
        # may not act as a sibling who has no PIN.
        connection.send_error(msg["id"], "unauthorized", "not_your_member")
        return
    if pin_hash:
        pin = msg.get("pin")
        if pin is None:
            connection.send_error(msg["id"], "pin_required", "pin_required")
            return
        # Counted before the (slow) check, so guesses sent at once all count.
        locked_for = wall.guard.failed(member_id)
        if not await hass.async_add_executor_job(verify_pin, pin, pin_hash):
            if locked_for:
                # someone is guessing: let automations tell a parent
                hass.bus.async_fire(
                    EVENT_PIN_LOCKED,
                    {"member_id": member_id, "name": member["name"], "seconds": int(locked_for)},
                )
            connection.send_error(msg["id"], "wrong_pin", "wrong_pin")
            return
        wall.guard.succeeded(member_id)
    token = wall.open(member_id, connection.user.id)
    principal = Principal(Role.DISPLAY, member_id)
    connection.send_result(
        msg["id"],
        {"token": token, "member_id": member_id, "is_adult": is_adult(household, principal)},
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "hubbub/wall/act",
        vol.Required("token"): str,
        vol.Required("ops"): vol.All(list, vol.Length(max=MAX_OPS_PER_REQUEST)),
    }
)
@callback
def ws_wall_act(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Apply operations as the member selected on the wall.

    An adult who typed their PIN acts as that adult, like their own phone (and
    like the ESP32 display after the PIN), so they may also add and change
    events and tasks there. Everyone else acts as the wall (``Role.DISPLAY``):
    check off, ask for rewards, nothing to plan.
    """
    entry = _entry(hass)
    if entry is None:
        _not_loaded(connection, msg)
        return
    member_id = entry.runtime_data.wall.use(msg["token"], connection.user.id)
    if member_id is None:
        connection.send_error(msg["id"], "session_expired", "session_expired")
        return
    household = entry.runtime_data.household
    principal = Principal(Role.DISPLAY, member_id)
    if is_adult(household, principal):  # an adult with a PIN, so the PIN was typed
        principal = Principal(Role.MEMBER, member_id)
    try:
        results = household.apply(msg["ops"], principal)
    except RequestError as err:
        connection.send_error(msg["id"], "invalid_request", str(err))
        return
    connection.send_result(msg["id"], {"results": [r.as_dict() for r in results]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "hubbub/wall/add_item",
        vol.Optional("member_id"): vol.Any(None, str),
        vol.Required("list_id"): str,
        vol.Required("name"): vol.All(str, vol.Length(max=MAX_WALL_ITEM_NAME)),
    }
)
@callback
def ws_wall_add_item(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Put something on a shopping list for whoever tapped their face on the wall.

    As at the ESP32 display: no PIN, because it is a name on the list and not
    a permission; an item still to buy is not added twice, and one that was
    bought comes back. Answers ``added``, ``back`` or ``present``. Without a
    member (a household nobody is in yet) it is added as the tablet's login.
    """
    entry = _entry(hass)
    if entry is None:
        _not_loaded(connection, msg)
        return
    household = entry.runtime_data.household
    caller = principal_for_user(household, connection.user)
    member_id = msg.get("member_id")
    if member_id is not None and household.get("members", member_id) is None:
        connection.send_error(msg["id"], "invalid", "unknown_member")
        return
    if (
        member_id is not None
        and caller.role is Role.MEMBER
        and caller.member_id not in (None, member_id)
        and not is_adult(household, caller)
    ):
        # as for hubbub/wall/unlock: a child's own login is not a wall tablet
        connection.send_error(msg["id"], "unauthorized", "not_your_member")
        return
    record_id = new_ulid()
    try:
        op = display_format.add_item_op(
            household, msg["list_id"], msg["name"], new_ulid(), record_id, MAX_WALL_ITEM_NAME
        )
    except RequestError as err:
        if str(err) == "already_there":
            connection.send_result(msg["id"], {"status": "present"})
        else:
            connection.send_error(msg["id"], "invalid_request", str(err))
        return
    principal = caller if member_id is None else Principal(Role.DISPLAY, member_id)
    [result] = household.apply([op], principal)
    if result.status != "applied":
        connection.send_error(msg["id"], "rejected", result.error or result.status)
        return
    connection.send_result(
        msg["id"], {"status": "added" if op["record_id"] == record_id else "back"}
    )


@websocket_api.websocket_command(
    {vol.Required("type"): "hubbub/wall/lock", vol.Required("token"): str}
)
@callback
def ws_wall_lock(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """End a wall session."""
    entry = _entry(hass)
    if entry is not None:
        entry.runtime_data.wall.close(msg["token"])
    connection.send_result(msg["id"])


# ------------------------------------------------------- lights and heating
#
# The wall tablet shows and switches what an admin picked for the phones. It is
# logged in to Home Assistant, so it could call any action there anyway: these
# commands give nothing beyond that. They offer only the picked entities, and
# only what this user may read and control in Home Assistant.


def _things_for(home: HomeControl, user: User) -> list[dict[str, Any]]:
    return [
        t
        for t in home.things()
        if all(user.permissions.check_entity(e, POLICY_READ) for e in t.get("members", [t["id"]]))
    ]


@websocket_api.websocket_command({vol.Required("type"): "hubbub/home/subscribe"})
@callback
def ws_home_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The picked lights and thermostats now, and again whenever they change.

    Like hubbub/subscribe, the subscription outlives reloads of the integration.
    """
    if _entry(hass) is None:
        _not_loaded(connection, msg)
        return

    @callback
    def send() -> None:
        entry = _entry(hass)
        things = [] if entry is None else _things_for(entry.runtime_data.home, connection.user)
        connection.send_message(websocket_api.event_message(msg["id"], {"things": things}))

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL_HOME_CHANGED, send)
    connection.send_result(msg["id"])
    send()


@websocket_api.websocket_command(
    {
        vol.Required("type"): "hubbub/home/act",
        vol.Required("entity_id"): vol.All(str, vol.Length(max=255)),
        vol.Optional("on"): bool,
        vol.Optional("temperature"): vol.Any(int, float),
    }
)
@websocket_api.async_response
async def ws_home_act(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Switch a picked light or set a picked thermostat, from the wall tablet.

    Reported as ``hubbub_home_action`` with the Home Assistant user.
    """
    entry = _entry(hass)
    if entry is None:
        _not_loaded(connection, msg)
        return
    on, temperature = msg.get("on"), msg.get("temperature")
    if (on is None) == (temperature is None) or isinstance(temperature, bool):
        connection.send_error(msg["id"], "invalid", "invalid_request")
        return
    entity_id = msg["entity_id"]
    home = entry.runtime_data.home
    try:
        members = home.members(entity_id)
    except HomeError as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    if not all(connection.user.permissions.check_entity(e, POLICY_CONTROL) for e in members):
        connection.send_error(msg["id"], "unauthorized", "unauthorized")
        return
    context = Context(user_id=connection.user.id)
    try:
        if on is not None:
            await home.async_switch(entity_id, on, context)
        else:
            await home.async_set_temperature(entity_id, float(temperature), context)
    except HomeError as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    hass.bus.async_fire(
        EVENT_HOME_ACTION,
        {
            "user_id": connection.user.id,
            "entity_id": entity_id,
            **({"on": on} if on is not None else {"temperature": temperature}),
        },
        context=context,
    )
    connection.send_result(msg["id"], {"things": _things_for(home, connection.user)})


# ------------------------------------------------------- members and points


@_admin(
    {
        vol.Required("type"): "hubbub/member/set_pin",
        vol.Required("member_id"): str,
        vol.Required("pin"): vol.Any(None, str),
    }
)
async def ws_member_set_pin(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """Set or clear a member's wall PIN."""
    pin = msg["pin"]
    if pin is not None and not valid_pin(pin):
        raise ValueError("invalid_pin")
    pin_hash = None if pin is None else await hass.async_add_executor_job(hash_pin, pin)
    entry.runtime_data.household.set_pin_hash(msg["member_id"], pin_hash)
    entry.runtime_data.wall.close_member(msg["member_id"])
    entry.runtime_data.wall.guard.succeeded(msg["member_id"])
    return None


@_admin(
    {
        vol.Required("type"): "hubbub/points/adjust",
        vol.Required("member_id"): str,
        vol.Required("delta"): vol.All(int, vol.Range(min=-100_000, max=100_000)),
        vol.Optional("note"): vol.Any(None, vol.All(str, vol.Length(max=200))),
    },
    with_user=True,
)
async def ws_points_adjust(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any], user: User
) -> Any:
    """Correct a member's points by hand."""
    household = entry.runtime_data.household
    if msg["delta"] == 0:
        raise ValueError("invalid_delta")
    by = principal_for_user(household, user).member_id
    try:
        return household.adjust_points(msg["member_id"], msg["delta"], msg.get("note"), by)
    except Rejected as err:
        raise ValueError(err.code) from err


# ------------------------------------------------------------------ weather


@_admin(
    {
        vol.Required("type"): "hubbub/weather/select",
        vol.Required("entity_id"): vol.Any(None, vol.All(str, vol.Length(max=255))),
    }
)
async def ws_weather_select(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """Pick the weather entity shown in the Today view and on the wall."""
    entity_id = msg["entity_id"]
    if entity_id is not None and (
        not entity_id.startswith("weather.") or hass.states.get(entity_id) is None
    ):
        raise ValueError("unknown_entity")
    entry.runtime_data.weather.async_select(entity_id)
    return {"entity_id": entity_id}


@_admin(
    {
        vol.Required("type"): "hubbub/modules/update",
        vol.Required("modules"): vol.All([vol.In(MODULES)], vol.Unique()),
    }
)
async def ws_modules_update(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """Switch parts of Hubbub on and off for the household (nothing is deleted)."""
    household = entry.runtime_data.household
    household.set_modules(msg["modules"])
    return {"modules": household.modules}


# --------------------------------------------------------------------- home


@_admin({vol.Required("type"): "hubbub/home/get"})
async def ws_home_get(hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]) -> Any:
    """The lights and thermostats picked for the phones, and all that could be."""
    home = entry.runtime_data.home
    return {
        "entity_ids": home.entity_ids,
        "groups": home.groups,
        "heating": home.heating,
        "names": home.names,
        "candidates": home.candidates(),
    }


@_admin(
    {
        vol.Required("type"): "hubbub/home/select",
        vol.Required("entity_ids"): vol.All(
            [vol.All(str, vol.Length(max=255))], vol.Length(max=200)
        ),
        vol.Optional("groups"): vol.All(
            [vol.All([vol.All(str, vol.Length(max=255))], vol.Length(max=20))],
            vol.Length(max=60),
        ),
        vol.Optional("heating"): vol.All([vol.All(str, vol.Length(max=255))], vol.Length(max=60)),
        vol.Optional("names"): vol.All(
            {vol.All(str, vol.Length(max=255)): vol.All(str, vol.Length(max=200))},
            vol.Length(max=60),
        ),
    }
)
async def ws_home_select(hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]) -> Any:
    """Pick what the phones, the wall and the displays show and switch.

    Groups, switches with the heating and own names stay as they were unless given.
    """
    home = entry.runtime_data.home
    chosen = home.async_select(
        msg["entity_ids"], msg.get("groups"), msg.get("heating"), msg.get("names")
    )
    return {
        "entity_ids": chosen,
        "groups": home.groups,
        "heating": home.heating,
        "names": home.names,
    }


# ----------------------------------------------------------------- shopping


@_admin({vol.Required("type"): "hubbub/shopping/sources/get"})
async def ws_shopping_sources_get(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """The to-do lists whose items move to shopping lists, and all that could be picked."""
    return entry.runtime_data.inbox.snapshot()


@_admin(
    {
        vol.Required("type"): "hubbub/shopping/sources/select",
        vol.Required("list_id"): vol.All(str, vol.Length(max=64)),
        vol.Required("entity_id"): vol.Any(None, vol.All(str, vol.Length(max=255))),
    }
)
async def ws_shopping_sources_select(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """Pick the to-do list a shopping list takes its items from (for example Alexa's)."""
    inbox = entry.runtime_data.inbox
    inbox.async_select(msg["list_id"], msg["entity_id"])
    return inbox.snapshot()


# ------------------------------------------------------------ notifications

_TIME = vol.Any(None, "", vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"))


@_admin({vol.Required("type"): "hubbub/notifications/get"})
async def ws_notifications_get(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """When the morning summary and the open tasks go out."""
    notifier = entry.runtime_data.notifier
    return {"digest_time": notifier.digest_time, "tasks_time": notifier.tasks_time}


@_admin(
    {
        vol.Required("type"): "hubbub/notifications/update",
        vol.Optional("digest_time"): _TIME,
        vol.Optional("tasks_time"): _TIME,
    }
)
async def ws_notifications_update(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """Change the times (empty: off)."""
    notifier = entry.runtime_data.notifier
    values = {k: msg[k] or None for k in ("digest_time", "tasks_time") if k in msg}
    notifier.async_update_settings(**values)
    return {"digest_time": notifier.digest_time, "tasks_time": notifier.tasks_time}


@_admin({vol.Required("type"): "hubbub/notifications/test", vol.Required("device_id"): str})
async def ws_notifications_test(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """Send a test notification to one phone."""
    state = entry.runtime_data.remote.state
    device = state.devices.get(msg["device_id"])
    if device is None or device.push is None:
        raise ValueError("no_subscription")
    sent = await entry.runtime_data.notifier.async_send(
        None, {"k": "test"}, topic=None, ttl=600, device_ids=[device.id]
    )
    push = state.devices[device.id].push
    return {"sent": bool(sent), "error": push.get("last_error") if push else "push_expired"}


_REGIONS_CACHE = f"{DOMAIN}_holiday_regions"


@_admin(
    {
        vol.Required("type"): "hubbub/holidays/regions",
        vol.Optional("country"): vol.All(str, vol.Length(max=2)),
    }
)
async def ws_holiday_regions(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """Countries, or a country's regions, for adding school or public holidays."""
    language = (hass.config.language or "en").split("-")[0]
    country = msg.get("country")
    cache: dict[tuple[str, str | None], list[dict[str, str]]] = hass.data.setdefault(
        _REGIONS_CACHE, {}
    )
    if (language, country) not in cache:
        try:
            regions = await fetch_regions(async_get_clientsession(hass), language, country)
        except SourceError as err:
            raise ValueError(err.code) from err
        cache[language, country] = regions
    return {"regions": cache[language, country], "country": hass.config.country}


@_admin(
    {
        vol.Required("type"): "hubbub/calendars/subscribe",
        vol.Required("url"): vol.All(str, vol.Length(max=MAX_URL + 16)),
        vol.Optional("calendar_id"): str,
        vol.Optional("name"): vol.Any(None, vol.All(str, vol.Length(max=60))),
        vol.Optional("color"): vol.Any(None, str),
        vol.Optional("member_id"): vol.Any(None, str),
    }
)
async def ws_calendars_subscribe(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """Show a calendar from an .ics address, or give a subscription a new address.

    The address is read once here, so a wrong one is refused right away. It is
    stored on the server only: clients see the calendar, never the address.
    """
    url = normalize_ics_url(msg["url"])
    try:
        text = await fetch_ics(async_get_clientsession(hass), url)
        await hass.async_add_executor_job(parse, text)
    except (SourceError, IcsError) as err:
        raise ValueError(err.code) from err
    values = {k: msg[k] for k in ("name", "color", "member_id") if k in msg}
    if msg.get("calendar_id") is None and not values.get("name"):
        values["name"] = calendar_name(text) or "iCal"
    try:
        calendar_id = entry.runtime_data.household.subscribe_calendar(
            url, values, msg.get("calendar_id")
        )
    except Rejected as err:
        raise ValueError(err.code) from err
    return {"calendar_id": calendar_id}


# ------------------------------------------------------------------ feeds


def _feeds(entry: HubbubConfigEntry) -> list[dict[str, Any]]:
    return [f.public() for f in entry.runtime_data.remote.state.feeds.values()]


@_admin({vol.Required("type"): "hubbub/feeds/list"})
async def ws_feeds_list(hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]) -> Any:
    """Calendar feeds of every member (without their addresses)."""
    return {"feeds": _feeds(entry)}


@_admin(
    {
        vol.Required("type"): "hubbub/feeds/create",
        vol.Required("member_id"): str,
        vol.Required("scope"): vol.In(FEED_SCOPES),
        vol.Optional("name"): vol.Any(None, vol.All(str, vol.Length(max=60))),
    }
)
async def ws_feeds_create(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """A feed for a member; its address is in this answer only (only a hash is kept)."""
    if entry.runtime_data.household.get("members", msg["member_id"]) is None:
        raise ValueError("unknown_member")
    remote = entry.runtime_data.remote
    settings = remote.state.settings
    if not settings.enabled or not settings.public_url:
        raise ValueError("remote_access_off")  # phones reach feeds through the gateway
    feed, token = remote.state.add_feed(msg["member_id"], msg["scope"], name=msg.get("name"))
    return {"feed": feed.public(), "url": remote.gateway.feed_url(token), "feeds": _feeds(entry)}


@_admin({vol.Required("type"): "hubbub/feeds/revoke", vol.Required("feed_id"): str})
async def ws_feeds_revoke(
    hass: HomeAssistant, entry: HubbubConfigEntry, msg: dict[str, Any]
) -> Any:
    """Stop a feed: its address answers 404 from now on."""
    entry.runtime_data.remote.state.revoke_feed(msg["feed_id"])
    return {"feeds": _feeds(entry)}
