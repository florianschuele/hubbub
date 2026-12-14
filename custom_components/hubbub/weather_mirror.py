"""Mirror one Home Assistant weather entity for the Today view and the wall.

Like external calendars: phones cannot read Home Assistant, so the weather an
admin picks is copied into a read-only record that syncs to every device.
"""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from .const import CONF_WEATHER_ENTITY
from .domain import Household

_LOGGER = logging.getLogger(__name__)

REFRESH_INTERVAL = timedelta(minutes=30)
# a weather entity that is still starting up may answer without a forecast
RETRY_SECONDS = 60
FORECAST_DAILY = 1  # WeatherEntityFeature.FORECAST_DAILY
FORECAST_DAYS = 5
DEBOUNCE_SECONDS = 1.0


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return round(float(value), 1)


class WeatherMirror:
    """Keeps the ``weather`` record in step with the selected entity."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, household: Household) -> None:
        """Bind to the entry (the selection lives in its options)."""
        self.hass = hass
        self.entry = entry
        self.household = household
        self._unsubs: list[CALLBACK_TYPE] = []
        self._track: CALLBACK_TYPE | None = None
        self._pending: CALLBACK_TYPE | None = None

    @property
    def entity_id(self) -> str | None:
        """The selected weather entity, if any."""
        value = self.entry.options.get(CONF_WEATHER_ENTITY)
        return value if isinstance(value, str) else None

    @callback
    def async_start(self) -> None:
        """Follow the entity and refresh regularly."""

        @callback
        def tick(_now: Any) -> None:
            self.schedule()

        self._unsubs.append(async_track_time_interval(self.hass, tick, REFRESH_INTERVAL))
        self._follow()
        self.schedule(0)

    @callback
    def async_stop(self) -> None:
        """Stop all listeners."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._track:
            self._track()
            self._track = None
        if self._pending:
            self._pending()
            self._pending = None

    @callback
    def async_select(self, entity_id: str | None) -> None:
        """Pick another entity (or none)."""
        options = {**self.entry.options, CONF_WEATHER_ENTITY: entity_id}
        self.hass.config_entries.async_update_entry(self.entry, options=options)
        self._follow()
        self.schedule(0)

    @callback
    def schedule(self, delay: float = DEBOUNCE_SECONDS) -> None:
        """Refresh soon; several triggers in a row cause one refresh."""
        if self._pending:
            self._pending()

        @callback
        def run(_now: Any) -> None:
            self._pending = None
            self.entry.async_create_background_task(
                self.hass, self.async_refresh(), "hubbub weather"
            )

        self._pending = async_call_later(self.hass, delay, run)

    @callback
    def _follow(self) -> None:
        if self._track:
            self._track()
            self._track = None
        if entity_id := self.entity_id:

            @callback
            def changed(_event: Event[Any]) -> None:
                self.schedule()

            self._track = async_track_state_change_event(self.hass, [entity_id], changed)

    async def async_refresh(self) -> None:
        """Copy the current weather and the daily forecast."""
        entity_id = self.entity_id
        if entity_id is None:
            self.household.mirror_weather(None)
            return
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return  # keep the last copy; a restart or a hiccup should not blank the wall
        attributes = state.attributes
        forecast = await self._forecast(entity_id)
        self.household.mirror_weather(
            {
                "entity_id": entity_id,
                "name": str(attributes.get("friendly_name") or entity_id)[:100],
                "condition": state.state[:40],
                "temperature": _number(attributes.get("temperature")),
                "unit": str(attributes.get("temperature_unit") or "")[:10] or None,
                "forecast": forecast,
            }
        )
        features = attributes.get("supported_features")
        if not forecast and isinstance(features, int) and features & FORECAST_DAILY:
            self.schedule(RETRY_SECONDS)

    async def _forecast(self, entity_id: str) -> list[dict[str, Any]]:
        try:
            response = await self.hass.services.async_call(
                "weather",
                "get_forecasts",
                {"entity_id": entity_id, "type": "daily"},
                blocking=True,
                return_response=True,
            )
        except HomeAssistantError as err:
            _LOGGER.debug("No daily forecast from %s: %s", entity_id, err)
            return []
        result = (response or {}).get(entity_id)
        items = result.get("forecast") if isinstance(result, dict) else None
        days: list[dict[str, Any]] = []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("datetime"), str):
                continue
            when = dt_util.parse_datetime(item["datetime"])
            if when is None:
                continue
            days.append(
                {
                    # forecasts are in UTC; local midnight may be "yesterday" there
                    "date": dt_util.as_local(when).date().isoformat(),
                    "condition": str(item.get("condition") or "")[:40] or None,
                    "high": _number(item.get("temperature")),
                    "low": _number(item.get("templow")),
                    "precipitation_probability": _number(item.get("precipitation_probability")),
                }
            )
            if len(days) == FORECAST_DAYS:
                break
        return days
