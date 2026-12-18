"""Lights, switches and thermostats for the phones (the app's Home tab) and the wall.

An admin picks them in the panel; the list lives in the entry's options. A
paired phone reads their states and switches them through the gateway
(``gateway/views.py``), which reaches this module only through the facade.
Nothing else in Home Assistant can be read or called this way. The wall
tablet, logged in to Home Assistant, uses the same list over the WebSocket
(``websocket_api.py``).

The list is also what the ESP32 displays show: ``sensor.hubbub_home`` carries
it with the states (``display_payload``), and a display's taps come back
through ``displays.py``. Several thermostats of one room can act as one row
(a group, named after its first thermostat), a switch can be shown with the
heating, and every row can have a name of its own.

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

from .const import (
    CONF_HOME_ENTITIES,
    CONF_HOME_GROUPS,
    CONF_HOME_HEATING,
    CONF_HOME_NAMES,
    DOMAIN,
    SIGNAL_HOME_CHANGED,
)

_LOGGER = logging.getLogger(__name__)

# switched on and off; a thermostat gets a temperature
SWITCHED = ("light", "switch", "fan", "input_boolean")
DOMAINS = (*SWITCHED, "climate")
MAX_ENTITIES = 60
DEBOUNCE_SECONDS = 0.5
ACTION_TIMEOUT = 10.0
DEFAULT_STEP = 0.5
MAX_GROUP = 6  # thermostats in one row
MAX_NAME = 40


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

    @property
    def groups(self) -> list[list[str]]:
        """Thermostats that act as one row; the first one names the row."""
        picked = set(self.entity_ids)
        groups = []
        for group in self.entry.options.get(CONF_HOME_GROUPS) or []:
            if isinstance(group, list):
                members = [e for e in group if isinstance(e, str) and e in picked]
                if len(members) > 1:
                    groups.append(members)
        return groups

    @property
    def heating(self) -> list[str]:
        """Switches shown with the heating (a heater's socket)."""
        rows = set(self.row_ids())
        value = self.entry.options.get(CONF_HOME_HEATING) or []
        return [e for e in value if isinstance(e, str) and e in rows and _switched(e)]

    @property
    def names(self) -> dict[str, str]:
        """Names of the rows' own, instead of what Home Assistant calls them."""
        rows = set(self.row_ids())
        value = self.entry.options.get(CONF_HOME_NAMES) or {}
        if not isinstance(value, dict):
            return {}
        return {k: v for k, v in value.items() if k in rows and isinstance(v, str) and v}

    def rows(self) -> list[list[str]]:
        """The rows in the order picked: one entity, or a group of thermostats."""
        by_first: dict[str, list[str]] = {}
        member: set[str] = set()
        for group in self.groups:
            by_first[group[0]] = group
            member.update(group[1:])
        return [by_first.get(e, [e]) for e in self.entity_ids if e not in member]

    def row_ids(self) -> list[str]:
        """Each row's ID: its entity, or its group's first thermostat."""
        return [row[0] for row in self.rows()]

    def members(self, row_id: str) -> list[str]:
        """The entities of a row; HomeError if it is not one."""
        for row in self.rows():
            if row[0] == row_id:
                return row
        raise HomeError("unknown_entity")

    @callback
    def async_select(
        self,
        entity_ids: list[str],
        groups: list[list[str]] | None = None,
        heating: list[str] | None = None,
        names: dict[str, str] | None = None,
    ) -> list[str]:
        """Pick the entities the phones, the wall and the displays show (an admin).

        ``groups``, ``heating`` and ``names`` are kept as they were when not given
        (as far as their entities are still picked).
        """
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
        # kept from before: only as far as their entities are still picked
        if groups is None:
            groups = [kept for g in self.groups if len(kept := [e for e in g if e in chosen]) > 1]
        groups = _checked_groups(groups, chosen)
        grouped = {e for group in groups for e in group[1:]}
        rows = [e for e in chosen if e not in grouped]
        if heating is None:
            heating = [e for e in self.heating if e in rows]
        if names is None:
            names = {k: v for k, v in self.names.items() if k in rows}
        if any(e not in rows or not _switched(e) for e in heating):
            raise HomeError("invalid_heating")
        kept_names: dict[str, str] = {}
        for row_id, name in names.items():
            name = name.strip()
            if row_id not in rows or len(name) > MAX_NAME:
                raise HomeError("invalid_name")
            if name:
                kept_names[row_id] = name
        options = {
            **self.entry.options,
            CONF_HOME_ENTITIES: chosen,
            CONF_HOME_GROUPS: groups,
            CONF_HOME_HEATING: list(dict.fromkeys(heating)),
            CONF_HOME_NAMES: kept_names,
        }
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
        """The rows as the app shows them: by area, then by name.

        A row is an entity's ``_thing``, or a group's (``members``), and says
        whether it belongs with the heating.
        """
        names, heating = self.names, set(self.heating)
        things = []
        for row in self.rows():
            thing = self._thing(row[0]) if len(row) == 1 else self._group(row)
            if row[0] in names:
                thing["name"] = names[row[0]]
            thing["heating"] = thing["kind"] == "climate" or row[0] in heating
            things.append(thing)
        things.sort(key=lambda t: (t["area"] is None, t["area"] or "", t["name"].casefold()))
        return things

    def _group(self, row: list[str]) -> dict[str, Any]:
        """Thermostats acting as one: the first one's name, the narrowest limits."""
        parts = [self._thing(e) for e in row]
        first = parts[0]
        live = [p for p in parts if p["reachable"]]

        def first_of(key: str) -> Any:
            return next((p[key] for p in live if p[key] is not None), None)

        lows = [p["min"] for p in live if p["min"] is not None]
        highs = [p["max"] for p in live if p["max"] is not None]
        actions = [p["action"] for p in live if p["action"]]
        return {
            **first,
            "members": row,
            "reachable": bool(live),
            "mode": first_of("mode"),
            "action": "heating" if "heating" in actions else (actions[0] if actions else None),
            "current": first_of("current"),
            "target": first_of("target"),
            "min": max(lows) if lows else None,
            "max": min(highs) if highs else None,
            "step": max(p["step"] for p in parts),
        }

    def display_payload(self) -> dict[str, Any]:
        """The rows and their states, short, for ESP32 displays (``sensor.hubbub_home``)."""
        rows = []
        for thing in self.things():
            row: dict[str, Any] = {
                "i": thing["id"],
                "n": thing["name"],
                "s": thing["area"] or "",
                "k": {"climate": "c", "light": "l"}.get(thing["kind"], "s"),
                "r": 1 if thing["reachable"] else 0,
            }
            if thing["heating"]:
                row["h"] = 1
            if thing["kind"] != "climate":
                row["o"] = 1 if thing["on"] else 0
            else:
                for key, short in (
                    ("current", "c"),
                    ("target", "t"),
                    ("min", "lo"),
                    ("max", "hi"),
                    ("step", "st"),
                ):
                    if thing[key] is not None:
                        row[short] = thing[key]
                if thing["action"] == "heating" or thing["mode"] == "heat":
                    row["w"] = 1
            rows.append(row)
        return {"v": 1, "h": rows}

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

    async def async_switch(self, row_id: str, on: bool, context: Context | None = None) -> None:
        """Switch a picked light or switch on or off."""
        members = self.members(row_id)
        if not all(_switched(e) for e in members):
            raise HomeError("unsupported_action")
        domain = members[0].split(".", 1)[0]
        await self._call(
            domain, "turn_on" if on else "turn_off", {ATTR_ENTITY_ID: _one_or_all(members)}, context
        )

    async def async_set_temperature(
        self, row_id: str, temperature: float, context: Context | None = None
    ) -> None:
        """Set a picked thermostat (or all of a group), within its own limits."""
        members = self.members(row_id)
        if not all(e.startswith("climate.") for e in members):
            raise HomeError("unsupported_action")
        thing = self._thing(row_id) if len(members) == 1 else self._group(members)
        if not thing["reachable"] or thing["target"] is None:
            raise HomeError("unsupported_action")
        low = thing["min"] if thing["min"] is not None else 5.0
        high = thing["max"] if thing["max"] is not None else 35.0
        if not math.isfinite(temperature) or not low <= temperature <= high:
            raise HomeError("out_of_range")
        # the ones that take a temperature (some only measure)
        targets = [e for e in members if self._thing(e)["target"] is not None]
        await self._call(
            "climate",
            "set_temperature",
            {ATTR_ENTITY_ID: _one_or_all(targets), "temperature": round(temperature, 1)},
            context,
        )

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


def _one_or_all(entity_ids: list[str]) -> str | list[str]:
    """One entity as itself (as before groups), several as a list."""
    return entity_ids[0] if len(entity_ids) == 1 else entity_ids


def _switched(entity_id: str) -> bool:
    return entity_id.split(".", 1)[0] in SWITCHED


def _checked_groups(groups: list[list[str]], chosen: list[str]) -> list[list[str]]:
    """Groups of picked thermostats, none in two; HomeError("invalid_group") if not."""
    seen: set[str] = set()
    kept = []
    for group in groups:
        members = list(dict.fromkeys(group))
        if not 1 < len(members) <= MAX_GROUP:
            raise HomeError("invalid_group")
        for entity_id in members:
            if entity_id not in chosen or not entity_id.startswith("climate.") or entity_id in seen:
                raise HomeError("invalid_group")
            seen.add(entity_id)
        kept.append(members)
    return kept
