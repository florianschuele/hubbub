"""Hubbub: a family planner for Home Assistant."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import hashlib
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType

from . import websocket_api
from .const import (
    CONF_BOOTSTRAPPED,
    CONF_FIRST_MEMBER,
    DOMAIN,
    PANEL_COMPONENT,
    PANEL_FILE,
    PANEL_ICON,
    PANEL_TITLE,
    PANEL_URL_PATH,
    STATIC_URL,
)
from .domain import SYSTEM, Household, new_ulid
from .storage import HouseholdStorage

PLATFORMS: list[Platform] = [Platform.TODO]
FRONTEND_DIR = Path(__file__).parent / "frontend"
COMPACTION_INTERVAL = timedelta(hours=24)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class HubbubData:
    """Runtime data of a loaded household."""

    household: Household
    storage: HouseholdStorage


type HubbubConfigEntry = ConfigEntry[HubbubData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register things that exist once per HA instance."""
    websocket_api.async_setup(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HubbubConfigEntry) -> bool:
    """Load the household and start serving it."""
    storage = HouseholdStorage(hass, entry.entry_id)
    household = Household(await storage.async_load())
    storage.attach(household)
    entry.runtime_data = HubbubData(household, storage)

    if not entry.data.get(CONF_BOOTSTRAPPED):
        first = entry.data.get(CONF_FIRST_MEMBER)
        if first and not household.records("members"):
            household.apply(
                [
                    {
                        "id": new_ulid(),
                        "type": "put",
                        "collection": "members",
                        "record_id": new_ulid(),
                        "fields": {"name": first, "kind": "adult", "color": "#3f88c5"},
                    }
                ],
                SYSTEM,
            )
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_BOOTSTRAPPED: True})

    household.compact()
    entry.async_on_unload(
        async_track_time_interval(hass, lambda _now: household.compact(), COMPACTION_INTERVAL)
    )

    await _async_register_panel(hass)
    entry.async_on_unload(lambda: frontend.async_remove_panel(hass, PANEL_URL_PATH))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HubbubConfigEntry) -> bool:
    """Stop serving the household and write pending changes."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.storage.async_flush()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: HubbubConfigEntry) -> None:
    """Delete all household data when the integration is removed."""
    await HouseholdStorage(hass, entry.entry_id).async_remove()


async def _async_register_panel(hass: HomeAssistant) -> None:
    key = f"{DOMAIN}_static_registered"
    if not hass.data.get(key):
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(FRONTEND_DIR), cache_headers=False)]
        )
        hass.data[key] = True
    version = await hass.async_add_executor_job(_bundle_hash)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=PANEL_COMPONENT,
        sidebar_title=PANEL_TITLE,
        sidebar_icon=PANEL_ICON,
        module_url=f"{STATIC_URL}/{PANEL_FILE}?v={version}",
        embed_iframe=False,
        require_admin=False,
    )


def _bundle_hash() -> str:
    """Return a short hash of the panel bundle, for cache busting."""
    try:
        return hashlib.sha256((FRONTEND_DIR / PANEL_FILE).read_bytes()).hexdigest()[:12]
    except FileNotFoundError:
        return "missing"
