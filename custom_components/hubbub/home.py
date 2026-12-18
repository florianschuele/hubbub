"""Lights, switches and thermostats for the phones (the app's Home tab) and the wall.

An admin picks them in the panel; the list lives in the entry's options. A
paired phone reads their states and switches them through the gateway
(``gateway/views.py``), which reaches this module only through the facade.
Nothing else in Home Assistant can be read or called this way. The wall
tablet, logged in to Home Assistant, uses the same list over the WebSocket
(``websocket_api.py``).

The states are not copied into the household like the weather: thermostats
report every few minutes, and every household change wakes every display.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging
import math
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Context, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
import voluptuous as vol

from .const import CONF_HOME_ENTITIES, DOMAIN, SIGNAL_HOME_CHANGED

_LOGGER = logging.getLogger(__name__)

# switched on and off; a thermostat gets a temperature
SWITCHED = ("light", "switch", "fan", "input_boolean")
DOMAINS = (*SWITCHED, "climate")
MAX_ENTITIES = 60
DEBOUNCE_SECONDS = 0.5
ACTION_TIMEOUT = 10.0
DEFAULT_STEP = 0.5


class HomeError(ValueError):
    """A request the home tab cannot carry out; the message is the error code."""


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)


class HomeControl:
    """The picked entities: their states, switching them, and news when they change."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Bind to the entry (the selection lives in its options)."""
        self.hass = hass
        self.entry = entry
        self._listeners: list[Callable[[], None]] = []
        self._track: CALLBACK_TYPE | None = None
        self._pending: CALLBACK_TYPE | None = None

    # ------------------------------------------------------------ selection

    @property
    def entity_ids(self) -> list[str]:
        """The picked entities, in the order they were picked."""
        value = self.entry.options.get(CONF_HOME_ENTITIES)
        if not isinstance(value, list):
            return []
        return [e for e in value if isinstance(e, str) and e.split(".", 1)[0] in DOMAINS]

    @callback
    def async_select(self, entity_ids: list[str]) -> list[str]:
        """Pick the entities the phones show (an admin, in the panel)."""
        chosen: list[str] = []
        for entity_id in entity_ids:
            if entity_id.split(".", 1)[0] not in DOMAINS:
                raise HomeError("unsupported_entity")
            if (
                self.hass.states.get(entity_id) is None
                and er.async_get(self.hass).async_get(entity_id) is None
            ):
                raise HomeError("unknown_entity")
            if entity_id not in chosen:
                chosen.append(entity_id)
        if len(chosen) > MAX_ENTITIES:
            raise HomeError("too_many")
        options = {**self.entry.options, CONF_HOME_ENTITIES: chosen}
        self.hass.config_entries.async_update_entry(self.entry, options=options)
        self._follow()
        self._notify()
        return chosen

    def candidates(self) -> list[dict[str, Any]]:
        """Every entity an admin could pick, with its area, for the panel."""
        registry = er.async_get(self.hass)
        found = []
        for state in self.hass.states.async_all(DOMAINS):
            entry = registry.async_get(state.entity_id)
            if entry is not None and entry.platform == DOMAIN:
                continue  # Hubbub's own switches (remote access, ...)
            found.append(
                {
                    "entity_id": state.entity_id,
                    "name": self._name(state.entity_id),
                    "area": self._area(state.entity_id),
                    "domain": state.domain,
                }
            )
        found.sort(key=lambda c: (c["area"] is None, c["area"] or "", c["name"].casefold()))
        return found

    # --------------------------------------------------------------- states

    def things(self) -> list[dict[str, Any]]:
        """The picked entities as the app shows them: by area, then by name."""
        things = [self._thing(entity_id) for entity_id in self.entity_ids]
        things.sort(key=lambda t: (t["area"] is None, t["area"] or "", t["name"].casefold()))
        return things

    def _thing(self, entity_id: str) -> dict[str, Any]:
        domain = entity_id.split(".", 1)[0]
        state = self.hass.states.get(entity_id)
        value = state.state if state is not None else STATE_UNAVAILABLE
        reachable = value not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
        thing: dict[str, Any] = {
            "id": entity_id,
            "name": self._name(entity_id),
            "area": self._area(entity_id),
            "kind": "climate"
            if domain == "climate"
            else "light"
            if domain == "light"
            else "switch",
            "reachable": reachable,
        }
        if domain != "climate":
            thing["on"] = value == "on"
            return thing
        attributes = state.attributes if state is not None else {}
        target = _number(attributes.get("temperature"))
        thing |= {
            "mode": value if reachable else None,
            "action": attributes.get("hvac_action")
            if isinstance(attributes.get("hvac_action"), str)
            else None,
            "current": _number(attributes.get("current_temperature")),
            # None: the thermostat takes no temperature (it only measures)
            "target": target,
            "min": _number(attributes.get("min_temp")),
            "max": _number(attributes.get("max_temp")),
            "step": _number(attributes.get("target_temp_step")) or DEFAULT_STEP,
            "unit": self.hass.config.units.temperature_unit,
        }
        return thing

    def _name(self, entity_id: str) -> str:
        state = self.hass.states.get(entity_id)
        name = state.attributes.get("friendly_name") if state is not None else None
        if not isinstance(name, str) or not name.strip():
            entry = er.async_get(self.hass).async_get(entity_id)
            name = (entry.name or entry.original_name) if entry else None
        return (name or entity_id)[:80]

    def _area(self, entity_id: str) -> str | None:
        entry = er.async_get(self.hass).async_get(entity_id)
        if entry is None:
            return None
        area_id = entry.area_id
        if area_id is None and entry.device_id:
            device = dr.async_get(self.hass).async_get(entry.device_id)
            area_id = device.area_id if device else None
        area = ar.async_get(self.hass).async_get_area(area_id) if area_id else None
        return area.name if area else None

    # ------------------------------------------------------------- actions

    async def async_switch(self, entity_id: str, on: bool, context: Context | None = None) -> None:
        """Switch a picked light or switch on or off."""
        domain = self._picked(entity_id)
        if domain not in SWITCHED:
            raise HomeError("unsupported_action")
        await self._call(
            domain, "turn_on" if on else "turn_off", {ATTR_ENTITY_ID: entity_id}, context
        )

    async def async_set_temperature(
        self, entity_id: str, temperature: float, context: Context | None = None
    ) -> None:
        """Set a picked thermostat, within its own limits."""
        if self._picked(entity_id) != "climate":
            raise HomeError("unsupported_action")
        thing = self._thing(entity_id)
        if not thing["reachable"] or thing["target"] is None:
            raise HomeError("unsupported_action")
        low = thing["min"] if thing["min"] is not None else 5.0
        high = thing["max"] if thing["max"] is not None else 35.0
        if not math.isfinite(temperature) or not low <= temperature <= high:
            raise HomeError("out_of_range")
        await self._call(
            "climate",
            "set_temperature",
            {ATTR_ENTITY_ID: entity_id, "temperature": round(temperature, 1)},
            context,
        )

    def _picked(self, entity_id: str) -> str:
        if entity_id not in self.entity_ids:
            raise HomeError("unknown_entity")
        return entity_id.split(".", 1)[0]

    async def _call(
        self, domain: str, service: str, data: dict[str, Any], context: Context | None
    ) -> None:
        try:
            async with asyncio.timeout(ACTION_TIMEOUT):
                await self.hass.services.async_call(
                    domain, service, data, blocking=True, context=context or Context()
                )
        except (HomeAssistantError, vol.Invalid, TimeoutError) as err:
            _LOGGER.warning("Could not %s %s: %s", service, data[ATTR_ENTITY_ID], err)
            raise HomeError("failed") from err

    # --------------------------------------------------------------- news

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call listener soon after a picked entity changed, or the pick did."""
        self._listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsubscribe

    @callback
    def async_start(self) -> None:
        """Follow the picked entities."""
        self._follow()

    @callback
    def async_stop(self) -> None:
        """Stop following."""
        if self._track:
            self._track()
            self._track = None
        if self._pending:
            self._pending()
            self._pending = None
        self._listeners.clear()

    @callback
    def _follow(self) -> None:
        if self._track:
            self._track()
            self._track = None
        if entity_ids := self.entity_ids:

            @callback
            def changed(_event: Event[Any]) -> None:
                self._schedule()

            self._track = async_track_state_change_event(self.hass, entity_ids, changed)

    @callback
    def _schedule(self) -> None:
        """Several changes in a row (a group of lights) make one notice."""
        if self._pending:
            return

        @callback
        def run(_now: Any) -> None:
            self._pending = None
            self._notify()

        self._pending = async_call_later(self.hass, DEBOUNCE_SECONDS, run)

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()
        # the wall tablets' subscriptions, which outlive a reload of the entry
        async_dispatcher_send(self.hass, SIGNAL_HOME_CHANGED)
