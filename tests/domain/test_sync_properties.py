"""Property-based tests: replicas converge, retries are harmless."""

from __future__ import annotations

from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from custom_components.hubbub.domain import Household, Principal, Role, new_ulid

ADMIN = Principal(Role.ADMIN)
LIST_IDS = [new_ulid() for _ in range(2)]
ITEM_IDS = [new_ulid() for _ in range(4)]

list_put = st.builds(
    lambda rid, name: ("shopping_lists", "put", rid, {"name": name}),
    st.sampled_from(LIST_IDS),
    st.sampled_from(["A", "B", ""]),
)
item_put = st.builds(
    lambda rid, lid, fields: ("shopping_items", "put", rid, {"list_id": lid, **fields}),
    st.sampled_from(ITEM_IDS),
    st.sampled_from(LIST_IDS),
    st.fixed_dictionaries(
        {},
        optional={
            "name": st.sampled_from(["Milk", "Tea"]),
            "checked": st.booleans(),
            "quantity": st.integers(-1, 3),
        },
    ),
)
deletes = st.builds(
    lambda pair: (pair[0], "delete", pair[1], None),
    st.sampled_from(
        [("shopping_lists", i) for i in LIST_IDS] + [("shopping_items", i) for i in ITEM_IDS]
    ),
)
op_spec = st.one_of(list_put, item_put, deletes)


def to_op(spec: tuple[str, str, str, dict[str, Any] | None]) -> dict[str, Any]:
    collection, kind, record_id, fields = spec
    op: dict[str, Any] = {
        "id": new_ulid(),
        "type": kind,
        "collection": collection,
        "record_id": record_id,
    }
    if fields is not None:
        op["fields"] = fields
    return op


class Replica:
    """Minimal client replica as the apps keep it."""

    def __init__(self) -> None:
        self.cursor: int | None = None
        self.records: dict[tuple[str, str], dict[str, Any]] = {}

    def pull(self, hh: Household, ops: list[dict[str, Any]] | None = None) -> None:
        response = hh.sync(self.cursor, ops or [], ADMIN)
        if response["full"]:
            self.records.clear()
        for change in response["changes"]:
            key = (change["collection"], change["record"]["id"])
            if change["record"]["deleted"]:
                self.records.pop(key, None)
            else:
                self.records[key] = change["record"]
        self.cursor = response["cursor"]


def snapshot(hh: Household) -> dict[tuple[str, str], dict[str, Any]]:
    changes, _ = hh.changes_since(None)
    return {(c["collection"], c["record"]["id"]): c["record"] for c in changes}


@settings(max_examples=200, deadline=None)
@given(
    specs=st.lists(op_spec, max_size=30),
    pulls=st.lists(st.booleans(), min_size=30, max_size=30),
    retries=st.lists(st.booleans(), min_size=30, max_size=30),
)
def test_incremental_replica_converges(
    specs: list[Any], pulls: list[bool], retries: list[bool]
) -> None:
    hh = Household()
    phone, tablet = Replica(), Replica()
    sent: list[dict[str, Any]] = []
    for index, spec in enumerate(specs):
        op = to_op(spec)
        sent.append(op)
        phone.pull(hh, [op])
        if retries[index]:
            # a lost response makes the phone resend everything so far
            phone.pull(hh, sent)
        if pulls[index]:
            tablet.pull(hh)
    phone.pull(hh)
    tablet.pull(hh)
    expected = snapshot(hh)
    assert phone.records == expected
    assert tablet.records == expected


@settings(max_examples=100, deadline=None)
@given(specs=st.lists(op_spec, max_size=30))
def test_no_orphaned_items(specs: list[Any]) -> None:
    hh = Household()
    hh.apply([to_op(s) for s in specs], ADMIN)
    live_lists = {r["id"] for r in hh.records("shopping_lists")}
    assert all(item["list_id"] in live_lists for item in hh.records("shopping_items"))


@settings(max_examples=100, deadline=None)
@given(specs=st.lists(op_spec, max_size=30))
def test_replay_is_a_no_op(specs: list[Any]) -> None:
    hh = Household()
    ops = [to_op(s) for s in specs]
    first = hh.apply(ops, ADMIN)
    before = (hh.seq, snapshot(hh))
    results = hh.apply(ops, ADMIN)
    # remembered; malformed ones are not, and are refused (or ignored) again
    for earlier, again in zip(first, results, strict=True):
        assert again.status == "duplicate" or (
            earlier.status == "rejected" and again.status in ("rejected", "ignored")
        )
    assert (hh.seq, snapshot(hh)) == before
