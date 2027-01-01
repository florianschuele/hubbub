"""Collection-specific rules: who may do what, and what follows from it.

The household applies operations generically (validate, merge, store). For
some collections that is not enough: completing a chore credits points and
moves the chore to its next date and assignee; approving a reward spends
points. Those consequences are computed here, on the server, so a client can
never award itself points. Clients only *ask* (create a completion or a
redemption); the server decides.

Who counts as an adult (may approve, may act for others):

* HA admins in the panel and Home Assistant itself;
* HA users and paired phones linked to an adult member. A child's phone acts
  as the child (``Role.MEMBER``, like the child's own HA login), and the
  member's kind is looked up with every request, never remembered;
* the wall tablet while an adult is selected there, but only if that adult
  has a PIN (otherwise a child could just tap the parent's avatar).

An ESP32 display (``Role.SCREEN``) has no PIN entry and is never an adult.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import TYPE_CHECKING, Any

from . import agenda, recurrence
from .schema import Rejected, Role

if TYPE_CHECKING:
    from .household import Change, Household, Principal


def is_adult(household: Household, principal: Principal) -> bool:
    """Whether the principal may approve and act for other members."""
    if principal.role in (Role.ADMIN, Role.SYSTEM):
        return True
    if principal.member_id is None or principal.role is Role.SCREEN:
        return False
    member = household.get("members", principal.member_id)
    if member is None or member["kind"] != "adult":
        return False
    if principal.role is Role.DISPLAY:
        return bool(member.get("has_pin"))
    return True


def _may_act_for(household: Household, principal: Principal, member_id: str) -> bool:
    return principal.member_id == member_id or is_adult(household, principal)


class Rules:
    """Hooks for one collection; the defaults allow everything."""

    def check_put(
        self,
        household: Household,
        existing: Mapping[str, Any] | None,
        values: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        """Validate a put; may add server-derived values. Raise Rejected to refuse."""
        return values

    def after_put(
        self,
        household: Household,
        record: dict[str, Any],
        previous: Mapping[str, Any] | None,
        principal: Principal,
        changes: list[Change],
    ) -> None:
        """Apply consequences of a stored put (``previous`` is None on create)."""

    def check_delete(
        self, household: Household, record: Mapping[str, Any], principal: Principal
    ) -> None:
        """Raise Rejected to refuse a delete."""

    def after_delete(
        self, household: Household, previous: Mapping[str, Any], changes: list[Change]
    ) -> None:
        """Apply consequences of a delete (also for cascaded deletes)."""


def _merged(existing: Mapping[str, Any] | None, values: Mapping[str, Any], key: str) -> Any:
    if key in values:
        return values[key]
    return None if existing is None else existing.get(key)


def _sets(existing: Mapping[str, Any] | None, values: Mapping[str, Any], *keys: str) -> bool:
    """Whether a put gives one of these fields a new value (a new record gives them all)."""
    return existing is None or any(k in values and values[k] != existing.get(k) for k in keys)


def _own(record: Mapping[str, Any], principal: Principal) -> bool:
    """Whether the principal is the member who made the record; nobody's record is nobody's own."""
    return principal.member_id is not None and record.get("created_by") == principal.member_id


class MemberRules(Rules):
    """Removing a member takes them out of every task, event and meal."""

    def after_delete(
        self, household: Household, previous: Mapping[str, Any], changes: list[Change]
    ) -> None:
        member_id = previous["id"]
        for task in household.records("tasks"):
            if member_id in (task["assignees"] or []):
                assignees = [a for a in task["assignees"] if a != member_id]
                household.update("tasks", task["id"], {"assignees": assignees}, changes)
                TaskRules.fix_turn(household, household.get("tasks", task["id"]), changes)
        for event in household.records("events"):
            if member_id in (event["participants"] or []):
                participants = [p for p in event["participants"] if p != member_id]
                household.update("events", event["id"], {"participants": participants}, changes)
        for calendar in household.records("external_calendars"):
            if calendar["member_id"] == member_id:
                household.update("external_calendars", calendar["id"], {"member_id": None}, changes)
        for meal in household.records("meals"):
            if meal["cook"] == member_id:
                household.update("meals", meal["id"], {"cook": None}, changes)
        _cancel_requests(household, "member_id", member_id, changes)


class RewardRules(Rules):
    """Removing a reward withdraws the open requests for it."""

    def after_delete(
        self, household: Household, previous: Mapping[str, Any], changes: list[Change]
    ) -> None:
        _cancel_requests(household, "reward_id", previous["id"], changes)


def _cancel_requests(household: Household, key: str, value: str, changes: list[Change]) -> None:
    """Withdraw open reward requests that nobody can decide any more."""
    for request in household.records("redemptions"):
        if request[key] == value and request["status"] == "requested":
            household.update("redemptions", request["id"], {"status": "cancelled"}, changes)


class ShoppingItemRules(Rules):
    """Who put an item on the list, also when a bought one goes back on it.

    A new item gets ``added_by`` from the household (the acting member).
    Ticking a bought item off again is putting it on the list once more, so it
    then names whoever did that, or nobody (Home Assistant, a display nobody
    said who was at).
    """

    def check_put(
        self,
        household: Household,
        existing: Mapping[str, Any] | None,
        values: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        if (
            existing is not None
            and existing.get("checked")
            and values.get("checked") is False
            and "added_by" not in values
        ):
            values["added_by"] = principal.member_id
        return values


class EventRules(Rules):
    """Start and end fit together; changed occurrences point at a series."""

    def check_put(
        self,
        household: Household,
        existing: Mapping[str, Any] | None,
        values: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        start, end = _merged(existing, values, "start"), _merged(existing, values, "end")
        if start is not None and end is not None:
            if agenda.is_all_day(start) != agenda.is_all_day(end):
                raise Rejected("invalid:end")
            if end < start or (agenda.is_all_day(start) and end == start):
                raise Rejected("invalid:end")
        rule = _merged(existing, values, "rrule")
        if start is not None and rule:
            if not agenda.FIRST_YEAR <= int(start[:4]) <= agenda.LAST_YEAR:
                raise Rejected("invalid:start")  # a series from year 1 is all expansion
            try:
                agenda.check_series(rule, start)
            except ValueError:
                # a day the rule takes from the start that its months lack
                raise Rejected("invalid:rrule") from None
        parent_id = _merged(existing, values, "recurrence_of")
        recurrence_id = _merged(existing, values, "recurrence_id")
        if (parent_id is None) != (recurrence_id is None):
            raise Rejected("required:recurrence_id" if parent_id else "required:recurrence_of")
        if parent_id is not None:
            parent = household.get("events", parent_id)
            if parent is None or not parent["rrule"] or parent["recurrence_of"]:
                raise Rejected("invalid_ref:recurrence_of")
            if _merged(existing, values, "rrule"):
                raise Rejected("invalid:rrule")
            if agenda.is_all_day(recurrence_id) != agenda.is_all_day(parent["start"]):
                raise Rejected("invalid:recurrence_id")
        return values


def _check_turn(household: Household, task: Mapping[str, Any], member_id: str) -> None:
    """Rules for a non-adult ticking off a repeating chore.

    Each occurrence counts once: the one due now (or the next one, a little
    early), but not the ones after it, which checking off moves on to. And a
    rotating chore is done by whoever's turn it is.
    """
    if task["due"] > household.today().isoformat() and any(
        c["task_id"] == task["id"]
        and c["status"] != "rejected"
        and (c["due"] or "") >= household.today().isoformat()
        for c in household.records("completions")
    ):
        raise Rejected("not_due")  # this period's occurrence is done
    current = task["current_assignee"]
    if task["assignment"] == "rotating" and current is not None and member_id != current:
        raise Rejected("not_your_turn")


def _moved_on_by(household: Household, task: Mapping[str, Any], record: Mapping[str, Any]) -> bool:
    """Whether checking off ``record`` is what moved ``task`` to its due date.

    Not if a later occurrence has been checked off since (that one moved it).
    """
    if record["due"] is None:  # checked off while it was a one-off task
        return False
    return task["due"] > record["due"] and not any(
        c["task_id"] == task["id"]
        and c["id"] != record["id"]
        and c["status"] != "rejected"
        and (c["due"] or "") >= record["due"]
        for c in household.records("completions")
    )


def _own_plain_task(task: Mapping[str, Any], principal: Principal) -> bool:
    """A task without points or approval that this principal created."""
    return (
        principal.member_id is not None
        and task.get("created_by") == principal.member_id
        and not task.get("points")
        and not task.get("needs_approval")
    )


class TaskRules(Rules):
    """Repeat rules need a due date; rotating tasks always know whose turn it is.

    Chores with points are set up by adults. Anyone else (a child with a Home
    Assistant login, an HA user who is no member) may plan only their own
    tasks without points, so nobody can award themselves points.
    """

    def check_put(
        self,
        household: Household,
        existing: Mapping[str, Any] | None,
        values: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        if not is_adult(household, principal):
            if existing is not None and not _own_plain_task(existing, principal):
                raise Rejected("adults_only")
            if values.get("points") or values.get("needs_approval"):
                raise Rejected("adults_only")
        if (
            values.get("hof_group") is not None
            and _sets(existing, values, "hof_group")
            and "hof" not in household.modules
        ):
            raise Rejected("module_off")  # tasks are always there, the Hof's animals are not
        if _merged(existing, values, "repeat") and not _merged(existing, values, "due"):
            raise Rejected("required:due")
        return values

    def check_delete(
        self, household: Household, record: Mapping[str, Any], principal: Principal
    ) -> None:
        # deleting also removes the completions, the history adults decide on
        if not is_adult(household, principal) and not _own_plain_task(record, principal):
            raise Rejected("adults_only")

    def after_put(
        self,
        household: Household,
        record: dict[str, Any],
        previous: Mapping[str, Any] | None,
        principal: Principal,
        changes: list[Change],
    ) -> None:
        self.fix_turn(household, record, changes)

    @staticmethod
    def fix_turn(
        household: Household, task: Mapping[str, Any] | None, changes: list[Change]
    ) -> None:
        """Keep ``current_assignee`` consistent with assignment and assignees."""
        if task is None:
            return
        assignees = task["assignees"] or []
        current = task["current_assignee"]
        if task["assignment"] == "rotating" and assignees:
            if current not in assignees:
                household.update("tasks", task["id"], {"current_assignee": assignees[0]}, changes)
        elif current is not None:
            household.update("tasks", task["id"], {"current_assignee": None}, changes)


def _award(
    household: Household,
    member_id: str,
    delta: int,
    reason: str,
    ref_id: str,
    by: str | None,
    changes: list[Change],
) -> None:
    if delta:
        household.create(
            "points",
            {"member_id": member_id, "delta": delta, "reason": reason, "ref_id": ref_id, "by": by},
            changes,
        )


class CompletionRules(Rules):
    """Completing a task, and approving or rejecting a completion."""

    def check_put(
        self,
        household: Household,
        existing: Mapping[str, Any] | None,
        values: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        if existing is not None:
            return self._check_decision(household, existing, values, principal)

        if values.get("status") is not None:
            raise Rejected("read_only:status")
        task = household.get("tasks", values["task_id"]) if values.get("task_id") else None
        if task is None:
            raise Rejected("required:task_id")
        member_id = values.get("member_id")
        if member_id is None:
            raise Rejected("required:member_id")
        if not _may_act_for(household, principal, member_id):
            raise Rejected("forbidden")
        assignees = task["assignees"] or []
        # with names, only they ("whoever is first" among them); without, anyone
        if assignees and member_id not in assignees:
            raise Rejected("not_assignee")
        adult = is_adult(household, principal)
        if task["repeat"]:
            # Recurring: the client names the occurrence it saw. If someone else
            # completed it in the meantime, the task has moved on.
            if values.get("due") != task["due"]:
                raise Rejected("already_done")
            if not adult:
                _check_turn(household, task, member_id)
        elif task["done"]:
            raise Rejected("already_done")

        approved = not task["needs_approval"] or adult
        return {
            **values,
            "due": task["due"],
            "status": "approved" if approved else "pending",
            "points": task["points"] or 0,
            "decided_by": principal.member_id if task["needs_approval"] and adult else None,
        }

    def _check_decision(
        self,
        household: Household,
        existing: Mapping[str, Any],
        values: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        if set(values) - {"status"}:
            raise Rejected("read_only")
        new = values.get("status", existing["status"])
        if new == existing["status"]:
            return {}
        if not is_adult(household, principal):
            raise Rejected("forbidden")
        allowed = {("pending", "approved"), ("pending", "rejected"), ("approved", "rejected")}
        if (existing["status"], new) not in allowed:
            raise Rejected("invalid_transition")
        return {"status": new, "decided_by": principal.member_id}

    def after_put(
        self,
        household: Household,
        record: dict[str, Any],
        previous: Mapping[str, Any] | None,
        principal: Principal,
        changes: list[Change],
    ) -> None:
        member_id, points, by = record["member_id"], record["points"] or 0, record["decided_by"]
        if previous is None:
            self._advance(household, record["task_id"], changes)
            if record["status"] == "approved":
                _award(household, member_id, points, "task", record["id"], by, changes)
            return
        if previous["status"] == record["status"]:
            return
        if record["status"] == "approved":
            _award(household, member_id, points, "task", record["id"], by, changes)
        elif record["status"] == "rejected":
            if previous["status"] == "approved":
                _award(household, member_id, -points, "reversal", record["id"], by, changes)
            task = household.get("tasks", record["task_id"])
            if task is None:
                return
            if not task["repeat"]:
                household.update("tasks", task["id"], {"done": False}, changes)
            elif _moved_on_by(household, task, record):
                # the occurrence is not done after all: it is due again, and
                # it is still the same person's turn
                update: dict[str, Any] = {"due": record["due"]}
                if task["assignment"] == "rotating" and member_id in (task["assignees"] or []):
                    update["current_assignee"] = member_id
                household.update("tasks", task["id"], update, changes)

    @staticmethod
    def _advance(household: Household, task_id: str, changes: list[Change]) -> None:
        task = household.get("tasks", task_id)
        if task is None:
            return
        if not task["repeat"]:
            household.update("tasks", task_id, {"done": True}, changes)
            return
        rule = recurrence.parse(task["repeat"])
        due = rule.next_due(date.fromisoformat(task["due"]), household.today())
        update: dict[str, Any] = {"due": due.isoformat()}
        assignees = task["assignees"] or []
        if task["assignment"] == "rotating" and assignees:
            current = task["current_assignee"]
            index = assignees.index(current) if current in assignees else -1
            update["current_assignee"] = assignees[(index + 1) % len(assignees)]
        household.update("tasks", task_id, update, changes)

    def check_delete(
        self, household: Household, record: Mapping[str, Any], principal: Principal
    ) -> None:
        # History is kept; a wrong completion is rejected, not deleted.
        raise Rejected("forbidden")


class RedemptionRules(Rules):
    """Asking for a reward, and deciding on the request."""

    def check_put(
        self,
        household: Household,
        existing: Mapping[str, Any] | None,
        values: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        if existing is not None:
            return self._check_decision(household, existing, values, principal)

        if values.get("status") is not None:
            raise Rejected("read_only:status")
        reward = household.get("rewards", values["reward_id"]) if values.get("reward_id") else None
        if reward is None or reward["active"] is False:
            raise Rejected("unavailable")
        member_id = values.get("member_id")
        if member_id is None:
            raise Rejected("required:member_id")
        if not _may_act_for(household, principal, member_id):
            raise Rejected("forbidden")
        cost = reward["cost"]
        if household.balance(member_id) - household.reserved(member_id) < cost:
            raise Rejected("insufficient_points")
        adult = is_adult(household, principal)
        return {
            **values,
            "status": "approved" if adult else "requested",
            "cost": cost,
            "decided_by": principal.member_id if adult else None,
        }

    def _check_decision(
        self,
        household: Household,
        existing: Mapping[str, Any],
        values: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        if set(values) - {"status"}:
            raise Rejected("read_only")
        new = values.get("status", existing["status"])
        if new == existing["status"]:
            return {}
        if existing["status"] != "requested":
            raise Rejected("invalid_transition")
        if new == "cancelled":
            if not _may_act_for(household, principal, existing["member_id"]):
                raise Rejected("forbidden")
            return {"status": new}
        if not is_adult(household, principal):
            raise Rejected("forbidden")
        if new == "approved" and household.balance(existing["member_id"]) < existing["cost"]:
            raise Rejected("insufficient_points")
        return {"status": new, "decided_by": principal.member_id}

    def after_put(
        self,
        household: Household,
        record: dict[str, Any],
        previous: Mapping[str, Any] | None,
        principal: Principal,
        changes: list[Change],
    ) -> None:
        if record["status"] == "approved" and (
            previous is None or previous["status"] != "approved"
        ):
            _award(
                household,
                record["member_id"],
                -record["cost"],
                "reward",
                record["id"],
                record["decided_by"],
                changes,
            )

    def check_delete(
        self, household: Household, record: Mapping[str, Any], principal: Principal
    ) -> None:
        raise Rejected("forbidden")


class ExternalCalendarRules(Rules):
    """Each source needs its own key: an entity, a region, or (set by the server) a URL."""

    def check_put(
        self,
        household: Household,
        existing: Mapping[str, Any] | None,
        values: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        source = _merged(existing, values, "source") or "entity"
        if source == "entity":
            entity_id = _merged(existing, values, "entity_id")
            if not isinstance(entity_id, str) or not entity_id.startswith("calendar."):
                raise Rejected("invalid:entity_id")
        elif source in ("school_holidays", "public_holidays") and not _merged(
            existing, values, "region"
        ):
            raise Rejected("invalid:region")
        return values


class HofPlanRules(Rules):
    """Seasons, crops and jobs are the plan: adults write it, everyone reads it."""

    def check_put(
        self,
        household: Household,
        existing: Mapping[str, Any] | None,
        values: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        if not is_adult(household, principal):
            raise Rejected("forbidden")
        season_id = _merged(existing, values, "season_id")
        if existing is not None and season_id != existing.get("season_id"):
            raise Rejected("read_only:season_id")  # a crop or job stays in its season
        crop_id = _merged(existing, values, "crop_id")
        if crop_id is not None:
            crop = household.get("hof_crops", crop_id)
            if crop is None or crop["season_id"] != season_id:
                raise Rejected("invalid_ref:crop_id")
            if _merged(existing, values, "group_id") is not None:
                raise Rejected("invalid:group_id")  # about a crop or about animals, not both
        shopping = values.get("shopping")
        if shopping is not None and not _is_shopping(shopping):
            raise Rejected("invalid:shopping")
        low, high = _merged(existing, values, "yield_min"), _merged(existing, values, "yield_max")
        if low is not None and high is not None and high < low:
            raise Rejected("invalid:yield_max")
        return values

    def check_delete(
        self, household: Household, record: Mapping[str, Any], principal: Principal
    ) -> None:
        if not is_adult(household, principal):
            raise Rejected("forbidden")


class HofJobRules(HofPlanRules):
    """A tick says which crop it was about, so it follows its job to another crop."""

    def after_put(
        self,
        household: Household,
        record: dict[str, Any],
        previous: Mapping[str, Any] | None,
        principal: Principal,
        changes: list[Change],
    ) -> None:
        if previous is None or previous["crop_id"] == record["crop_id"]:
            return
        for entry in household.records("hof_log"):
            if entry["job_id"] == record["id"]:
                household.update("hof_log", entry["id"], {"crop_id": record["crop_id"]}, changes)


class HofAreaRules(Rules):
    """Plots and their areas are part of the plan: an adult's.

    Areas nest one level deep: beds and runs lie in a block, and a block
    lies in nothing. So there are no circles, and deleting a block never
    goes deeper than its beds.
    """

    def check_put(
        self,
        household: Household,
        existing: Mapping[str, Any] | None,
        values: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        if not is_adult(household, principal):
            raise Rejected("forbidden")
        plot_id = _merged(existing, values, "plot_id")
        if existing is not None and plot_id != existing.get("plot_id"):
            raise Rejected("read_only:plot_id")  # an area stays on its plot
        if values.get("outline") is not None and not _is_points(values["outline"]):
            raise Rejected("invalid:outline")
        if values.get("shape") is not None and not _is_shape(values["shape"]):
            raise Rejected("invalid:shape")
        parent_id = _merged(existing, values, "parent_id")
        kind = _merged(existing, values, "kind")
        if parent_id is not None:
            parent = household.get("hof_areas", parent_id)
            if (
                parent is None
                or parent["plot_id"] != plot_id
                or parent["kind"] != "block"
                or kind == "block"
            ):
                raise Rejected("invalid_ref:parent_id")
        if (
            existing is not None
            and existing.get("kind") == "block"
            and kind != "block"
            and any(a["parent_id"] == existing["id"] for a in household.records("hof_areas"))
        ):
            raise Rejected("invalid:kind")  # what holds beds stays a block
        return values

    def check_delete(
        self, household: Household, record: Mapping[str, Any], principal: Principal
    ) -> None:
        if not is_adult(household, principal):
            raise Rejected("forbidden")

    def after_delete(
        self, household: Household, record: Mapping[str, Any], changes: list[Change]
    ) -> None:
        """An area that is gone is no place for animals: groups and moves forget it."""
        gone = record["id"]
        for group in household.records("hof_groups"):
            if gone in (group["areas"] or []):
                kept = [a for a in group["areas"] if a != gone]
                household.update("hof_groups", group["id"], {"areas": kept or None}, changes)
        for move in household.records("hof_moves"):
            if gone in (move["areas"] or []):
                kept = [a for a in move["areas"] if a != gone]
                household.update("hof_moves", move["id"], {"areas": kept}, changes)


class HofGroupRules(Rules):
    """Which animals there are is part of the plan: an adult's."""

    def check_put(
        self,
        household: Household,
        existing: Mapping[str, Any] | None,
        values: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        if not is_adult(household, principal):
            raise Rejected("forbidden")
        return values

    def check_delete(
        self, household: Household, record: Mapping[str, Any], principal: Principal
    ) -> None:
        if not is_adult(household, principal):
            raise Rejected("forbidden")

    def after_delete(
        self, household: Household, record: Mapping[str, Any], changes: list[Change]
    ) -> None:
        """The chores that were for a group stay chores, for no group."""
        for task in household.records("tasks"):
            if task.get("hof_group") == record["id"]:
                household.update("tasks", task["id"], {"hof_group": None}, changes)


class HofMoveRules(Rules):
    """Moving the animals is everyone's job; a move says where, and stays what it was."""

    def check_put(
        self,
        household: Household,
        existing: Mapping[str, Any] | None,
        values: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        if existing is not None:
            if not is_adult(household, principal):
                raise Rejected("forbidden")
            if "group_id" in values and values["group_id"] != existing["group_id"]:
                raise Rejected("read_only:group_id")
        # (a move whose areas were all deleted since keeps its day, and stays editable)
        if _sets(existing, values, "areas") and not values.get("areas"):
            raise Rejected("required:areas")
        return values

    def check_delete(
        self, household: Household, record: Mapping[str, Any], principal: Principal
    ) -> None:
        if not is_adult(household, principal) and not _own(record, principal):
            raise Rejected("forbidden")


class HofPlantingRules(Rules):
    """What is in a bed: a crop of the same season or a label, within the bed's length.

    Where it lies is checked when it is put there. A bed that is made
    shorter afterwards does not make its plantings uneditable: they are
    drawn as far as the bed goes, until someone moves them.
    """

    def check_put(
        self,
        household: Household,
        existing: Mapping[str, Any] | None,
        values: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        if not is_adult(household, principal):
            raise Rejected("forbidden")
        season_id = _merged(existing, values, "season_id")
        if existing is not None and season_id != existing["season_id"]:
            raise Rejected("read_only:season_id")
        crop_id = _merged(existing, values, "crop_id")
        if crop_id is not None:
            crop = household.get("hof_crops", crop_id)
            if crop is None or crop["season_id"] != season_id:
                raise Rejected("invalid_ref:crop_id")
        elif not (_merged(existing, values, "label") or "").strip():
            raise Rejected("required:label")
        if not _sets(existing, values, "area_id", "from_m", "to_m"):
            return values
        area = household.get("hof_areas", _merged(existing, values, "area_id"))
        if area is None or area["kind"] != "bed":
            raise Rejected("invalid_ref:area_id")
        start, end = _merged(existing, values, "from_m"), _merged(existing, values, "to_m")
        if (start is None) != (end is None):
            raise Rejected("invalid:to_m")
        if start is not None and end is not None:
            length = area["length_m"]
            if start >= end or length is None or end > length:
                raise Rejected("invalid:to_m")
        return values

    def check_delete(
        self, household: Household, record: Mapping[str, Any], principal: Principal
    ) -> None:
        if not is_adult(household, principal):
            raise Rejected("forbidden")


def _is_metres(value: Any, *, positive: bool = False) -> bool:
    """A place or a size on a site plan: a number of metres within ten kilometres."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    return (0 < value <= 10_000) if positive else (-10_000 <= value <= 10_000)


def _is_points(value: Any) -> bool:
    """[[x, y], ...]: the corners of an outline, three to sixty of them."""
    return (
        isinstance(value, list)
        and 3 <= len(value) <= 60
        and all(
            isinstance(point, list) and len(point) == 2 and all(_is_metres(n) for n in point)
            for point in value
        )
    )


def _is_shape(value: Any) -> bool:
    """Where an area lies on the plan: a rectangle, a circle or an outline."""
    if not isinstance(value, dict):
        return False
    match sorted(value):
        case ["h", "w", "x", "y"]:
            return (
                _is_metres(value["x"])
                and _is_metres(value["y"])
                and _is_metres(value["w"], positive=True)
                and _is_metres(value["h"], positive=True)
            )
        case ["cx", "cy", "radius"]:
            return (
                _is_metres(value["cx"])
                and _is_metres(value["cy"])
                and _is_metres(value["radius"], positive=True)
            )
        case ["points"]:
            return _is_points(value["points"])
    return False


def _is_shopping(value: Any) -> bool:
    """[{"name": "Vlies", "quantity": "10 m"}]: names up to 120, quantities up to 60 characters."""
    if not isinstance(value, list) or len(value) > 60:
        return False
    for item in value:
        if not isinstance(item, dict) or not set(item) <= {"name", "quantity"}:
            return False
        name, quantity = item.get("name"), item.get("quantity")
        if not isinstance(name, str) or not 0 < len(name) <= 120:
            return False
        if quantity is not None and (not isinstance(quantity, str) or len(quantity) > 60):
            return False
    return True


class HofLogRules(Rules):
    """The diary: everyone ticks off, notes and harvests; only adults undo for others.

    An entry says what it is about and never changes its mind: a tick names
    its job, a harvest its crop and the amount. A note that came with the
    plan is part of the plan, so an adult's.
    """

    def check_put(
        self,
        household: Household,
        existing: Mapping[str, Any] | None,
        values: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        adult = is_adult(household, principal)
        if existing is not None:
            if not adult and not _own(existing, principal):
                raise Rejected("forbidden")
            for name in ("season_id", "kind", "job_id", "group_id"):
                if name in values and values[name] != existing[name]:
                    raise Rejected(f"read_only:{name}")
        kind = _merged(existing, values, "kind")
        season_id = _merged(existing, values, "season_id")
        job_id, crop_id = _merged(existing, values, "job_id"), _merged(existing, values, "crop_id")
        if kind == "plan" and not adult:
            raise Rejected("forbidden")
        if kind in ("done", "skipped"):
            job = household.get("hof_jobs", job_id) if job_id else None
            if job is None or job["season_id"] != season_id or job["kind"] == "harvest":
                raise Rejected("invalid_ref:job_id")
            # the crop a tick is about is its job's: never a client's word
            values["crop_id"] = job["crop_id"]
        elif job_id is not None:
            raise Rejected("invalid:job_id")
        group_id = _merged(existing, values, "group_id")
        if kind == "harvest":
            # of a crop or from a group of animals: one of the two
            if (crop_id is None) == (group_id is None):
                raise Rejected("required:crop_id" if crop_id is None else "invalid:group_id")
            if _merged(existing, values, "amount") is None:
                raise Rejected("required:amount")
        elif group_id is not None:
            raise Rejected("invalid:group_id")
        if kind in ("note", "plan") and not (_merged(existing, values, "text") or "").strip():
            raise Rejected("required:text")
        if crop_id is not None and kind not in ("done", "skipped"):
            crop = household.get("hof_crops", crop_id)
            if crop is None or crop["season_id"] != season_id:
                raise Rejected("invalid_ref:crop_id")
        return values

    def check_delete(
        self, household: Household, record: Mapping[str, Any], principal: Principal
    ) -> None:
        if is_adult(household, principal):
            return
        if record["kind"] == "plan" or not _own(record, principal):
            raise Rejected("forbidden")


RULES: dict[str, Rules] = {
    "external_calendars": ExternalCalendarRules(),
    "hof_seasons": HofPlanRules(),
    "hof_crops": HofPlanRules(),
    "hof_jobs": HofJobRules(),
    "hof_log": HofLogRules(),
    "hof_plots": HofAreaRules(),
    "hof_areas": HofAreaRules(),
    "hof_plantings": HofPlantingRules(),
    "hof_groups": HofGroupRules(),
    "hof_moves": HofMoveRules(),
    "members": MemberRules(),
    "rewards": RewardRules(),
    "shopping_items": ShoppingItemRules(),
    "events": EventRules(),
    "tasks": TaskRules(),
    "completions": CompletionRules(),
    "redemptions": RedemptionRules(),
}


def responsible(task: Mapping[str, Any], member_id: str) -> bool:
    """Whether a task is on this member's plate."""
    assignees = task["assignees"] or []
    match task["assignment"]:
        case "rotating" if assignees:
            return bool(task["current_assignee"] == member_id)
        case "open":
            return not assignees or member_id in assignees
    return member_id in assignees


def open_tasks(household: Household, member_id: str) -> list[dict[str, Any]]:
    """Tasks the member should do today or should have done already."""
    today = household.today().isoformat()
    return [
        t
        for t in household.records("tasks")
        if not t["done"] and (t["due"] is None or t["due"] <= today) and responsible(t, member_id)
    ]
