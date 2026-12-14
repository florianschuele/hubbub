"""The weather an admin picks reaches every device as a read-only record."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.weather import (
    DATA_COMPONENT,
    Forecast,
    WeatherEntity,
    WeatherEntityFeature,
)
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.hubbub.domain import new_ulid

from .test_gateway import Admin, put


class GardenWeather(WeatherEntity):
    """A stand-in for any weather integration."""

    _attr_name = "Garden"
    _attr_unique_id = "garden"
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_supported_features = WeatherEntityFeature.FORECAST_DAILY

    def __init__(self) -> None:
        self._attr_condition = "sunny"
        self._attr_native_temperature = 4.25
        self.days: list[Forecast] = [
            # local midnight in Berlin is 23:00 UTC the day before
            Forecast(
                datetime="2026-12-14T23:00:00+00:00",
                condition="rainy",
                native_temperature=6,
                native_templow=1,
                precipitation_probability=80,
            ),
            Forecast(
                datetime="2026-12-15T23:00:00+00:00",
                condition="snowy",
                native_temperature=0,
                native_templow=-3,
            ),
        ]

    async def async_forecast_daily(self) -> list[Forecast] | None:
        return self.days


@pytest.fixture
async def garden(hass: HomeAssistant) -> GardenWeather:
    assert await async_setup_component(hass, "weather", {})
    entity = GardenWeather()
    await hass.data[DATA_COMPONENT].async_add_entities([entity])
    await hass.async_block_till_done()
    return entity


async def settle(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float = 2) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_weather_is_mirrored(
    hass: HomeAssistant,
    setup_hubbub,
    hass_ws_client,
    garden: GardenWeather,
    freezer: FrozenDateTimeFactory,
) -> None:
    await hass.config.async_update(time_zone="Europe/Berlin")
    household = setup_hubbub.runtime_data.household
    admin = Admin(await hass_ws_client(hass))
    assert household.records("weather") == []

    assert "unknown_entity" in await admin.error("hubbub/weather/select", entity_id="sensor.x")
    await admin.call("hubbub/weather/select", entity_id="weather.garden")
    await settle(hass, freezer)
    [record] = household.records("weather")
    assert record["condition"] == "sunny"
    assert (record["temperature"], record["unit"], record["name"]) == (4.2, "°C", "Garden")
    assert record["forecast"] == [
        {
            "date": "2026-12-15",
            "condition": "rainy",
            "high": 6.0,
            "low": 1.0,
            "precipitation_probability": 80.0,
        },
        {
            "date": "2026-12-16",
            "condition": "snowy",
            "high": 0.0,
            "low": -3.0,
            "precipitation_probability": None,
        },
    ]
    assert setup_hubbub.options["weather_entity"] == "weather.garden"

    # a state change refreshes; an unchanged refresh costs nothing
    seq = household.seq
    setup_hubbub.runtime_data.weather.schedule(0)
    await settle(hass, freezer)
    assert household.seq == seq
    garden._attr_condition = "cloudy"
    garden.async_write_ha_state()
    await settle(hass, freezer)
    assert household.records("weather")[0]["condition"] == "cloudy"

    # no forecast yet (the source is still starting): try again a minute later
    days, garden.days = garden.days, []
    garden._attr_condition = "rainy"
    garden.async_write_ha_state()
    await settle(hass, freezer)
    assert household.records("weather")[0]["forecast"] == []
    garden.days = days
    await settle(hass, freezer, 61)
    assert len(household.records("weather")[0]["forecast"]) == 2

    # unavailable keeps the last copy
    garden._attr_available = False
    garden.async_write_ha_state()
    await settle(hass, freezer)
    assert household.records("weather")[0]["condition"] == "rainy"

    # clients cannot write it
    result = await admin.call(
        "hubbub/sync",
        cursor=None,
        ops=[put("weather", new_ulid(), entity_id="weather.x", condition="sunny")],
    )
    assert result["results"][0]["status"] == "rejected"

    # the selection survives a restart of the integration, and can be cleared
    assert await hass.config_entries.async_reload(setup_hubbub.entry_id)
    await hass.async_block_till_done()
    assert setup_hubbub.runtime_data.weather.entity_id == "weather.garden"
    await admin.call("hubbub/weather/select", entity_id=None)
    await settle(hass, freezer)
    assert setup_hubbub.runtime_data.household.records("weather") == []
