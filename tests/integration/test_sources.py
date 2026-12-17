"""Calendars Hubbub fetches itself: school and public holidays, .ics addresses."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.hubbub.domain import new_ulid
from custom_components.hubbub.sources import OPENHOLIDAYS

from .test_gateway import Admin, put

SCHOOL = f"{OPENHOLIDAYS}/SchoolHolidays"
PUBLIC = f"{OPENHOLIDAYS}/PublicHolidays"
CHRISTMAS = {
    "startDate": "2026-12-23",
    "endDate": "2027-01-09",
    "name": [
        {"language": "EN", "text": "Christmas"},
        {"language": "DE", "text": "Weihnachtsferien"},
    ],
    "nationwide": False,
    "subdivisions": [{"code": "DE-BW"}],
}


@pytest.fixture
async def ws(hass: HomeAssistant, setup_hubbub, hass_ws_client) -> Admin:
    await hass.config.async_update(time_zone="Europe/Berlin", language="de", country="DE")
    return Admin(await hass_ws_client(hass))


async def settle(hass: HomeAssistant, freezer: FrozenDateTimeFactory, delta: timedelta) -> None:
    freezer.tick(delta)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


def requests(aioclient_mock: AiohttpClientMocker, url: str) -> list[Any]:
    return [call for call in aioclient_mock.mock_calls if str(call[1]).startswith(url)]


async def test_school_holidays_are_mirrored(
    hass: HomeAssistant,
    setup_hubbub,
    ws: Admin,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    household = setup_hubbub.runtime_data.household
    aioclient_mock.get(SCHOOL, json=[CHRISTMAS, {"broken": True}])
    calendar_id = new_ulid()
    op = put(
        "external_calendars",
        calendar_id,
        source="school_holidays",
        region="DE-BW",
        name="Schulferien",
    )
    result = await ws.call("hubbub/sync", cursor=None, ops=[op])
    assert result["results"][0]["status"] == "applied"
    await settle(hass, freezer, timedelta(seconds=3))

    [mirrored] = household.records("external_events")
    # all-day, end exclusive; in the household's language
    assert (mirrored["summary"], mirrored["start"], mirrored["end"]) == (
        "Weihnachtsferien",
        "2026-12-23",
        "2027-01-10",
    )
    [call] = requests(aioclient_mock, SCHOOL)
    query = call[1].query
    assert (query["countryIsoCode"], query["subdivisionCode"], query["languageIsoCode"]) == (
        "DE",
        "DE-BW",
        "DE",
    )
    assert household.get("external_calendars", calendar_id)["error"] is None

    # fetched once a day, not with every 15-minute refresh
    await settle(hass, freezer, timedelta(minutes=16))
    await settle(hass, freezer, timedelta(seconds=3))
    assert len(requests(aioclient_mock, SCHOOL)) == 1

    # a failed fetch keeps the copy and says why; it is retried sooner
    aioclient_mock.clear_requests()
    aioclient_mock.get(SCHOOL, status=500)
    await settle(hass, freezer, timedelta(hours=24))
    await settle(hass, freezer, timedelta(seconds=3))
    assert [r["summary"] for r in household.records("external_events")] == ["Weihnachtsferien"]
    assert household.get("external_calendars", calendar_id)["error"] == "unreachable"
    aioclient_mock.clear_requests()
    aioclient_mock.get(SCHOOL, json=[])
    await settle(hass, freezer, timedelta(minutes=31))
    await settle(hass, freezer, timedelta(seconds=3))
    assert household.records("external_events") == []
    assert household.get("external_calendars", calendar_id)["error"] is None


async def test_public_holidays_of_a_whole_country(
    hass: HomeAssistant,
    setup_hubbub,
    ws: Admin,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    household = setup_hubbub.runtime_data.household
    new_year = {
        "startDate": "2027-01-01",
        "endDate": "2027-01-01",
        "name": [{"language": "DE", "text": "Neujahr"}],
        "nationwide": True,
    }
    epiphany = {
        "startDate": "2027-01-06",
        "endDate": "2027-01-06",
        "name": [{"language": "DE", "text": "Heilige Drei Könige"}],
        "nationwide": False,
        "subdivisions": [{"code": "DE-BW"}],
    }
    aioclient_mock.get(PUBLIC, json=[new_year, epiphany])
    op = put("external_calendars", new_ulid(), source="public_holidays", region="DE")
    await ws.call("hubbub/sync", cursor=None, ops=[op])
    await settle(hass, freezer, timedelta(seconds=3))
    # without a region, only what applies everywhere
    assert [r["summary"] for r in household.records("external_events")] == ["Neujahr"]
    assert "subdivisionCode" not in requests(aioclient_mock, PUBLIC)[0][1].query


@pytest.mark.parametrize(
    ("values", "code"),
    [
        ({"source": "school_holidays"}, "invalid:region"),
        ({"source": "school_holidays", "region": "Baden"}, "invalid:region"),
        ({"source": "entity"}, "invalid:entity_id"),
        ({"entity_id": "sensor.x"}, "invalid:entity_id"),
        ({"source": "carrier_pigeon"}, "invalid:source"),
    ],
)
async def test_each_source_needs_its_key(ws: Admin, values: dict[str, Any], code: str) -> None:
    result = await ws.call(
        "hubbub/sync", cursor=None, ops=[put("external_calendars", new_ulid(), **values)]
    )
    assert (result["results"][0]["status"], result["results"][0]["error"]) == ("rejected", code)


async def test_holiday_regions(ws: Admin, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(
        f"{OPENHOLIDAYS}/Subdivisions",
        json=[
            {"code": "DE-BW", "name": [{"language": "DE", "text": "Baden-Württemberg"}]},
            {
                "code": "DE-BY",
                "name": [{"language": "DE", "text": "Bayern"}],
                "children": [
                    {"code": "DE-BY-AU", "name": [{"language": "DE", "text": "Augsburg"}]}
                ],
            },
            {"code": "not a code", "name": []},
        ],
    )
    result = await ws.call("hubbub/holidays/regions", country="DE")
    assert result == {
        "regions": [
            {"code": "DE-BW", "name": "Baden-Württemberg"},
            {"code": "DE-BY", "name": "Bayern"},
            {"code": "DE-BY-AU", "name": "Bayern: Augsburg"},
        ],
        "country": "DE",
    }
    # asked once, then remembered
    await ws.call("hubbub/holidays/regions", country="DE")
    assert len(aioclient_mock.mock_calls) == 1
    assert await ws.error("hubbub/holidays/regions", country="de") == "invalid region"
