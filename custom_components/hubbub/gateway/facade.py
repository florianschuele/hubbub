"""The only door from the internet-facing gateway into Hubbub.

The gateway never sees the ``hass`` object. Everything it may do is listed
here: sync planner data as one member, learn about changes, report events,
and the lights and thermostats an admin picked for the phones (``HomeAccess``).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from ..domain import Change, Household, Principal, RequestError, Role, is_adult

# what the gateway offers besides the household's own features and modules
GATEWAY_FEATURES = ("push", "home")

EventSink = Callable[[str, dict[str, Any]], None]
IcsReader = Callable[[str], Awaitable[dict[str, Any]]]
FeedWriter = Callable[[str, str], str]  # (member_id, scope) -> .ics text


class HomeAccess(Protocol):
    """The picked lights, switches and thermostats (``home.HomeControl``).

    Raises ``home.HomeError`` (a ``ValueError`` would do as well) with an error
    code when an entity is not picked or the action does not fit it.
    """

    entity_ids: list[str]

    def things(self) -> list[dict[str, Any]]:
        """The picked entities and their states."""
        ...

    async def async_switch(self, entity_id: str, on: bool) -> None:
        """Switch a picked light or switch."""
        ...

    async def async_set_temperature(self, entity_id: str, temperature: float) -> None:
        """Set a picked thermostat."""
        ...

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call listener when a picked entity or the pick changed."""
        ...


class GatewayFacade:
    """Planner access scoped to paired devices."""

    def __init__(
        self,
        household: Household,
        household_name: str,
        emit: EventSink,
        read_ics: IcsReader | None = None,
        write_feed: FeedWriter | None = None,
        home: HomeAccess | None = None,
    ) -> None:
        """Wrap a household."""
        self._household = household
        self._emit = emit
        self._read_ics = read_ics
        self._write_feed = write_feed
        self._home = home
        self.household_name = household_name

    @property
    def cursor(self) -> int:
        """The household's current sequence number."""
        return self._household.seq

    def capabilities(self) -> list[str]:
        """What a phone may offer: the household's features, its modules, and the gateway's."""
        return [*self._household.capabilities(), *GATEWAY_FEATURES]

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
        response["capabilities"] = self.capabilities()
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
        """Call listener with the new cursor after every change.

        Also when no record changed but a module was switched: that gives the
        household a new sequence number too, so phones ask again.
        """
        told = self._household.seq

        def on_change(changes: list[Change]) -> None:
            nonlocal told
            if self._household.seq != told:
                told = self._household.seq
                listener(told)

        return self._household.subscribe(on_change)

    # -------------------------------------------------------------- home

    def home_things(self) -> list[dict[str, Any]]:
        """The lights and thermostats an admin picked for the phones (maybe none)."""
        return self._home.things() if self._home is not None else []

    async def home_act(
        self,
        member_id: str,
        device_id: str,
        entity_id: str,
        on: bool | None = None,
        temperature: float | None = None,
    ) -> None:
        """Switch or set one picked entity, as any member (adults and children alike).

        Only what an admin picked, and only switching and setting a temperature;
        reported as ``hubbub_home_action`` so it shows who did it.
        """
        if self._home is None:
            raise ValueError("unavailable")
        if on is not None:
            await self._home.async_switch(entity_id, on)
        elif temperature is not None:
            await self._home.async_set_temperature(entity_id, temperature)
        else:
            raise ValueError("invalid_request")
        self.emit(
            "hubbub_home_action",
            {
                "member_id": member_id,
                "device_id": device_id,
                "entity_id": entity_id,
                **({"on": on} if on is not None else {"temperature": temperature}),
            },
        )

    def subscribe_home(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call listener when a picked entity or the pick changed."""
        if self._home is None:
            return lambda: None
        return self._home.subscribe(listener)

    def emit(self, event: str, data: dict[str, Any]) -> None:
        """Report an event (forwarded to the HA event bus by the glue layer)."""
        self._emit(event, data)
