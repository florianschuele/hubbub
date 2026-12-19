"""Kill switch for remote access (`switch.hubbub_remote_access`)."""

from __future__ import annotations

from typing import Any

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HubbubConfigEntry
from .callers import principal_for_context
from .domain import Principal, Role, is_adult
from .entity import device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HubbubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the switch."""
    async_add_entities([RemoteAccessSwitch(entry)])


class RemoteAccessSwitch(SwitchEntity):
    """Turns the phone gateway on and off instantly."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "remote_access"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: HubbubConfigEntry) -> None:
        """Bind to the entry's gateway state."""
        self._state = entry.runtime_data.remote.state
        self._household = entry.runtime_data.household
        self._attr_unique_id = f"{entry.entry_id}_remote_access"
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        """Follow state changes."""
        self.async_on_remove(self._state.subscribe(self._changed))

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()

    @property
    def is_on(self) -> bool:
        """Is the gateway answering?"""
        return self._state.settings.enabled

    async def _caller(self) -> Principal:
        return await principal_for_context(self.hass, self._household, self._context)

    def _refuse(self) -> None:
        raise Unauthorized(
            context=self._context, entity_id=self.entity_id, permission=POLICY_CONTROL
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the gateway (needs a public address); only an admin may.

        Home Assistant lets every user call entity actions; switching phones
        back on after an admin switched them off is the admin's decision, as
        everything else about remote access. Automations and scripts started
        by the system act without a user and may.
        """
        if (await self._caller()).role not in (Role.ADMIN, Role.SYSTEM):
            self._refuse()
        try:
            self._state.update_settings(enabled=True)
        except ValueError as err:
            raise HomeAssistantError("Set the public address in the Hubbub panel first") from err

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the gateway; open streams close right away.

        An emergency stop for every adult: admins, automations, and Home
        Assistant logins linked to an adult member. Not for a child's login
        or one linked to nobody (the wall tablet).
        """
        if not is_adult(self._household, await self._caller()):
            self._refuse()
        self._state.update_settings(enabled=False)
