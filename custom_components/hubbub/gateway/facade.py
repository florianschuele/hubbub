"""The only door from the internet-facing gateway into Hubbub.

The gateway never sees the ``hass`` object. Everything it may do is listed
here: sync planner data as one member, learn about changes, and report events.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from ..domain import Change, Household, Principal, RequestError, Role, is_adult
from ..domain.schema import FEATURES

CAPABILITIES = [*FEATURES, "push"]

EventSink = Callable[[str, dict[str, Any]], None]
IcsReader = Callable[[str], Awaitable[dict[str, Any]]]
FeedWriter = Callable[[str, str], str]  # (member_id, scope) -> .ics text


class GatewayFacade:
    """Planner access scoped to paired devices."""

    def __init__(
        self,
        household: Household,
        household_name: str,
        emit: EventSink,
        read_ics: IcsReader | None = None,
        write_feed: FeedWriter | None = None,
    ) -> None:
        """Wrap a household."""
        self._household = household
        self._emit = emit
        self._read_ics = read_ics
        self._write_feed = write_feed
        self.household_name = household_name

    @property
    def cursor(self) -> int:
        """The household's current sequence number."""
        return self._household.seq

    def member_exists(self, member_id: str) -> bool:
        """Whether the member still exists (devices and feeds belong to adults and children)."""
        return self._household.get("members", member_id) is not None

    def feed_ics(self, member_id: str, scope: str) -> str:
        """The calendar feed of a member (written by feed.build)."""
        if self._write_feed is None:
            raise RuntimeError("no feed writer")
        return self._write_feed(member_id, scope)

    @staticmethod
    def principal(member_id: str) -> Principal:
        """Who a phone of this member is: the member, as with their own HA login.

        Never an admin. Whether it counts as an adult is not part of it: the
        rules look up the member's kind with every request
        (``rules.is_adult``), so a member changed to a child has a child's
        rights from the next request on, and a child's phone never approves.
        """
        return Principal(Role.MEMBER, member_id)

    def is_adult(self, member_id: str) -> bool:
        """Whether a phone of this member counts as an adult right now."""
        return is_adult(self._household, self.principal(member_id))

    def sync(self, member_id: str, cursor: int | None, ops: list[Any]) -> dict[str, Any]:
        """One sync round trip as this member (never as admin)."""
        response = self._household.sync(cursor, ops, self.principal(member_id))
        response["capabilities"] = CAPABILITIES
        return response

    def apply(self, member_id: str, ops: list[Any]) -> dict[str, Any]:
        """Only apply operations as this member, without pulling changes."""
        if len(ops) > 10:
            raise RequestError("too_many_ops")
        results = self._household.apply(ops, self.principal(member_id))
        return {"results": [r.as_dict() for r in results]}

    async def read_ics(self, text: str) -> dict[str, Any]:
        """The events of an .ics file, to import (see ics.drafts); writes nothing.

        Raises ValueError with a code when the text is not a calendar.
        """
        if self._read_ics is None:
            raise ValueError("unavailable")
        result = await self._read_ics(text)
        for draft in result["events"]:
            draft["known"] = self._household.known("events", draft["id"])
        return result

    def subscribe(self, listener: Callable[[int], None]) -> Callable[[], None]:
        """Call listener with the new cursor after every change."""

        def on_change(changes: list[Change]) -> None:
            if changes:
                listener(self._household.seq)

        return self._household.subscribe(on_change)

    def emit(self, event: str, data: dict[str, Any]) -> None:
        """Report an event (forwarded to the HA event bus by the glue layer)."""
        self._emit(event, data)
