"""WebSocket commands for the HA panel and the wall tablet (HA-authenticated).

The sync command speaks exactly the same protocol as the phone gateway will:
push operations, pull changes since a cursor. Only the transport and the
authentication differ.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
import voluptuous as vol

from .const import CONF_HOUSEHOLD_NAME, DOMAIN
from .domain import MAX_OPS_PER_REQUEST, Change, Household, Principal, RequestError, Role

if TYPE_CHECKING:
    from homeassistant.auth.models import User

    from . import HubbubConfigEntry

API_VERSION = 1
CAPABILITIES = ["members", "shopping"]


@callback
def async_setup(hass: HomeAssistant) -> None:
    """Register WebSocket commands."""
    websocket_api.async_register_command(hass, ws_info)
    websocket_api.async_register_command(hass, ws_sync)
    websocket_api.async_register_command(hass, ws_subscribe)
    websocket_api.async_register_command(hass, ws_users)


def _entry(hass: HomeAssistant) -> HubbubConfigEntry | None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return entries[0] if entries else None


def principal_for_user(household: Household, user: User) -> Principal:
    """Map an HA user to a planner principal."""
    member_id = next(
        (m["id"] for m in household.records("members") if m.get("ha_user_id") == user.id),
        None,
    )
    return Principal(Role.ADMIN if user.is_admin else Role.MEMBER, member_id)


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
            "capabilities": CAPABILITIES,
            "is_admin": principal.role is Role.ADMIN,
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
    response["capabilities"] = CAPABILITIES
    connection.send_result(msg["id"], response)


@websocket_api.websocket_command({vol.Required("type"): "hubbub/subscribe"})
@callback
def ws_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Send a nudge with the new cursor whenever something changes."""
    entry = _entry(hass)
    if entry is None:
        _not_loaded(connection, msg)
        return
    household = entry.runtime_data.household

    @callback
    def on_change(changes: list[Change]) -> None:
        if changes:
            connection.send_message(
                websocket_api.event_message(msg["id"], {"cursor": household.seq})
            )

    unsubscribe = household.subscribe(on_change)

    @callback
    def close() -> None:
        # ValueError: the household was reloaded and the listener is already gone
        with contextlib.suppress(ValueError):
            unsubscribe()

    connection.subscriptions[msg["id"]] = close
    connection.send_result(msg["id"])
    connection.send_message(websocket_api.event_message(msg["id"], {"cursor": household.seq}))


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
