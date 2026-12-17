"""Calendars Hubbub fetches itself: holidays and subscribed .ics addresses.

School and public holidays come from the OpenHolidays API
(https://www.openholidaysapi.org; data under the Open Database License,
ODbL 1.0). Home Assistant asks it once a day for the household's region;
nothing about the household is sent besides that region and the language.

Subscribed addresses are fetched like a calendar app would, with a size and
time limit, and read by ``ics``.
"""

from __future__ import annotations

from datetime import date, timedelta
import logging
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import aiohttp

from .domain.schema import validate_region

_LOGGER = logging.getLogger(__name__)

OPENHOLIDAYS = "https://openholidaysapi.org"
HOLIDAY_PATHS = {"school_holidays": "SchoolHolidays", "public_holidays": "PublicHolidays"}
# school years are planned well ahead; the API answers at most three years
HOLIDAYS_PAST = timedelta(days=14)
HOLIDAYS_FUTURE = timedelta(days=550)
MAX_ICS_BYTES = 5_000_000
MAX_URL = 2048
TIMEOUT = aiohttp.ClientTimeout(total=30)


class SourceError(Exception):
    """A calendar could not be fetched; ``code`` is stored for the admin to see."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# ------------------------------------------------------------------ holidays


async def fetch_holidays(
    session: aiohttp.ClientSession, kind: str, region: str, language: str, today: date
) -> list[dict[str, Any]]:
    """Holidays of a region around today as mirrored items (all-day, end exclusive)."""
    validate_region(region)
    country = region.split("-")[0]
    params = {
        "countryIsoCode": country,
        "languageIsoCode": language.upper(),
        "validFrom": (today - HOLIDAYS_PAST).isoformat(),
        "validTo": (today + HOLIDAYS_FUTURE).isoformat(),
    }
    if region != country:
        params["subdivisionCode"] = region
    data = await _get_json(session, f"{OPENHOLIDAYS}/{HOLIDAY_PATHS[kind]}", params)
    items = []
    for entry in data if isinstance(data, list) else []:
        try:
            start = date.fromisoformat(entry["startDate"])
            end = date.fromisoformat(entry["endDate"])
        except KeyError, TypeError, ValueError:
            continue
        if region == country and not entry.get("nationwide"):
            continue  # a country without a region: what applies everywhere
        items.append(
            {
                "summary": _text(entry.get("name"), language) or "-",
                "start": start.isoformat(),
                "end": (max(end, start) + timedelta(days=1)).isoformat(),
            }
        )
    return items


async def fetch_regions(
    session: aiohttp.ClientSession, language: str, country: str | None
) -> list[dict[str, str]]:
    """Countries, or the subdivisions of a country (nested ones flattened)."""
    params = {"languageIsoCode": language.upper()}
    if country is None:
        data = await _get_json(session, f"{OPENHOLIDAYS}/Countries", params)
        regions = [
            {"code": c.get("isoCode", ""), "name": _text(c.get("name"), language)}
            for c in data
            if isinstance(c, dict)
        ]
    else:
        validate_region(country)
        params["countryIsoCode"] = country
        data = await _get_json(session, f"{OPENHOLIDAYS}/Subdivisions", params)
        regions = []

        def walk(items: Any, parent: str) -> None:
            for item in items if isinstance(items, list) else []:
                if not isinstance(item, dict):
                    continue
                name = _text(item.get("name"), language)
                regions.append(
                    {"code": item.get("code", ""), "name": f"{parent}: {name}" if parent else name}
                )
                walk(item.get("children"), name)

        walk(data, "")
    valid = []
    for region in regions:
        try:
            validate_region(region["code"])
        except ValueError:
            continue
        valid.append(region)
    return sorted(valid, key=lambda r: r["name"])


def _text(names: Any, language: str) -> str:
    """The name in the household's language, else the first one."""
    if not isinstance(names, list) or not names:
        return ""
    for name in names:
        if isinstance(name, dict) and str(name.get("language", "")).lower() == language.lower():
            return str(name.get("text", ""))
    first = names[0]
    return str(first.get("text", "")) if isinstance(first, dict) else ""


async def _get_json(session: aiohttp.ClientSession, url: str, params: dict[str, str]) -> Any:
    try:
        async with session.get(
            url, params=params, timeout=TIMEOUT, headers={"Accept": "application/json"}
        ) as response:
            if response.status != 200:
                _LOGGER.debug("%s answered %s", url, response.status)
                raise SourceError("unreachable")
            return await response.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        _LOGGER.debug("Could not read %s: %s", url, err)
        raise SourceError("unreachable") from err


# --------------------------------------------------------------- .ics files


def normalize_ics_url(value: str) -> str:
    """An http(s) address; ``webcal://`` (what calendar sites link) means https."""
    value = value.strip()
    if len(value) > MAX_URL:
        raise ValueError("invalid_url")
    parts = urlsplit(value)
    scheme = parts.scheme.lower()
    if scheme in ("webcal", "webcals"):
        scheme = "https"
    if scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise ValueError("invalid_url")
    return urlunsplit((scheme, parts.netloc, parts.path, parts.query, ""))


async def fetch_ics(session: aiohttp.ClientSession, url: str) -> str:
    """The text behind an address, at most ``MAX_ICS_BYTES``."""
    try:
        async with session.get(
            normalize_ics_url(url),
            timeout=TIMEOUT,
            headers={"Accept": "text/calendar, */*;q=0.5"},
        ) as response:
            if response.status in (401, 403, 404, 410):
                raise SourceError("not_found")
            if response.status != 200:
                raise SourceError("unreachable")
            data = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                data += chunk
                if len(data) > MAX_ICS_BYTES:
                    raise SourceError("too_large")
    except ValueError as err:
        raise SourceError("invalid_url") from err
    except (aiohttp.ClientError, TimeoutError) as err:
        _LOGGER.debug("Could not fetch a subscribed calendar: %s", type(err).__name__)
        raise SourceError("unreachable") from err
    return data.decode("utf-8", errors="replace")
