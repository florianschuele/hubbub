"""Calendars Hubbub fetches itself: school and public holidays, .ics addresses."""

from __future__ import annotations

from datetime import timedelta
import json
import logging
import socket
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
from yarl import URL

from custom_components.hubbub import sources
from custom_components.hubbub.domain import new_ulid
from custom_components.hubbub.sources import OPENHOLIDAYS
from tests.device_signer import TestDevice

from .helpers import P, delete, pair, signed
from .test_gateway import HOST, Admin, put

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
    url = str(URL(url))  # as aiohttp spells it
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


SECRET = "private-0123456789abcdef0123456789abcdef"
GOOGLE = f"https://calendar.google.com/calendar/ical/anna%40example.com/{SECRET}/basic.ics"
FEED = (
    "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Google Inc//Google Calendar 70.9054//EN\r\n"
    "X-WR-CALNAME:Anna\\, Arbeit\r\nX-WR-TIMEZONE:Europe/Berlin\r\n"
    "BEGIN:VEVENT\r\nDTSTART;TZID=Europe/Berlin:20261218T090000\r\n"
    "DTEND;TZID=Europe/Berlin:20261218T093000\r\nRRULE:FREQ=WEEKLY;COUNT=3\r\n"
    "UID:standup@google.com\r\nSUMMARY:Standup\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
)


async def test_subscribe_to_an_ics_address(
    hass: HomeAssistant,
    setup_hubbub,
    ws: Admin,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    freezer.move_to("2026-12-17T12:00:00+01:00")
    household = setup_hubbub.runtime_data.household
    aioclient_mock.get(GOOGLE, text=FEED)
    # webcal:// is what calendar sites link
    result = await ws.call(
        "hubbub/calendars/subscribe", url=GOOGLE.replace("https://", "webcal://")
    )
    calendar_id = result["calendar_id"]
    await settle(hass, freezer, timedelta(seconds=3))

    calendar = household.get("external_calendars", calendar_id)
    assert (calendar["source"], calendar["name"], calendar["url"], calendar["error"]) == (
        "ics",
        "Anna, Arbeit",
        GOOGLE,
        None,
    )
    assert [(r["summary"], r["start"]) for r in household.records("external_events")] == [
        ("Standup", "2026-12-18T09:00:00+01:00"),
        ("Standup", "2026-12-25T09:00:00+01:00"),
        ("Standup", "2027-01-01T09:00:00+01:00"),
    ]

    # the address is the key to Anna's calendar: no client ever sees it
    synced = await ws.call("hubbub/sync", cursor=None)
    assert SECRET not in json.dumps(synced)
    [record] = [c["record"] for c in synced["changes"] if c["record"]["id"] == calendar_id]
    assert "url" not in record
    # nor can one change it
    result = await ws.call(
        "hubbub/sync",
        cursor=None,
        ops=[put("external_calendars", calendar_id, url="https://evil.example/x.ics")],
    )
    assert result["results"][0]["error"] == "read_only:url"

    # read again every half hour, not with every refresh
    assert len(requests(aioclient_mock, GOOGLE)) == 2  # checked once, then mirrored
    await settle(hass, freezer, timedelta(minutes=16))
    await settle(hass, freezer, timedelta(seconds=3))
    assert len(requests(aioclient_mock, GOOGLE)) == 2
    aioclient_mock.clear_requests()
    aioclient_mock.get(GOOGLE, status=404)
    await settle(hass, freezer, timedelta(minutes=16))
    await settle(hass, freezer, timedelta(seconds=3))
    assert len(requests(aioclient_mock, GOOGLE)) == 1
    # Google answers 404 once the address is reset: the last copy stays
    assert household.get("external_calendars", calendar_id)["error"] == "not_found"
    assert len(household.records("external_events")) == 3

    assert SECRET not in caplog.text


async def test_a_subscription_gets_a_new_address(
    hass: HomeAssistant,
    setup_hubbub,
    ws: Admin,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    household = setup_hubbub.runtime_data.household
    aioclient_mock.get(GOOGLE, text=FEED)
    member_id = household.records("members")[0]["id"]
    result = await ws.call(
        "hubbub/calendars/subscribe", url=GOOGLE, name="Arbeit", member_id=member_id
    )
    calendar_id = result["calendar_id"]
    await settle(hass, freezer, timedelta(seconds=3))
    household.set_private_field("external_calendars", calendar_id, "error", "not_found")

    # Google's "reset" makes a new address; owner, color and name stay
    new_url = GOOGLE.replace(SECRET, "private-ffff")
    aioclient_mock.get(new_url, text=FEED.replace("Standup", "Daily"))
    await ws.call("hubbub/calendars/subscribe", url=new_url, calendar_id=calendar_id)
    await settle(hass, freezer, timedelta(seconds=3))
    calendar = household.get("external_calendars", calendar_id)
    assert (calendar["name"], calendar["member_id"], calendar["url"], calendar["error"]) == (
        "Arbeit",
        member_id,
        new_url,
        None,
    )
    assert {r["summary"] for r in household.records("external_events")} == {"Daily"}
    assert SECRET not in caplog.text
    assert "private-ffff" not in caplog.text


@pytest.mark.parametrize(
    ("url", "answer", "code"),
    [
        ("ftp://example.com/a.ics", None, "invalid_url"),
        ("https://anna:secret@example.com/a.ics", None, "invalid_url"),
        ("https://example.com/a.ics", {"text": "<html>Sign in</html>"}, "not_a_calendar"),
        ("https://example.com/a.ics", {"text": FEED[:200]}, "not_a_calendar"),
        ("https://example.com/a.ics", {"status": 404}, "not_found"),
        ("https://example.com/a.ics", {"status": 401}, "not_found"),
        ("https://example.com/a.ics", {"status": 502}, "unreachable"),
    ],
)
async def test_a_wrong_address_is_refused_right_away(
    setup_hubbub,
    ws: Admin,
    aioclient_mock: AiohttpClientMocker,
    url: str,
    answer: dict[str, Any] | None,
    code: str,
) -> None:
    if answer is not None:
        aioclient_mock.get(url, **answer)
    assert await ws.error("hubbub/calendars/subscribe", url=url) == code
    assert setup_hubbub.runtime_data.household.records("external_calendars") == []


async def test_only_subscriptions_get_a_new_address(
    setup_hubbub, ws: Admin, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(GOOGLE, text=FEED)
    holidays = new_ulid()
    await ws.call(
        "hubbub/sync",
        cursor=None,
        ops=[put("external_calendars", holidays, source="public_holidays", region="DE")],
    )
    for calendar_id in (holidays, new_ulid()):
        error = await ws.error("hubbub/calendars/subscribe", url=GOOGLE, calendar_id=calendar_id)
        assert error == "not_found"
    error = await ws.error("hubbub/calendars/subscribe", url=GOOGLE, member_id=new_ulid())
    assert error == "invalid_ref:member_id"


async def test_phones_never_see_the_address(
    hass: HomeAssistant, enabled: Admin, client, setup_hubbub, aioclient_mock
) -> None:
    aioclient_mock.get(GOOGLE, text=FEED)
    await enabled.call("hubbub/calendars/subscribe", url=GOOGLE, name="Arbeit")
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    resp = await signed(client, device, "POST", f"{P}/sync", {"cursor": None})
    body = await resp.text()
    assert resp.status == 200
    assert "Arbeit" in body
    assert SECRET not in body


async def test_read_an_ics_file_to_import(setup_hubbub, ws: Admin) -> None:
    household = setup_hubbub.runtime_data.household
    result = await ws.call("hubbub/calendar/read_ics", text=FEED)
    [standup] = result["events"]
    assert (standup["summary"], standup["rrule"], standup["tz"]) == (
        "Standup",
        "FREQ=WEEKLY;COUNT=3",
        "Europe/Berlin",
    )
    assert household.records("events") == []  # reading writes nothing
    # the client writes the drafts as ordinary events
    fields = {
        k: v
        for k, v in standup.items()
        if k not in ("id", "rule_dropped", "known") and v is not None
    }
    synced = await ws.call("hubbub/sync", cursor=None, ops=[put("events", standup["id"], **fields)])
    assert synced["results"][0]["status"] == "applied"
    assert household.get("events", standup["id"])["summary"] == "Standup"
    # read again: the household has it; deleted, writing that ID would be ignored
    [again] = (await ws.call("hubbub/calendar/read_ics", text=FEED))["events"]
    assert again["known"] == "live"
    await ws.call("hubbub/sync", cursor=None, ops=[delete("events", standup["id"])])
    [again] = (await ws.call("hubbub/calendar/read_ics", text=FEED))["events"]
    assert again["known"] == "deleted"
    assert await ws.error("hubbub/calendar/read_ics", text="<html></html>") == "not_a_calendar"


async def test_phones_read_ics_files(
    hass: HomeAssistant, enabled: Admin, client, setup_hubbub
) -> None:
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    resp = await signed(client, device, "POST", f"{P}/calendar/read", {"text": FEED})
    assert resp.status == 200
    assert [(e["summary"], e["known"]) for e in (await resp.json())["events"]] == [
        ("Standup", None)
    ]
    resp = await signed(client, device, "POST", f"{P}/calendar/read", {"text": "nope"})
    assert (resp.status, await resp.json()) == (400, {"error": "not_a_calendar"})
    resp = await signed(client, device, "POST", f"{P}/calendar/read", {"file": FEED})
    assert resp.status == 400
    # a handful at a time
    statuses = [
        (await signed(client, device, "POST", f"{P}/calendar/read", {"text": FEED})).status
        for _ in range(4)
    ]
    assert statuses[-1] == 429
    # only for paired phones
    resp = await client.post(f"{P}/calendar/read", json={"text": FEED})
    assert resp.status == 404


# ------------------------------------------- security review 2, G6: redirects

CALENDAR = "https://calendar.example.com/a.ics"


@pytest.mark.parametrize(
    "url", ["http://calendar.example.com/a.ics", "http://8.8.8.8/a.ics", "http://example.com."]
)
async def test_plain_http_only_at_home(
    setup_hubbub, ws: Admin, aioclient_mock: AiohttpClientMocker, url: str
) -> None:
    """On the internet, anyone on the way could change the calendar or read its address."""
    aioclient_mock.get(url, text=FEED)
    assert await ws.error("hubbub/calendars/subscribe", url=url) == "https_required"
    assert aioclient_mock.mock_calls == []


@pytest.mark.parametrize(
    "url",
    [
        "http://192.168.1.5/cal.ics",
        "http://nas.local/cal.ics",
        "http://nas:8080/cal.ics",
        "http://[fd00::5]/cal.ics",
        "http://calendar.home.arpa/cal.ics",
    ],
)
async def test_plain_http_at_home_still_works(
    setup_hubbub, ws: Admin, aioclient_mock: AiohttpClientMocker, url: str
) -> None:
    aioclient_mock.get(url, text=FEED)
    await ws.call("hubbub/calendars/subscribe", url=url)


@pytest.mark.parametrize(
    "location",
    [
        "http://192.168.1.10/relay/0?turn=on",
        "https://192.168.1.10/relay/0?turn=on",
        "https://127.0.0.1:8123/api/",
        "https://[::1]/x",
        "https://[::ffff:192.168.1.10]/x",
        "https://100.100.100.100/x",  # a tailnet
        "http://other.example.net/a.ics",  # only over HTTPS
        "http://calendar.example.com/a.ics",  # never down to HTTP
        "https://anna:pw@other.example.net/a.ics",
        "ftp://other.example.net/a.ics",
        "",
    ],
)
async def test_redirects_never_lead_into_the_home_network(
    setup_hubbub, ws: Admin, aioclient_mock: AiohttpClientMocker, location: str
) -> None:
    """The subscribed server must not send Home Assistant's requests to devices at home."""
    aioclient_mock.get(CALENDAR, status=302, headers={"Location": location})
    assert await ws.error("hubbub/calendars/subscribe", url=CALENDAR) == "redirect_refused"
    assert [str(call[1]) for call in aioclient_mock.mock_calls] == [CALENDAR]


async def test_redirects_to_public_hosts_are_followed(
    hass: HomeAssistant,
    setup_hubbub,
    ws: Admin,
    aioclient_mock: AiohttpClientMocker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Calendar sites move addresses: within the host, and to other public hosts."""
    sessions = []

    def public_session() -> Any:
        sessions.append(aioclient_mock.create_session(hass.loop))
        return sessions[-1]

    monkeypatch.setattr(sources, "_public_session", public_session)
    other = "https://p01-calendars.example.net/c.ics"
    aioclient_mock.get(CALENDAR, status=301, headers={"Location": "/b.ics"})
    aioclient_mock.get("https://calendar.example.com/b.ics", status=307,
                       headers={"Location": other})  # fmt: skip
    aioclient_mock.get(other, text=FEED)
    await ws.call("hubbub/calendars/subscribe", url=CALENDAR)
    assert len(sessions) == 1 and sessions[0].closed  # only for the other host


async def test_redirects_end_somewhere(
    setup_hubbub, ws: Admin, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(CALENDAR, status=302, headers={"Location": "/b.ics"})
    aioclient_mock.get("https://calendar.example.com/b.ics", status=302,
                       headers={"Location": "/a.ics"})  # fmt: skip
    assert await ws.error("hubbub/calendars/subscribe", url=CALENDAR) == "redirect_refused"
    assert len(aioclient_mock.mock_calls) == sources.MAX_REDIRECTS + 1


async def test_other_hosts_resolve_to_public_addresses_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What a redirect names is checked as resolved, so DNS rebinding cannot get past."""
    answers: list[str] = []

    async def resolve(self: Any, host: str, port: int = 0, family: int = 0) -> list[Any]:
        return [
            {"hostname": host, "host": a, "port": port, "family": socket.AF_INET, "proto": 0,
             "flags": 0}
            for a in answers
        ]  # fmt: skip

    monkeypatch.setattr(sources.ThreadedResolver, "resolve", resolve)
    resolver = sources._PublicResolver()
    for home in (["192.168.1.10"], ["127.0.0.1"], ["100.64.0.1"], ["169.254.169.254"]):
        answers[:] = home
        with pytest.raises(sources._NotPublic):
            await resolver.resolve("rebind.example", 443)
    answers[:] = ["192.168.1.10", "93.184.216.34"]
    assert [r["host"] for r in await resolver.resolve("both.example", 443)] == ["93.184.216.34"]
    await resolver.close()


async def test_a_redirect_to_a_name_at_home_is_refused(
    setup_hubbub, ws: Admin, aioclient_mock: AiohttpClientMocker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The whole way: the second request goes through the public-only session, unmocked."""

    async def resolve(self: Any, host: str, port: int = 0, family: int = 0) -> list[Any]:
        return [{"hostname": host, "host": "192.168.1.10", "port": port,
                 "family": socket.AF_INET, "proto": 0, "flags": 0}]  # fmt: skip

    monkeypatch.setattr(sources.ThreadedResolver, "resolve", resolve)
    rebind = "https://rebind.example.net/a.ics"
    aioclient_mock.get(CALENDAR, status=302, headers={"Location": rebind})
    assert await ws.error("hubbub/calendars/subscribe", url=CALENDAR) == "redirect_refused"
