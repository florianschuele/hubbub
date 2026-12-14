"""Kill switch for remote access (`switch.hubbub_remote_access`)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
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
        """Enable the gateway (needs a public address)."""
        try:
            self._state.update_settings(enabled=True)
        except ValueError as err:
            raise HomeAssistantError("Set the public address in the Hubbub panel first") from err

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the gateway; open streams close right away."""
        self._state.update_settings(enabled=False)
