"""A shopping list takes its items from another to-do list (a voice assistant's)."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.todo import (
    DATA_COMPONENT,
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.hubbub.domain import SYSTEM, new_ulid

from .helpers import Admin, delete, put

GET = "hubbub/shopping/sources/get"
SELECT = "hubbub/shopping/sources/select"


class VoiceList(TodoListEntity):
    """A stand-in for a voice assistant's list, as its integration shows it."""

    _attr_should_poll = False
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
    )

    def __init__(self, name: str = "Alexa shopping list") -> None:
        self._attr_name = name
        self._attr_unique_id = name
        self._attr_todo_items = []
        self.broken: Exception | None = None  # what removing raises
        self.removed: list[str] = []

    def say(self, *names: str) -> None:
        """Somebody tells the assistant to put things on the list."""
        for name in names:
            self._attr_todo_items.append(
                TodoItem(uid=new_ulid(), summary=name, status=TodoItemStatus.NEEDS_ACTION)
            )
        self.async_write_ha_state()

    @property
    def open(self) -> list[str]:
        return [i.summary for i in self._attr_todo_items if i.status == TodoItemStatus.NEEDS_ACTION]

    async def async_create_todo_item(self, item: TodoItem) -> None:
        self.say(item.summary)

    async def async_update_todo_item(self, item: TodoItem) -> None:
        if self.broken:
            raise self.broken
        for mine in self._attr_todo_items:
            if mine.uid == item.uid:
                mine.status = item.status
        self.async_write_ha_state()

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        if self.broken:
            raise self.broken
        self.removed.extend(uids)
        self._attr_todo_items = [i for i in self._attr_todo_items if i.uid not in uids]
        self.async_write_ha_state()


class TickOnlyList(VoiceList):
    """A list whose items can be ticked off but not removed."""

    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM | TodoListEntityFeature.UPDATE_TODO_ITEM
    )


class ReadOnlyList(VoiceList):
    """A list Home Assistant can only read."""

    _attr_supported_features = TodoListEntityFeature(0)


async def add_entity(hass: HomeAssistant, entity: VoiceList) -> VoiceList:
    assert await async_setup_component(hass, "todo", {})
    await hass.data[DATA_COMPONENT].async_add_entities([entity])
    await hass.async_block_till_done()
    return entity


@pytest.fixture
async def alexa(hass: HomeAssistant) -> VoiceList:
    return await add_entity(hass, VoiceList())


def make_list(entry, name: str = "Supermarket") -> str:
    list_id = new_ulid()
    entry.runtime_data.household.apply([put("shopping_lists", list_id, name=name)], SYSTEM)
    return list_id


def items(entry, list_id: str) -> list[dict]:
    found = [
        i for i in entry.runtime_data.household.records("shopping_items") if i["list_id"] == list_id
    ]
    return sorted(found, key=lambda i: i["position"] or 0)


def names(entry, list_id: str, *, checked: bool = False) -> list[str]:
    return [i["name"] for i in items(entry, list_id) if bool(i["checked"]) is checked]


def problems(entry) -> dict[str, str]:
    """What the panel is told; read directly where the clock jumped (the socket times out)."""
    return entry.runtime_data.inbox.snapshot()["problems"]


async def settle(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float = 3) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_what_is_said_moves_to_the_shopping_list(
    hass: HomeAssistant,
    setup_hubbub,
    admin: Admin,
    alexa: VoiceList,
    freezer: FrozenDateTimeFactory,
) -> None:
    entry = setup_hubbub
    list_id = make_list(entry)
    alexa.say("butter")  # already there when the list is picked

    answer = await admin.call(SELECT, list_id=list_id, entity_id=alexa.entity_id)
    assert answer["sources"] == {list_id: alexa.entity_id}
    assert entry.options["shopping_sources"] == {list_id: alexa.entity_id}
    await settle(hass, freezer)
    assert names(entry, list_id) == ["Butter"]
    assert alexa.open == []

    # voice assistants write small and with stray blanks; a name with capitals is kept
    alexa.say("milch", "  frische   eier ", "iPhone Hülle")
    await settle(hass, freezer)
    assert names(entry, list_id) == ["Butter", "Milch", "Frische eier", "iPhone Hülle"]
    assert alexa.open == []
    assert hass.states.get(alexa.entity_id).state == "0"
    # nobody is named as the one who added them
    assert {i["added_by"] for i in items(entry, list_id)} == {None}
    assert (await admin.call(GET))["problems"] == {}


async def test_nothing_twice_and_bought_comes_back(
    hass: HomeAssistant,
    setup_hubbub,
    admin: Admin,
    alexa: VoiceList,
    freezer: FrozenDateTimeFactory,
) -> None:
    entry = setup_hubbub
    household = entry.runtime_data.household
    list_id = make_list(entry)
    milk, bread = new_ulid(), new_ulid()
    household.apply(
        [
            put("shopping_items", milk, list_id=list_id, name="Milk", position=1, checked=False),
            put("shopping_items", bread, list_id=list_id, name="Bread", position=2, checked=True),
        ],
        SYSTEM,
    )
    await admin.call(SELECT, list_id=list_id, entity_id=alexa.entity_id)

    alexa.say("milk", "bread", "milk")
    await settle(hass, freezer)
    assert names(entry, list_id) == ["Milk", "Bread"]
    assert len(items(entry, list_id)) == 2  # the bought bread came back, no second one
    assert household.get("shopping_items", bread)["checked"] is False
    assert alexa.open == []


async def test_an_item_that_cannot_be_removed_is_not_added_again(
    hass: HomeAssistant,
    setup_hubbub,
    admin: Admin,
    alexa: VoiceList,
    freezer: FrozenDateTimeFactory,
) -> None:
    entry = setup_hubbub
    household = entry.runtime_data.household
    list_id = make_list(entry)
    await admin.call(SELECT, list_id=list_id, entity_id=alexa.entity_id)

    alexa.broken = HomeAssistantError("Amazon says no")
    alexa.say("milk")
    await settle(hass, freezer)
    assert names(entry, list_id) == ["Milk"]
    assert alexa.open == ["milk"]
    assert (await admin.call(GET))["problems"] == {list_id: "failed"}

    # bought meanwhile: the item still waiting over there must not bring it back
    [milk] = items(entry, list_id)
    household.apply([put("shopping_items", milk["id"], checked=True)], SYSTEM)
    await settle(hass, freezer, 301)
    assert names(entry, list_id) == []
    assert names(entry, list_id, checked=True) == ["Milk"]

    # an integration's own fault is no worse than a refusal
    alexa.broken = KeyError("stale")
    await settle(hass, freezer, 301)
    assert names(entry, list_id) == []
    assert problems(entry) == {list_id: "failed"}

    alexa.broken = None
    await settle(hass, freezer, 301)
    assert alexa.open == []
    assert names(entry, list_id, checked=True) == ["Milk"]
    assert problems(entry) == {}

    # said again later, it is a new wish
    alexa.say("milk")
    await settle(hass, freezer)
    assert names(entry, list_id) == ["Milk"]


async def test_the_regular_look_finds_what_no_state_change_told(
    hass: HomeAssistant,
    setup_hubbub,
    admin: Admin,
    alexa: VoiceList,
    freezer: FrozenDateTimeFactory,
) -> None:
    entry = setup_hubbub
    list_id = make_list(entry)
    await admin.call(SELECT, list_id=list_id, entity_id=alexa.entity_id)
    await settle(hass, freezer)

    # as many open items as before: the entity's state does not change
    alexa._attr_todo_items.append(TodoItem(uid="quiet", summary="salt", status="needs_action"))
    await settle(hass, freezer)
    assert names(entry, list_id) == []
    await settle(hass, freezer, 301)
    assert names(entry, list_id) == ["Salt"]
    assert alexa.removed == ["quiet"]


async def test_ticked_off_where_nothing_can_be_removed(
    hass: HomeAssistant, setup_hubbub, admin: Admin, freezer: FrozenDateTimeFactory
) -> None:
    entry = setup_hubbub
    list_id = make_list(entry)
    other = await add_entity(hass, TickOnlyList("Bring"))
    other.say("soap")
    await admin.call(SELECT, list_id=list_id, entity_id=other.entity_id)
    await settle(hass, freezer)
    assert names(entry, list_id) == ["Soap"]
    assert other.open == []
    assert [i.status for i in other._attr_todo_items] == [TodoItemStatus.COMPLETED]
    # what is ticked off over there is left alone
    await settle(hass, freezer, 301)
    assert len(items(entry, list_id)) == 1


async def test_what_can_be_picked(
    hass: HomeAssistant,
    setup_hubbub,
    admin: Admin,
    alexa: VoiceList,
    freezer: FrozenDateTimeFactory,
) -> None:
    entry = setup_hubbub
    list_id, drugstore = make_list(entry), make_list(entry, "Drugstore")
    await hass.async_block_till_done()
    readonly = await add_entity(hass, ReadOnlyList("Read only"))
    own = er.async_get(hass).async_get_entity_id(
        "todo", "hubbub", f"{entry.entry_id}_shopping_{drugstore}"
    )
    assert own is not None

    answer = await admin.call(GET)
    assert answer["sources"] == {}
    # not Hubbub's own lists (shopping lists, members' tasks), not one that only reads
    assert answer["candidates"] == [{"entity_id": alexa.entity_id, "name": "Alexa shopping list"}]

    assert "unknown_list" in await admin.error(SELECT, list_id="nope", entity_id=alexa.entity_id)
    assert "unknown_entity" in await admin.error(SELECT, list_id=list_id, entity_id="todo.nope")
    assert "unsupported_entity" in await admin.error(
        SELECT, list_id=list_id, entity_id="light.kitchen"
    )
    assert "unsupported_entity" in await admin.error(
        SELECT, list_id=list_id, entity_id=readonly.entity_id
    )
    assert "own_list" in await admin.error(SELECT, list_id=list_id, entity_id=own)
    assert entry.options.get("shopping_sources") in (None, {})

    # one to-do list feeds one shopping list: picked for another, it moves
    await admin.call(SELECT, list_id=list_id, entity_id=alexa.entity_id)
    answer = await admin.call(SELECT, list_id=drugstore, entity_id=alexa.entity_id)
    assert answer["sources"] == {drugstore: alexa.entity_id}
    alexa.say("shampoo")
    await settle(hass, freezer)
    assert names(entry, drugstore) == ["Shampoo"]
    assert names(entry, list_id) == []

    # none again: what is said stays with the assistant
    answer = await admin.call(SELECT, list_id=drugstore, entity_id=None)
    assert answer["sources"] == {}
    alexa.say("soap")
    await settle(hass, freezer, 301)
    assert alexa.open == ["soap"]
    assert names(entry, drugstore) == ["Shampoo"]


async def test_two_lists_two_sources(
    hass: HomeAssistant,
    setup_hubbub,
    admin: Admin,
    alexa: VoiceList,
    freezer: FrozenDateTimeFactory,
) -> None:
    entry = setup_hubbub
    market, drugstore = make_list(entry), make_list(entry, "Drugstore")
    custom = await add_entity(hass, VoiceList("Alexa drugstore"))
    await admin.call(SELECT, list_id=market, entity_id=alexa.entity_id)
    await admin.call(SELECT, list_id=drugstore, entity_id=custom.entity_id)
    alexa.say("apples")
    custom.say("toothpaste")
    await settle(hass, freezer)
    assert names(entry, market) == ["Apples"]
    assert names(entry, drugstore) == ["Toothpaste"]


async def test_a_list_that_is_gone(
    hass: HomeAssistant,
    setup_hubbub,
    admin: Admin,
    alexa: VoiceList,
    freezer: FrozenDateTimeFactory,
) -> None:
    entry = setup_hubbub
    household = entry.runtime_data.household
    list_id = make_list(entry)
    await admin.call(SELECT, list_id=list_id, entity_id=alexa.entity_id)
    await settle(hass, freezer)

    # the assistant's list is away (logged out): nothing is lost, and the admin sees why
    alexa._attr_available = False
    alexa.async_write_ha_state()
    await settle(hass, freezer)
    answer = await admin.call(GET)
    assert answer["problems"] == {list_id: "unavailable"}
    assert {"entity_id": alexa.entity_id, "name": "Alexa shopping list"} in answer["candidates"]
    alexa._attr_available = True
    alexa.say("rice")
    await settle(hass, freezer)
    assert names(entry, list_id) == ["Rice"]
    assert (await admin.call(GET))["problems"] == {}

    # the shopping list is deleted: its pick goes with it
    household.apply([delete("shopping_lists", list_id)], SYSTEM)
    await hass.async_block_till_done()
    assert entry.options["shopping_sources"] == {}
    alexa.say("flour")
    await settle(hass, freezer, 301)
    assert alexa.open == ["flour"]


async def test_picks_survive_a_reload(
    hass: HomeAssistant,
    setup_hubbub,
    admin: Admin,
    alexa: VoiceList,
    freezer: FrozenDateTimeFactory,
) -> None:
    entry = setup_hubbub
    list_id = make_list(entry)
    await admin.call(SELECT, list_id=list_id, entity_id=alexa.entity_id)
    await settle(hass, freezer)

    assert await hass.config_entries.async_unload(entry.entry_id)
    alexa.say("tea")  # while Hubbub is not running
    await settle(hass, freezer, 301)
    assert alexa.open == ["tea"]

    assert await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass, freezer)
    assert names(entry, list_id) == ["Tea"]
    assert alexa.open == []


async def test_only_admins_pick(
    hass: HomeAssistant, setup_hubbub, alexa: VoiceList, hass_ws_client, hass_read_only_access_token
) -> None:
    list_id = make_list(setup_hubbub)
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    for message in (
        {"type": GET},
        {"type": SELECT, "list_id": list_id, "entity_id": alexa.entity_id},
    ):
        await ws.send_json_auto_id(message)
        answer = await ws.receive_json()
        assert not answer["success"]
        assert answer["error"]["code"] == "unauthorized"
    assert setup_hubbub.options.get("shopping_sources") is None
