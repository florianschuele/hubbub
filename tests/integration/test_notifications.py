"""Web Push to paired phones: subscriptions, reminders, summaries, approvals, actions."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.hubbub.const import DOMAIN
from custom_components.hubbub.domain import Principal, Role, new_ulid
from custom_components.hubbub.gateway.state import CENTRAL_APP_ORIGIN
from custom_components.hubbub.gateway.webpush import unb64url
from tests.device_signer import TestDevice
from tests.integration.helpers import HOST, Admin, P, adult_id, pair, put, signed
from tests.push_receiver import PushReceiver

ENDPOINT = "https://fcm.googleapis.com/fcm/send/anna-phone"
CHILD_ENDPOINT = "https://fcm.googleapis.com/fcm/send/ben-tablet"


@pytest.fixture(autouse=True)
def midday(freezer: FrozenDateTimeFactory) -> None:
    """Start every test at noon (the tests run in US/Pacific, 20:00 UTC).

    The tests wait up to three hours of frozen time from "now". Started in
    the three hours before the morning summary (07:00), such a wait ran across
    it and one more push arrived than the test counts: two tests failed every
    day in the early morning Pacific, which is the early afternoon in Europe.
    """
    freezer.move_to(datetime.now(dt_util.UTC).replace(hour=20, minute=0, second=0, microsecond=0))


async def settle(hass: HomeAssistant, freezer: FrozenDateTimeFactory, delta: timedelta) -> None:
    freezer.tick(delta)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def subscribed_phone(
    admin: Admin,
    client: Any,
    entry: Any,
    aioclient_mock: AiohttpClientMocker,
    status: int = 201,
    *,
    member_id: str | None = None,
    endpoint: str = ENDPOINT,
) -> tuple[TestDevice, PushReceiver]:
    """Pair a phone (Anna's, unless named) and turn on notifications, like the app does."""
    device = TestDevice(HOST)
    await pair(admin, client, entry, device, member_id=member_id)
    resp = await signed(client, device, "GET", f"{P}/push/subscribe")
    assert resp.status == 200
    state = await resp.json()
    assert state["endpoint"] is None and len(unb64url(state["public_key"])) == 65
    receiver = PushReceiver(endpoint)
    resp = await signed(
        client,
        device,
        "POST",
        f"{P}/push/subscribe",
        {"subscription": receiver.subscription(), "topics": {"digest": True}},
    )
    assert resp.status == 200, await resp.text()
    body = await resp.json()
    assert body["endpoint"] == endpoint
    assert body["topics"] == {
        "reminders": True,
        "digest": True,
        "tasks": True,
        "approvals": True,
        "shopping": False,  # this app did not ask: it is too old to show such a message
    }
    assert body["public_key"] == state["public_key"]
    aioclient_mock.post(endpoint, status=status)
    return device, receiver


def pushed(aioclient_mock: AiohttpClientMocker, receiver: PushReceiver) -> list[dict[str, Any]]:
    """Messages the push service received, decrypted like the phone does."""
    return [
        receiver.message(data)
        for method, url, data, _headers in aioclient_mock.mock_calls
        if method == "POST" and str(url) == receiver.endpoint
    ]


def last_headers(aioclient_mock: AiohttpClientMocker) -> dict[str, str]:
    return [h for m, url, _d, h in aioclient_mock.mock_calls if str(url) == ENDPOINT][-1]


def wall(when: datetime) -> str:
    return dt_util.as_local(when).replace(tzinfo=None).isoformat(timespec="seconds")


async def add_event(hass: HomeAssistant, entry: Any, start: datetime, **fields: Any) -> str:
    event_id = new_ulid()
    household = entry.runtime_data.household
    [result] = household.apply(
        [
            put(
                "events",
                event_id,
                start=wall(start),
                end=wall(start + timedelta(hours=1)),
                tz=hass.config.time_zone,
                **fields,
            )
        ],
        Principal(Role.ADMIN, None),
    )
    assert result.status == "applied", result
    return event_id


async def test_reminder_reaches_the_phone_once(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    enabled: Admin,
    client,
    setup_hubbub,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    device, receiver = await subscribed_phone(enabled, client, setup_hubbub, aioclient_mock)
    snapshot = await enabled.call("hubbub/gateway/get")
    [listed] = [d for d in snapshot["devices"] if d["id"] == device.device_id]
    assert listed["push"]["service"] == "Google"
    assert "endpoint" not in listed["push"] and "auth" not in listed["push"]

    reminders = async_capture_events(hass, "hubbub_event_reminder")
    start = dt_util.now().replace(second=0, microsecond=0) + timedelta(minutes=40)
    anna = adult_id(setup_hubbub)
    event_id = await add_event(
        hass,
        setup_hubbub,
        start,
        summary="Dentist",
        location="Main St",
        participants=[anna],
        reminders=[30, 10],
    )
    await settle(hass, freezer, timedelta(minutes=5))
    assert pushed(aioclient_mock, receiver) == []

    await settle(hass, freezer, timedelta(minutes=6))
    [message] = pushed(aioclient_mock, receiver)
    assert message == {
        "v": 1,
        "k": "reminder",
        "event": event_id,
        "s": "Dentist",
        "start": start.astimezone(dt_util.get_default_time_zone()).isoformat(),
        "allDay": False,
        "min": 30,
        "loc": "Main St",
        "who": ["Anna"],
    }
    headers = last_headers(aioclient_mock)
    assert headers["Urgency"] == "high"
    assert 0 < int(headers["TTL"]) <= 30 * 60
    assert headers["Content-Encoding"] == "aes128gcm"
    assert headers["Authorization"].startswith("vapid t=")
    [fired] = reminders
    assert fired.data["summary"] == "Dentist" and fired.data["minutes_before"] == 30
    assert fired.data["participant_names"] == ["Anna"]

    # nothing twice, not even after a reload
    assert await hass.config_entries.async_reload(setup_hubbub.entry_id)
    await hass.async_block_till_done()
    await settle(hass, freezer, timedelta(minutes=1))
    assert len(pushed(aioclient_mock, receiver)) == 1

    # the second reminder, then nothing more
    await settle(hass, freezer, timedelta(minutes=19))
    assert [m["min"] for m in pushed(aioclient_mock, receiver)] == [30, 10]
    await settle(hass, freezer, timedelta(hours=2))
    assert len(pushed(aioclient_mock, receiver)) == 2
    assert len(reminders) == 2
    device_state = setup_hubbub.runtime_data.remote.state.devices[device.device_id]
    assert device_state.push["last_ok"] is not None and device_state.push["failures"] == 0


async def test_moved_events_and_late_reminders(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    enabled: Admin,
    client,
    setup_hubbub,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    _device, receiver = await subscribed_phone(enabled, client, setup_hubbub, aioclient_mock)
    household = setup_hubbub.runtime_data.household
    start = dt_util.now().replace(second=0, microsecond=0) + timedelta(minutes=20)
    event_id = await add_event(hass, setup_hubbub, start, summary="Swim", reminders=[10])

    # moved by an hour before the reminder went out: reminded for the new time
    [result] = household.apply(
        [
            put(
                "events",
                event_id,
                start=wall(start + timedelta(hours=1)),
                end=wall(start + timedelta(hours=2)),
            )
        ],
        Principal(Role.ADMIN, None),
    )
    assert result.status == "applied"
    await settle(hass, freezer, timedelta(minutes=15))
    assert pushed(aioclient_mock, receiver) == []
    await settle(hass, freezer, timedelta(minutes=60))
    assert [m["s"] for m in pushed(aioclient_mock, receiver)] == ["Swim"]

    # Home Assistant was down when a reminder was due: it still goes out if not too late
    soon = dt_util.now().replace(second=0, microsecond=0) + timedelta(minutes=12)
    household.apply(
        [
            put(
                "events",
                new_ulid(),
                summary="Late",
                start=wall(soon),
                end=wall(soon + timedelta(hours=1)),
                tz=hass.config.time_zone,
                reminders=[10],
            )
        ],
        Principal(Role.ADMIN, None),
    )
    assert await hass.config_entries.async_unload(setup_hubbub.entry_id)
    await settle(hass, freezer, timedelta(minutes=5))
    assert [m["s"] for m in pushed(aioclient_mock, receiver)] == ["Swim"]
    assert await hass.config_entries.async_setup(setup_hubbub.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [m["s"] for m in pushed(aioclient_mock, receiver)] == ["Swim", "Late"]


async def test_gone_subscriptions_are_dropped(
    hass: HomeAssistant, enabled: Admin, client, setup_hubbub, aioclient_mock
) -> None:
    device, _receiver = await subscribed_phone(
        enabled, client, setup_hubbub, aioclient_mock, status=410
    )
    response = await hass.services.async_call(
        DOMAIN, "notify", {"message": "Dinner!"}, blocking=True, return_response=True
    )
    assert response == {"sent": 0}
    state = setup_hubbub.runtime_data.remote.state
    assert state.devices[device.device_id].push is None
    assert state.audit[-1].kind == "push_expired"


async def test_failures_are_recorded_and_the_test_button(
    hass: HomeAssistant, enabled: Admin, client, setup_hubbub, aioclient_mock
) -> None:
    device, receiver = await subscribed_phone(
        enabled, client, setup_hubbub, aioclient_mock, status=403
    )
    result = await enabled.call("hubbub/notifications/test", device_id=device.device_id)
    assert result == {"sent": False, "error": "http_403"}
    aioclient_mock.clear_requests()
    aioclient_mock.post(ENDPOINT, status=201)
    result = await enabled.call("hubbub/notifications/test", device_id=device.device_id)
    assert result == {"sent": True, "error": None}
    assert pushed(aioclient_mock, receiver) == [{"v": 1, "k": "test"}]


async def test_notify_action_and_kill_switch(
    hass: HomeAssistant, enabled: Admin, client, setup_hubbub, aioclient_mock
) -> None:
    _device, receiver = await subscribed_phone(enabled, client, setup_hubbub, aioclient_mock)
    response = await hass.services.async_call(
        DOMAIN,
        "notify",
        {"message": "Dinner is ready", "title": "Kitchen", "members": ["anna"], "view": "today"},
        blocking=True,
        return_response=True,
    )
    assert response == {"sent": 1}
    assert pushed(aioclient_mock, receiver) == [
        {"v": 1, "k": "message", "body": "Dinner is ready", "title": "Kitchen", "view": "today"}
    ]

    # not for a child's login (review decision 2); an adult's login may
    household = setup_hubbub.runtime_data.household
    child = await hass.auth.async_create_user("Ben", group_ids=["system-users"])
    adult = await hass.auth.async_create_user("Dad", group_ids=["system-users"])
    ben, dad = new_ulid(), new_ulid()
    household.apply(
        [
            put("members", ben, name="Ben", kind="child", ha_user_id=child.id),
            put("members", dad, name="Dad", kind="adult", ha_user_id=adult.id),
        ],
        Principal(Role.SYSTEM),
    )
    for action in ("notify", "send_digest"):
        data = {"message": "Free ice cream"} if action == "notify" else {}
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN, action, data, blocking=True, context=Context(user_id=child.id)
            )
    response = await hass.services.async_call(
        DOMAIN,
        "notify",
        {"message": "Home soon"},
        blocking=True,
        return_response=True,
        context=Context(user_id=adult.id),
    )
    assert response == {"sent": 1}

    # remote access off: phones are silent too
    await enabled.call("hubbub/gateway/update", enabled=False)
    response = await hass.services.async_call(
        DOMAIN, "notify", {"message": "Hello?"}, blocking=True, return_response=True
    )
    assert response == {"sent": 0}
    assert len(pushed(aioclient_mock, receiver)) == 2


async def test_subscription_rules(
    hass: HomeAssistant, enabled: Admin, client, setup_hubbub, aioclient_mock
) -> None:
    device, receiver = await subscribed_phone(enabled, client, setup_hubbub, aioclient_mock)
    path = f"{P}/push/subscribe"
    local = {**receiver.subscription(), "endpoint": "https://192.168.1.10/push"}
    for payload, error in (
        ({"subscription": local}, "invalid_endpoint"),
        ({"subscription": receiver.subscription(), "topics": {"spam": True}}, "invalid_request"),
        ({"subscription": receiver.subscription(), "topics": {"digest": 1}}, "invalid_request"),
        ({"subscription": {"endpoint": ENDPOINT}}, "invalid_subscription"),
    ):
        resp = await signed(client, device, "POST", path, payload)
        assert resp.status == 400 and (await resp.json())["error"] == error

    # unsigned requests get the same 404 as everything else
    resp = await client.get(path)
    assert resp.status == 404

    # the central app may call it cross-origin, like /sync
    preflight = {"Origin": CENTRAL_APP_ORIGIN, "Access-Control-Request-Method": "POST"}
    resp = await client.options(path, headers=preflight)
    assert resp.status == 204
    assert resp.headers["Access-Control-Allow-Origin"] == CENTRAL_APP_ORIGIN
    headers = device.sign("GET", path) | {"Origin": CENTRAL_APP_ORIGIN}
    resp = await client.get(path, headers=headers)
    assert resp.headers["Access-Control-Allow-Origin"] == CENTRAL_APP_ORIGIN

    # topics: only what the phone wants
    resp = await signed(
        client,
        device,
        "POST",
        path,
        {"subscription": receiver.subscription(), "topics": {"digest": False}},
    )
    assert (await resp.json())["topics"]["digest"] is False
    sent = await setup_hubbub.runtime_data.notifier.async_send_digest()
    assert sent == 0

    # turned off on the phone
    resp = await signed(client, device, "POST", path, {"subscription": None})
    assert (await resp.json())["endpoint"] is None

    # revoked phones lose their subscription
    resp = await signed(client, device, "POST", path, {"subscription": receiver.subscription()})
    assert resp.status == 200
    await enabled.call("hubbub/device/update", device_id=device.device_id, action="revoke")
    assert setup_hubbub.runtime_data.remote.state.devices[device.device_id].push is None


async def test_morning_summary_open_tasks_and_done(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    enabled: Admin,
    client,
    setup_hubbub,
    aioclient_mock,
) -> None:
    device, receiver = await subscribed_phone(enabled, client, setup_hubbub, aioclient_mock)
    assert await enabled.call("hubbub/notifications/get") == {
        "digest_time": "07:00",
        "tasks_time": "18:00",
    }
    # one at a time: jumping ahead in time would fire both
    assert await enabled.call("hubbub/notifications/update", tasks_time="") == {
        "digest_time": "07:00",
        "tasks_time": None,
    }
    notifier = setup_hubbub.runtime_data.notifier
    household = setup_hubbub.runtime_data.household
    anna = adult_id(setup_hubbub)
    now = dt_util.now()
    tomorrow = (now + timedelta(days=1)).date()
    task_id = new_ulid()
    household.apply(
        [
            put(
                "tasks",
                task_id,
                title="Water plants",
                assignees=[anna],
                due=tomorrow.isoformat(),
                points=3,
            ),
            put(
                "events",
                new_ulid(),
                summary="School trip",
                start=tomorrow.isoformat(),
                end=(tomorrow + timedelta(days=1)).isoformat(),
            ),
            put(
                "events",
                new_ulid(),
                summary="Choir",
                start=f"{tomorrow}T19:00:00",
                end=f"{tomorrow}T20:00:00",
                tz=hass.config.time_zone,
            ),
        ],
        Principal(Role.ADMIN, None),
    )
    morning = datetime.combine(tomorrow, datetime.min.time(), tzinfo=now.tzinfo).replace(hour=7)
    freezer.move_to(morning - timedelta(seconds=5))
    await settle(hass, freezer, timedelta(seconds=10))
    [digest] = pushed(aioclient_mock, receiver)
    assert digest["k"] == "digest" and digest["day"] == tomorrow.isoformat()
    assert [e["s"] for e in digest["events"]] == ["School trip", "Choir"]
    assert digest["tasks"] == ["Water plants"] and digest["overdue"] == 0

    notifier.async_update_settings(tasks_time="18:00")
    freezer.move_to(morning.replace(hour=18) - timedelta(seconds=5))
    await settle(hass, freezer, timedelta(seconds=10))
    task_message = pushed(aioclient_mock, receiver)[-1]
    assert task_message == {
        "v": 1,
        "k": "task",
        "task": task_id,
        "due": tomorrow.isoformat(),
        "s": "Water plants",
        "points": 3,
    }

    # "Done" on the phone: a signed operation, without pulling every change
    completion = put(
        "completions", new_ulid(), task_id=task_id, member_id=anna, due=task_message["due"]
    )
    resp = await signed(client, device, "POST", f"{P}/sync", {"ops": [completion], "pull": False})
    assert resp.status == 200
    body = await resp.json()
    assert set(body) == {"results"} and body["results"][0]["status"] == "applied"
    assert household.get("tasks", task_id)["done"] is True
    resp = await signed(client, device, "POST", f"{P}/sync", {"ops": [], "pull": "no"})
    assert resp.status == 400


async def test_children_ask_adults_approve_from_the_notification(
    hass: HomeAssistant, enabled: Admin, client, setup_hubbub, aioclient_mock
) -> None:
    device, receiver = await subscribed_phone(enabled, client, setup_hubbub, aioclient_mock)
    household = setup_hubbub.runtime_data.household
    mia, task_id, reward_id = new_ulid(), new_ulid(), new_ulid()
    household.apply(
        [
            put("members", mia, name="Mia", kind="child"),
            put("tasks", task_id, title="Trash", assignees=[mia], points=5, needs_approval=True),
            put("rewards", reward_id, title="Movie night", cost=5),
        ],
        Principal(Role.ADMIN, None),
    )
    completion_id = new_ulid()
    household.apply(
        [put("completions", completion_id, task_id=task_id, member_id=mia)],
        Principal(Role.DISPLAY, mia),
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    [ask] = pushed(aioclient_mock, receiver)
    assert ask == {
        "v": 1,
        "k": "approval",
        "c": "completions",
        "id": completion_id,
        "who": "Mia",
        "s": "Trash",
        "points": 5,
    }
    approve = {
        "id": new_ulid(),
        "type": "put",
        "collection": "completions",
        "record_id": completion_id,
        "fields": {"status": "approved"},
    }
    resp = await signed(client, device, "POST", f"{P}/sync", {"ops": [approve], "pull": False})
    assert (await resp.json())["results"][0]["status"] == "applied"
    assert household.balance(mia) == 5

    redemption_id = new_ulid()
    household.apply(
        [put("redemptions", redemption_id, reward_id=reward_id, member_id=mia)],
        Principal(Role.DISPLAY, mia),
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    ask = pushed(aioclient_mock, receiver)[-1]
    assert (ask["c"], ask["id"], ask["s"], ask["points"]) == (
        "redemptions",
        redemption_id,
        "Movie night",
        5,
    )
    # an approved request does not ask again
    household.apply(
        [
            {
                "id": new_ulid(),
                "type": "put",
                "collection": "redemptions",
                "record_id": redemption_id,
                "fields": {"status": "approved"},
            }
        ],
        Principal(Role.ADMIN, None),
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(pushed(aioclient_mock, receiver)) == 2


async def test_overdue_tasks_fire_an_event_at_midnight(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, setup_hubbub
) -> None:
    overdue = async_capture_events(hass, "hubbub_task_overdue")
    household = setup_hubbub.runtime_data.household
    today = dt_util.now().date()
    household.apply(
        [
            put(
                "tasks",
                new_ulid(),
                title="Tax return",
                due=today.isoformat(),
                assignees=[adult_id(setup_hubbub)],
            ),
            put("tasks", new_ulid(), title="Later", due=(today + timedelta(days=3)).isoformat()),
        ],
        Principal(Role.ADMIN, None),
    )
    midnight = datetime.combine(
        today + timedelta(days=1), datetime.min.time(), tzinfo=dt_util.get_default_time_zone()
    )
    freezer.move_to(midnight + timedelta(seconds=25))
    await settle(hass, freezer, timedelta(seconds=10))
    [event] = overdue
    assert event.data["title"] == "Tax return" and event.data["assignee_names"] == ["Anna"]
    await settle(hass, freezer, timedelta(days=1))
    assert len(overdue) == 1


async def test_a_childs_device_hears_only_about_the_child(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    enabled: Admin,
    client,
    setup_hubbub,
    aioclient_mock,
) -> None:
    """Its own events, its own chores, answers to its own requests: nothing else."""
    household = setup_hubbub.runtime_data.household
    notifier = setup_hubbub.runtime_data.notifier
    anna = adult_id(setup_hubbub)
    ben, mia = new_ulid(), new_ulid()
    own, siblings, reward = new_ulid(), new_ulid(), new_ulid()
    today = dt_util.now().date().isoformat()
    household.apply(
        [
            put("members", ben, name="Ben", kind="child"),
            put("members", mia, name="Mia", kind="child"),
            put(
                "tasks",
                own,
                title="Trash",
                assignees=[ben],
                due=today,
                points=5,
                needs_approval=True,
            ),
            put("tasks", siblings, title="Dishes", assignees=[mia], due=today, points=3),
            put("rewards", reward, title="Movie night", cost=3),
        ],
        Principal(Role.ADMIN, None),
    )
    household.adjust_points(ben, 10, None, None)
    parent, parents = await subscribed_phone(enabled, client, setup_hubbub, aioclient_mock)
    tablet, bens = await subscribed_phone(
        enabled, client, setup_hubbub, aioclient_mock, member_id=ben, endpoint=CHILD_ENDPOINT
    )

    # reminders: events Ben takes part in, not the family's or a parent's
    start = dt_util.now().replace(second=0, microsecond=0) + timedelta(minutes=40)
    await add_event(
        hass, setup_hubbub, start, summary="Swimming", participants=[ben], reminders=[30]
    )
    await add_event(
        hass, setup_hubbub, start, summary="Dentist", participants=[anna], reminders=[30]
    )
    await add_event(hass, setup_hubbub, start, summary="Dinner", reminders=[30])
    await settle(hass, freezer, timedelta(minutes=11))
    assert [m["s"] for m in pushed(aioclient_mock, bens)] == ["Swimming"]
    # an event of only children still reaches the parents
    assert sorted(m["s"] for m in pushed(aioclient_mock, parents)) == [
        "Dentist",
        "Dinner",
        "Swimming",
    ]

    # open tasks: only Ben's own, with "Done"; no morning summary of the family's day
    await notifier.async_send_open_tasks()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert pushed(aioclient_mock, bens)[-1] == {
        "v": 1,
        "k": "task",
        "task": own,
        "due": today,
        "s": "Trash",
        "points": 5,
    }
    assert len(pushed(aioclient_mock, bens)) == 2
    assert await notifier.async_send_digest([ben]) == 0
    seen_by_parents = len(pushed(aioclient_mock, parents))

    # "Done" in the notification completes as Ben: it waits for a parent
    completion = new_ulid()
    done = put("completions", completion, task_id=own, member_id=ben, due=today)
    resp = await signed(client, tablet, "POST", f"{P}/sync", {"ops": [done], "pull": False})
    assert (await resp.json())["results"][0]["status"] == "applied"
    assert household.get("completions", completion)["status"] == "pending"
    assert household.balance(ben) == 10
    await hass.async_block_till_done(wait_background_tasks=True)
    [ask] = pushed(aioclient_mock, parents)[seen_by_parents:]
    assert (ask["k"], ask["id"]) == ("approval", completion)
    assert len(pushed(aioclient_mock, bens)) == 2  # children are never asked to approve

    async def decide(request: str, status: str) -> None:
        decision = put("redemptions", request, status=status)
        resp = await signed(client, parent, "POST", f"{P}/sync", {"ops": [decision], "pull": False})
        assert (await resp.json())["results"][0]["status"] == "applied"
        await hass.async_block_till_done(wait_background_tasks=True)

    async def ask_for_reward() -> str:
        request = new_ulid()
        ask = put("redemptions", request, reward_id=reward, member_id=ben)
        resp = await signed(client, tablet, "POST", f"{P}/sync", {"ops": [ask], "pull": False})
        assert (await resp.json())["results"][0]["status"] == "applied"
        await hass.async_block_till_done(wait_background_tasks=True)
        return request

    # a reward: the parents are asked; the parent's answer goes to Ben only
    request = await ask_for_reward()
    assert pushed(aioclient_mock, parents)[-1]["id"] == request
    seen_by_parents = len(pushed(aioclient_mock, parents))
    await decide(request, "approved")
    assert pushed(aioclient_mock, bens)[-1] == {
        "v": 1,
        "k": "answer",
        "c": "redemptions",
        "id": request,
        "s": "Movie night",
        "ok": True,
        "points": 3,
    }
    assert len(pushed(aioclient_mock, parents)) == seen_by_parents
    declined = await ask_for_reward()
    await decide(declined, "rejected")
    assert (pushed(aioclient_mock, bens)[-1]["id"], pushed(aioclient_mock, bens)[-1]["ok"]) == (
        declined,
        False,
    )
    # withdrawn by Ben himself: no answer
    withdrawn = await ask_for_reward()
    answers = len(pushed(aioclient_mock, bens))
    cancel = put("redemptions", withdrawn, status="cancelled")
    resp = await signed(client, tablet, "POST", f"{P}/sync", {"ops": [cancel], "pull": False})
    assert (await resp.json())["results"][0]["status"] == "applied"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(pushed(aioclient_mock, bens)) == answers
    assert all(m["k"] in ("reminder", "task", "answer") for m in pushed(aioclient_mock, bens))


async def test_new_shopping_items_reach_the_other_adults(
    hass: HomeAssistant, enabled: Admin, client, setup_hubbub, aioclient_mock, freezer
) -> None:
    device, receiver = await subscribed_phone(enabled, client, setup_hubbub, aioclient_mock)
    household = setup_hubbub.runtime_data.household
    anna = adult_id(setup_hubbub)
    tom, groceries, milk, bread, eggs, soap = (new_ulid() for _ in range(6))
    household.apply(
        [
            put("members", tom, name="Tom", kind="adult"),
            put("shopping_lists", groceries, name="Groceries"),
        ],
        Principal(Role.ADMIN, None),
    )

    def add(member: str | None, *items: tuple[str, str]) -> None:
        results = household.apply(
            [put("shopping_items", i, list_id=groceries, name=name) for i, name in items],
            Principal(Role.ADMIN, member),
        )
        assert all(r.status == "applied" for r in results), results

    # an app from before this topic never gets such a message
    add(tom, (soap, "Soap"))
    await settle(hass, freezer, timedelta(seconds=31))
    assert pushed(aioclient_mock, receiver) == []

    resp = await signed(
        client,
        device,
        "POST",
        f"{P}/push/subscribe",
        {"subscription": receiver.subscription(), "topics": {"shopping": True}},
    )
    assert (await resp.json())["topics"]["shopping"] is True

    # typed one after the other: one message, without what is bought or gone by then
    add(tom, (milk, "Milk"))
    await settle(hass, freezer, timedelta(seconds=20))
    add(tom, (bread, "Bread"), (eggs, "Eggs"))
    household.apply([put("shopping_items", eggs, checked=True)], Principal(Role.ADMIN, anna))
    await settle(hass, freezer, timedelta(seconds=20))
    assert pushed(aioclient_mock, receiver) == []
    await settle(hass, freezer, timedelta(seconds=11))
    assert pushed(aioclient_mock, receiver) == [
        {
            "v": 1,
            "k": "shopping",
            "list": groceries,
            "name": "Groceries",
            "items": ["Milk", "Bread"],
            "more": 0,
            "who": "Tom",
        }
    ]

    # not for what Anna adds herself, nor for a tick or a new name
    add(anna, (new_ulid(), "Butter"))
    household.apply(
        [
            put("shopping_items", milk, checked=True),
            put("shopping_items", bread, name="Brown bread"),
        ],
        Principal(Role.ADMIN, tom),
    )
    await settle(hass, freezer, timedelta(seconds=31))
    assert len(pushed(aioclient_mock, receiver)) == 1

    # from a list in Home Assistant (nobody's): everyone hears
    add(None, (new_ulid(), "Salt"))
    await settle(hass, freezer, timedelta(seconds=31))
    assert pushed(aioclient_mock, receiver)[-1] == {
        "v": 1,
        "k": "shopping",
        "list": groceries,
        "name": "Groceries",
        "items": ["Salt"],
        "more": 0,
    }
