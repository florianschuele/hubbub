"""One `todo` entity per shopping list, so lists work with Assist and stock cards."""

from __future__ import annotations

from typing import Any

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HubbubConfigEntry
from .const import DOMAIN, NAME
from .domain import SYSTEM, Change, Household, new_ulid


def device_info(entry: HubbubConfigEntry) -> DeviceInfo:
    """The one service device that groups all Hubbub entities."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=NAME,
        entry_type=DeviceEntryType.SERVICE,
        manufacturer="Hubbub",
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HubbubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create and remove list entities as lists come and go."""
    household = entry.runtime_data.household
    entities: dict[str, ShoppingListTodo] = {}

    @callback
    def reconcile(changes: list[Change]) -> None:
        live = {r["id"] for r in household.records("shopping_lists")}
        new = [ShoppingListTodo(entry, household, list_id) for list_id in live - set(entities)]
        for entity in new:
            entities[entity.list_id] = entity
        if new:
            async_add_entities(new)
        registry = er.async_get(hass)
        for list_id in set(entities) - live:
            entity = entities.pop(list_id)
            if entity.entity_id and registry.async_get(entity.entity_id):
                registry.async_remove(entity.entity_id)
            elif entity.hass is not None:
                hass.async_create_task(entity.async_remove())
        touched: set[str] = set()
        for change in changes:
            if change.collection == "shopping_lists":
                touched.add(change.record_id)
            elif change.collection == "shopping_items":
                item = household.get("shopping_items", change.record_id)
                if item is not None:
                    touched.add(item["list_id"])
                else:
                    touched.update(entities)  # a deleted item; cheap enough to refresh all
        for list_id in touched & set(entities):
            entities[list_id].refresh()

    reconcile([])
    entry.async_on_unload(household.subscribe(reconcile))


class ShoppingListTodo(TodoListEntity):
    """A shopping list as a to-do list."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
        | TodoListEntityFeature.MOVE_TODO_ITEM
        | TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
    )

    def __init__(self, entry: HubbubConfigEntry, household: Household, list_id: str) -> None:
        """Bind the entity to one list."""
        self.list_id = list_id
        self._household = household
        self._attr_unique_id = f"{entry.entry_id}_shopping_{list_id}"
        self._attr_device_info = device_info(entry)
        self._update_attrs()

    def _items(self) -> list[dict[str, Any]]:
        items = [
            i for i in self._household.records("shopping_items") if i["list_id"] == self.list_id
        ]
        items.sort(
            key=lambda i: (i["position"] if i["position"] is not None else 0, i["created_at"])
        )
        return items

    def _update_attrs(self) -> None:
        record = self._household.get("shopping_lists", self.list_id)
        if record is not None:
            self._attr_name = record["name"]
        self._attr_todo_items = [
            TodoItem(
                uid=item["id"],
                summary=_summary(item),
                status=TodoItemStatus.COMPLETED if item["checked"] else TodoItemStatus.NEEDS_ACTION,
                description=item["note"] or None,
            )
            for item in self._items()
        ]

    @callback
    def refresh(self) -> None:
        """Re-read from the household and publish."""
        self._update_attrs()
        if self.hass is not None:
            self.async_write_ha_state()

    def _apply(self, *ops: dict[str, Any]) -> None:
        results = self._household.apply([{"id": new_ulid(), **op} for op in ops], SYSTEM)
        for result in results:
            if result.status == "rejected":
                raise ValueError(f"Hubbub rejected the change: {result.error}")

    async def async_create_todo_item(self, item: TodoItem) -> None:
        """Add an item at the end of the list."""
        items = self._items()
        position = (items[-1]["position"] or 0) + 1 if items else 1
        fields: dict[str, Any] = {
            "list_id": self.list_id,
            "name": item.summary or "",
            "checked": item.status == TodoItemStatus.COMPLETED,
            "position": position,
        }
        if item.description:
            fields["note"] = item.description
        self._apply(
            {
                "type": "put",
                "collection": "shopping_items",
                "record_id": new_ulid(),
                "fields": fields,
            }
        )

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Rename, check or uncheck an item."""
        assert item.uid is not None
        current = self._household.get("shopping_items", item.uid)
        fields: dict[str, Any] = {}
        if item.summary is not None and (current is None or item.summary != _summary(current)):
            fields["name"] = item.summary
        if item.status is not None:
            fields["checked"] = item.status == TodoItemStatus.COMPLETED
        fields["note"] = item.description
        self._apply(
            {"type": "put", "collection": "shopping_items", "record_id": item.uid, "fields": fields}
        )

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Delete items."""
        self._apply(
            *({"type": "delete", "collection": "shopping_items", "record_id": uid} for uid in uids)
        )

    async def async_move_todo_item(self, uid: str, previous_uid: str | None = None) -> None:
        """Place an item right after another one (or first)."""
        items = [i for i in self._items() if i["id"] != uid]
        positions = [i["position"] if i["position"] is not None else 0 for i in items]
        if previous_uid is None:
            index = 0
        else:
            index = next((n + 1 for n, i in enumerate(items) if i["id"] == previous_uid), 0)
        before = positions[index - 1] if index > 0 else (positions[0] - 2 if positions else 0)
        after = positions[index] if index < len(positions) else before + 2
        self._apply(
            {
                "type": "put",
                "collection": "shopping_items",
                "record_id": uid,
                "fields": {"position": (before + after) / 2},
            }
        )


def _summary(item: dict[str, Any]) -> str:
    """Item name with quantity, as shown in HA's to-do card."""
    quantity, unit = item.get("quantity"), item.get("unit")
    if quantity is None:
        return str(item["name"])
    amount = f"{quantity:g}{' ' + unit if unit else ''}"
    return f"{item['name']} ({amount})"
