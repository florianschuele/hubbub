"""The only door from the internet-facing gateway into Hubbub.

The gateway never sees the ``hass`` object. Everything it may do is listed
here: sync planner data as one member, learn about changes, and report events.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..domain import Change, Household, Principal, RequestError, Role

CAPABILITIES = ["members", "shopping", "tasks", "points", "calendar", "push"]

EventSink = Callable[[str, dict[str, Any]], None]


class GatewayFacade:
    """Planner access scoped to paired devices."""

    def __init__(self, household: Household, household_name: str, emit: EventSink) -> None:
        """Wrap a household."""
        self._household = household
        self._emit = emit
        self.household_name = household_name

    @property
    def cursor(self) -> int:
        """The household's current sequence number."""
        return self._household.seq

    def is_adult_member(self, member_id: str) -> bool:
        """Devices may only belong to adult members."""
        member = self._household.get("members", member_id)
        return member is not None and member["kind"] == "adult"

    def sync(self, member_id: str, cursor: int | None, ops: list[Any]) -> dict[str, Any]:
        """One sync round trip as this member (never as admin)."""
        response = self._household.sync(cursor, ops, Principal(Role.MEMBER, member_id))
        response["capabilities"] = CAPABILITIES
        return response

    def apply(self, member_id: str, ops: list[Any]) -> dict[str, Any]:
        """Only apply operations as this member, without pulling changes."""
        if len(ops) > 10:
            raise RequestError("too_many_ops")
        results = self._household.apply(ops, Principal(Role.MEMBER, member_id))
        return {"results": [r.as_dict() for r in results]}

    def subscribe(self, listener: Callable[[int], None]) -> Callable[[], None]:
        """Call listener with the new cursor after every change."""

        def on_change(changes: list[Change]) -> None:
            if changes:
                listener(self._household.seq)

        return self._household.subscribe(on_change)

    def emit(self, event: str, data: dict[str, Any]) -> None:
        """Report an event (forwarded to the HA event bus by the glue layer)."""
        self._emit(event, data)
