"""Shopping lists as todo entities."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.hubbub.domain import SYSTEM, new_ulid


def put(collection: str, record_id: str, **fields) -> dict:
    return {
        "id": new_ulid(),
        "type": "put",
        "collection": collection,
        "record_id": record_id,
        "fields": fields,
    }


async def make_list(hass: HomeAssistant, entry, name: str = "Groceries") -> tuple[str, str]:
    household = entry.runtime_data.household
    list_id = new_ulid()
    household.apply([put("shopping_lists", list_id, name=name)], SYSTEM)
    await hass.async_block_till_done()
    entity_id = er.async_get(hass).async_get_entity_id(
        "todo", "hubbub", f"{entry.entry_id}_shopping_{list_id}"
    )
    assert entity_id is not None
    return list_id, entity_id


async def get_items(hass: HomeAssistant, entity_id: str) -> list[dict]:
    result = await hass.services.async_call(
        "todo", "get_items", {"entity_id": entity_id}, blocking=True, return_response=True
    )
    return result[entity_id]["items"]


async def test_list_becomes_entity(hass: HomeAssistant, setup_hubbub) -> None:
    _, entity_id = await make_list(hass, setup_hubbub)
    assert entity_id == "todo.hubbub_groceries"
    assert hass.states.get(entity_id).state == "0"


async def test_items_round_trip_through_todo_services(hass: HomeAssistant, setup_hubbub) -> None:
    _, entity_id = await make_list(hass, setup_hubbub)
    household = setup_hubbub.runtime_data.household

    for name in ("Milk", "Bread", "Eggs"):
        await hass.services.async_call(
            "todo", "add_item", {"entity_id": entity_id, "item": name}, blocking=True
        )
    assert hass.states.get(entity_id).state == "3"
    assert [i["name"] for i in household.records("shopping_items")] == ["Milk", "Bread", "Eggs"]

    await hass.services.async_call(
        "todo",
        "update_item",
        {"entity_id": entity_id, "item": "Bread", "status": "completed"},
        blocking=True,
    )
    bread = next(i for i in household.records("shopping_items") if i["name"] == "Bread")
    assert bread["checked"] is True
    assert hass.states.get(entity_id).state == "2"

    await hass.services.async_call(
        "todo", "remove_item", {"entity_id": entity_id, "item": "Milk"}, blocking=True
    )
    assert [i["summary"] for i in await get_items(hass, entity_id)] == ["Bread", "Eggs"]


async def test_household_changes_update_entity(hass: HomeAssistant, setup_hubbub) -> None:
    list_id, entity_id = await make_list(hass, setup_hubbub)
    household = setup_hubbub.runtime_data.household
    household.apply(
        [put("shopping_items", new_ulid(), list_id=list_id, name="Flour", quantity=2, unit="kg")],
        SYSTEM,
    )
    await hass.async_block_till_done()
    assert [i["summary"] for i in await get_items(hass, entity_id)] == ["Flour (2 kg)"]


async def test_move_item(hass: HomeAssistant, setup_hubbub, hass_ws_client) -> None:
    list_id, entity_id = await make_list(hass, setup_hubbub)
    household = setup_hubbub.runtime_data.household
    ids = [new_ulid() for _ in range(3)]
    household.apply(
        [
            put("shopping_items", i, list_id=list_id, name=n, position=p)
            for i, n, p in zip(ids, "ABC", (1, 2, 3), strict=True)
        ],
        SYSTEM,
    )
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": "todo/item/move", "entity_id": entity_id, "uid": ids[2]}
    )
    assert (await client.receive_json())["success"]
    await client.send_json_auto_id(
        {"type": "todo/item/move", "entity_id": entity_id, "uid": ids[0], "previous_uid": ids[1]}
    )
    assert (await client.receive_json())["success"]
    assert [i["summary"] for i in await get_items(hass, entity_id)] == ["C", "B", "A"]


async def test_deleting_list_removes_entity(hass: HomeAssistant, setup_hubbub) -> None:
    list_id, entity_id = await make_list(hass, setup_hubbub)
    setup_hubbub.runtime_data.household.apply(
        [
            {
                "id": new_ulid(),
                "type": "delete",
                "collection": "shopping_lists",
                "record_id": list_id,
            }
        ],
        SYSTEM,
    )
    await hass.async_block_till_done()
    assert hass.states.get(entity_id) is None
    assert er.async_get(hass).async_get(entity_id) is None
