"""A child's own phone or tablet: an adult pairs it, and it acts as the child.

It has exactly the rights of the child's own Home Assistant login: it ticks
off the child's chores (those that need approval wait for a parent), asks for
rewards, adds to the shopping list and plans the child's own tasks without
points. It never approves and never acts for a sibling.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from custom_components.hubbub.callers import principal_for_user
from custom_components.hubbub.domain import Principal, Role, is_adult, new_ulid
from tests.device_signer import TestDevice
from tests.integration.helpers import HOST, Admin, P, delete, pair, put, signed

ADMIN = Principal(Role.ADMIN, None)


def add_members(entry: Any, **kinds: str) -> dict[str, str]:
    """Members by name: kind ("adult" or "child")."""
    ids = {name: new_ulid() for name in kinds}
    results = entry.runtime_data.household.apply(
        [put("members", ids[name], name=name, kind=kind) for name, kind in kinds.items()], ADMIN
    )
    assert all(r.status == "applied" for r in results), results
    return ids


async def phone_sync(client: Any, device: TestDevice, ops: list[dict[str, Any]]) -> list[Any]:
    resp = await signed(client, device, "POST", f"{P}/sync", {"cursor": None, "ops": ops})
    assert resp.status == 200, await resp.text()
    return [(r["status"], r.get("error")) for r in (await resp.json())["results"]]


async def test_an_adult_pairs_a_childs_device(
    hass: HomeAssistant,
    enabled: Admin,
    client,
    setup_hubbub,
    hass_ws_client,
    hass_read_only_user,
    hass_read_only_access_token,
) -> None:
    household = setup_hubbub.runtime_data.household
    ids = add_members(setup_hubbub, Ben="child")
    household.apply([put("members", ids["Ben"], ha_user_id=hass_read_only_user.id)], ADMIN)

    # only admins open a pairing window, so a child cannot pair a device for anyone
    child_login = await hass_ws_client(hass, hass_read_only_access_token)
    await child_login.send_json_auto_id({"type": "hubbub/pairing/open", "member_id": ids["Ben"]})
    assert (await child_login.receive_json())["error"]["code"] == "unauthorized"

    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device, member_id=ids["Ben"])
    resp = await signed(client, device, "GET", f"{P}/pair/status")
    assert (await resp.json())["member_id"] == ids["Ben"]
    [listed] = (await enabled.call("hubbub/gateway/get"))["devices"]
    assert (listed["member_id"], listed["status"]) == (ids["Ben"], "active")

    # the device is the child, exactly like the child's own login: never an adult
    facade = setup_hubbub.runtime_data.remote.gateway.facade
    assert facade.principal(ids["Ben"]) == principal_for_user(household, hass_read_only_user)
    assert facade.is_adult(ids["Ben"]) is False
    assert is_adult(household, facade.principal(ids["Ben"])) is False

    # it sees the household like any member
    resp = await signed(client, device, "POST", f"{P}/sync", {"cursor": None})
    names = {c["record"].get("name") for c in (await resp.json())["changes"]}
    assert {"Anna", "Ben"} <= names


async def test_a_childs_device_has_the_rights_of_the_childs_login(
    hass: HomeAssistant,
    enabled: Admin,
    client,
    setup_hubbub,
    hass_ws_client,
    hass_read_only_user,
    hass_read_only_access_token,
) -> None:
    household = setup_hubbub.runtime_data.household
    ids = add_members(setup_hubbub, Ben="child", Mia="child")
    ben, mia = ids["Ben"], ids["Mia"]
    household.apply([put("members", ben, ha_user_id=hass_read_only_user.id)], ADMIN)
    household.adjust_points(ben, 50, None, None)
    household.adjust_points(mia, 50, None, None)
    login = Admin(await hass_ws_client(hass, hass_read_only_access_token))
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device, member_id=ben)

    def records() -> dict[str, str]:
        """The same household records for each run, so both start alike."""
        r = {name: new_ulid() for name in ("own", "mias", "approval", "reward", "list")}
        r["pending"], r["mias_request"] = new_ulid(), new_ulid()
        household.apply(
            [
                put(
                    "tasks", r["own"], title="Trash", assignees=[ben], points=5, needs_approval=True
                ),
                put("tasks", r["mias"], title="Dishes", assignees=[mia], points=3),
                put("tasks", r["approval"], title="Tidy", assignees=[mia], needs_approval=True),
                put("rewards", r["reward"], title="Movie night", cost=5),
                put("shopping_lists", r["list"], name="Groceries"),
            ],
            ADMIN,
        )
        household.apply(
            [
                put("completions", r["pending"], task_id=r["approval"], member_id=mia),
                put("redemptions", r["mias_request"], reward_id=r["reward"], member_id=mia),
            ],
            Principal(Role.DISPLAY, mia),
        )
        return r

    def scenario(r: dict[str, str]) -> tuple[list[dict[str, Any]], dict[str, str]]:
        done, plan, request = new_ulid(), new_ulid(), new_ulid()
        ops = [
            put("completions", done, task_id=r["own"], member_id=ben),
            put("completions", new_ulid(), task_id=r["mias"], member_id=mia),
            put("completions", new_ulid(), task_id=r["mias"], member_id=ben),
            put("completions", done, status="approved"),
            put("completions", r["pending"], status="approved"),
            delete("completions", done),
            put("tasks", new_ulid(), title="Bike", points=50),
            put("tasks", new_ulid(), title="Bike", needs_approval=True),
            put("tasks", plan, title="Pack bag", assignees=[ben]),
            put("tasks", plan, title="Pack the school bag"),
            put("tasks", plan, points=5),
            put("tasks", r["mias"], points=100),
            delete("tasks", r["mias"]),
            put("redemptions", request, reward_id=r["reward"], member_id=ben),
            put("redemptions", request, status="approved"),
            put("redemptions", new_ulid(), reward_id=r["reward"], member_id=mia),
            put("redemptions", r["mias_request"], status="cancelled"),
            put("shopping_items", new_ulid(), list_id=r["list"], name="Milk"),
            put(
                "events",
                new_ulid(),
                summary="Football",
                start="2027-01-09T10:00:00",
                end="2027-01-09T11:00:00",
            ),
            put("members", ben, kind="adult"),
            put("rewards", new_ulid(), title="Pony", cost=1),
        ]
        return ops, {"done": done, "plan": plan, "request": request}

    expected = [
        ("applied", None),  # ticks off their own chore ...
        ("rejected", "forbidden"),  # ... but not for a sibling
        ("rejected", "not_assignee"),
        ("rejected", "forbidden"),  # approves nothing, not their own
        ("rejected", "forbidden"),  # nor a sibling's
        ("rejected", "forbidden"),  # completions are history
        ("rejected", "adults_only"),  # no chores with points
        ("rejected", "adults_only"),  # or approval
        ("applied", None),  # their own plain task
        ("applied", None),
        ("rejected", "adults_only"),
        ("rejected", "adults_only"),  # not someone else's task
        ("rejected", "adults_only"),
        ("applied", None),  # asks for a reward
        ("rejected", "forbidden"),  # cannot grant it
        ("rejected", "forbidden"),  # nor ask for a sibling
        ("rejected", "forbidden"),  # nor withdraw a sibling's request
        ("applied", None),  # shopping list
        ("applied", None),  # family calendar
        ("rejected", "forbidden"),  # cannot make themselves an adult
        ("rejected", "forbidden"),  # no rewards admin
    ]
    by_login = await login.call("hubbub/sync", cursor=None, ops=scenario(records())[0])
    assert [(r["status"], r.get("error")) for r in by_login["results"]] == expected

    ops, made = scenario(records())
    assert await phone_sync(client, device, ops) == expected
    assert household.get("completions", made["done"])["status"] == "pending"
    assert household.get("redemptions", made["request"])["status"] == "requested"
    assert household.get("tasks", made["plan"])["created_by"] == ben
    assert household.balance(ben) == 50  # nothing credited without a parent

    # "Done" from a notification takes the same way (an apply without pulling)
    r = records()
    resp = await signed(
        client,
        device,
        "POST",
        f"{P}/sync",
        {
            "ops": [
                put("completions", new_ulid(), task_id=r["mias"], member_id=mia),
                put("completions", r["pending"], status="approved"),
            ],
            "pull": False,
        },
    )
    assert [x.get("error") for x in (await resp.json())["results"]] == ["forbidden", "forbidden"]

    # calendar feeds open the family's calendar to anyone with the address:
    # an adult makes one for a child in the panel, the child's device cannot
    resp = await signed(client, device, "POST", f"{P}/feeds", {"scope": "family"})
    assert resp.status == 400 and (await resp.json())["error"] == "adults_only"
    made_feed = await enabled.call("hubbub/feeds/create", member_id=ben, scope="mine")
    resp = await signed(client, device, "GET", f"{P}/feeds")
    assert [f["id"] for f in (await resp.json())["feeds"]] == [made_feed["feed"]["id"]]
    resp = await signed(client, device, "DELETE", f"{P}/feeds", {"id": made_feed["feed"]["id"]})
    assert resp.status == 204


async def test_a_member_changed_to_a_child_keeps_the_device_with_a_childs_rights(
    hass: HomeAssistant, enabled: Admin, client, setup_hubbub
) -> None:
    household = setup_hubbub.runtime_data.household
    ids = add_members(setup_hubbub, Tom="adult", Mia="child")
    tom, mia = ids["Tom"], ids["Mia"]

    def pending() -> str:
        """Mia ticked off a chore that waits for a parent."""
        chore, completion = new_ulid(), new_ulid()
        household.apply(
            [put("tasks", chore, title="Tidy", assignees=[mia], points=2, needs_approval=True)],
            ADMIN,
        )
        household.apply(
            [put("completions", completion, task_id=chore, member_id=mia)],
            Principal(Role.DISPLAY, mia),
        )
        assert household.get("completions", completion)["status"] == "pending"
        return completion

    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device, member_id=tom)
    first = pending()
    assert await phone_sync(client, device, [put("completions", first, status="approved")]) == [
        ("applied", None)
    ]

    # an admin makes Tom a child: the device stays, and from now on it is a child's
    await enabled.call("hubbub/sync", cursor=None, ops=[put("members", tom, kind="child")])
    [listed] = (await enabled.call("hubbub/gateway/get"))["devices"]
    assert listed["status"] == "active"
    assert "not_adult" not in {a["kind"] for a in await enabled.call("hubbub/audit")}
    second = pending()
    assert await phone_sync(
        client,
        device,
        [
            put("completions", second, status="approved"),
            put("tasks", new_ulid(), title="Bike", points=50),
            put("members", tom, kind="adult"),  # only admins change who is an adult
        ],
    ) == [("rejected", "forbidden"), ("rejected", "adults_only"), ("rejected", "forbidden")]
    resp = await signed(client, device, "POST", f"{P}/feeds", {"scope": "mine"})
    assert (await resp.json())["error"] == "adults_only"

    # and back: an admin made Tom an adult again, so the device is an adult's
    await enabled.call("hubbub/sync", cursor=None, ops=[put("members", tom, kind="adult")])
    assert await phone_sync(client, device, [put("completions", second, status="approved")]) == [
        ("applied", None)
    ]

    # deleting the member still ends the device
    await enabled.call("hubbub/sync", cursor=None, ops=[delete("members", tom)])
    assert (await signed(client, device, "POST", f"{P}/sync", {"cursor": 0})).status == 404
    [listed] = (await enabled.call("hubbub/gateway/get"))["devices"]
    assert listed["status"] == "revoked"
