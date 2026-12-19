"""Mirror external calendars into the household (read-only).

Phones never talk to Home Assistant itself, so they cannot read its calendars.
Instead, the calendars an admin picks are copied into the ``external_events``
collection for a window around today, and sync to every device like
everything else. Sources:

- a Home Assistant calendar entity: refreshed when it reports a change, when
  the selection changes, and every 15 minutes as a fallback;
- a subscribed .ics address (for example Google's private address): fetched
  every 30 minutes;
- school or public holidays of a region (OpenHolidays API): fetched daily.

A source that cannot be read keeps its last copy, and its record says why.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.components.calendar import DATA_COMPONENT, CalendarEntity
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from . import ics
from .const import DOMAIN
from .domain import Change, Household
from .sources import SourceError, fetch_holidays, fetch_ics

_LOGGER = logging.getLogger(__name__)

REFRESH_INTERVAL = timedelta(minutes=15)
PAST = timedelta(days=14)
FUTURE = timedelta(days=180)
DEBOUNCE_SECONDS = 2.0
# how often Hubbub fetches the sources it reads itself
FETCH_EVERY = {
    "ics": timedelta(minutes=30),
    "school_holidays": timedelta(hours=24),
    "public_holidays": timedelta(hours=24),
}
RETRY_AFTER = timedelta(minutes=30)


class ExternalMirror:
    """Keeps ``external_events`` in step with the selected HA calendars."""

    def __init__(self, hass: HomeAssistant, household: Household) -> None:
        """Bind to the household."""
        self.hass = hass
        self.household = household
        self._lock = asyncio.Lock()
        self._unsubs: list[Callable[[], None]] = []
        self._track_states: CALLBACK_TYPE | None = None
        self._tracked: frozenset[str] = frozenset()
        self._pending: CALLBACK_TYPE | None = None
        # entity_id -> (entity, unsubscribe) for change notifications
        self._watching: dict[str, tuple[CalendarEntity, CALLBACK_TYPE]] = {}
        # calendar id -> (what was fetched, when, whether it worked)
        self._fetched: dict[str, tuple[str, datetime, bool]] = {}

    @callback
    def async_start(self) -> None:
        """Start following the selection, the clock and the calendars."""
        self._unsubs.append(self.household.subscribe(self._on_household_change))

        @callback
        def tick(_now: Any) -> None:
            self.schedule()

        self._unsubs.append(async_track_time_interval(self.hass, tick, REFRESH_INTERVAL))
        self._follow_states()
        self.schedule(0)

    @callback
    def async_stop(self) -> None:
        """Stop all listeners."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._track_states:
            self._track_states()
            self._track_states = None
        for _entity, unsub in self._watching.values():
            unsub()
        self._watching.clear()
        if self._pending:
            self._pending()
            self._pending = None

    @callback
    def schedule(self, delay: float = DEBOUNCE_SECONDS) -> None:
        """Refresh soon (several triggers in a row cause one refresh)."""
        if self._pending:
            self._pending()

        @callback
        def run(_now: Any) -> None:
            self._pending = None
            self.hass.async_create_background_task(self.async_refresh(), "hubbub mirror")

        self._pending = async_call_later(self.hass, delay, run)

    @callback
    def _on_household_change(self, changes: list[Change]) -> None:
        if any(c.collection == "external_calendars" for c in changes):
            self._follow_states()
            self.schedule()

    @callback
    def _follow_states(self) -> None:
        entity_ids = frozenset(
            c["entity_id"]
            for c in self.household.records("external_calendars")
            if (c.get("source") or "entity") == "entity" and c.get("entity_id")
        )
        self._watch_entities(entity_ids)
        if entity_ids == self._tracked:
            return
        if self._track_states:
            self._track_states()
            self._track_states = None
        self._tracked = entity_ids
        if entity_ids:

            @callback
            def changed(_event: Event[Any]) -> None:
                self.schedule()

            self._track_states = async_track_state_change_event(
                self.hass, list(entity_ids), changed
            )

    @callback
    def _watch_entities(self, entity_ids: frozenset[str]) -> None:
        """Get told about every change of the selected calendars.

        The state only changes when the *next* event changes, so adding an
        event next month would go unnoticed for up to 15 minutes. Calendar
        entities notify their event subscribers (the ones behind HA's own
        calendar card) after every write, which catches those too.
        """
        component = self.hass.data.get(DATA_COMPONENT)

        def current(entity_id: str) -> CalendarEntity | None:
            entity = component.get_entity(entity_id) if component else None
            return entity if isinstance(entity, CalendarEntity) else None

        for entity_id, (entity, unsub) in list(self._watching.items()):
            if entity_id not in entity_ids or current(entity_id) is not entity:
                unsub()
                del self._watching[entity_id]
        now = dt_util.now()

        @callback
        def changed(events: Any) -> None:
            if events is not None:
                self.schedule()

        for entity_id in entity_ids - self._watching.keys():
            if (entity := current(entity_id)) is None or self._is_own(entity_id):
                continue
            # the window only matters for what the entity sends along (unused)
            unsub = entity.async_subscribe_events(now, now + timedelta(minutes=1), changed)
            self._watching[entity_id] = (entity, unsub)

    def _is_own(self, entity_id: str) -> bool:
        entry = er.async_get(self.hass).async_get(entity_id)
        return entry is not None and entry.platform == DOMAIN

    async def async_refresh(self) -> None:
        """Copy the events of every selected calendar."""
        self._follow_states()  # calendars that were not loaded yet
        async with self._lock:
            now = dt_util.now()
            start = dt_util.start_of_local_day(now) - PAST
            end = dt_util.start_of_local_day(now) + FUTURE
            calendars = self.household.records("external_calendars")
            for calendar in calendars:
                source = calendar.get("source") or "entity"
                if source != "entity":
                    await self._fetch_source(calendar, source, now, start, end)
                    continue
                entity_id = calendar.get("entity_id") or ""
                if self._is_own(entity_id):
                    continue  # never mirror Hubbub's own calendars
                events = await self._fetch(entity_id, start, end)
                if events is not None:
                    self.household.mirror_external(calendar["id"], events)
            current = {c["id"] for c in calendars}
            for calendar_id in self._fetched.keys() - current:
                del self._fetched[calendar_id]

    async def _fetch_source(
        self, calendar: dict[str, Any], source: str, now: datetime, start: Any, end: Any
    ) -> None:
        """Fetch a holiday calendar or an .ics address when it is due."""
        calendar_id = calendar["id"]
        key = "\0".join((source, calendar.get("region") or "", calendar.get("url") or ""))
        last = self._fetched.get(calendar_id)
        if last is not None and last[0] == key:
            wait = FETCH_EVERY[source] if last[2] else RETRY_AFTER
            if now - last[1] < wait:
                return
        session = async_get_clientsession(self.hass)
        error: str | None = None
        items: list[dict[str, Any]] | None = None
        try:
            if source == "ics":
                if not calendar.get("url"):
                    raise SourceError("no_url")
                text = await fetch_ics(session, calendar["url"])
                items = await self.hass.async_add_executor_job(
                    _read_ics, text, start, end, dt_util.get_default_time_zone()
                )
            else:
                language = (self.hass.config.language or "en").split("-")[0]
                items = await fetch_holidays(
                    session, source, calendar.get("region") or "", language, now.date()
                )
        except (SourceError, ics.IcsError) as err:
            error = err.code
        except ValueError, ArithmeticError:
            # one calendar's odd content must not stop the others' refresh
            error = "invalid"
        self._fetched[calendar_id] = (key, now, error is None)
        if items is not None:
            self.household.mirror_external(calendar_id, items)
        if calendar.get("error") != error and self.household.get("external_calendars", calendar_id):
            self.household.set_private_field("external_calendars", calendar_id, "error", error)

    async def _fetch(self, entity_id: str, start: Any, end: Any) -> list[dict[str, Any]] | None:
        """Events of one calendar, or None if it cannot be read right now."""
        if not entity_id.startswith("calendar.") or self.hass.states.get(entity_id) is None:
            return None
        try:
            response = await self.hass.services.async_call(
                "calendar",
                "get_events",
                {"entity_id": entity_id, "start_date_time": start, "end_date_time": end},
                blocking=True,
                return_response=True,
            )
        except HomeAssistantError as err:
            # keep the last copy instead of emptying it on a hiccup
            _LOGGER.debug("Could not read %s: %s", entity_id, err)
            return None
        result = (response or {}).get(entity_id)
        if not isinstance(result, dict) or not isinstance(result.get("events"), list):
            return None
        return [e for e in result["events"] if isinstance(e, dict) and "start" in e and "end" in e]


def _read_ics(text: str, start: datetime, end: datetime, tz: Any) -> list[dict[str, Any]]:
    """Parse and expand in one executor job."""
    return ics.occurrences(ics.parse(text), start, end, tz)
