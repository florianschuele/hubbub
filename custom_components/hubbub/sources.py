"""Calendars Hubbub fetches itself: holidays and subscribed .ics addresses.

School and public holidays come from the OpenHolidays API
(https://www.openholidaysapi.org; data under the Open Database License,
ODbL 1.0). Home Assistant asks it once a day for the household's region;
nothing about the household is sent besides that region and the language.

Subscribed addresses are fetched like a calendar app would, with a size and
time limit, and read by ``ics``. Only the host the admin entered may be in the
home network: a redirect to another host is followed only over HTTPS and only
to public addresses (the subscribed server must not be able to send Home
Assistant's requests to devices at home), and plain HTTP only to hosts at home.
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
import ipaddress
import logging
import socket
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import aiohttp
from aiohttp.abc import AbstractResolver, ResolveResult
from aiohttp.resolver import ThreadedResolver
from homeassistant.util.ssl import get_default_context
from yarl import URL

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
MAX_REDIRECTS = 5
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
# names that only mean something inside a home network (RFC 6762, 8375 and habit)
_HOME_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal", ".localdomain")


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
    """An http(s) address; ``webcal://`` (what calendar sites link) means https.

    Plain HTTP only for a host at home (an address in a private range, a name
    without a dot or under .local, .lan, .home.arpa): on the internet anyone
    on the way could change the calendar or read its secret address
    (ValueError ``https_required``).
    """
    value = value.strip()
    if len(value) > MAX_URL:
        raise ValueError("invalid_url")
    parts = urlsplit(value)
    scheme = parts.scheme.lower()
    if scheme in ("webcal", "webcals"):
        scheme = "https"
    if scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise ValueError("invalid_url")
    if scheme == "http" and not _at_home(parts.hostname):
        raise ValueError("https_required")
    return urlunsplit((scheme, parts.netloc, parts.path, parts.query, ""))


def _at_home(host: str) -> bool:
    """Whether a host name or address can only be one in the home network."""
    host = host.lower().rstrip(".")
    try:
        return not _is_public(host)
    except ValueError:
        pass  # a name
    return "." not in host or host.endswith(_HOME_SUFFIXES)


def _is_public(address: str) -> bool:
    """Whether an IP address is on the internet (not loopback, private, link-local, CGNAT)."""
    ip = ipaddress.ip_address(address.split("%")[0])  # ValueError: not an address
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


class _NotPublic(OSError):
    """A redirect led to a name that resolves into a private network."""


class _PublicResolver(AbstractResolver):
    """Resolves only to public addresses (for hosts a redirect named).

    The connection uses exactly what this returns, so a name that answers
    differently on a second lookup (DNS rebinding) cannot get past it.
    """

    def __init__(self) -> None:
        self._resolver = ThreadedResolver()

    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_INET
    ) -> list[ResolveResult]:
        found = await self._resolver.resolve(host, port, family)
        public = [entry for entry in found if _is_public(entry["host"])]
        if not public:
            raise _NotPublic(f"{host} is not a public address")
        return public

    async def close(self) -> None:
        await self._resolver.close()


def _public_session() -> aiohttp.ClientSession:
    """A session for the hosts redirects name: public addresses only."""
    connector = aiohttp.TCPConnector(resolver=_PublicResolver(), ssl=get_default_context())
    return aiohttp.ClientSession(connector=connector)


def _redirect(first: URL, current: URL, location: str | None) -> URL:
    """Where a redirect may lead; SourceError ``redirect_refused`` if nowhere."""
    try:
        target = current.join(URL(location or ""))
    except ValueError:
        raise SourceError("redirect_refused") from None
    if (
        not location
        or target.scheme not in ("http", "https")
        or not target.host
        or target.user
        or target.password
    ):
        raise SourceError("redirect_refused")
    if target.host.lower() == (first.host or "").lower():
        # the host the admin entered, maybe at home: never down to plain HTTP
        if first.scheme == "https" and target.scheme != "https":
            raise SourceError("redirect_refused")
        return target
    if target.scheme != "https":
        raise SourceError("redirect_refused")
    try:
        if not _is_public(target.host):
            raise SourceError("redirect_refused")
    except ValueError:
        pass  # a name: _PublicResolver checks what it resolves to
    return target


async def fetch_ics(session: aiohttp.ClientSession, url: str) -> str:
    """The text behind an address, at most ``MAX_ICS_BYTES``.

    ``session`` fetches from the host the admin entered (which may be at
    home); hosts that redirects name are fetched over a session that reaches
    public addresses only.
    """
    try:
        first = URL(normalize_ics_url(url))
    except ValueError as err:
        code = str(err) if str(err) == "https_required" else "invalid_url"
        raise SourceError(code) from err
    target = first
    others: aiohttp.ClientSession | None = None
    try:
        async with asyncio.timeout(TIMEOUT.total):  # for all redirects together
            for _hop in range(MAX_REDIRECTS + 1):
                client = session
                if target.host != first.host:
                    client = others = others or _public_session()
                async with client.get(
                    target,
                    timeout=TIMEOUT,
                    headers={"Accept": "text/calendar, */*;q=0.5"},
                    allow_redirects=False,
                ) as response:
                    if response.status in _REDIRECTS:
                        target = _redirect(first, target, response.headers.get("Location"))
                        continue
                    if response.status in (401, 403, 404, 410):
                        raise SourceError("not_found")
                    if response.status != 200:
                        raise SourceError("unreachable")
                    data = bytearray()
                    async for chunk in response.content.iter_chunked(65536):
                        data += chunk
                        if len(data) > MAX_ICS_BYTES:
                            raise SourceError("too_large")
                    return data.decode("utf-8", errors="replace")
            raise SourceError("redirect_refused")  # too many
    except aiohttp.ClientConnectorDNSError as err:
        if isinstance(err.os_error, _NotPublic):
            raise SourceError("redirect_refused") from err
        _LOGGER.debug("Could not fetch a subscribed calendar: %s", type(err).__name__)
        raise SourceError("unreachable") from err
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        _LOGGER.debug("Could not fetch a subscribed calendar: %s", type(err).__name__)
        raise SourceError("unreachable") from err
    finally:
        if others is not None:
            await others.close()
