"""Hubbub: a family planner for Home Assistant."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import hashlib
from pathlib import Path
from zoneinfo import ZoneInfo

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_CORE_CONFIG_UPDATE, Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from . import services, websocket_api
from .const import (
    CARDS_FILE,
    CARDS_LOADER_FILE,
    CONF_BOOTSTRAPPED,
    CONF_FIRST_MEMBER,
    CONF_HOUSEHOLD_NAME,
    DOMAIN,
    PANEL_COMPONENT,
    PANEL_FILE,
    PANEL_ICON,
    PANEL_TITLE,
    PANEL_URL_PATH,
    SIGNAL_CHANGED,
    SIGNAL_SELFCHECK,
    STATIC_URL,
    STORAGE_VERSION,
)
from .displays import Displays
from .domain import SYSTEM, Change, Household, new_ulid
from .domain.migrations import NewerDataError
from .events import async_setup_events
from .external import ExternalMirror
from .home import HomeControl
from .notifier import Notifier
from .remote_access import RemoteAccess, async_setup_remote_access, async_unload_remote_access
from .selfcheck import async_run_selfcheck, update_repair_issue
from .shopping_inbox import ShoppingInbox
from .storage import HouseholdStorage
from .wall import WallSessions
from .weather_mirror import WeatherMirror

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.CALENDAR,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TODO,
]
FRONTEND_DIR = Path(__file__).parent / "frontend"
CARDS_KEY = f"{DOMAIN}_cards_url"
COMPACTION_INTERVAL = timedelta(hours=24)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class HubbubData:
    """Runtime data of a loaded household."""

    household: Household
    storage: HouseholdStorage
    remote: RemoteAccess
    wall: WallSessions
    mirror: ExternalMirror
    weather: WeatherMirror
    notifier: Notifier
    displays: Displays
    home: HomeControl
    inbox: ShoppingInbox


type HubbubConfigEntry = ConfigEntry[HubbubData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register things that exist once per HA instance."""
    websocket_api.async_setup(hass)
    services.async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HubbubConfigEntry) -> bool:
    """Load the household and start serving it."""
    storage = HouseholdStorage(hass, entry.entry_id)
    try:
        household = Household(await storage.async_load(), tz=ZoneInfo(hass.config.time_zone))
    except NewerDataError as err:
        # Nothing is saved: the newer version's data stays as it was.
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="newer_data",
            translation_placeholders={"found": str(err.version)},
        ) from err
    storage.attach(household)
    home = HomeControl(hass, entry)
    remote = await async_setup_remote_access(
        hass, entry.entry_id, household, entry.data[CONF_HOUSEHOLD_NAME], home
    )

    @callback
    def follow_time_zone(_event: Event) -> None:
        household.tz = ZoneInfo(hass.config.time_zone)

    entry.async_on_unload(hass.bus.async_listen(EVENT_CORE_CONFIG_UPDATE, follow_time_zone))

    told = household.seq

    @callback
    def announce(changes: list[Change]) -> None:
        # also when no record changed but a module was switched: that gives
        # the household a new sequence number too
        nonlocal told
        if household.seq != told:
            told = household.seq
            async_dispatcher_send(hass, SIGNAL_CHANGED, told)

    entry.async_on_unload(household.subscribe(announce))
    mirror = ExternalMirror(hass, household)
    weather = WeatherMirror(hass, entry, household)
    notifier = Notifier(hass, entry, household, remote.state)
    wall = WallSessions()
    # one guard for both: wrong PINs at a display and at the wall count together
    displays = Displays(hass, household, wall.guard, home=home)
    inbox = ShoppingInbox(hass, entry, household)
    entry.runtime_data = HubbubData(
        household, storage, remote, wall, mirror, weather, notifier, displays, home, inbox
    )
    entry.async_on_unload(async_setup_events(hass, household))
    entry.async_on_unload(displays.async_start())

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

    @callback
    def daily(_now: object = None) -> None:
        household.compact()
        remote.state.deactivate_unused()
        entry.async_create_background_task(
            hass, async_run_entry_selfcheck(hass, entry), "hubbub selfcheck"
        )

    daily()
    entry.async_on_unload(async_track_time_interval(hass, daily, COMPACTION_INTERVAL))

    # The panel stays across unload/reload: removing it would send every open
    # panel and wall tablet to the default dashboard. It goes with the entry.
    await _async_register_panel(hass)
    await _async_register_cards(hass)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    mirror.async_start()
    entry.async_on_unload(mirror.async_stop)
    weather.async_start()
    entry.async_on_unload(weather.async_stop)
    home.async_start()
    entry.async_on_unload(home.async_stop)
    inbox.async_start()
    entry.async_on_unload(inbox.async_stop)
    await notifier.async_start()
    # clients that stayed open across a reload catch up
    async_dispatcher_send(hass, SIGNAL_CHANGED, household.seq)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HubbubConfigEntry) -> bool:
    """Stop serving the household and write pending changes."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.notifier.async_stop()
        await async_unload_remote_access(hass, entry.runtime_data.remote)
        await entry.runtime_data.storage.async_flush()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: HubbubConfigEntry) -> None:
    """Delete all household data when the integration is removed."""
    await HouseholdStorage(hass, entry.entry_id).async_remove()
    for name in ("gateway", "notifications"):
        await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.{name}").async_remove()
    update_repair_issue(hass, None, None)
    if PANEL_URL_PATH in hass.data.get(frontend.DATA_PANELS, {}):
        frontend.async_remove_panel(hass, PANEL_URL_PATH)
    if url := hass.data.pop(CARDS_KEY, None):
        frontend.remove_extra_js_url(hass, url)


async def async_run_entry_selfcheck(hass: HomeAssistant, entry: HubbubConfigEntry) -> None:
    """Run the exposure self-check if remote access is on, and publish the result."""
    remote = entry.runtime_data.remote
    settings = remote.state.settings
    if settings.enabled and settings.public_url:
        remote.selfcheck = await async_run_selfcheck(hass, settings.public_url)
    else:
        remote.selfcheck = None
    update_repair_issue(hass, remote.selfcheck, settings.public_url)
    async_dispatcher_send(hass, f"{SIGNAL_SELFCHECK}_{entry.entry_id}")


async def _async_register_panel(hass: HomeAssistant) -> None:
    key = f"{DOMAIN}_static_registered"
    if not hass.data.get(key):
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(FRONTEND_DIR), cache_headers=False)]
        )
        hass.data[key] = True
    if PANEL_URL_PATH in hass.data.get(frontend.DATA_PANELS, {}):
        return
    version = await hass.async_add_executor_job(_bundle_hash, PANEL_FILE)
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


async def _async_register_cards(hass: HomeAssistant) -> None:
    """Offer the Lovelace cards on every dashboard (once per HA instance)."""
    if hass.data.get(CARDS_KEY):
        return
    version = await hass.async_add_executor_job(_bundle_hash, CARDS_LOADER_FILE, CARDS_FILE)
    url = f"{STATIC_URL}/{CARDS_LOADER_FILE}?v={version}"
    frontend.add_extra_js_url(hass, url)
    hass.data[CARDS_KEY] = url


def _bundle_hash(*names: str) -> str:
    """Return a short hash of frontend bundles, for cache busting."""
    digest = hashlib.sha256()
    try:
        for name in names:
            digest.update((FRONTEND_DIR / name).read_bytes())
    except FileNotFoundError:
        return "missing"
    return digest.hexdigest()[:12]
