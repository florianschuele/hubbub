"""Sensors."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HubbubConfigEntry
from .entity import device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HubbubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add sensors."""
    async_add_entities([PairedDevicesSensor(entry)])


class PairedDevicesSensor(SensorEntity):
    """Number of active paired phones."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "paired_devices"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, entry: HubbubConfigEntry) -> None:
        """Bind to the entry's gateway state."""
        self._state = entry.runtime_data.remote.state
        self._attr_unique_id = f"{entry.entry_id}_paired_devices"
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        """Follow state changes."""
        self.async_on_remove(self._state.subscribe(self._changed))

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> int:
        """Active devices."""
        return self._state.active_count()
