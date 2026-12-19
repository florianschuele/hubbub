"""Tests for tasks, completions, the points ledger and rewards."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.hubbub.domain import (
    SYSTEM,
    Household,
    Principal,
    Rejected,
    Role,
    is_adult,
    new_ulid,
)

from .test_household import Clock, delete, put

ADMIN = Principal(Role.ADMIN)


class Family:
    """A household with two parents and two children, and helpers to act."""

    def __init__(self, hh: Household, clock: Clock) -> None:
        self.hh, self.clock = hh, clock
        self.mom = self.member("Mom", "adult")
        self.dad = self.member("Dad", "adult")
        self.ann = self.member("Ann", "child")
        self.ben = self.member("Ben", "child")
        self.mom_phone = Principal(Role.MEMBER, self.mom)
        self.wall_ann = Principal(Role.DISPLAY, self.ann)
        self.wall_ben = Principal(Role.DISPLAY, self.ben)
        self.wall_mom = Principal(Role.DISPLAY, self.mom)

    def member(self, name: str, kind: str) -> str:
        member_id = new_ulid()
        self.ok(put("members", member_id, name=name, kind=kind), ADMIN)
        return member_id

    def ok(self, op: dict[str, Any], principal: Principal) -> None:
        [result] = self.hh.apply([op], principal)
        assert result.status == "applied", result

    def refused(self, op: dict[str, Any], principal: Principal) -> str:
        [result] = self.hh.apply([op], principal)
        assert result.status == "rejected", result
        assert result.error is not None
        return result.error

    def task(self, principal: Principal | None = None, **fields: Any) -> str:
        task_id = new_ulid()
        self.ok(put("tasks", task_id, **fields), principal or self.mom_phone)
        return task_id

    def complete(self, task_id: str, member_id: str, principal: Principal) -> str:
        completion_id = new_ulid()
        due = self.hh.get("tasks", task_id)["due"]  # type: ignore[index]
        self.ok(
            put("completions", completion_id, task_id=task_id, member_id=member_id, due=due),
            principal,
        )
        return completion_id

    def decide(self, collection: str, record_id: str, status: str, principal: Principal) -> None:
        self.ok(put(collection, record_id, status=status), principal)

    def reward(self, cost: int, **fields: Any) -> str:
        reward_id = new_ulid()
        self.ok(put("rewards", reward_id, title="Ice cream", cost=cost, **fields), ADMIN)
        return reward_id

    def redeem(self, reward_id: str, member_id: str, principal: Principal) -> str:
        redemption_id = new_ulid()
        self.ok(
            put("redemptions", redemption_id, reward_id=reward_id, member_id=member_id), principal
        )
        return redemption_id

    def set_pin(self, member_id: str) -> None:
        self.hh.set_pin_hash(member_id, "pbkdf2$hash")

    def turn(self, task_id: str) -> str | None:
        return self.hh.get("tasks", task_id)["current_assignee"]  # type: ignore[index]


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def family(clock: Clock) -> Family:
    return Family(Household(now=clock, tz=ZoneInfo("Europe/Berlin")), clock)


def test_today_uses_household_time_zone(clock: Clock) -> None:
    clock.now = datetime(2026, 12, 14, 23, 30, tzinfo=UTC)
    assert Household(now=clock, tz=ZoneInfo("Europe/Berlin")).today() == date(2026, 12, 15)
    assert Household(now=clock).today() == date(2026, 12, 14)


def test_rotating_chore_runs_correctly_for_four_weeks(family: Family) -> None:
    """Roadmap 0.3: a weekly rotating chore, done by whoever's turn it is."""
    hh, clock = family.hh, family.clock
    trash = family.task(
        title="Take out the trash",
        assignees=[family.ann, family.ben, family.dad],
        assignment="rotating",
        due="2026-12-14",
        repeat="FREQ=WEEKLY",
        points=5,
    )
    done_by = []
    for week in range(4):
        task = hh.get("tasks", trash)
        assert task is not None
        assert task["due"] == (date(2026, 12, 14) + timedelta(weeks=week)).isoformat()
        member = task["current_assignee"]
        done_by.append(member)
        # each person checks it off on the wall tablet (Dad on his phone)
        principal = family.mom_phone if member == family.dad else Principal(Role.DISPLAY, member)
        family.complete(trash, member, principal)
        clock.now += timedelta(weeks=1)
    assert done_by == [family.ann, family.ben, family.dad, family.ann]
    assert hh.get("tasks", trash)["due"] == "2027-01-11"  # type: ignore[index]
    assert family.turn(trash) == family.ben
    assert hh.balance(family.ann) == 10
    assert hh.balance(family.ben) == 5
    assert hh.balance(family.dad) == 5
    assert len(hh.records("completions")) == 4


def test_late_completion_skips_missed_weeks_and_rotates_once(family: Family) -> None:
    trash = family.task(
        title="Trash",
        assignees=[family.ann, family.ben],
        assignment="rotating",
        due="2026-12-14",
        repeat="FREQ=WEEKLY",
    )
    family.clock.now += timedelta(days=17)  # Thursday two weeks later
    family.complete(trash, family.ann, family.wall_ann)
    assert family.hh.get("tasks", trash)["due"] == "2027-01-04"  # type: ignore[index]
    assert family.turn(trash) == family.ben


def test_concurrent_completions_of_one_occurrence(family: Family) -> None:
    """Two phones check off the same chore offline: the second one is refused."""
    dishes = family.task(title="Dishes", due="2026-12-14", repeat="FREQ=DAILY", points=2)
    op1 = put("completions", new_ulid(), task_id=dishes, member_id=family.mom, due="2026-12-14")
    op2 = put("completions", new_ulid(), task_id=dishes, member_id=family.dad, due="2026-12-14")
    first, second = family.hh.apply([op1, op2], family.mom_phone)
    assert first.status == "applied"
    assert (second.status, second.error) == ("rejected", "already_done")
    assert family.hh.balance(family.mom) == 2
    assert family.hh.balance(family.dad) == 0


def test_one_off_task_is_done_once(family: Family) -> None:
    task = family.task(title="Call grandma", points=3)
    family.complete(task, family.dad, family.mom_phone)
    assert family.hh.get("tasks", task)["done"] is True  # type: ignore[index]
    op = put("completions", new_ulid(), task_id=task, member_id=family.mom)
    assert family.refused(op, family.mom_phone) == "already_done"


def test_child_completion_needs_approval(family: Family) -> None:
    room = family.task(title="Tidy room", assignees=[family.ann], points=10, needs_approval=True)
    completion = family.complete(room, family.ann, family.wall_ann)
    record = family.hh.get("completions", completion)
    assert record is not None
    assert record["status"] == "pending"
    assert family.hh.balance(family.ann) == 0
    # Ann cannot approve her own chore on the wall
    op = put("completions", completion, status="approved")
    assert family.refused(op, family.wall_ann) == "forbidden"
    family.decide("completions", completion, "approved", family.mom_phone)
    assert family.hh.balance(family.ann) == 10
    assert family.hh.get("completions", completion)["decided_by"] == family.mom  # type: ignore[index]


def test_adult_checking_off_for_a_child_approves_directly(family: Family) -> None:
    room = family.task(title="Tidy", assignees=[family.ann], points=4, needs_approval=True)
    completion = family.complete(room, family.ann, family.mom_phone)
    assert family.hh.get("completions", completion)["status"] == "approved"  # type: ignore[index]
    assert family.hh.balance(family.ann) == 4


def test_rejecting_reverses_points_and_reopens_one_off_task(family: Family) -> None:
    task = family.task(title="Homework", assignees=[family.ben], points=6)
    completion = family.complete(task, family.ben, family.wall_ben)
    assert family.hh.balance(family.ben) == 6
    family.decide("completions", completion, "rejected", family.mom_phone)
    assert family.hh.balance(family.ben) == 0
    assert family.hh.get("tasks", task)["done"] is False  # type: ignore[index]
    reasons = [p["reason"] for p in family.hh.records("points")]
    assert reasons == ["task", "reversal"]  # the ledger keeps both entries
    # rejected stays rejected
    op = put("completions", completion, status="approved")
    assert family.refused(op, family.mom_phone) == "invalid_transition"


def test_completion_rules(family: Family) -> None:
    task = family.task(title="Feed the cat", assignees=[family.ann], due="2026-12-14")
    # a child cannot check off for someone else
    op = put("completions", new_ulid(), task_id=task, member_id=family.ann)
    assert family.refused(op, family.wall_ben) == "forbidden"
    # only assignees of a fixed task
    op = put("completions", new_ulid(), task_id=task, member_id=family.ben)
    assert family.refused(op, family.mom_phone) == "not_assignee"
    # clients cannot set the status, the points or the decider
    for fields in ({"status": "approved"}, {"points": 100}, {"decided_by": family.mom}):
        op = put("completions", new_ulid(), task_id=task, member_id=family.ann, **fields)
        assert family.refused(op, family.mom_phone).startswith("read_only")
    # a recurring task needs the occurrence
    daily = family.task(title="Teeth", due="2026-12-14", repeat="FREQ=DAILY")
    op = put("completions", new_ulid(), task_id=daily, member_id=family.ann)
    assert family.refused(op, family.wall_ann) == "already_done"
    # history cannot be deleted
    completion = family.complete(task, family.ann, family.wall_ann)
    assert family.refused(delete("completions", completion), ADMIN) == "forbidden"
    # nor can a completion be moved to another task or member
    op = put("completions", completion, member_id=family.ben)
    assert family.refused(op, ADMIN) == "read_only"


def test_open_task_anyone(family: Family) -> None:
    task = family.task(title="Water plants", assignment="open")
    family.complete(task, family.ben, family.wall_ben)
    assert family.hh.get("tasks", task)["done"] is True  # type: ignore[index]


def test_open_task_with_names_only_them(family: Family) -> None:
    """ "Whoever is first" among the names: nobody else collects the points (review 2, G8)."""
    task = family.task(title="Water plants", assignees=[family.ann], assignment="open")
    op = put("completions", new_ulid(), task_id=task, member_id=family.ben)
    assert family.refused(op, family.wall_ben) == "not_assignee"
    family.complete(task, family.ann, family.wall_ann)
    assert family.hh.get("tasks", task)["done"] is True  # type: ignore[index]


def test_points_cannot_be_written_by_clients(family: Family) -> None:
    for principal in (ADMIN, family.mom_phone, family.wall_ann, SYSTEM):
        op = put("points", new_ulid(), member_id=family.ann, delta=1000, reason="adjustment")
        assert family.refused(op, principal) == "forbidden"


def test_adjust_points(family: Family) -> None:
    entry = family.hh.adjust_points(family.ann, 25, "Birthday bonus", by=family.mom)
    assert entry["reason"] == "adjustment"
    assert family.hh.balance(family.ann) == 25
    family.hh.adjust_points(family.ann, -5, None, by=None)
    assert family.hh.balance(family.ann) == 20
    with pytest.raises(Rejected):
        family.hh.adjust_points(new_ulid(), 5, None, None)


def test_tasks_are_not_edited_on_the_wall(family: Family) -> None:
    op = put("tasks", new_ulid(), title="Free points", points=10_000)
    assert family.refused(op, family.wall_ann) == "forbidden"
    op = put("tasks", new_ulid(), title="Weekly", repeat="FREQ=WEEKLY")
    assert family.refused(op, family.mom_phone) == "required:due"
    op = put("tasks", new_ulid(), title="Bad", due="2026-12-14", repeat="FREQ=SECONDLY")
    assert family.refused(op, family.mom_phone) == "invalid:repeat"
    op = put("tasks", new_ulid(), title="Ghost", assignees=[new_ulid()])
    assert family.refused(op, family.mom_phone) == "invalid_ref:assignees"


def test_children_cannot_give_themselves_points(family: Family) -> None:
    """A child with their own Home Assistant login plans tasks without points."""
    ann = Principal(Role.MEMBER, family.ann)
    unlinked = Principal(Role.MEMBER)  # an HA user who is no member, e.g. the kitchen tablet
    for principal in (ann, unlinked):
        op = put("tasks", new_ulid(), title="Free points", assignees=[family.ann], points=10_000)
        assert family.refused(op, principal) == "adults_only"
    # a chore a parent set up stays as it is
    chore = family.task(title="Tidy up", assignees=[family.ann], points=10, needs_approval=True)
    for change in ({"needs_approval": False}, {"points": 500}, {"title": "Done"}):
        assert family.refused(put("tasks", chore, **change), ann) == "adults_only"
    assert family.refused(delete("tasks", chore), ann) == "adults_only"
    # checking it off still waits for a parent
    family.complete(chore, family.ann, ann)
    assert family.hh.balance(family.ann) == 0
    # their own to-do without points is theirs to plan
    own = new_ulid()
    family.ok(put("tasks", own, title="Read a book", assignees=[family.ann]), ann)
    family.ok(put("tasks", own, title="Read two books"), ann)
    assert family.refused(put("tasks", own, points=1), ann) == "adults_only"
    family.ok(delete("tasks", own), ann)
    # someone else's to-do is not
    other = family.task(title="Bake", assignees=[family.ben])
    assert family.refused(put("tasks", other, title="Burn"), ann) == "adults_only"


def test_rotation_follows_edits_and_member_removal(family: Family) -> None:
    task = family.task(
        title="Dishes",
        assignees=[family.ann, family.ben],
        assignment="rotating",
        due="2026-12-14",
        repeat="FREQ=DAILY",
    )
    assert family.turn(task) == family.ann
    family.ok(delete("members", family.ann), ADMIN)
    assert family.hh.get("tasks", task)["assignees"] == [family.ben]  # type: ignore[index]
    assert family.turn(task) == family.ben
    family.ok(put("tasks", task, assignment="fixed"), family.mom_phone)
    assert family.turn(task) is None


def test_reward_flow_on_the_wall(family: Family) -> None:
    """Roadmap 0.3: a child redeems a reward on the tablet."""
    ice_cream = family.reward(cost=20)
    family.hh.adjust_points(family.ann, 30, None, None)
    request = family.redeem(ice_cream, family.ann, family.wall_ann)
    assert family.hh.get("redemptions", request)["status"] == "requested"  # type: ignore[index]
    assert family.hh.balance(family.ann) == 30  # nothing spent yet
    # the request reserves the points: a second one does not fit
    op = put("redemptions", new_ulid(), reward_id=ice_cream, member_id=family.ann)
    assert family.refused(op, family.wall_ann) == "insufficient_points"
    # Mom without a PIN on the wall is not trusted as a parent
    op = put("redemptions", request, status="approved")
    assert family.refused(op, family.wall_mom) == "forbidden"
    family.set_pin(family.mom)
    family.decide("redemptions", request, "approved", family.wall_mom)
    assert family.hh.balance(family.ann) == 10
    record = family.hh.get("redemptions", request)
    assert record is not None
    assert (record["status"], record["decided_by"], record["cost"]) == ("approved", family.mom, 20)
    # decided requests stay decided
    op = put("redemptions", request, status="rejected")
    assert family.refused(op, family.mom_phone) == "invalid_transition"


def test_redemption_rules(family: Family) -> None:
    reward = family.reward(cost=10)
    family.hh.adjust_points(family.ben, 10, None, None)
    op = put("redemptions", new_ulid(), reward_id=reward, member_id=family.ann)
    assert family.refused(op, family.wall_ann) == "insufficient_points"
    op = put("redemptions", new_ulid(), reward_id=reward, member_id=family.ben)
    assert family.refused(op, family.wall_ann) == "forbidden"
    request = family.redeem(reward, family.ben, family.wall_ben)
    family.decide("redemptions", request, "cancelled", family.wall_ben)
    assert family.hh.balance(family.ben) == 10
    # an adult's request is approved right away
    direct = family.redeem(reward, family.ben, family.mom_phone)
    assert family.hh.get("redemptions", direct)["status"] == "approved"  # type: ignore[index]
    assert family.hh.balance(family.ben) == 0
    # inactive rewards cannot be requested; the catalog is for admins
    family.ok(put("rewards", reward, active=False), ADMIN)
    family.hh.adjust_points(family.ben, 10, None, None)
    op = put("redemptions", new_ulid(), reward_id=reward, member_id=family.ben)
    assert family.refused(op, family.wall_ben) == "unavailable"
    op = put("rewards", new_ulid(), title="Pony", cost=1)
    assert family.refused(op, family.mom_phone) == "forbidden"
    assert family.refused(delete("redemptions", direct), ADMIN) == "forbidden"


def test_removing_a_reward_or_member_withdraws_open_requests(family: Family) -> None:
    ice_cream, pony = family.reward(cost=5), family.reward(cost=5)
    family.hh.adjust_points(family.ann, 20, None, None)
    family.hh.adjust_points(family.ben, 20, None, None)
    for_ann = family.redeem(ice_cream, family.ann, family.wall_ann)
    pony_ann = family.redeem(pony, family.ann, family.wall_ann)
    granted = family.redeem(ice_cream, family.ben, family.mom_phone)
    for_ben = family.redeem(ice_cream, family.ben, family.wall_ben)
    family.ok(delete("rewards", ice_cream), ADMIN)
    status = {r["id"]: r["status"] for r in family.hh.records("redemptions")}
    assert status == {
        for_ann: "cancelled", pony_ann: "requested", granted: "approved", for_ben: "cancelled"
    }  # fmt: skip
    assert family.hh.reserved(family.ann) == 5
    family.ok(delete("members", family.ann), ADMIN)
    assert family.hh.get("redemptions", pony_ann)["status"] == "cancelled"  # type: ignore[index]


def test_approval_needs_points_at_decision_time(family: Family) -> None:
    reward = family.reward(cost=10)
    family.hh.adjust_points(family.ann, 10, None, None)
    request = family.redeem(reward, family.ann, family.wall_ann)
    family.hh.adjust_points(family.ann, -5, "oops", None)
    op = put("redemptions", request, status="approved")
    assert family.refused(op, family.mom_phone) == "insufficient_points"


def test_who_is_an_adult(family: Family) -> None:
    hh = family.hh
    assert is_adult(hh, ADMIN)
    assert is_adult(hh, SYSTEM)
    assert is_adult(hh, family.mom_phone)
    assert not is_adult(hh, Principal(Role.MEMBER))  # HA user not linked to a member
    assert not is_adult(hh, Principal(Role.MEMBER, family.ann))  # HA user of a child
    assert not is_adult(hh, family.wall_ann)
    assert not is_adult(hh, family.wall_mom)  # no PIN
    family.set_pin(family.mom)
    assert is_adult(hh, family.wall_mom)
    assert hh.get("members", family.mom)["has_pin"] is True  # type: ignore[index]
    assert "pin_hash" not in hh.public("members", hh.get("members", family.mom))  # type: ignore[arg-type]


def test_cursor_carries_server_side_effects(family: Family) -> None:
    """A client pulling after its own completion receives the derived changes."""
    task = family.task(title="Trash", due="2026-12-14", repeat="FREQ=WEEKLY", points=1)
    cursor = family.hh.seq
    op = put("completions", new_ulid(), task_id=task, member_id=family.mom, due="2026-12-14")
    response = family.hh.sync(cursor, [op], family.mom_phone)
    collections = sorted({c["collection"] for c in response["changes"]})
    assert collections == ["completions", "points", "tasks"]


def test_children_check_off_each_occurrence_once(family: Family) -> None:
    """Checking off moves a repeating chore on; a child cannot keep checking it off."""
    dishes = family.task(
        title="Dishes", assignees=[family.ann], due="2026-12-14", repeat="FREQ=DAILY", points=5
    )
    family.complete(dishes, family.ann, family.wall_ann)
    assert family.hh.get("tasks", dishes)["due"] == "2026-12-15"  # type: ignore[index]
    for principal in (family.wall_ann, Principal(Role.MEMBER, family.ann)):  # wall, phone
        op = put("completions", new_ulid(), task_id=dishes, member_id=family.ann, due="2026-12-15")
        assert family.refused(op, principal) == "not_due"
    assert family.hh.balance(family.ann) == 5
    family.clock.now += timedelta(days=1)
    family.complete(dishes, family.ann, family.wall_ann)
    assert family.hh.balance(family.ann) == 10
    # a parent may check off ahead, e.g. before a holiday
    family.complete(dishes, family.ann, family.mom_phone)
    assert family.hh.balance(family.ann) == 15


def test_children_may_check_off_the_coming_occurrence_early(family: Family) -> None:
    bins = family.task(
        title="Bins", assignees=[family.ben], due="2026-12-17", repeat="FREQ=WEEKLY", points=3
    )
    family.complete(bins, family.ben, family.wall_ben)  # Monday, for Thursday
    assert family.hh.get("tasks", bins)["due"] == "2026-12-24"  # type: ignore[index]
    op = put("completions", new_ulid(), task_id=bins, member_id=family.ben, due="2026-12-24")
    assert family.refused(op, family.wall_ben) == "not_due"
    family.clock.now += timedelta(days=4)  # Friday: this week's is done, next week's comes
    family.complete(bins, family.ben, family.wall_ben)
    assert family.hh.balance(family.ben) == 6


def test_rotating_chores_go_by_turn(family: Family) -> None:
    trash = family.task(
        title="Trash",
        assignees=[family.ann, family.ben],
        assignment="rotating",
        due="2026-12-14",
        repeat="FREQ=WEEKLY",
        points=5,
    )
    assert family.turn(trash) == family.ann
    op = put("completions", new_ulid(), task_id=trash, member_id=family.ben, due="2026-12-14")
    assert family.refused(op, family.wall_ben) == "not_your_turn"
    family.complete(trash, family.ben, family.mom_phone)  # a parent can swap turns
    assert family.hh.balance(family.ben) == 5
    assert family.turn(trash) == family.ben


def test_rejecting_a_repeating_chore_makes_it_due_again(family: Family) -> None:
    trash = family.task(
        title="Trash",
        assignees=[family.ann, family.ben],
        assignment="rotating",
        due="2026-12-14",
        repeat="FREQ=WEEKLY",
        points=5,
        needs_approval=True,
    )
    completion = family.complete(trash, family.ann, family.wall_ann)
    assert (family.hh.get("tasks", trash)["due"], family.turn(trash)) == ("2026-12-21", family.ben)  # type: ignore[index]
    family.decide("completions", completion, "rejected", family.mom_phone)
    assert (family.hh.get("tasks", trash)["due"], family.turn(trash)) == ("2026-12-14", family.ann)  # type: ignore[index]
    # done properly this time; a later rejection of an older completion moves nothing
    redo = family.complete(trash, family.ann, family.wall_ann)
    family.clock.now += timedelta(weeks=1)
    family.complete(trash, family.ben, family.wall_ben)
    family.decide("completions", redo, "rejected", family.mom_phone)
    assert (family.hh.get("tasks", trash)["due"], family.turn(trash)) == ("2026-12-28", family.ann)  # type: ignore[index]
