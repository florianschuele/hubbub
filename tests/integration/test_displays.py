"""ESP32 displays: sensor.hubbub_today and taps sent as ESPHome events."""

from __future__ import annotations

from datetime import timedelta
import hashlib
import hmac
import json
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from custom_components.hubbub.displays import EVENT_TYPE, MAX_TAPS, MAX_TAPS_ALL, MAX_WARNED
from custom_components.hubbub.domain import new_ulid

from .helpers import Admin, adult_id, put

TODAY = "sensor.hubbub_today"


@pytest.fixture
async def ws(hass: HomeAssistant, setup_hubbub, hass_ws_client) -> Admin:
    return Admin(await hass_ws_client(hass))


def make_device(hass: HomeAssistant, domain: str, name: str) -> str:
    entry = MockConfigEntry(domain=domain, title=name)
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(domain, name)}, name=name
    )
    return device.id


async def tap(hass: HomeAssistant, device_id: str, **data: Any) -> None:
    hass.bus.async_fire(EVENT_TYPE, {"device_id": device_id, **data})
    await hass.async_block_till_done()


def shown(hass: HomeAssistant) -> dict[str, Any]:
    state = hass.states.get(TODAY)
    assert state is not None
    data: dict[str, Any] = json.loads(state.attributes["display"])
    return data


async def apply(ws: Admin, *ops: dict[str, Any]) -> None:
    results = (await ws.call("hubbub/sync", cursor=None, ops=list(ops)))["results"]
    assert all(r["status"] == "applied" for r in results), results


async def test_display_checks_off_a_chore(hass: HomeAssistant, setup_hubbub, ws) -> None:
    """Roadmap 0.7: checking off a task on the display reaches everyone."""
    household = setup_hubbub.runtime_data.household
    mia, room, groceries, milk = new_ulid(), new_ulid(), new_ulid(), new_ulid()
    await apply(
        ws,
        put("members", mia, name="Mia", kind="child"),
        put("tasks", room, title="Tidy room", assignees=[mia], points=10, needs_approval=True),
        put("shopping_lists", groceries, name="Groceries"),
        put("shopping_items", milk, list_id=groceries, name="Milk"),
    )
    state = hass.states.get(TODAY)
    assert state.state == household.today().isoformat()
    assert state.attributes["open_tasks"] == 1
    assert state.attributes["shopping_items"] == 1
    data = shown(hass)
    [task] = data["t"]
    assert data["m"][task["f"][0]]["id"] == mia

    kitchen = make_device(hass, "esphome", "Kitchen display")
    completed = async_capture_events(hass, "hubbub_task_completed")
    await tap(hass, kitchen, action="hello", version="0.7.0")
    await tap(hass, kitchen, action="complete", task=room, member=mia, due=task["d"])
    [completion] = household.records("completions")
    assert (completion["member_id"], completion["status"]) == (mia, "pending")
    assert household.balance(mia) == 0
    assert len(completed) == 1
    assert shown(hass)["t"] == []

    await tap(hass, kitchen, action="check", item=milk)
    assert household.get("shopping_items", milk)["checked"] is True
    assert hass.states.get(TODAY).attributes["shopping_items"] == 0

    # a second tap on the same chore changes nothing
    await tap(hass, kitchen, action="complete", task=room, member=mia, due="")
    assert len(household.records("completions")) == 1
    info = setup_hubbub.runtime_data.displays.seen[kitchen]
    assert (info.name, info.version) == ("Kitchen display", "0.7.0")
    assert info.last_error == "already_done"


async def test_display_adds_to_the_shopping_list(hass: HomeAssistant, setup_hubbub, ws) -> None:
    """A child taps the banana: it is on the list, once."""
    household = setup_hubbub.runtime_data.household
    displays = setup_hubbub.runtime_data.displays
    kitchen = make_device(hass, "esphome", "Kitchen display")
    assert "add" not in shown(hass)
    groceries = new_ulid()
    await apply(ws, put("shopping_lists", groceries, name="Groceries"))
    offer = shown(hass)["add"]
    assert offer["l"] == [{"id": groceries, "n": "Groceries"}]
    [emoji, name, _color] = offer["q"][7]

    await tap(hass, kitchen, action="add_item", list=groceries, name=name)
    [item] = household.records("shopping_items")
    assert (item["name"], item["checked"], item["list_id"]) == (name, False, groceries)
    [shopping_list] = shown(hass)["sl"]
    assert shopping_list["i"] == [{"id": item["id"], "s": name, "q": "", "g": 0, "e": emoji}]
    assert hass.states.get(TODAY).attributes["shopping_items"] == 1

    await tap(hass, kitchen, action="add_item", list=groceries, name=name.upper())
    assert displays.seen[kitchen].last_error == "already_there"
    await tap(hass, kitchen, action="add_item", list=groceries, name="Schrauben 4x40")
    assert displays.seen[kitchen].last_error is None
    assert [i["name"] for i in household.records("shopping_items")] == [name, "Schrauben 4x40"]

    for data in (
        {"list": groceries},
        {"list": groceries, "name": 5},
        {"list": groceries, "name": "x" * 61},
        {"name": "Milk"},
        {"list": new_ulid(), "name": "Milk"},
    ):
        await tap(hass, kitchen, action="add_item", **data)
        assert displays.seen[kitchen].last_error is not None, data
    assert len(household.records("shopping_items")) == 2

    # Since 1.8 the display asks "Who are you?" first, and the list shows who it was.
    mia = new_ulid()
    await apply(ws, put("members", mia, name="Mia", kind="child"))
    await tap(hass, kitchen, action="add_item", list=groceries, name="Gummy bears", member=mia)
    assert displays.seen[kitchen].last_error is None
    [bears] = [i for i in household.records("shopping_items") if i["name"] == "Gummy bears"]
    assert bears["added_by"] == mia
    data = shown(hass)
    [shown_bears] = [i for i in data["sl"][0]["i"] if i["id"] == bears["id"]]
    assert data["m"][shown_bears["b"]]["id"] == mia
    # someone removed meanwhile: the item still goes on the list, without a name
    await tap(hass, kitchen, action="add_item", list=groceries, name="Cake", member=new_ulid())
    assert displays.seen[kitchen].last_error is None
    [cake] = [i for i in household.records("shopping_items") if i["name"] == "Cake"]
    assert cake["added_by"] is None


async def test_only_esphome_devices(
    hass: HomeAssistant, setup_hubbub, ws, caplog: pytest.LogCaptureFixture
) -> None:
    household = setup_hubbub.runtime_data.household
    groceries, milk = new_ulid(), new_ulid()
    await apply(
        ws,
        put("shopping_lists", groceries, name="Groceries"),
        put("shopping_items", milk, list_id=groceries, name="Milk"),
    )
    other = make_device(hass, "zha", "Button")
    for device_id in (other, "nonexistent", None):
        await tap(hass, device_id, action="check", item=milk)  # type: ignore[arg-type]
    assert not household.get("shopping_items", milk)["checked"]
    assert caplog.text.count("not an ESPHome device") == 3

    kitchen = make_device(hass, "esphome", "Kitchen display")
    dr.async_get(hass).async_update_device(kitchen, disabled_by=dr.DeviceEntryDisabler.USER)
    await tap(hass, kitchen, action="check", item=milk)
    assert not household.get("shopping_items", milk)["checked"]


async def test_bad_requests_and_flooding(hass: HomeAssistant, setup_hubbub, ws) -> None:
    household = setup_hubbub.runtime_data.household
    displays = setup_hubbub.runtime_data.displays
    kitchen = make_device(hass, "esphome", "Kitchen display")
    for data in (
        {"action": "delete_everything"},
        {"action": "check"},
        {"action": "check", "item": "x" * 65},
        {"action": "complete", "task": new_ulid()},
        {"action": "complete", "task": new_ulid(), "member": 5},
    ):
        await tap(hass, kitchen, **data)
        assert displays.seen[kitchen].last_error is not None
    assert household.records("completions") == []

    groceries = new_ulid()
    items = [new_ulid() for _ in range(MAX_TAPS + 5)]
    await apply(
        ws,
        put("shopping_lists", groceries, name="Groceries"),
        *[put("shopping_items", i, list_id=groceries, name="Thing") for i in items],
    )
    displays.seen[kitchen].taps.clear()
    for item in items:
        await tap(hass, kitchen, action="check", item=item)
    checked = [i for i in items if household.get("shopping_items", i)["checked"]]
    assert len(checked) == MAX_TAPS
    assert displays.seen[kitchen].last_error == "too_many_taps"


async def test_today_follows_the_language(hass: HomeAssistant, setup_hubbub, ws) -> None:
    await hass.config.async_update(language="de")
    await apply(ws, put("tasks", new_ulid(), title="Müll", assignment="open"))
    data = shown(hass)
    assert data["l"]["tasks"] == "Aufgaben"
    assert [day["l"] for day in data["w"]][:2] == ["Heute", "Morgen"]
    assert len(data["w"]) == 7
    assert data["t"][0]["s"] == "Müll"
    assert "Müll" in hass.states.get(TODAY).attributes["display"]


def pin_key(adult: dict[str, Any], pin: str) -> bytes:
    """What the display derives from a typed PIN: the stored hash (domain/pin.py)."""
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(adult["s"]), adult["i"])


def pin_proof(adult: dict[str, Any], pin: str, nonce: str, member_id: str, tag: str) -> str:
    key = pin_key(adult, pin)
    return hmac.new(key, f"{nonce}|{member_id}|{tag}".encode(), hashlib.sha256).hexdigest()


class Session:
    """A display after an adult's PIN: signs its requests like the firmware does."""

    def __init__(self, hass: HomeAssistant, device: str, key: bytes, tag: str) -> None:
        self.hass, self.device, self.key, self.tag, self.counter = hass, device, key, tag, 0

    def auth(self, action: str, fields: list[str], counter: int | None = None) -> str:
        if counter is None:
            self.counter += 1
            counter = self.counter
        message = f"{self.tag}|{counter}|{action}" + "".join(
            f"|{len(f.encode())}:{f}" for f in fields
        )
        mac = hmac.new(self.key, message.encode(), hashlib.sha256).hexdigest()
        return f"{self.tag}:{counter}:{mac}"

    async def add_task(self, title: str, members: str = "", due: str = "") -> str:
        auth = self.auth("add_task", [title, members, due])
        await tap(
            self.hass,
            self.device,
            action="add_task",
            title=title,
            members=members,
            due=due,
            auth=auth,
        )
        return auth

    async def add_event(self, title: str, date: str, time: str = "", members: str = "") -> None:
        auth = self.auth("add_event", [title, date, time, members])
        await tap(
            self.hass,
            self.device,
            action="add_event",
            title=title,
            date=date,
            time=time,
            members=members,
            auth=auth,
        )

    def result(self) -> str | None:
        found: str | None = shown(self.hass)["pin"]["r"].get(self.tag)
        return found


async def unlock(hass: HomeAssistant, device: str, member_id: str, pin: str, tag: str) -> str:
    """Type a PIN at a display; returns how it went."""
    data = shown(hass)
    index = next(i for i, m in enumerate(data["m"]) if m["id"] == member_id)
    [adult] = [a for a in data["pin"]["a"] if a["m"] == index]
    proof = pin_proof(adult, pin, data["pin"]["n"], member_id, tag)
    nonce = data["pin"]["n"]
    await tap(hass, device, action="unlock", member=member_id, proof=proof, tag=tag, nonce=nonce)
    result: str = shown(hass)["pin"]["r"][tag]
    return result


async def open_session(
    hass: HomeAssistant, device: str, member_id: str, pin: str, tag: str
) -> Session:
    assert await unlock(hass, device, member_id, pin, tag) == "ok"
    data = shown(hass)
    index = next(i for i, m in enumerate(data["m"]) if m["id"] == member_id)
    [adult] = [a for a in data["pin"]["a"] if a["m"] == index]
    return Session(hass, device, pin_key(adult, pin), tag)


async def test_display_adds_tasks_and_events_with_an_adults_pin(
    hass: HomeAssistant, setup_hubbub, ws, freezer
) -> None:
    household = setup_hubbub.runtime_data.household
    anna, mia = adult_id(setup_hubbub), new_ulid()
    await apply(ws, put("members", mia, name="Mia", kind="child"))
    await ws.call("hubbub/member/set_pin", member_id=anna, pin="2468")
    kitchen = make_device(hass, "esphome", "Kitchen display")
    hall = make_device(hass, "esphome", "Hall display")
    today = household.today()

    # the display learns how to check a PIN, but not the PIN or its hash
    state = hass.states.get(TODAY)
    stored = household.get("members", anna)["pin_hash"]
    assert stored.split("$")[3] not in state.attributes["display"]
    data = shown(hass)
    assert [data["m"][a["m"]]["id"] for a in data["pin"]["a"]] == [anna]
    assert data["can"] == ["note", "task", "event", "edit", "meal"]

    # without a PIN: no task, no event
    await tap(hass, kitchen, action="add_task", title="Feed the cat", members=mia)
    await tap(hass, kitchen, action="add_event", title="Dentist", date=today.isoformat())
    assert household.records("tasks") == [] and household.records("events") == []
    assert setup_hubbub.runtime_data.displays.seen[kitchen].last_error == "invalid:auth"

    # a wrong PIN, and the right one with an old number, are both refused
    old = shown(hass)["pin"]["n"]
    assert await unlock(hass, kitchen, anna, "1111", "0000000000000001") == "no"
    assert shown(hass)["pin"]["n"] != old
    data = shown(hass)
    adult = data["pin"]["a"][0]
    replay = pin_proof(adult, "2468", old, anna, "0000000000000002")
    await tap(
        hass, kitchen, action="unlock", member=anna, proof=replay, tag="0000000000000002", nonce=old
    )
    assert shown(hass)["pin"]["r"]["0000000000000002"] == "again"  # not counted, not opened
    current = shown(hass)["pin"]["n"]
    await tap(
        hass,
        kitchen,
        action="unlock",
        member=anna,
        proof=replay,
        tag="0000000000000002",
        nonce=current,
    )
    assert shown(hass)["pin"]["r"]["0000000000000002"] == "no"

    # nonsense from any ESPHome device: refused, nothing lands in the sensor
    await tap(
        hass,
        hall,
        action="unlock",
        member=anna,
        proof="ä" * 64,
        tag="0000000000000009",
        nonce=current,
    )
    await tap(hass, hall, action="unlock", member=anna, proof="0" * 64, tag="x" * 64, nonce=current)
    await tap(hass, hall, action="add_task", title="x", auth="y" * 390 + ":1:" + "0" * 64)
    await tap(hass, hall, action="add_task", title="x", auth="0000000000000009:1:" + "0" * 64)
    assert set(shown(hass)["pin"]["r"]) == {"0000000000000001", "0000000000000002"}

    session = await open_session(hass, kitchen, anna, "2468", "0000000000000003")
    tomorrow = (today + timedelta(days=1)).isoformat()
    await session.add_task("Feed the cat", mia, tomorrow)
    [task] = household.records("tasks")
    assert (task["title"], task["assignees"], task["created_by"]) == ("Feed the cat", [mia], anna)
    assert task["due"] == tomorrow
    assert not task["points"] and not task["needs_approval"] and not task["repeat"]
    assert task["assignment"] == "fixed"
    assert session.result() == "1:ok"
    # for nobody in particular: everyone's
    await session.add_task("Water the plants")
    plants = next(t for t in household.records("tasks") if t["title"] == "Water the plants")
    assert (plants["assignees"], plants["assignment"]) == ([], "open")
    assert any(t["s"] == "Water the plants" for t in shown(hass)["t"])
    delete = {"id": new_ulid(), "type": "delete", "collection": "tasks", "record_id": plants["id"]}
    await apply(ws, delete)

    await session.add_event("Dentist", today.isoformat(), "15:30", f"{anna},{mia}")
    await session.add_event("Holiday", today.isoformat())
    dentist, holiday = sorted(household.records("events"), key=lambda e: e["summary"])
    assert dentist["start"] == f"{today.isoformat()}T15:30:00"
    assert dentist["end"] == f"{today.isoformat()}T16:30:00"
    assert (dentist["participants"], dentist["created_by"]) == ([anna, mia], anna)
    assert holiday["start"] == today.isoformat()
    assert holiday["end"] == (today + timedelta(days=1)).isoformat()

    # Another ESPHome device can name the kitchen display (Home Assistant lets it),
    # and it sees the requests on the bus, but it cannot send one again ...
    sent = await session.add_task("Once", mia)
    await tap(hass, hall, action="add_task", title="Once", members=mia, due="", auth=sent)
    assert sorted(t["title"] for t in household.records("tasks")) == ["Feed the cat", "Once"]
    # ... nor change what was signed, nor sign one: that ends the session (as "lock"
    # would), and the display hears so with its next request
    following = session.auth("add_task", ["Mine", mia, ""])
    await tap(
        hass, kitchen, action="add_task", title="Changed", members=mia, due="", auth=following
    )
    await session.add_task("After the forgery", mia)
    assert session.result() == f"{session.counter}:locked"
    assert sorted(t["title"] for t in household.records("tasks")) == ["Feed the cat", "Once"]
    session = await open_session(hass, kitchen, anna, "2468", "000000000000000a")
    forged = f"000000000000000a:1:{'0' * 64}"
    await tap(hass, hall, action="add_task", title="Forged", members=mia, due="", auth=forged)
    await session.add_task("Mine", mia)
    assert session.result() == "1:locked"
    assert sorted(t["title"] for t in household.records("tasks")) == ["Feed the cat", "Once"]
    session = await open_session(hass, kitchen, anna, "2468", "000000000000000b")

    # two minutes after the last use the session is over, and the display is told so
    freezer.tick(timedelta(seconds=119))
    await session.add_task("Still open", mia)
    freezer.tick(timedelta(seconds=121))
    await session.add_task("Too late", mia)
    assert session.result() == f"{session.counter}:locked"
    titles = sorted(t["title"] for t in household.records("tasks"))
    assert titles == ["Feed the cat", "Once", "Still open"]

    # "lock" closes it at once
    session = await open_session(hass, kitchen, anna, "2468", "0000000000000004")
    await tap(hass, kitchen, action="lock", session="0000000000000004")
    await session.add_task("After lock", mia)
    assert session.result() == "1:locked"
    assert len(household.records("tasks")) == 3

    # a new PIN ends every session opened with the old one
    session = await open_session(hass, kitchen, anna, "2468", "0000000000000005")
    await ws.call("hubbub/member/set_pin", member_id=anna, pin="1357")
    await session.add_task("Old PIN", mia)
    assert len(household.records("tasks")) == 3

    # what a display cannot do even when open
    session = await open_session(hass, kitchen, anna, "1357", "0000000000000006")
    await session.add_task("x" * 61, mia)
    await session.add_task("Nobody", new_ulid())
    await session.add_task("Far", mia, (today + timedelta(days=61)).isoformat())
    await session.add_task("Twice", f"{mia},{mia}")
    await session.add_event("Late", today.isoformat(), "25:00")
    assert len(household.records("tasks")) == 3 and len(household.records("events")) == 2
    assert session.result() == f"{session.counter}:error"


async def test_wrong_pins_at_a_display_lock_the_adult(
    hass: HomeAssistant, setup_hubbub, ws
) -> None:
    anna = adult_id(setup_hubbub)
    await ws.call("hubbub/member/set_pin", member_id=anna, pin="2468")
    kitchen = make_device(hass, "esphome", "Kitchen display")
    locked = async_capture_events(hass, "hubbub_pin_locked")
    results = [await unlock(hass, kitchen, anna, "0000", f"{i + 16:016x}") for i in range(5)]
    assert results == ["no", "no", "no", "no", "wait:60"]
    assert len(locked) == 1
    # now even the right PIN waits, here and on the wall tablet
    assert (await unlock(hass, kitchen, anna, "2468", "0000000000000007")).startswith("wait:")
    assert setup_hubbub.runtime_data.wall.guard.retry_after(anna) > 0
    # a child has no PIN to try, and a member without one cannot be opened
    child = new_ulid()
    await apply(ws, put("members", child, name="Mia", kind="child"))
    await tap(hass, kitchen, action="unlock", member=child, proof="0" * 64, tag="0000000000000008")
    assert "0000000000000008" not in shown(hass)["pin"]["r"]


async def test_display_pins_a_note(hass: HomeAssistant, setup_hubbub, ws) -> None:
    household = setup_hubbub.runtime_data.household
    kitchen = make_device(hass, "esphome", "Kitchen display")
    await tap(hass, kitchen, action="add_note", text=" Frohe  Weihnachten! ")
    await tap(hass, kitchen, action="add_note", text="Pink", color="#ffd6e0")
    await tap(hass, kitchen, action="add_note", text="Red", color="#ff0000")
    await tap(hass, kitchen, action="add_note", text="x" * 121)
    notes = sorted(household.records("notes"), key=lambda n: n["position"])
    assert [(n["text"], n["color"]) for n in notes] == [
        ("Frohe Weihnachten!", "#fff3b0"),
        ("Pink", "#ffd6e0"),
    ]
    assert notes[0]["created_by"] is None
    # newest first on the display
    assert [n["t"] for n in shown(hass)["n"]] == ["Pink", "Frohe Weihnachten!"]


async def test_display_shows_the_meals_and_lists_their_ingredients(
    hass: HomeAssistant, setup_hubbub, ws
) -> None:
    """The week shows each day's meals; one tap puts a meal's ingredients on a list."""
    household = setup_hubbub.runtime_data.household
    displays = setup_hubbub.runtime_data.displays
    kitchen = make_device(hass, "esphome", "Kitchen display")
    groceries, soup, plain = new_ulid(), new_ulid(), new_ulid()
    tomorrow = (household.today() + timedelta(days=1)).isoformat()
    await apply(
        ws,
        put("shopping_lists", groceries, name="Groceries"),
        put("shopping_items", new_ulid(), list_id=groceries, name="Onions"),
        put(
            "meals",
            soup,
            date=tomorrow,
            slot="lunch",
            title="Pumpkin soup",
            ingredients="1 pumpkin\n2 onions\n500 ml stock\n\n",
        ),
        put("meals", plain, date=tomorrow, title="Leftovers"),
    )
    week = shown(hass)["w"]
    assert week[0]["ml"] == []
    assert week[1]["ml"] == [
        {"id": soup, "s": "lunch", "t": "Pumpkin soup", "c": -1, "z": 3},
        {"id": plain, "s": "dinner", "t": "Leftovers", "c": -1, "z": 0},
    ]

    await tap(hass, kitchen, action="add_ingredients", meal=soup, list=groceries)
    assert displays.seen[kitchen].last_error is None
    items = household.records("shopping_items")
    assert sorted((i["name"], i["quantity"], i["unit"]) for i in items) == [
        ("Onions", None, None),  # already there: not twice
        ("pumpkin", 1, None),
        ("stock", 500, "ml"),
    ]
    assert all(i["added_by"] is None for i in items)

    await tap(hass, kitchen, action="add_ingredients", meal=soup, list=groceries)
    assert displays.seen[kitchen].last_error == "already_there"
    for data in (
        {"meal": plain, "list": groceries},
        {"meal": new_ulid(), "list": groceries},
        {"meal": soup, "list": new_ulid()},
        {"meal": soup},
    ):
        await tap(hass, kitchen, action="add_ingredients", **data)
        assert displays.seen[kitchen].last_error is not None, data
    assert len(household.records("shopping_items")) == 3


async def test_display_plans_meals_with_an_adults_pin(
    hass: HomeAssistant, setup_hubbub, ws, freezer
) -> None:
    """Adding, changing and deleting a meal takes an adult's PIN; nobody else may."""
    household = setup_hubbub.runtime_data.household
    displays = setup_hubbub.runtime_data.displays
    anna, mia = adult_id(setup_hubbub), new_ulid()
    await apply(ws, put("members", mia, name="Mia", kind="child"))
    await ws.call("hubbub/member/set_pin", member_id=anna, pin="2468")
    await ws.call("hubbub/member/set_pin", member_id=mia, pin="1357")
    kitchen = make_device(hass, "esphome", "Kitchen display")
    today = household.today()
    tomorrow = (today + timedelta(days=1)).isoformat()
    assert "meal" in shown(hass)["can"]

    # without a PIN, or with a made-up session: nothing
    await tap(hass, kitchen, action="add_meal", title="Pizza", date=tomorrow, slot="dinner")
    assert household.records("meals") == []
    assert displays.seen[kitchen].last_error == "invalid:auth"
    # a child's PIN opens nothing at a display
    data = shown(hass)
    assert [data["m"][a["m"]]["id"] for a in data["pin"]["a"]] == [anna]

    session = await open_session(hass, kitchen, anna, "2468", "0123456789abcdef")

    async def send(action: str, **fields: str) -> str | None:
        auth = session.auth(action, list(fields.values()))
        await tap(hass, kitchen, action=action, auth=auth, **fields)
        return session.result()

    def ok() -> str:
        return f"{session.counter}:ok"

    def error() -> str:
        return f"{session.counter}:error"

    assert await send("add_meal", title="Pizza", date=tomorrow, slot="dinner", cook="") == ok()
    assert (
        await send("add_meal", title="Porridge", date=tomorrow, slot="breakfast", cook=mia) == ok()
    )
    meals = {m["title"]: m for m in household.records("meals")}
    assert (meals["Pizza"]["date"], meals["Pizza"]["slot"], meals["Pizza"]["cook"]) == (
        tomorrow,
        "dinner",
        None,
    )
    assert meals["Porridge"]["cook"] == mia
    assert meals["Pizza"]["created_by"] == anna  # as the adult who typed the PIN
    # the display sees them with their ids, in the order of the day
    week = shown(hass)["w"][1]["ml"]
    index = next(i for i, m in enumerate(shown(hass)["m"]) if m["id"] == mia)
    assert [(m["id"], m["s"], m["t"], m["c"]) for m in week] == [
        (meals["Porridge"]["id"], "breakfast", "Porridge", index),
        (meals["Pizza"]["id"], "dinner", "Pizza", -1),
    ]

    # nonsense is refused, signed or not
    assert await send("add_meal", title="Soup", date=tomorrow, slot="brunch", cook="") == error()
    assert await send("add_meal", title="Soup", date="2020-01-01", slot="lunch", cook="") == error()
    assert await send("add_meal", title="Soup", date=tomorrow, slot="lunch", cook="x") == error()
    assert len(household.records("meals")) == 2

    # changing keeps what the display does not show; an empty title deletes
    pizza = meals["Pizza"]["id"]
    await apply(ws, put("meals", pizza, ingredients="1 dough\n200 g cheese"))
    assert (
        await send(
            "edit_meal", meal=pizza, title="Lasagne", date=today.isoformat(), slot="lunch", cook=mia
        )
        == ok()
    )
    changed = household.get("meals", pizza)
    assert (changed["title"], changed["date"], changed["slot"], changed["cook"]) == (
        "Lasagne",
        today.isoformat(),
        "lunch",
        mia,
    )
    assert changed["ingredients"] == "1 dough\n200 g cheese"
    unknown = new_ulid()
    assert (
        await send("edit_meal", meal=unknown, title="X", date=tomorrow, slot="lunch", cook="")
        == error()
    )
    assert await send("edit_meal", meal=pizza, title="", date="", slot="", cook="") == ok()
    assert household.get("meals", pizza) is None

    # a signature for one meal does not change another
    porridge = meals["Porridge"]["id"]
    auth = session.auth("edit_meal", [pizza, "", "", "", ""])
    await tap(hass, kitchen, action="edit_meal", meal=porridge, title="", auth=auth)
    assert session.result() == f"{session.counter}:locked"
    assert household.get("meals", porridge) is not None


async def test_display_wishes_for_a_reward_and_an_adult_decides(
    hass: HomeAssistant, setup_hubbub, ws
) -> None:
    """A child taps a reward (no PIN); an adult grants or declines it there with their PIN."""
    household = setup_hubbub.runtime_data.household
    displays = setup_hubbub.runtime_data.displays
    anna, mia = adult_id(setup_hubbub), new_ulid()
    ice, zoo, hidden = new_ulid(), new_ulid(), new_ulid()
    await apply(
        ws,
        put("members", mia, name="Mia", kind="child"),
        put("rewards", zoo, title="Zoo", cost=50, icon="🦁"),
        put("rewards", ice, title="Ice cream", cost=10, icon="🍦"),
        put("rewards", hidden, title="Old", cost=1, active=False),
    )
    await ws.call("hubbub/points/adjust", member_id=mia, delta=25)
    await ws.call("hubbub/member/set_pin", member_id=anna, pin="2468")
    kitchen = make_device(hass, "esphome", "Kitchen display")
    data = shown(hass)
    assert data["rw"] == [
        {"id": ice, "t": "Ice cream", "c": 10, "e": "🍦", "k": "#ffc8dd"},
        {"id": zoo, "t": "Zoo", "c": 50, "e": "🦁", "k": "#f6ae2d"},
    ]
    assert data["rq"] == []
    child = next(m for m in data["m"] if m["id"] == mia)
    assert (child["p"], child["q"]) == (25, 0)

    # too dear, a hidden reward, nonsense: nothing
    await tap(hass, kitchen, action="wish", reward=zoo, member=mia)
    assert displays.seen[kitchen].last_error == "insufficient_points"
    await tap(hass, kitchen, action="wish", reward=hidden, member=mia)
    await tap(hass, kitchen, action="wish", reward=ice)
    assert household.records("redemptions") == []

    await tap(hass, kitchen, action="wish", reward=ice, member=mia)
    [wish] = household.records("redemptions")
    assert (wish["status"], wish["cost"], wish["decided_by"]) == ("requested", 10, None)
    data = shown(hass)
    index = next(i for i, m in enumerate(data["m"]) if m["id"] == mia)
    assert data["rq"] == [
        {
            "id": wish["id"],
            "r": ice,
            "m": index,
            "t": "Ice cream",
            "c": 10,
            "e": "🍦",
            "k": "#ffc8dd",
        }
    ]
    assert next(m for m in data["m"] if m["id"] == mia)["q"] == 10

    # deciding needs an adult's PIN: unsigned, it does nothing
    await tap(hass, kitchen, action="decide", wish=wish["id"], answer="approved")
    assert household.get("redemptions", wish["id"])["status"] == "requested"

    session = await open_session(hass, kitchen, anna, "2468", "a1b2c3d4e5f60718")
    for answer in ("maybe", "cancelled"):
        auth = session.auth("decide", [wish["id"], answer])
        await tap(hass, kitchen, action="decide", wish=wish["id"], answer=answer, auth=auth)
        assert session.result() == f"{session.counter}:error"
    auth = session.auth("decide", [wish["id"], "approved"])
    await tap(hass, kitchen, action="decide", wish=wish["id"], answer="approved", auth=auth)
    assert session.result() == f"{session.counter}:ok"
    decided = household.get("redemptions", wish["id"])
    assert (decided["status"], decided["decided_by"]) == ("approved", anna)
    assert household.balance(mia) == 15
    assert shown(hass)["rq"] == []


async def test_display_changes_and_deletes(hass: HomeAssistant, setup_hubbub, ws, freezer) -> None:
    """Items and notes freely; tasks and events with an adult's PIN, if they do not repeat."""
    household = setup_hubbub.runtime_data.household
    displays = setup_hubbub.runtime_data.displays
    anna, mia = adult_id(setup_hubbub), new_ulid()
    groceries, milk, eggs, note = new_ulid(), new_ulid(), new_ulid(), new_ulid()
    once, chore, dentist, trip, weekly = new_ulid(), new_ulid(), new_ulid(), new_ulid(), new_ulid()
    today = household.today()
    tomorrow = today + timedelta(days=1)
    await apply(
        ws,
        put("members", mia, name="Mia", kind="child"),
        put("shopping_lists", groceries, name="Groceries"),
        put("shopping_items", milk, list_id=groceries, name="Milk"),
        put("shopping_items", eggs, list_id=groceries, name="Eggs"),
        put("notes", note, text="Hello", color="#fff3b0"),
        put("tasks", once, title="Feed the cat", assignees=[mia], due=today.isoformat()),
        put(
            "tasks",
            chore,
            title="Trash",
            due=today.isoformat(),
            repeat="FREQ=WEEKLY",
            assignment="open",
        ),
        put(
            "events",
            dentist,
            summary="Dentist",
            start=f"{today.isoformat()}T15:30:00",
            end=f"{today.isoformat()}T16:15:00",
            participants=[mia],
        ),
        put(
            "events",
            trip,
            summary="Trip",
            start=today.isoformat(),
            end=(today + timedelta(days=3)).isoformat(),
        ),
        put(
            "events",
            weekly,
            summary="Swimming",
            start=f"{today.isoformat()}T17:00:00",
            end=f"{today.isoformat()}T18:00:00",
            rrule="FREQ=WEEKLY",
        ),
    )
    await ws.call("hubbub/member/set_pin", member_id=anna, pin="2468")
    kitchen = make_device(hass, "esphome", "Kitchen display")

    # what the display needs to fill in its forms, for what it may change
    data = shown(hass)
    index = next(i for i, m in enumerate(data["m"]) if m["id"] == mia)
    assert data["n"] == [{"id": note, "t": "Hello", "c": "#fff3b0"}]
    tasks = {t["s"]: t for t in data["t"]}
    assert tasks["Feed the cat"]["x"] == [index] and "dl" in tasks["Feed the cat"]
    assert "x" not in tasks["Trash"]
    events = {e["s"]: e for e in data["e"]}
    assert (events["Dentist"]["id"], events["Dentist"]["at"]) == (dentist, "15:30")
    assert (events["Trip"]["id"], events["Trip"]["at"]) == (trip, "")
    assert "id" not in events["Swimming"]
    # in the week only on the day it starts, with whom it is for
    week = {e["s"]: e for e in data["w"][1]["e"]}
    assert "id" not in week["Trip"] and "w" not in week["Trip"]
    assert {e["s"]: e for e in data["w"][0]["e"]}["Dentist"]["w"] == [index]

    # shopping items and notes: no PIN
    await tap(hass, kitchen, action="edit_item", item=milk, name=" Oat  milk ")
    assert household.get("shopping_items", milk)["name"] == "Oat milk"
    await tap(hass, kitchen, action="edit_item", item=milk, name="eggs")
    assert displays.seen[kitchen].last_error == "already_there"
    await tap(hass, kitchen, action="edit_item", item=eggs, name="")
    assert household.get("shopping_items", eggs) is None
    await tap(hass, kitchen, action="edit_note", note=note, text="Hi there", color="#ffd6e0")
    assert (household.get("notes", note)["text"], household.get("notes", note)["color"]) == (
        "Hi there",
        "#ffd6e0",
    )
    await tap(hass, kitchen, action="edit_note", note=note, text="Red", color="#ff0000")
    assert household.get("notes", note)["text"] == "Hi there"
    await tap(hass, kitchen, action="edit_note", note=note)
    assert household.get("notes", note) is None

    # tasks and events: not without a PIN
    await tap(hass, kitchen, action="edit_task", task=once, title="", members="", due="")
    await tap(hass, kitchen, action="edit_event", event=dentist, title="")
    assert household.get("tasks", once) is not None
    assert household.get("events", dentist) is not None

    session = await open_session(hass, kitchen, anna, "2468", "a1b2c3d4e5f60718")

    async def edit_task(task: str, title: str, members: str = "", due: str = "") -> str | None:
        auth = session.auth("edit_task", [task, title, members, due])
        await tap(
            hass,
            kitchen,
            action="edit_task",
            task=task,
            title=title,
            members=members,
            due=due,
            auth=auth,
        )
        return session.result()

    async def edit_event(
        event: str, title: str, date: str = "", time: str = "", members: str = ""
    ) -> str | None:
        auth = session.auth("edit_event", [event, title, date, time, members])
        await tap(
            hass,
            kitchen,
            action="edit_event",
            event=event,
            title=title,
            date=date,
            time=time,
            members=members,
            auth=auth,
        )
        return session.result()

    assert (
        await edit_task(once, "Feed the dog", "", tomorrow.isoformat()) == f"{session.counter}:ok"
    )
    changed = household.get("tasks", once)
    assert (changed["title"], changed["assignees"], changed["assignment"], changed["due"]) == (
        "Feed the dog",
        [],
        "open",
        tomorrow.isoformat(),
    )
    # a repeating chore is changed in the app
    assert await edit_task(chore, "Bins") == f"{session.counter}:error"
    assert household.get("tasks", chore)["title"] == "Trash"

    # an event keeps its length: 45 minutes, three days
    assert (
        await edit_event(dentist, "Dentist", tomorrow.isoformat(), "08:00", mia)
        == f"{session.counter}:ok"
    )
    moved = household.get("events", dentist)
    assert (moved["start"], moved["end"], moved["participants"]) == (
        f"{tomorrow.isoformat()}T08:00:00",
        f"{tomorrow.isoformat()}T08:45:00",
        [mia],
    )
    assert await edit_event(trip, "Holiday", tomorrow.isoformat()) == f"{session.counter}:ok"
    trip_now = household.get("events", trip)
    assert (trip_now["summary"], trip_now["start"], trip_now["end"]) == (
        "Holiday",
        tomorrow.isoformat(),
        (tomorrow + timedelta(days=3)).isoformat(),
    )
    assert await edit_event(weekly, "Swim") == f"{session.counter}:error"

    # deleting: no title
    assert await edit_task(once, "") == f"{session.counter}:ok"
    assert household.get("tasks", once) is None
    assert await edit_event(dentist, "") == f"{session.counter}:ok"
    assert household.get("events", dentist) is None


async def test_today_keeps_its_id_in_any_language(hass: HomeAssistant) -> None:
    """A display finds sensor.hubbub_today without being told, also in German."""
    from custom_components.hubbub.const import CONF_FIRST_MEMBER, CONF_HOUSEHOLD_NAME, DOMAIN

    hass.config.language = "de"
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Die Müllers",
        data={CONF_HOUSEHOLD_NAME: "Die Müllers", CONF_FIRST_MEMBER: "Anna"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(TODAY)
    assert state is not None
    assert state.attributes["friendly_name"] == "Hubbub Heute"


async def test_flooding_through_several_displays(
    hass: HomeAssistant, setup_hubbub, ws, caplog: pytest.LogCaptureFixture
) -> None:
    """One ESPHome node can name any display's ID and any other sender (review 2, G8)."""
    household = setup_hubbub.runtime_data.household
    displays = setup_hubbub.runtime_data.displays
    screens = [make_device(hass, "esphome", f"Display {n}") for n in range(4)]
    groceries = new_ulid()
    items = [new_ulid() for _ in range(4 * MAX_TAPS)]
    await apply(
        ws,
        put("shopping_lists", groceries, name="Groceries"),
        *[put("shopping_items", i, list_id=groceries, name="Thing") for i in items],
    )
    for n, item in enumerate(items):
        await tap(hass, screens[n % 4], action="check", item=item)
    checked = [i for i in items if household.get("shopping_items", i)["checked"]]
    assert len(checked) == MAX_TAPS_ALL
    assert displays.seen[screens[3]].last_error == "too_many_taps"

    for n in range(3 * MAX_WARNED):
        await tap(hass, f"made-up-{n}", action="check", item=items[0])
    assert caplog.text.count("not an ESPHome device") == MAX_WARNED
