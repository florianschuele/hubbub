"""Shopping lists that take their items from another to-do list.

Home Assistant shows the lists of voice assistants and shopping apps as to-do
entities: Alexa's shopping list (the Alexa Devices integration), Bring!,
Google Tasks, Home Assistant's own shopping list. An admin picks one for a
Hubbub shopping list; what is put on it, for example by saying "Alexa, put
milk on the shopping list", moves to the Hubbub list: it is added here and
then removed there. Nothing goes the other way, so there is nothing to keep
in step and no loop: the other list is an inbox, Hubbub is the list.

Which list feeds which lives in the entry's options. Hubbub only uses Home
Assistant's to-do actions (``todo.get_items``, ``todo.remove_item``); it knows
nothing about Amazon or any other service behind the entity.

Items are added like at the wall: one that is still to buy is not added
twice, one that was bought comes back. Nobody is named as the one who added
it. An item is removed over there only once it is on the Hubbub list; if
removing fails it is tried again, without touching the Hubbub list again
(until Home Assistant restarts: then it is added like a new one, which puts a
bought one back on the list).
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
from typing import Any

from homeassistant.components.todo import TodoListEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)

from .const import CONF_SHOPPING_SOURCES, DOMAIN
from .domain import HA_ACTION, Change, Household, RequestError, new_ulid
from .domain import display as display_format

_LOGGER = logging.getLogger(__name__)

# A to-do entity's state is the number of open items: it does not change when
# one item goes and another comes at the same moment, hence the regular look.
REFRESH_INTERVAL = timedelta(minutes=5)
DEBOUNCE_SECONDS = 2.0
MAX_ITEMS_PER_RUN = 100
MAX_NAME = 120  # the schema's limit for an item's name

# why a list gets nothing at the moment, for the admin to see
UNAVAILABLE = "unavailable"  # the other list is not there (logged out, still starting)
UNSUPPORTED = "unsupported"  # items cannot be removed from it
FAILED = "failed"  # reading it or removing from it failed
REJECTED = "rejected"  # Hubbub did not take an item (it stays on the other list)


def _clean(summary: Any) -> str:
    """An item's name as Hubbub writes it: one line, a capital first, not too long."""
    if not isinstance(summary, str):
        return ""
    name = " ".join(summary.split())[:MAX_NAME].rstrip()
    # voice assistants write everything small ("milch")
    if name and name == name.lower():
        name = name[0].upper() + name[1:]
    return name


def _removable(features: Any) -> bool:
    return isinstance(features, int) and bool(
        features & (TodoListEntityFeature.DELETE_TODO_ITEM | TodoListEntityFeature.UPDATE_TODO_ITEM)
    )


class ShoppingInbox:
    """Moves what lands on the picked to-do lists to their Hubbub shopping lists."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, household: Household) -> None:
        """Bind to the entry (the picks live in its options)."""
        self.hass = hass
        self.entry = entry
        self.household = household
        self.problems: dict[str, str] = {}  # list id -> why it gets nothing
        self._lock = asyncio.Lock()
        self._unsubs: list[CALLBACK_TYPE] = []
        self._track: CALLBACK_TYPE | None = None
        self._pending: CALLBACK_TYPE | None = None
        # entity -> items that are on the Hubbub list but could not be removed yet
        self._handed: dict[str, set[str]] = {}

    # ---------------------------------------------------------------- picks

    @property
    def sources(self) -> dict[str, str]:
        """Shopping list id -> the to-do entity it takes its items from."""
        value = self.entry.options.get(CONF_SHOPPING_SOURCES)
        if not isinstance(value, dict):
            return {}
        return {
            list_id: entity_id
            for list_id, entity_id in value.items()
            if isinstance(list_id, str)
            and isinstance(entity_id, str)
            and entity_id.startswith("todo.")
        }

    def _own(self, entity_id: str) -> bool:
        entry = er.async_get(self.hass).async_get(entity_id)
        return entry is not None and entry.platform == DOMAIN

    def candidates(self) -> list[dict[str, str]]:
        """Every to-do list an admin could pick: not Hubbub's own, and items can be removed."""
        picked = set(self.sources.values())
        found = []
        for state in self.hass.states.async_all("todo"):
            if self._own(state.entity_id):
                continue
            if state.entity_id not in picked and not _removable(
                state.attributes.get("supported_features")
            ):
                continue
            name = str(state.attributes.get("friendly_name") or state.entity_id)[:100]
            found.append({"entity_id": state.entity_id, "name": name})
            picked.discard(state.entity_id)
        # a picked one that is gone for now still shows what is picked
        found.extend({"entity_id": entity_id, "name": entity_id} for entity_id in picked)
        return sorted(found, key=lambda c: (c["name"].casefold(), c["entity_id"]))

    def snapshot(self) -> dict[str, Any]:
        """The picks, what is wrong with them and what could be picked, for the panel."""
        sources = self.sources
        return {
            "sources": sources,
            "problems": {k: v for k, v in self.problems.items() if k in sources},
            "candidates": self.candidates(),
        }

    @callback
    def async_select(self, list_id: str, entity_id: str | None) -> None:
        """Pick the to-do list a shopping list takes its items from, or none (an admin).

        One to-do list feeds one shopping list: picked for another, it moves.
        """
        if self.household.get("shopping_lists", list_id) is None:
            raise ValueError("unknown_list")
        sources = self.sources
        sources.pop(list_id, None)
        if entity_id is not None:
            if not entity_id.startswith("todo."):
                raise ValueError("unsupported_entity")
            state = self.hass.states.get(entity_id)
            if state is None:
                raise ValueError("unknown_entity")
            if self._own(entity_id):
                # a Hubbub list emptied into another one, or two into each other
                raise ValueError("own_list")
            if state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN) and not _removable(
                state.attributes.get("supported_features")
            ):
                raise ValueError("unsupported_entity")
            sources = {k: v for k, v in sources.items() if v != entity_id}
            sources[list_id] = entity_id
        self._store(sources)
        self.schedule(0)

    def _store(self, sources: dict[str, str]) -> None:
        options = {**self.entry.options, CONF_SHOPPING_SOURCES: sources}
        self.hass.config_entries.async_update_entry(self.entry, options=options)
        self.problems = {k: v for k, v in self.problems.items() if k in sources}
        used = set(sources.values())
        # Kept per to-do list, also when it now feeds another shopping list: an
        # item already handed to the old one is only removed over there, not
        # added to the new one too (it was said while the old one was picked).
        self._handed = {k: v for k, v in self._handed.items() if k in used}
        self._follow()

    # ------------------------------------------------------------ following

    @callback
    def async_start(self) -> None:
        """Follow the picked lists, the shopping lists and the clock."""
        self._unsubs.append(self.household.subscribe(self._on_household_change))

        @callback
        def tick(_now: Any) -> None:
            if self.sources:
                self._run_now()

        self._unsubs.append(async_track_time_interval(self.hass, tick, REFRESH_INTERVAL))
        self._follow()
        if self.sources:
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
    def schedule(self, delay: float = DEBOUNCE_SECONDS) -> None:
        """Look soon; several triggers in a row cause one look."""
        if self._pending:
            self._pending()

        @callback
        def run(_now: Any) -> None:
            self._run_now()

        self._pending = async_call_later(self.hass, delay, run)

    @callback
    def _run_now(self) -> None:
        if self._pending:
            self._pending()
            self._pending = None
        self.entry.async_create_background_task(
            self.hass, self.async_refresh(), "hubbub shopping inbox"
        )

    @callback
    def _on_household_change(self, changes: list[Change]) -> None:
        """A deleted shopping list takes nothing any more."""
        if not any(c.collection == "shopping_lists" for c in changes):
            return
        sources = self.sources
        kept = {
            list_id: entity_id
            for list_id, entity_id in sources.items()
            if self.household.get("shopping_lists", list_id) is not None
        }
        if kept != sources:
            self._store(kept)

    @callback
    def _follow(self) -> None:
        if self._track:
            self._track()
            self._track = None
        entity_ids = sorted(set(self.sources.values()))
        if not entity_ids:
            return

        @callback
        def changed(_event: Event[Any]) -> None:
            self.schedule()

        self._track = async_track_state_change_event(self.hass, entity_ids, changed)

    # --------------------------------------------------------------- moving

    async def async_refresh(self) -> None:
        """Move what is on the picked lists to their shopping lists."""
        async with self._lock:
            for list_id, entity_id in self.sources.items():
                try:
                    problem = await self._take(list_id, entity_id)
                except Exception:  # one list's integration must not stop the others
                    _LOGGER.exception("Taking the items of %s failed", entity_id)
                    problem = FAILED
                if self.sources.get(list_id) != entity_id:
                    continue  # picked anew while this ran
                if problem is None:
                    self.problems.pop(list_id, None)
                else:
                    self.problems[list_id] = problem

    async def _take(self, list_id: str, entity_id: str) -> str | None:
        """Move one list's open items; answers what went wrong, if anything."""
        if self.household.get("shopping_lists", list_id) is None:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return UNAVAILABLE
        features = state.attributes.get("supported_features")
        if not _removable(features):
            return UNSUPPORTED
        try:
            response = await self.hass.services.async_call(
                "todo",
                "get_items",
                {"entity_id": entity_id, "status": ["needs_action"]},
                blocking=True,
                return_response=True,
            )
        except HomeAssistantError as err:
            _LOGGER.warning("Cannot read the to-do list %s: %s", entity_id, err)
            return FAILED
        result = (response or {}).get(entity_id)
        items = result.get("items") if isinstance(result, dict) else None
        if not isinstance(items, list):
            return FAILED

        handed = self._handed.setdefault(entity_id, set())
        seen: set[str] = set()
        problem: str | None = None
        for item in items[:MAX_ITEMS_PER_RUN]:
            uid = item.get("uid") if isinstance(item, dict) else None
            if not isinstance(uid, str) or not uid:
                continue  # nothing to remove it by
            seen.add(uid)
            if uid not in handed:
                if not self._add(list_id, item.get("summary")):
                    problem = REJECTED
                    continue  # it stays over there, the others still move
                handed.add(uid)
            if self.sources.get(list_id) != entity_id:
                return None  # picked anew meanwhile: leave the rest where it is
            if not await self._remove(entity_id, uid, features):
                return FAILED  # tried again at the next look
            handed.discard(uid)
        handed &= seen  # what somebody removed over there meanwhile
        return problem

    def _add(self, list_id: str, summary: Any) -> bool:
        """Put an item on the shopping list; False if Hubbub did not take it."""
        name = _clean(summary)
        if not name:
            return True  # nothing to buy: just remove it over there
        try:
            op = display_format.add_item_op(
                self.household, list_id, name, new_ulid(), new_ulid(), MAX_NAME
            )
        except RequestError as err:
            # still to buy: it is on the list, which is all that was asked for
            return str(err) == "already_there"
        [result] = self.household.apply([op], HA_ACTION)
        if result.status != "applied":
            _LOGGER.warning("Hubbub did not take %r from a to-do list: %s", name, result.error)
            return False
        return True

    async def _remove(self, entity_id: str, uid: str, features: int) -> bool:
        """Remove an item over there (tick it off where nothing can be removed)."""
        try:
            if features & TodoListEntityFeature.DELETE_TODO_ITEM:
                await self.hass.services.async_call(
                    "todo", "remove_item", {"entity_id": entity_id, "item": [uid]}, blocking=True
                )
            else:
                await self.hass.services.async_call(
                    "todo",
                    "update_item",
                    {"entity_id": entity_id, "item": uid, "status": "completed"},
                    blocking=True,
                )
        except HomeAssistantError as err:
            _LOGGER.warning("Cannot remove an item from the to-do list %s: %s", entity_id, err)
            return False
        return True
