"""Tasks, points and rewards in Home Assistant: wall sessions, actions, sensors, events."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.hubbub.const import DOMAIN
from custom_components.hubbub.domain import new_ulid
from custom_components.hubbub.domain.pin import MAX_FAILURES

from ..device_signer import TestDevice
from .test_gateway import HOST, Admin, P, pair, put, signed


@pytest.fixture
async def ws(hass: HomeAssistant, setup_hubbub, hass_ws_client) -> Admin:
    return Admin(await hass_ws_client(hass))


async def add_member(ws: Admin, name: str, kind: str) -> str:
    member_id = new_ulid()
    result = await ws.call(
        "hubbub/sync", cursor=None, ops=[put("members", member_id, name=name, kind=kind)]
    )
    assert result["results"][0]["status"] == "applied"
    return member_id


async def apply(ws: Admin, *ops: dict[str, Any]) -> list[dict[str, Any]]:
    return (await ws.call("hubbub/sync", cursor=None, ops=list(ops)))["results"]


def anna(entry) -> str:
    [member] = [m for m in entry.runtime_data.household.records("members") if m["name"] == "Anna"]
    return member["id"]


async def test_wall_flow_child_redeems_reward(hass: HomeAssistant, setup_hubbub, ws) -> None:
    """Roadmap 0.3: a child does a chore and redeems a reward on the tablet."""
    household = setup_hubbub.runtime_data.household
    mia = await add_member(ws, "Mia", "child")
    task_id, reward_id = new_ulid(), new_ulid()
    await apply(
        ws,
        put("tasks", task_id, title="Feed the cat", assignees=[mia], points=15),
        put("rewards", reward_id, title="Movie night", cost=10),
    )
    completed = async_capture_events(hass, "hubbub_task_completed")
    requested = async_capture_events(hass, "hubbub_reward_requested")
    approved = async_capture_events(hass, "hubbub_reward_approved")
    points_changed = async_capture_events(hass, "hubbub_points_changed")

    # Mia has no PIN: tapping her avatar is enough
    session = await ws.call("hubbub/wall/unlock", member_id=mia)
    assert session["is_adult"] is False
    token = session["token"]
    result = await ws.call(
        "hubbub/wall/act",
        token=token,
        ops=[put("completions", new_ulid(), task_id=task_id, member_id=mia)],
    )
    assert result["results"][0]["status"] == "applied"
    redemption = new_ulid()
    result = await ws.call(
        "hubbub/wall/act",
        token=token,
        ops=[put("redemptions", redemption, reward_id=reward_id, member_id=mia)],
    )
    assert result["results"][0]["status"] == "applied"
    # she cannot approve it herself, nor write tasks
    result = await ws.call(
        "hubbub/wall/act",
        token=token,
        ops=[
            put("redemptions", redemption, status="approved"),
            put("tasks", new_ulid(), title="Free points", points=100),
        ],
    )
    assert [r["error"] for r in result["results"]] == ["forbidden", "forbidden"]
    await ws.call("hubbub/wall/lock", token=token)
    assert await ws.error("hubbub/wall/act", token=token, ops=[]) == "session_expired"

    # Anna (an adult) approves on the wall with her PIN
    await ws.call("hubbub/member/set_pin", member_id=anna(setup_hubbub), pin="2468")
    assert await ws.error("hubbub/wall/unlock", member_id=anna(setup_hubbub)) == "pin_required"
    parent = await ws.call("hubbub/wall/unlock", member_id=anna(setup_hubbub), pin="2468")
    assert parent["is_adult"] is True
    result = await ws.call(
        "hubbub/wall/act",
        token=parent["token"],
        ops=[put("redemptions", redemption, status="approved")],
    )
    assert result["results"][0]["status"] == "applied"
    await hass.async_block_till_done()

    assert household.balance(mia) == 5
    assert [e.data["member_name"] for e in completed] == ["Mia"]
    assert [e.data["reward"] for e in requested] == ["Movie night"]
    assert [e.data["reward"] for e in approved] == ["Movie night"]
    assert [(e.data["delta"], e.data["balance"]) for e in points_changed] == [(15, 15), (-10, 5)]
    assert hass.states.get("sensor.hubbub_mia_points").state == "5"


async def test_an_adult_plans_on_the_wall_after_the_pin(
    hass: HomeAssistant, setup_hubbub, ws
) -> None:
    """Adding and changing events, tasks and meals on the wall takes an adult's PIN."""
    household = setup_hubbub.runtime_data.household
    mia = await add_member(ws, "Mia", "child")
    tom = await add_member(ws, "Tom", "adult")  # no PIN
    chore, meal_id = new_ulid(), new_ulid()
    await apply(
        ws,
        put("tasks", chore, title="Feed the cat", assignees=[mia], points=15),
        put("meals", meal_id, date="2026-12-19", title="Pizza", url="https://example.com/pizza"),
    )
    event_id = new_ulid()

    def event() -> dict[str, Any]:  # each attempt is a new operation
        return put(
            "events",
            event_id,
            summary="Piano",
            start="2026-12-19T16:00:00",
            end="2026-12-19T17:00:00",
            tz="Europe/Berlin",
            participants=[mia],
        )

    # a child, or an adult without a PIN (a child could tap them), plans nothing
    for member in (mia, tom):
        token = (await ws.call("hubbub/wall/unlock", member_id=member))["token"]
        result = await ws.call(
            "hubbub/wall/act",
            token=token,
            ops=[event(), put("meals", meal_id, title="Ice cream")],
        )
        assert [r["error"] for r in result["results"]] == ["forbidden", "forbidden"]

    await ws.call("hubbub/member/set_pin", member_id=anna(setup_hubbub), pin="2468")
    token = (await ws.call("hubbub/wall/unlock", member_id=anna(setup_hubbub), pin="2468"))["token"]
    result = await ws.call(
        "hubbub/wall/act",
        token=token,
        ops=[
            event(),
            put("tasks", chore, title="Feed the cat and the fish"),
            put("meals", meal_id, title="Pizza Margherita", slot="lunch", cook=tom),
        ],
    )
    assert [r["status"] for r in result["results"]] == ["applied", "applied", "applied"]
    assert household.get("events", event_id)["created_by"] == anna(setup_hubbub)
    task = household.get("tasks", chore)
    assert (task["title"], task["points"]) == ("Feed the cat and the fish", 15)
    meal = household.get("meals", meal_id)
    assert (meal["title"], meal["slot"], meal["cook"], meal["url"]) == (
        "Pizza Margherita",
        "lunch",
        tom,
        "https://example.com/pizza",  # a change keeps what the wall does not show
    )


async def test_pin_guessing_locks_member(hass: HomeAssistant, setup_hubbub, ws) -> None:
    member = anna(setup_hubbub)
    locked = async_capture_events(hass, "hubbub_pin_locked")
    await ws.call("hubbub/member/set_pin", member_id=member, pin="1357")
    for _ in range(MAX_FAILURES):
        assert await ws.error("hubbub/wall/unlock", member_id=member, pin="0000") == "wrong_pin"
    error = await ws.error("hubbub/wall/unlock", member_id=member, pin="1357")
    assert error.startswith("retry_after:")
    # a parent can be told (review decision 5)
    await hass.async_block_till_done()
    assert [e.data["member_id"] for e in locked] == [member]
    assert locked[0].data["seconds"] > 0
    # the PIN hash never reaches clients
    result = await ws.call("hubbub/sync", cursor=None)
    [record] = [c["record"] for c in result["changes"] if c["collection"] == "members"]
    assert "pin_hash" not in record
    assert record["has_pin"] is True
    # an admin resetting the PIN also lifts the lock
    await ws.call("hubbub/member/set_pin", member_id=member, pin="9753")
    assert (await ws.call("hubbub/wall/unlock", member_id=member, pin="9753"))["is_adult"]
    assert await ws.error("hubbub/member/set_pin", member_id=member, pin="12") == "invalid_pin"
    await ws.call("hubbub/member/set_pin", member_id=member, pin=None)
    assert (await ws.call("hubbub/wall/unlock", member_id=member))["is_adult"] is False


async def test_wall_session_is_bound_to_the_user(
    hass: HomeAssistant, setup_hubbub, ws, hass_ws_client, hass_read_only_access_token
) -> None:
    token = (await ws.call("hubbub/wall/unlock", member_id=anna(setup_hubbub)))["token"]
    other = Admin(await hass_ws_client(hass, hass_read_only_access_token))
    assert await other.error("hubbub/wall/act", token=token, ops=[]) == "session_expired"


async def test_wall_session_expires(hass: HomeAssistant, setup_hubbub, ws) -> None:
    wall = setup_hubbub.runtime_data.wall
    now = [1000.0]
    wall._clock = lambda: now[0]
    token = (await ws.call("hubbub/wall/unlock", member_id=anna(setup_hubbub)))["token"]
    now[0] += 100
    await ws.call("hubbub/wall/act", token=token, ops=[])  # activity extends the session
    now[0] += 100
    await ws.call("hubbub/wall/act", token=token, ops=[])
    now[0] += 121
    assert await ws.error("hubbub/wall/act", token=token, ops=[]) == "session_expired"


async def test_admin_only_commands(
    hass: HomeAssistant, setup_hubbub, hass_ws_client, hass_read_only_access_token
) -> None:
    user = Admin(await hass_ws_client(hass, hass_read_only_access_token))
    member = anna(setup_hubbub)
    for type_, data in (
        ("hubbub/member/set_pin", {"member_id": member, "pin": "1234"}),
        ("hubbub/points/adjust", {"member_id": member, "delta": 5}),
    ):
        await user.ws.send_json_auto_id({"type": type_, **data})
        msg = await user.ws.receive_json()
        assert msg["error"]["code"] == "unauthorized"


async def test_points_adjust(hass: HomeAssistant, setup_hubbub, ws) -> None:
    member = anna(setup_hubbub)
    entry = await ws.call("hubbub/points/adjust", member_id=member, delta=7, note="Bonus")
    assert (entry["delta"], entry["reason"], entry["note"]) == (7, "adjustment", "Bonus")
    assert await ws.error("hubbub/points/adjust", member_id=new_ulid(), delta=1) == (
        "invalid_ref:member_id"
    )
    assert await ws.error("hubbub/points/adjust", member_id=member, delta=0) == "invalid_delta"
    await hass.async_block_till_done()
    assert hass.states.get("sensor.hubbub_anna_points").state == "7"


async def test_actions(hass: HomeAssistant, setup_hubbub, ws) -> None:
    household = setup_hubbub.runtime_data.household
    ben = await add_member(ws, "Ben", "child")
    response = await hass.services.async_call(
        DOMAIN,
        "add_task",
        {"title": "Mow the lawn", "assignees": ["ben"], "points": 20, "due": "2026-12-01"},
        blocking=True,
        return_response=True,
    )
    task = household.get("tasks", response["task_id"])
    assert task is not None
    assert task["assignees"] == [ben]
    await hass.async_block_till_done()
    assert hass.states.get("sensor.hubbub_ben_open_tasks").state == "1"
    attributes = hass.states.get("sensor.hubbub_ben_open_tasks").attributes
    assert attributes["overdue"] == 1
    assert attributes["tasks"][0]["title"] == "Mow the lawn"

    await hass.services.async_call(DOMAIN, "complete_task", {"task": "mow the lawn"}, blocking=True)
    await hass.async_block_till_done()
    assert household.balance(ben) == 20
    assert hass.states.get("sensor.hubbub_ben_open_tasks").state == "0"
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "complete_task", {"task": "Mow the lawn"}, blocking=True
        )  # already done
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "complete_task", {"task": "Nope"}, blocking=True)

    await hass.services.async_call(
        DOMAIN, "adjust_points", {"member": "Ben", "points": -5, "note": "Fine"}, blocking=True
    )
    assert household.balance(ben) == 15
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "adjust_points", {"member": "Nobody", "points": 1}, blocking=True
        )


async def test_member_sensors_follow_members(hass: HomeAssistant, setup_hubbub, ws) -> None:
    lea = await add_member(ws, "Lea", "child")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.hubbub_lea_points").state == "0"
    registry = er.async_get(hass)
    assert registry.async_get("sensor.hubbub_lea_open_tasks") is not None
    await apply(ws, {"id": new_ulid(), "type": "delete", "collection": "members", "record_id": lea})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.hubbub_lea_points") is None
    assert registry.async_get("sensor.hubbub_lea_points") is None


async def test_phone_checks_off_and_approves(
    hass: HomeAssistant, setup_hubbub, hass_ws_client, hass_client_no_auth, aioclient_mock
) -> None:
    """A paired phone (an adult) works with tasks through the gateway."""
    from .test_gateway import PUBLIC_URL

    for path in ("/", "/auth/authorize", "/api/"):
        aioclient_mock.get(PUBLIC_URL + path, status=404)
    admin = Admin(await hass_ws_client(hass))
    await admin.call("hubbub/gateway/update", public_url=PUBLIC_URL, enabled=True)
    client = await hass_client_no_auth()
    phone = TestDevice(HOST)
    await pair(admin, client, setup_hubbub, phone)
    kid = await add_member(admin, "Kid", "child")
    task_id = new_ulid()
    await apply(admin, put("tasks", task_id, title="Room", assignees=[kid], points=3))
    await admin.call("hubbub/wall/unlock", member_id=kid)
    household = setup_hubbub.runtime_data.household

    completion = new_ulid()
    resp = await signed(
        client,
        phone,
        "POST",
        f"{P}/sync",
        {"cursor": None, "ops": [put("completions", completion, task_id=task_id, member_id=kid)]},
    )
    body = await resp.json()
    assert body["results"][0]["status"] == "applied", body
    assert "tasks" in body["capabilities"]
    assert household.balance(kid) == 3
    # phones cannot touch the rewards catalog or the ledger
    resp = await signed(
        client,
        phone,
        "POST",
        f"{P}/sync",
        {
            "cursor": None,
            "ops": [
                put("rewards", new_ulid(), title="x", cost=1),
                put("points", new_ulid(), member_id=kid, delta=99, reason="task"),
            ],
        },
    )
    assert [r["error"] for r in (await resp.json())["results"]] == ["forbidden", "forbidden"]


async def test_actions_and_to_do_lists_act_as_the_caller(
    hass: HomeAssistant, setup_hubbub, ws
) -> None:
    """A child's HA login gets the child's rights everywhere, not Home Assistant's."""
    from homeassistant.core import Context
    from homeassistant.exceptions import Unauthorized

    household = setup_hubbub.runtime_data.household
    ben = await add_member(ws, "Ben", "child")
    user = await hass.auth.async_create_user("Ben", group_ids=["system-users"])
    assert not user.is_admin
    await apply(ws, put("members", ben, ha_user_id=user.id))
    child = Context(user_id=user.id)
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            DOMAIN, "adjust_points", {"member": "Ben", "points": 100}, blocking=True, context=child
        )
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "add_task",
            {"title": "Free points", "assignees": ["Ben"], "points": 100},
            blocking=True,
            context=child,
        )
    # an automation (no user) sets up the chore
    for title in ("Dishes", "Trash", "Laundry"):
        await hass.services.async_call(
            DOMAIN,
            "add_task",
            {"title": title, "assignees": ["Ben"], "points": 10, "needs_approval": True},
            blocking=True,
        )
    await hass.async_block_till_done()
    tasks = {t["title"]: t for t in household.records("tasks")}
    # ticked off by Ben himself, in the to-do panel or with an action: waits for a parent
    await hass.services.async_call(
        "todo",
        "update_item",
        {"item": "Dishes", "status": "completed"},
        target={"entity_id": "todo.hubbub_tasks_ben"},
        blocking=True,
        context=child,
    )
    await hass.services.async_call(
        DOMAIN, "complete_task", {"task": "Trash"}, blocking=True, context=child
    )
    statuses = {
        c["task_id"]: c["status"] for c in household.records("completions") if c["member_id"] == ben
    }
    assert statuses == {tasks["Dishes"]["id"]: "pending", tasks["Trash"]["id"]: "pending"}
    assert household.balance(ben) == 0
    # nor can he rename a parent's chore
    with pytest.raises(ValueError, match="adults_only"):
        await hass.services.async_call(
            "todo",
            "update_item",
            {"item": "Laundry", "rename": "Nap"},
            target={"entity_id": "todo.hubbub_tasks_ben"},
            blocking=True,
            context=child,
        )
    # an automation checking off is Home Assistant itself
    await hass.services.async_call(DOMAIN, "complete_task", {"task": "Laundry"}, blocking=True)
    assert household.balance(ben) == 10


async def test_parallel_pin_guesses_are_counted(hass: HomeAssistant, setup_hubbub, ws) -> None:
    """Guesses sent all at once must not slip past the lock while PINs are checked."""
    member = anna(setup_hubbub)
    await ws.call("hubbub/member/set_pin", member_id=member, pin="1357")
    for n in range(40):
        await ws.ws.send_json_auto_id(
            {"type": "hubbub/wall/unlock", "member_id": member, "pin": f"{n:04d}"}
        )
    errors = [(await ws.ws.receive_json())["error"]["code"] for _ in range(40)]
    assert errors.count("wrong_pin") == MAX_FAILURES
    assert errors.count("locked") == 40 - MAX_FAILURES


async def test_assist_and_automations_tick_off_as_the_list_owner(
    hass: HomeAssistant, setup_hubbub, ws, hass_admin_user
) -> None:
    """Assist calls the to-do entity without saying who asked; that is not an approval."""
    from homeassistant.components.todo import intent as todo_intent
    from homeassistant.core import Context
    from homeassistant.helpers import intent

    assert await async_setup_component(hass, "homeassistant", {})
    await todo_intent.async_setup_intents(hass)
    household = setup_hubbub.runtime_data.household
    ben = await add_member(ws, "Ben", "child")
    for title in ("Dishes", "Trash", "Laundry", "Bins"):
        await hass.services.async_call(
            DOMAIN,
            "add_task",
            {"title": title, "assignees": ["Ben"], "points": 10, "needs_approval": True},
            blocking=True,
        )
    await hass.async_block_till_done()
    entity_id = "todo.hubbub_tasks_ben"
    # a parent renames a chore first: the list then holds the parent as its last caller
    await hass.services.async_call(
        "todo",
        "update_item",
        {"item": "Bins", "rename": "Washing"},
        target={"entity_id": entity_id},
        blocking=True,
        context=Context(user_id=hass_admin_user.id),
    )
    # by voice, from anyone: Assist does not tell the list who spoke
    for item, context in (("Dishes", Context()), ("Trash", Context(user_id=hass_admin_user.id))):
        await intent.async_handle(
            hass,
            "test",
            todo_intent.INTENT_LIST_COMPLETE_ITEM,
            {"name": {"value": hass.states.get(entity_id).name}, "item": {"value": item}},
            context=context,
            assistant="conversation",
        )
        await hass.async_block_till_done()
    # an automation ticking off through the to-do list is Ben too
    await hass.services.async_call(
        "todo",
        "update_item",
        {"item": "Laundry", "status": "completed"},
        target={"entity_id": entity_id},
        blocking=True,
    )
    statuses = [c["status"] for c in household.records("completions")]
    assert statuses == ["pending", "pending", "pending"]
    assert household.balance(ben) == 0
    # a parent ticking off through an action is an approval, as before
    await hass.services.async_call(
        "todo",
        "update_item",
        {"item": "Washing", "status": "completed"},
        target={"entity_id": entity_id},
        blocking=True,
        context=Context(user_id=hass_admin_user.id),
    )
    assert household.balance(ben) == 10


async def test_a_childs_login_is_not_a_wall_tablet(
    hass: HomeAssistant,
    setup_hubbub,
    ws,
    hass_ws_client,
    hass_read_only_user,
    hass_read_only_access_token,
) -> None:
    """Review F15: from their own login, a child cannot act as a sibling without a PIN."""
    ben = await add_member(ws, "Ben", "child")
    mia = await add_member(ws, "Mia", "child")
    await apply(ws, put("members", ben, ha_user_id=hass_read_only_user.id))
    child = Admin(await hass_ws_client(hass, hass_read_only_access_token))
    assert await child.error("hubbub/wall/unlock", member_id=mia) == "not_your_member"
    assert (await child.call("hubbub/wall/unlock", member_id=ben))["member_id"] == ben
    # with a PIN, knowing it is what counts
    await ws.call("hubbub/member/set_pin", member_id=mia, pin="2468")
    assert (await child.call("hubbub/wall/unlock", member_id=mia, pin="2468"))["member_id"] == mia
    # a wall tablet's own login (not linked to anyone) still picks anyone
    assert (await ws.call("hubbub/wall/unlock", member_id=ben))["member_id"] == ben
    # and so it is with who put something on the shopping list
    groceries = new_ulid()
    await apply(ws, put("shopping_lists", groceries, name="Groceries"))
    add = {"list_id": groceries, "name": "Cake"}
    assert await child.error("hubbub/wall/add_item", member_id=mia, **add) == "not_your_member"
    assert (await child.call("hubbub/wall/add_item", member_id=ben, **add))["status"] == "added"


async def test_the_wall_names_who_put_something_on_the_list(
    hass: HomeAssistant, setup_hubbub, ws
) -> None:
    """Issue #4: children press every button, so the list says whose it was."""
    household = setup_hubbub.runtime_data.household
    mia = await add_member(ws, "Mia", "child")
    groceries = new_ulid()
    await apply(ws, put("shopping_lists", groceries, name="Groceries"))

    async def add(member: str, name: str) -> str:
        result = await ws.call(
            "hubbub/wall/add_item", member_id=member, list_id=groceries, name=name
        )
        return str(result["status"])

    def item(name: str) -> dict[str, Any]:
        [found] = [i for i in household.records("shopping_items") if i["name"] == name]
        return found

    assert await add(mia, " Gummy  bears ") == "added"
    assert (item("Gummy bears")["added_by"], item("Gummy bears")["checked"]) == (mia, False)
    # not twice, and it stays Mia's
    assert await add(anna(setup_hubbub), "gummy bears") == "present"
    assert item("Gummy bears")["added_by"] == mia
    # bought, then put back by Anna (who has a PIN; a name on a list needs none)
    await apply(ws, put("shopping_items", item("Gummy bears")["id"], checked=True))
    assert await add(anna(setup_hubbub), "Gummy bears") == "back"
    assert (item("Gummy bears")["added_by"], item("Gummy bears")["checked"]) == (
        anna(setup_hubbub),
        False,
    )
    assert len(household.records("shopping_items")) == 1

    assert (
        await ws.error("hubbub/wall/add_item", member_id=new_ulid(), list_id=groceries, name="Cake")
        == "unknown_member"
    )
    assert (
        await ws.error("hubbub/wall/add_item", member_id=mia, list_id=groceries, name="   ")
        == "invalid:name"
    )
    assert (
        await ws.error("hubbub/wall/add_item", member_id=mia, list_id=new_ulid(), name="Cake")
        == "invalid_ref:list_id"
    )
    assert len(household.records("shopping_items")) == 1
    # nobody to name (a household without members yet): as the tablet's own login
    result = await ws.call("hubbub/wall/add_item", member_id=None, list_id=groceries, name="Tea")
    assert result["status"] == "added"
    assert item("Tea")["added_by"] is None
