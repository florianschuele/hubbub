"""Persistence of the household through Home Assistant's Store helper.

One store file per collection plus one for metadata, all under
``.storage/hubbub.<entry_id>.*``, so they are part of every HA backup.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .const import DOMAIN, SAVE_DELAY, STORAGE_VERSION
from .domain import COLLECTIONS, Change, Household

_META = "meta"


class HouseholdStorage:
    """Load and save one household."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Create stores for every collection."""
        self._stores: dict[str, Store[dict[str, Any]]] = {
            name: Store(
                hass,
                STORAGE_VERSION,
                f"{DOMAIN}.{entry_id}.{name}",
                private=True,
                atomic_writes=True,
            )
            for name in (_META, *COLLECTIONS)
        }
        self._household: Household | None = None
        self._unsubscribe: Any = None

    async def async_load(self) -> dict[str, Any]:
        """Return persisted data in the shape Household expects."""
        data: dict[str, Any] = {}
        for name, store in self._stores.items():
            stored = await store.async_load()
            if stored is not None:
                data[name] = stored
        return data

    @callback
    def attach(self, household: Household) -> None:
        """Save automatically whenever the household changes."""
        self._household = household
        self._unsubscribe = household.subscribe(self._on_change)

    @callback
    def _on_change(self, changes: list[Change]) -> None:
        names = {c.collection for c in changes} if changes else set(COLLECTIONS)
        for name in names:
            self._schedule(name)
        self._schedule(_META)

    @callback
    def _schedule(self, name: str) -> None:
        household = self._household
        assert household is not None
        if name == _META:
            self._stores[name].async_delay_save(household.meta_data, SAVE_DELAY)
        else:
            self._stores[name].async_delay_save(lambda: household.collection_data(name), SAVE_DELAY)

    async def async_flush(self) -> None:
        """Write everything now (on unload)."""
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        household = self._household
        if household is None:
            return
        for name, store in self._stores.items():
            data = household.meta_data() if name == _META else household.collection_data(name)
            await store.async_save(data)

    async def async_remove(self) -> None:
        """Delete all store files (when the config entry is removed)."""
        for store in self._stores.values():
            await store.async_remove()
