"""Tests for the household engine: operations, sync cursor, conflict rules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hubbub.domain import (
    MAX_OPS_PER_REQUEST,
    SYSTEM,
    Household,
    Principal,
    RequestError,
    Role,
    new_ulid,
)

ADMIN = Principal(Role.ADMIN)
PHONE = Principal(Role.MEMBER, member_id=None)


class Clock:
    """Controllable clock."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def put(collection: str, record_id: str, **fields: object) -> dict[str, object]:
    return {
        "id": new_ulid(),
        "type": "put",
        "collection": collection,
        "record_id": record_id,
        "fields": fields,
    }


def delete(collection: str, record_id: str) -> dict[str, object]:
    return {"id": new_ulid(), "type": "delete", "collection": collection, "record_id": record_id}


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def hh(clock: Clock) -> Household:
    return Household(now=clock)


def make_list(hh: Household, name: str = "Groceries") -> str:
    list_id = new_ulid()
    [result] = hh.apply([put("shopping_lists", list_id, name=name)], ADMIN)
    assert result.status == "applied"
    return list_id


def test_create_and_read(hh: Household) -> None:
    list_id = make_list(hh)
    item_id = new_ulid()
    [result] = hh.apply([put("shopping_items", item_id, list_id=list_id, name=" Milk ")], PHONE)
    assert result.status == "applied"
    item = hh.get("shopping_items", item_id)
    assert item is not None
    assert item["name"] == "Milk"
    assert item["checked"] is None
    assert item["seq"] == 2
    assert hh.seq == 2


def test_partial_update_last_writer_wins_per_field(hh: Household) -> None:
    list_id = make_list(hh)
    item_id = new_ulid()
    hh.apply([put("shopping_items", item_id, list_id=list_id, name="Milk")], PHONE)
    # two devices edit different fields; both edits survive
    hh.apply([put("shopping_items", item_id, quantity=2)], PHONE)
    hh.apply([put("shopping_items", item_id, checked=True)], ADMIN)
    item = hh.get("shopping_items", item_id)
    assert item is not None
    assert (item["name"], item["quantity"], item["checked"]) == ("Milk", 2, True)
    # same field: the later arrival wins
    hh.apply([put("shopping_items", item_id, quantity=3)], ADMIN)
    hh.apply([put("shopping_items", item_id, quantity=5)], PHONE)
    assert hh.get("shopping_items", item_id)["quantity"] == 5  # type: ignore[index]


def test_unchanged_put_does_not_bump_seq(hh: Household) -> None:
    list_id = make_list(hh)
    seq = hh.seq
    [result] = hh.apply([put("shopping_lists", list_id, name="Groceries")], ADMIN)
    assert result.status == "applied"
    assert hh.seq == seq


def test_duplicate_operation_is_idempotent(hh: Household) -> None:
    list_id = make_list(hh)
    op = put("shopping_items", new_ulid(), list_id=list_id, name="Bread")
    [first] = hh.apply([op], PHONE)
    seq = hh.seq
    [second] = hh.apply([op], PHONE)
    assert (first.status, second.status) == ("applied", "duplicate")
    assert hh.seq == seq


def test_delete_wins_over_later_edit(hh: Household) -> None:
    list_id = make_list(hh)
    item_id = new_ulid()
    hh.apply([put("shopping_items", item_id, list_id=list_id, name="Eggs")], PHONE)
    hh.apply([delete("shopping_items", item_id)], ADMIN)
    [result] = hh.apply([put("shopping_items", item_id, checked=True)], PHONE)
    assert result.status == "ignored"
    assert hh.get("shopping_items", item_id) is None


def test_delete_list_cascades_to_items(hh: Household) -> None:
    list_id = make_list(hh)
    other_id = make_list(hh, "Hardware")
    item_ids = [new_ulid() for _ in range(3)]
    hh.apply([put("shopping_items", i, list_id=list_id, name="x") for i in item_ids], ADMIN)
    keep_id = new_ulid()
    hh.apply([put("shopping_items", keep_id, list_id=other_id, name="Screws")], ADMIN)
    hh.apply([delete("shopping_lists", list_id)], ADMIN)
    assert [r["id"] for r in hh.records("shopping_items")] == [keep_id]
    changes, full = hh.changes_since(0)
    assert not full
    tombstones = [c for c in changes if c["record"]["deleted"]]
    assert len(tombstones) == 4  # three items and the list
    assert all("name" not in c["record"] for c in tombstones)


def test_item_needs_existing_list(hh: Household) -> None:
    [result] = hh.apply([put("shopping_items", new_ulid(), list_id=new_ulid(), name="x")], PHONE)
    assert (result.status, result.error) == ("rejected", "invalid_ref:list_id")


@pytest.mark.parametrize(
    ("fields", "error"),
    [
        ({"name": ""}, "required:name"),
        ({"name": "x" * 61}, "too_long:name"),
        ({"name": 5}, "invalid:name"),
        ({"name": "ok", "bogus": 1}, "unknown_field:bogus"),
        ({"position": float("nan"), "name": "ok"}, "invalid:position"),
        ({"icon": "x"}, "required:name"),
    ],
)
def test_validation(hh: Household, fields: dict[str, object], error: str) -> None:
    [result] = hh.apply([put("shopping_lists", new_ulid(), **fields)], PHONE)
    assert (result.status, result.error) == ("rejected", error)


@pytest.mark.parametrize(
    "op",
    [
        {"id": "nope", "type": "put", "collection": "shopping_lists", "record_id": new_ulid()},
        {"id": new_ulid(), "type": "put", "collection": "nope", "record_id": new_ulid()},
        {"id": new_ulid(), "type": "nope", "collection": "shopping_lists", "record_id": new_ulid()},
        {"id": new_ulid(), "type": "put", "collection": "shopping_lists", "record_id": "x"},
        {
            "id": new_ulid(),
            "type": "put",
            "collection": "shopping_lists",
            "record_id": new_ulid(),
            "fields": [1],
        },
        {
            "id": new_ulid(),
            "type": "put",
            "collection": "shopping_lists",
            "record_id": new_ulid(),
            "extra": 1,
        },
        "not a dict",
    ],
)
def test_malformed_operations_are_rejected(hh: Household, op: object) -> None:
    [result] = hh.apply([op], PHONE)
    assert result.status == "rejected"
    assert hh.seq == 0


def test_members_are_admin_only(hh: Household) -> None:
    member_id = new_ulid()
    [result] = hh.apply([put("members", member_id, name="Anna", kind="adult")], PHONE)
    assert (result.status, result.error) == ("rejected", "forbidden")
    [result] = hh.apply([put("members", member_id, name="Anna", kind="adult")], ADMIN)
    assert result.status == "applied"


def test_private_fields_are_never_written_or_sent(hh: Household) -> None:
    member_id = new_ulid()
    [result] = hh.apply([put("members", member_id, name="Ben", kind="child", pin_hash="x")], ADMIN)
    assert (result.status, result.error) == ("rejected", "read_only:pin_hash")
    hh.apply([put("members", member_id, name="Ben", kind="child")], ADMIN)
    hh.set_private_field("members", member_id, "pin_hash", "secret-hash")
    changes, _ = hh.changes_since(0)
    assert all("pin_hash" not in c["record"] for c in changes)
    assert hh.get("members", member_id)["pin_hash"] == "secret-hash"  # type: ignore[index]


def test_author_is_set_from_principal(hh: Household) -> None:
    member_id = new_ulid()
    hh.apply([put("members", member_id, name="Anna", kind="adult")], ADMIN)
    list_id = make_list(hh)
    item_id = new_ulid()
    hh.apply(
        [put("shopping_items", item_id, list_id=list_id, name="Tea")],
        Principal(Role.MEMBER, member_id),
    )
    assert hh.get("shopping_items", item_id)["added_by"] == member_id  # type: ignore[index]


def test_putting_a_bought_item_back_names_who_did(hh: Household) -> None:
    anna, mia = new_ulid(), new_ulid()
    hh.apply(
        [
            put("members", anna, name="Anna", kind="adult"),
            put("members", mia, name="Mia", kind="child"),
        ],
        ADMIN,
    )
    list_id = make_list(hh)
    item_id = new_ulid()
    hh.apply(
        [put("shopping_items", item_id, list_id=list_id, name="Tea")], Principal(Role.MEMBER, anna)
    )

    def added_by() -> str | None:
        return hh.get("shopping_items", item_id)["added_by"]  # type: ignore[index]

    # changing it or ticking it off leaves the name
    hh.apply([put("shopping_items", item_id, name="Green tea")], Principal(Role.MEMBER, mia))
    hh.apply([put("shopping_items", item_id, checked=True)], Principal(Role.MEMBER, mia))
    assert added_by() == anna
    # unticked: on the list again, by Mia
    hh.apply([put("shopping_items", item_id, checked=False)], Principal(Role.MEMBER, mia))
    assert added_by() == mia
    # unticking what is still to buy changes nothing
    hh.apply([put("shopping_items", item_id, checked=False)], Principal(Role.MEMBER, anna))
    assert added_by() == mia
    # put back by Home Assistant itself or a display nobody said who was at: nobody
    for nobody in (Principal(Role.SYSTEM), Principal(Role.SCREEN)):
        hh.apply([put("shopping_items", item_id, checked=True)], ADMIN)
        hh.apply([put("shopping_items", item_id, checked=False)], nobody)
        assert added_by() is None
    # and nobody may name someone else
    hh.apply([put("shopping_items", item_id, checked=True)], ADMIN)
    [result] = hh.apply(
        [put("shopping_items", item_id, checked=False, added_by=anna)], Principal(Role.MEMBER, mia)
    )
    assert (result.status, result.error) == ("rejected", "read_only:added_by")


def test_sync_round_trip_and_cursor(hh: Household) -> None:
    list_id = new_ulid()
    response = hh.sync(None, [put("shopping_lists", list_id, name="Groceries")], PHONE)
    assert response["full"] is True
    assert response["cursor"] == 1
    assert [c["record"]["id"] for c in response["changes"]] == [list_id]
    # nothing new
    response = hh.sync(1, [], PHONE)
    assert (response["changes"], response["full"], response["cursor"]) == ([], False, 1)
    # another client changes something
    hh.apply([put("shopping_lists", list_id, name="Food")], ADMIN)
    response = hh.sync(1, [], PHONE)
    assert [c["record"]["name"] for c in response["changes"]] == ["Food"]


def test_cursor_from_the_future_forces_full_sync(hh: Household) -> None:
    make_list(hh)
    assert hh.sync(99, [], PHONE)["full"] is True


@pytest.mark.parametrize("cursor", ["1", 1.5, True])
def test_invalid_cursor(hh: Household, cursor: object) -> None:
    with pytest.raises(RequestError):
        hh.sync(cursor, [], PHONE)  # type: ignore[arg-type]


def test_too_many_ops(hh: Household) -> None:
    with pytest.raises(RequestError):
        hh.apply([{}] * (MAX_OPS_PER_REQUEST + 1), PHONE)


def test_compaction_purges_old_tombstones_and_forces_full_sync(hh: Household, clock: Clock) -> None:
    list_id = make_list(hh)
    keep_id = make_list(hh, "Keep")
    hh.apply([delete("shopping_lists", list_id)], ADMIN)
    old_cursor = 2
    clock.now += timedelta(days=91)
    hh.compact()
    assert hh.purged_seq == 3
    response = hh.sync(old_cursor, [], PHONE)
    assert response["full"] is True
    assert [c["record"]["id"] for c in response["changes"]] == [keep_id]


def test_listeners_called_once_per_batch(hh: Household) -> None:
    calls = []
    unsubscribe = hh.subscribe(calls.append)
    list_id = new_ulid()
    hh.apply(
        [put("shopping_lists", list_id, name="A"), put("shopping_lists", list_id, icon="x")], ADMIN
    )
    assert len(calls) == 1
    assert len(calls[0]) == 2
    hh.apply([put("shopping_lists", list_id, name="A")], ADMIN)  # no change
    assert len(calls) == 1
    unsubscribe()
    hh.apply([put("shopping_lists", list_id, name="B")], ADMIN)
    assert len(calls) == 1


def test_persistence_round_trip(hh: Household, clock: Clock) -> None:
    list_id = make_list(hh)
    op = put("shopping_items", new_ulid(), list_id=list_id, name="Jam")
    hh.apply([op], SYSTEM)
    data = {"meta": hh.meta_data()} | {
        name: hh.collection_data(name) for name in ("members", "shopping_lists", "shopping_items")
    }
    restored = Household(data, now=clock)
    assert restored.seq == hh.seq
    assert restored.changes_since(0) == hh.changes_since(0)
    # remembered operation ids survive a restart
    assert restored.apply([op], SYSTEM)[0].status == "duplicate"


def test_hostile_values_are_rejected_not_raised(hh: Household) -> None:
    """Anything a client sends ends as a result; a batch is never left half done."""
    list_id = make_list(hh)
    item = new_ulid()
    ops = [
        put("shopping_items", item, list_id=list_id, name="Milk"),
        put("shopping_items", new_ulid(), list_id=list_id, name="Huge", position=10**400),
        put("shopping_items", new_ulid(), list_id=list_id, name="Huge", quantity=-(10**30)),
        put("shopping_items", new_ulid() + "\n", list_id=list_id, name="Newline"),
        {**put("shopping_items", new_ulid(), list_id=list_id, name="Id"), "id": new_ulid() + "\n"},
        put("events", new_ulid(), summary="Party", start="2026-12-24\n", end="2026-12-25"),
        put("members", new_ulid(), name="Eve", kind="adult", color="#123456\n"),
    ]
    results = hh.apply(ops, ADMIN)
    assert [r.status for r in results] == ["applied"] + ["rejected"] * 6
    assert [r.error for r in results[1:]] == [
        "invalid:position",
        "invalid:quantity",
        "invalid_record_id",
        "invalid_op",
        "invalid:start",
        "invalid:color",
    ]
    assert hh.get("shopping_items", item) is not None


def test_stored_data_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review F10: malformed operations are not remembered; records and IDs are capped."""
    from custom_components.hubbub.domain import household as module

    hh = Household()
    junk = [{"id": new_ulid(), "type": "put", "collection": "nope", "record_id": new_ulid()}]
    junk += [put("shopping_lists", new_ulid(), name="") for _ in range(10)]
    assert {r.status for r in hh.apply(junk, ADMIN)} == {"rejected"}
    assert hh.meta_data()["seen_ops"] == {}

    monkeypatch.setattr(module, "MAX_RECORDS", 3)
    monkeypatch.setattr(module, "MAX_SEEN_OPS", 4)
    ops = [put("shopping_lists", new_ulid(), name=f"L{n}") for n in range(4)]
    results = hh.apply(ops, ADMIN)
    assert [r.status for r in results] == ["applied"] * 3 + ["rejected"]
    assert results[-1].error == "limit"
    # Home Assistant itself is not limited (mirrored calendars, points)
    [result] = hh.apply([put("shopping_lists", new_ulid(), name="L5")], SYSTEM)
    assert result.status == "applied"
    seen = hh.meta_data()["seen_ops"]
    assert len(seen) == 4 and ops[0]["id"] not in seen  # the oldest went first
