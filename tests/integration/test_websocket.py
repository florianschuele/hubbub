"""WebSocket API: sync protocol, live nudges, permissions."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from custom_components.hubbub.domain import new_ulid


def put(collection: str, record_id: str, **fields) -> dict:
    return {
        "id": new_ulid(),
        "type": "put",
        "collection": collection,
        "record_id": record_id,
        "fields": fields,
    }


async def test_info(hass: HomeAssistant, setup_hubbub, hass_ws_client) -> None:
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "hubbub/info"})
    msg = await client.receive_json()
    assert msg["success"]
    assert msg["result"]["household_name"] == "The Millers"
    assert msg["result"]["is_admin"] is True
    assert msg["result"]["member_id"] is None


async def test_sync_round_trip(hass: HomeAssistant, setup_hubbub, hass_ws_client) -> None:
    client = await hass_ws_client(hass)
    list_id = new_ulid()
    await client.send_json_auto_id(
        {
            "type": "hubbub/sync",
            "cursor": None,
            "ops": [put("shopping_lists", list_id, name="Food")],
        }
    )
    msg = await client.receive_json()
    assert msg["success"], msg
    result = msg["result"]
    assert result["results"][0]["status"] == "applied"
    assert result["full"] is True
    collections = sorted(c["collection"] for c in result["changes"])
    assert collections == ["members", "shopping_lists"]
    cursor = result["cursor"]

    await client.send_json_auto_id({"type": "hubbub/sync", "cursor": cursor, "ops": []})
    msg = await client.receive_json()
    assert msg["result"]["changes"] == []


async def test_invalid_sync_requests(hass: HomeAssistant, setup_hubbub, hass_ws_client) -> None:
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "hubbub/sync", "cursor": -1})
    msg = await client.receive_json()
    assert not msg["success"]
    await client.send_json_auto_id({"type": "hubbub/sync", "cursor": 0, "ops": [{}] * 501})
    msg = await client.receive_json()
    assert not msg["success"]


async def test_two_clients_see_changes_live(
    hass: HomeAssistant, setup_hubbub, hass_ws_client
) -> None:
    """Roadmap 0.1 'done when': two panels see list changes live."""
    alice = await hass_ws_client(hass)
    bob = await hass_ws_client(hass)

    await bob.send_json_auto_id({"type": "hubbub/subscribe"})
    msg = await bob.receive_json()
    assert msg["success"]
    initial = await bob.receive_json()
    assert initial["type"] == "event"
    start = initial["event"]["cursor"]

    list_id = new_ulid()
    await alice.send_json_auto_id(
        {
            "type": "hubbub/sync",
            "cursor": None,
            "ops": [put("shopping_lists", list_id, name="Food")],
        }
    )
    assert (await alice.receive_json())["success"]

    nudge = await bob.receive_json()
    assert nudge["type"] == "event"
    assert nudge["event"]["cursor"] == start + 1

    await bob.send_json_auto_id({"type": "hubbub/sync", "cursor": start})
    msg = await bob.receive_json()
    assert [c["record"]["name"] for c in msg["result"]["changes"]] == ["Food"]


async def test_nudges_survive_a_reload(hass: HomeAssistant, setup_hubbub, hass_ws_client) -> None:
    """A wall tablet open for weeks keeps getting updates across reloads."""
    tablet = await hass_ws_client(hass)
    await tablet.send_json_auto_id({"type": "hubbub/subscribe"})
    assert (await tablet.receive_json())["success"]
    start = (await tablet.receive_json())["event"]["cursor"]

    assert await hass.config_entries.async_reload(setup_hubbub.entry_id)
    await hass.async_block_till_done()
    assert (await tablet.receive_json())["event"]["cursor"] == start  # catch-up after reload

    admin = await hass_ws_client(hass)
    await admin.send_json_auto_id(
        {
            "type": "hubbub/sync",
            "cursor": None,
            "ops": [put("shopping_lists", new_ulid(), name="X")],
        }
    )
    assert (await admin.receive_json())["success"]
    assert (await tablet.receive_json())["event"]["cursor"] == start + 1


async def test_non_admin_cannot_edit_members(
    hass: HomeAssistant, setup_hubbub, hass_ws_client, hass_read_only_access_token
) -> None:
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json_auto_id(
        {
            "type": "hubbub/sync",
            "cursor": 0,
            "ops": [put("members", new_ulid(), name="Mallory", kind="adult")],
        }
    )
    msg = await client.receive_json()
    assert msg["result"]["results"][0] == {
        "id": msg["result"]["results"][0]["id"],
        "status": "rejected",
        "error": "forbidden",
    }

    await client.send_json_auto_id({"type": "hubbub/users"})
    msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "unauthorized"


async def test_linked_member_is_author(
    hass: HomeAssistant, setup_hubbub, hass_ws_client, hass_admin_user
) -> None:
    household = setup_hubbub.runtime_data.household
    [member] = household.records("members")
    client = await hass_ws_client(hass)
    list_id, item_id = new_ulid(), new_ulid()
    await client.send_json_auto_id(
        {
            "type": "hubbub/sync",
            "cursor": 0,
            "ops": [
                put("members", member["id"], ha_user_id=hass_admin_user.id),
                put("shopping_lists", list_id, name="Food"),
            ],
        }
    )
    assert (await client.receive_json())["success"]
    await client.send_json_auto_id(
        {
            "type": "hubbub/sync",
            "cursor": 0,
            "ops": [put("shopping_items", item_id, list_id=list_id, name="Milk")],
        }
    )
    assert (await client.receive_json())["success"]
    assert household.get("shopping_items", item_id)["added_by"] == member["id"]

    await client.send_json_auto_id({"type": "hubbub/info"})
    msg = await client.receive_json()
    assert msg["result"]["member_id"] == member["id"]

    await client.send_json_auto_id({"type": "hubbub/users"})
    msg = await client.receive_json()
    assert hass_admin_user.id in [u["id"] for u in msg["result"]]
