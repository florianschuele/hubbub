"""Result of the exposure self-check (`binary_sensor.hubbub_exposure_problem`)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HubbubConfigEntry
from .const import SIGNAL_SELFCHECK
from .entity import device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HubbubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the binary sensor."""
    async_add_entities([ExposureProblemSensor(entry)])


class ExposureProblemSensor(BinarySensorEntity):
    """On when more than the gateway is reachable from outside."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "exposure_problem"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: HubbubConfigEntry) -> None:
        """Bind to the entry."""
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_exposure_problem"
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        """Update after every self-check."""
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, f"{SIGNAL_SELFCHECK}_{self._entry.entry_id}", self._changed
            )
        )

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()

    @property
    def is_on(self) -> bool | None:
        """Problem found? Unknown until a check ran."""
        result = self._entry.runtime_data.remote.selfcheck
        return None if result is None or result.status == "unreachable" else result.problem

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Details of the last check."""
        result = self._entry.runtime_data.remote.selfcheck
        return result.as_dict() if result else {}
