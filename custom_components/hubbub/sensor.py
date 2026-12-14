"""Sensors: paired phones, and points and open tasks per member."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_change

from . import HubbubConfigEntry
from .domain import Change, Household, open_tasks
from .entity import device_info

# Collections whose changes can move a member's numbers.
_RELEVANT = {"members", "tasks", "completions", "points"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HubbubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add sensors; member sensors follow the member list."""
    async_add_entities([PairedDevicesSensor(entry)])
    household = entry.runtime_data.household
    entities: dict[str, list[MemberSensor]] = {}

    @callback
    def reconcile(changes: list[Change]) -> None:
        live = {m["id"] for m in household.records("members")}
        new: list[MemberSensor] = []
        for member_id in live - set(entities):
            entities[member_id] = [
                PointsSensor(entry, household, member_id),
                OpenTasksSensor(entry, household, member_id),
            ]
            new.extend(entities[member_id])
        if new:
            async_add_entities(new)
        registry = er.async_get(hass)
        for member_id in set(entities) - live:
            for entity in entities.pop(member_id):
                if entity.entity_id and registry.async_get(entity.entity_id):
                    registry.async_remove(entity.entity_id)
                elif entity.hass is not None:
                    hass.async_create_task(entity.async_remove())
        if not changes or any(c.collection in _RELEVANT for c in changes):
            for sensors in entities.values():
                for sensor in sensors:
                    sensor.refresh()

    reconcile([])
    entry.async_on_unload(household.subscribe(reconcile))

    # "open today" changes at midnight without any data changing
    @callback
    def midnight(_now: object) -> None:
        reconcile([])

    entry.async_on_unload(async_track_time_change(hass, midnight, hour=0, minute=0, second=5))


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


class MemberSensor(SensorEntity):
    """A number about one member."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_state_class = SensorStateClass.MEASUREMENT
    key = ""

    def __init__(self, entry: HubbubConfigEntry, household: Household, member_id: str) -> None:
        """Bind to one member."""
        self._household = household
        self.member_id = member_id
        self._attr_unique_id = f"{entry.entry_id}_{member_id}_{self.key}"
        self._attr_translation_key = self.key
        self._attr_device_info = device_info(entry)
        member = household.get("members", member_id)
        self._attr_translation_placeholders = {"member": member["name"] if member else "?"}

    @callback
    def refresh(self) -> None:
        """Write the new state if the entity is live."""
        if self.hass is not None and self.entity_id:
            self.async_write_ha_state()


class PointsSensor(MemberSensor):
    """A member's points balance."""

    key = "points"
    _attr_native_unit_of_measurement = "points"

    @property
    def native_value(self) -> int:
        """Current balance."""
        return self._household.balance(self.member_id)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Points promised to open reward requests."""
        return {"reserved": self._household.reserved(self.member_id)}


class OpenTasksSensor(MemberSensor):
    """Tasks a member should do today or has missed."""

    key = "open_tasks"

    @property
    def native_value(self) -> int:
        """Number of open tasks."""
        return len(open_tasks(self._household, self.member_id))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Titles and due dates, for cards and displays."""
        today = self._household.today().isoformat()
        tasks = sorted(open_tasks(self._household, self.member_id), key=lambda t: t["due"] or "")
        return {
            "tasks": [
                {"id": t["id"], "title": t["title"], "due": t["due"], "points": t["points"] or 0}
                for t in tasks[:20]
            ],
            "overdue": sum(1 for t in tasks if t["due"] is not None and t["due"] < today),
        }
