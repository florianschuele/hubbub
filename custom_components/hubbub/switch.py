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

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the gateway (needs a public address); only an admin may.

        Home Assistant lets every user call entity actions; switching phones
        back on after an admin switched them off is the admin's decision, as
        everything else about remote access (security review 2, G3).
        Automations and scripts started by the system act without a user.
        """
        user_id = self._context.user_id if self._context else None
        if user_id is not None:
            user = await self.hass.auth.async_get_user(user_id)
            if user is None or not user.is_admin:
                raise Unauthorized(
                    context=self._context, entity_id=self.entity_id, permission=POLICY_CONTROL
                )
        try:
            self._state.update_settings(enabled=True)
        except ValueError as err:
            raise HomeAssistantError("Set the public address in the Hubbub panel first") from err

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the gateway; open streams close right away."""
        self._state.update_settings(enabled=False)
