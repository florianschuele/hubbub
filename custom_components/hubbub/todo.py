"""To-do entities, so Hubbub works with Assist, stock cards and automations.

* one per shopping list (``todo.hubbub_<list>``)
* one per member with the tasks on their plate (``todo.hubbub_tasks_<member>``):
  checking one off completes the task for that member, as on the wall
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HubbubConfigEntry
from .callers import CallerAware
from .domain import HA_ACTION, Change, Household, Principal, Role, new_ulid
from .domain.rules import responsible
from .entity import device_info

TASK_COLLECTIONS = {"tasks", "completions", "members"}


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

    members: dict[str, MemberTasksTodo] = {}

    @callback
    def reconcile_members(changes: list[Change]) -> None:
        live = {r["id"] for r in household.records("members")}
        new = [MemberTasksTodo(entry, household, m) for m in live - set(members)]
        for entity in new:
            members[entity.member_id] = entity
        if new:
            async_add_entities(new)
        registry = er.async_get(hass)
        for member_id in set(members) - live:
            entity = members.pop(member_id)
            if entity.entity_id and registry.async_get(entity.entity_id):
                registry.async_remove(entity.entity_id)
            elif entity.hass is not None:
                hass.async_create_task(entity.async_remove())
        if any(c.collection in TASK_COLLECTIONS for c in changes):
            for entity in members.values():
                entity.refresh()

    reconcile_members([])
    entry.async_on_unload(household.subscribe(reconcile_members))


class ShoppingListTodo(CallerAware, TodoListEntity):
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

    async def _apply(self, *ops: dict[str, Any], caller: bool = True) -> None:
        # The user who called; without one (an automation, Assist, the panel's
        # "move", which only reorders) Home Assistant itself: shopping lists
        # have nothing only adults may do. The record limits apply all the same.
        principal = await self.caller(self._household, HA_ACTION) if caller else HA_ACTION
        results = self._household.apply([{"id": new_ulid(), **op} for op in ops], principal)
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
        await self._apply(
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
        await self._apply(
            {"type": "put", "collection": "shopping_items", "record_id": item.uid, "fields": fields}
        )

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Delete items."""
        await self._apply(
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
        await self._apply(
            {
                "type": "put",
                "collection": "shopping_items",
                "record_id": uid,
                "fields": {"position": (before + after) / 2},
            },
            caller=False,
        )


class MemberTasksTodo(CallerAware, TodoListEntity):
    """The tasks on one member's plate (open and upcoming)."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "tasks"
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.SET_DUE_DATE_ON_ITEM
    )

    def __init__(self, entry: HubbubConfigEntry, household: Household, member_id: str) -> None:
        """Bind the entity to one member."""
        self.member_id = member_id
        self._household = household
        self._attr_unique_id = f"{entry.entry_id}_tasks_{member_id}"
        self._attr_device_info = device_info(entry)
        self._update_attrs()

    def _tasks(self) -> list[dict[str, Any]]:
        tasks = [
            t
            for t in self._household.records("tasks")
            if not t["done"] and responsible(t, self.member_id)
        ]
        tasks.sort(key=lambda t: (t["due"] or "", t["position"] or 0, t["title"]))
        return tasks

    def _update_attrs(self) -> None:
        member = self._household.get("members", self.member_id)
        self._attr_translation_placeholders = {"member": member["name"] if member else "?"}
        self._attr_todo_items = [
            TodoItem(
                uid=task["id"],
                summary=task["title"],
                status=TodoItemStatus.NEEDS_ACTION,
                due=date.fromisoformat(task["due"]) if task["due"] else None,
                description=task["notes"] or None,
            )
            for task in self._tasks()
        ]

    @callback
    def refresh(self) -> None:
        """Re-read from the household and publish."""
        self._update_attrs()
        if self.hass is not None:
            self.async_write_ha_state()

    async def _caller(self) -> Principal:
        # The user who ticked it off; without a user (Assist, a voice satellite,
        # an automation) the member whose list this is, never Home Assistant
        # itself: a child's chore still waits for a parent. Automations that
        # should approve use hubbub.complete_task.
        return await self.caller(self._household, Principal(Role.MEMBER, self.member_id))

    def _apply(self, op: dict[str, Any], principal: Principal) -> None:
        [result] = self._household.apply([{"id": new_ulid(), **op}], principal)
        if result.status == "rejected":
            raise ValueError(f"Hubbub rejected the change: {result.error}")

    async def async_create_todo_item(self, item: TodoItem) -> None:
        """A new task for this member."""
        fields: dict[str, Any] = {
            "title": item.summary or "",
            "assignees": [self.member_id],
            "assignment": "fixed",
        }
        if isinstance(item.due, datetime):
            fields["due"] = item.due.date().isoformat()
        elif isinstance(item.due, date):
            fields["due"] = item.due.isoformat()
        if item.description:
            fields["notes"] = item.description
        self._apply(
            {"type": "put", "collection": "tasks", "record_id": new_ulid(), "fields": fields},
            await self._caller(),
        )

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Checking a task off completes it for this member; renaming renames it."""
        assert item.uid is not None
        principal = await self._caller()  # once: both changes are one call
        task = self._household.get("tasks", item.uid)
        if task is None:
            raise ValueError("Hubbub does not know this task any more")
        fields: dict[str, Any] = {}
        if item.summary and item.summary != task["title"]:
            fields["title"] = item.summary
        if fields:
            self._apply(
                {"type": "put", "collection": "tasks", "record_id": task["id"], "fields": fields},
                principal,
            )
        if item.status == TodoItemStatus.COMPLETED:
            self._apply(
                {
                    "type": "put",
                    "collection": "completions",
                    "record_id": new_ulid(),
                    "fields": {
                        "task_id": task["id"],
                        "member_id": self.member_id,
                        "due": task["due"],
                    },
                },
                principal,
            )


def _summary(item: dict[str, Any]) -> str:
    """Item name with quantity, as shown in HA's to-do card."""
    quantity, unit = item.get("quantity"), item.get("unit")
    if quantity is None:
        return str(item["name"])
    amount = f"{quantity:g}{' ' + unit if unit else ''}"
    return f"{item['name']} ({amount})"
