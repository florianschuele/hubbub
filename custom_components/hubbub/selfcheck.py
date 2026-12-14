"""Exposure self-check (DESIGN.md 9.3).

Requests the configured public address for paths that must not be reachable
from outside. Anything but a 404 means more than the gateway is exposed.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN

PROBE_PATHS = ("/", "/auth/authorize", "/api/")
ISSUE_ID = "exposure_problem"
TIMEOUT = aiohttp.ClientTimeout(total=10)


@dataclass
class SelfCheckResult:
    """Outcome of one self-check."""

    checked_at: str
    status: str  # ok | exposed | unreachable
    findings: list[str] = field(default_factory=list)

    @property
    def problem(self) -> bool:
        """True if more than the gateway is reachable."""
        return self.status == "exposed"

    def as_dict(self) -> dict[str, Any]:
        """For the panel."""
        return asdict(self)


async def async_run_selfcheck(hass: HomeAssistant, public_url: str) -> SelfCheckResult:
    """Probe the public address. Only ever calls the configured address."""
    session = async_get_clientsession(hass)

    async def probe(path: str) -> int | None:
        try:
            async with session.get(
                public_url + path, allow_redirects=False, timeout=TIMEOUT
            ) as response:
                return response.status
        except aiohttp.ClientError, TimeoutError:
            return None

    statuses = await asyncio.gather(*(probe(path) for path in PROBE_PATHS))
    now = datetime.now(UTC).isoformat(timespec="seconds")
    if all(status is None for status in statuses):
        return SelfCheckResult(now, "unreachable")
    findings = [
        f"{path} → {status}"
        for path, status in zip(PROBE_PATHS, statuses, strict=True)
        if status is not None and status != 404
    ]
    return SelfCheckResult(now, "exposed" if findings else "ok", findings)


def update_repair_issue(
    hass: HomeAssistant, result: SelfCheckResult | None, url: str | None
) -> None:
    """Raise or clear the repair issue."""
    if result is not None and result.problem:
        ir.async_create_issue(
            hass,
            DOMAIN,
            ISSUE_ID,
            is_fixable=False,
            severity=ir.IssueSeverity.CRITICAL,
            translation_key=ISSUE_ID,
            translation_placeholders={
                "url": url or "",
                "findings": ", ".join(result.findings),
            },
            learn_more_url="https://github.com/florianschuele/hubbub/blob/main/docs/remote-access.md",
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, ISSUE_ID)
