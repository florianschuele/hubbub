"""Sensors: paired phones, members' points and open tasks, today, the meal, the Hof, the home."""

from __future__ import annotations

from datetime import date
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from . import HubbubConfigEntry
from .domain import Change, Household, hof, meals, open_tasks
from .domain import display as display_format
from .entity import device_info

# Collections whose changes can move a member's numbers.
_RELEVANT = {"members", "tasks", "completions", "points"}
# Collections today's overview does not show (rewards and wishes are on the display).
_NOT_SHOWN = {"weather"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HubbubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add sensors; member sensors follow the member list."""
    household = entry.runtime_data.household
    today = TodaySensor(entry, household)
    # a PIN typed at a display: the display reads how it went from this sensor
    entry.async_on_unload(entry.runtime_data.displays.listen(today.refresh))
    meal = MealSensor(entry, household)
    garden = HofSensor(entry, household)
    async_add_entities([PairedDevicesSensor(entry), today, meal, garden, HomeSensor(entry)])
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
        if not changes or any(c.collection not in _NOT_SHOWN for c in changes):
            today.refresh()
        if not changes or any(c.collection in ("meals", "members") for c in changes):
            meal.refresh()
        # no changes: the day turned, or the module was switched
        if not changes or any(c.collection.startswith("hof_") for c in changes):
            garden.refresh()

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


class TodaySensor(SensorEntity):
    """Today at a glance, for displays and dashboards.

    The state is today's date. ``display`` holds the overview ESP32 displays
    render (see ``domain/display.py``); the other attributes are a readable
    summary for templates.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "today"
    _attr_device_class = SensorDeviceClass.DATE
    # The overview changes with every checked-off item; keep it out of the history.
    _unrecorded_attributes = frozenset(
        {"display", "day", "events", "birthdays", "meals", "notes", "open_tasks", "shopping_items"}
    )

    def __init__(self, entry: HubbubConfigEntry, household: Household) -> None:
        """Bind to the household."""
        self._entry = entry
        self._household = household
        self._attr_unique_id = f"{entry.entry_id}_today"
        self._attr_device_info = device_info(entry)
        # The same ID whatever the language or the device's area, so a display finds
        # it without being told. Only when it is created: one that exists keeps its ID.
        self.entity_id = "sensor.hubbub_today"
        self._overview: dict[str, Any] = {}

    async def async_added_to_hass(self) -> None:
        """Compute the first overview."""
        self._overview = self._compute()

    @callback
    def refresh(self) -> None:
        """Recompute and write the state if the entity is live."""
        if self.hass is not None and self.entity_id:
            self._overview = self._compute()
            self.async_write_ha_state()

    def _compute(self) -> dict[str, Any]:
        return display_format.overview(
            self._household,
            dt_util.now(),
            self.hass.config.language,
            self._entry.runtime_data.displays.unlock_info(),
        )

    @property
    def native_value(self) -> date | None:
        """Today in the household's time zone."""
        return date.fromisoformat(self._overview["date"]) if self._overview else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """A readable summary, and the overview for displays."""
        overview = self._overview
        if not overview:
            return {}
        return {
            "day": overview["day"],
            "events": [{"time": e["t"], "title": e["s"]} for e in overview["e"]],
            "birthdays": overview["b"],
            "meals": [{"slot": m["s"], "title": m["t"]} for m in overview["ml"]],
            "notes": [n["t"] for n in overview["n"]],
            "open_tasks": len(overview["t"]),
            "shopping_items": sum(len(s["i"]) for s in overview["sl"]),
            "display": display_format.encode(overview),
        }


class MealSensor(SensorEntity):
    """Today's main meal: dinner, else lunch, else the day's first.

    For automations ("what's for dinner?") and dashboards. The attributes
    carry the cook and the ingredients.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "meal_today"
    _unrecorded_attributes = frozenset({"ingredients", "notes", "url"})

    def __init__(self, entry: HubbubConfigEntry, household: Household) -> None:
        """Bind to the household."""
        self._household = household
        self._attr_unique_id = f"{entry.entry_id}_meal_today"
        self._attr_device_info = device_info(entry)
        self._meal: dict[str, Any] | None = None

    async def async_added_to_hass(self) -> None:
        """Find today's meal."""
        self._meal = self._compute()

    @callback
    def refresh(self) -> None:
        """Look again and write the state if the entity is live."""
        if self.hass is not None and self.entity_id:
            self._meal = self._compute()
            self.async_write_ha_state()

    def _compute(self) -> dict[str, Any] | None:
        day = dt_util.now().astimezone(self._household.tz).date()
        meal = meals.main_meal(meals.on_day(self._household, day))
        return dict(meal) if meal is not None else None

    @property
    def native_value(self) -> str | None:
        """The meal's title, or nothing planned."""
        return self._meal["title"][:255] if self._meal else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Slot, cook and ingredients."""
        meal = self._meal
        if meal is None:
            return {}
        cook = self._household.get("members", meal["cook"]) if meal["cook"] else None
        return {
            "slot": meals.slot(meal),
            "cook": cook["name"] if cook else None,
            "ingredients": [i.name for i in meals.ingredients(meal)],
            "notes": meal["notes"],
            "url": meal["url"],
        }


class HofSensor(SensorEntity):
    """What the Hof asks for today: the number of open jobs.

    For automations ("tell me in the morning when something is due in the
    garden") and dashboards. The attributes name the jobs, what is ready to
    harvest and the animals that should move. Unavailable while the
    household has the Hof switched off.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "hof"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"jobs", "harvest", "move"})

    def __init__(self, entry: HubbubConfigEntry, household: Household) -> None:
        """Bind to the household."""
        self._household = household
        self._attr_unique_id = f"{entry.entry_id}_hof"
        self._attr_device_info = device_info(entry)
        self._due = hof.Due()

    async def async_added_to_hass(self) -> None:
        """Work out what is due."""
        self._due = self._compute()

    @callback
    def refresh(self) -> None:
        """Look again and write the state if the entity is live."""
        if self.hass is not None and self.entity_id:
            self._due = self._compute()
            self.async_write_ha_state()

    def _compute(self) -> hof.Due:
        day = dt_util.now().astimezone(self._household.tz).date()
        return hof.due(self._household, day)

    @property
    def available(self) -> bool:
        """Only where the household switched the Hof on."""
        return "hof" in self._household.modules

    @property
    def native_value(self) -> int:
        """How many jobs are open today."""
        return len(self._due.jobs)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The jobs, the harvests and the animals to move."""
        return {
            "season": self._due.season,
            "jobs": [title[:120] for title in self._due.jobs[:50]],
            "harvest": self._due.harvest[:50],
            "move": self._due.move[:50],
        }


class HomeSensor(SensorEntity):
    """The lights and thermostats picked in the panel, with their states, for displays.

    The state is how many rows there are; ``display`` holds them for ESP32
    displays (``HomeControl.display_payload``). It follows the entities on its
    own, apart from the household, so a light going on wakes no display's
    overview.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "home"
    _attr_icon = "mdi:lightbulb-group"
    # every light switched would end up in the history
    _unrecorded_attributes = frozenset({"display"})

    def __init__(self, entry: HubbubConfigEntry) -> None:
        """Bind to the entry's picked entities."""
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_home"
        self._attr_device_info = device_info(entry)
        # a fixed ID, so a display finds it without being told (see TodaySensor)
        self.entity_id = "sensor.hubbub_home"
        self._payload: dict[str, Any] = {"v": 1, "h": []}

    async def async_added_to_hass(self) -> None:
        """Follow the picked entities."""
        self._payload = self._entry.runtime_data.home.display_payload()
        self.async_on_remove(self._entry.runtime_data.home.subscribe(self.refresh))

    @callback
    def refresh(self) -> None:
        """Recompute and write the state if the entity is live."""
        if self.hass is not None and self.entity_id:
            self._payload = self._entry.runtime_data.home.display_payload()
            self.async_write_ha_state()

    @property
    def native_value(self) -> int:
        """How many lights, switches and thermostats are picked."""
        return len(self._payload["h"])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The rows and states, for displays."""
        return {"display": display_format.encode(self._payload)}
