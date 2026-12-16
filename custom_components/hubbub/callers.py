"""Who is asking: Home Assistant users and automations as planner principals.

The panel, actions and to-do lists give an HA user the same rights: an admin
acts as ADMIN, anyone else as the member they are linked to (with that
member's rights, so a child's chores still wait for a parent). Actions no
user started (automations, scripts) act as SYSTEM; entities decide for
themselves (``CallerAware.caller``).
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import TYPE_CHECKING

from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.helpers.entity import Entity

from .domain import SYSTEM, Household, Principal, Role

if TYPE_CHECKING:
    from homeassistant.auth.models import User


def principal_for_user(household: Household, user: User) -> Principal:
    """Map an HA user to a planner principal."""
    member_id = next(
        (m["id"] for m in household.records("members") if m.get("ha_user_id") == user.id),
        None,
    )
    return Principal(Role.ADMIN if user.is_admin else Role.MEMBER, member_id)


async def principal_for_context(
    hass: HomeAssistant, household: Household, context: Context | None
) -> Principal:
    """The user behind an action or entity call; without one, Home Assistant itself."""
    if context is None or context.user_id is None:
        return SYSTEM
    user = await hass.auth.async_get_user(context.user_id)
    if user is None:  # removed meanwhile: no rights beyond a plain member's
        return Principal(Role.MEMBER)
    return principal_for_user(household, user)


# The caller of the entity method running in this task. Home Assistant sets
# an entity's context in the same task just before it calls the entity for an
# action; Assist, voice satellites and the to-do card's "move" call the entity
# directly, in tasks of their own, and must not inherit an earlier caller.
# The value is a one-item list: Home Assistant runs the entity method in a
# child task, which sees the same list, so using it up there empties it for
# the task that called too.
_CALLER: ContextVar[list[tuple[str, Context]] | None] = ContextVar("hubbub_caller", default=None)


class CallerAware(Entity):
    """An entity whose methods can tell who called them right now."""

    @callback
    def async_set_context(self, context: Context) -> None:
        """Home Assistant is about to call this entity on behalf of ``context``."""
        super().async_set_context(context)
        _CALLER.set([(self.entity_id, context)])

    async def caller(self, household: Household, without_user: Principal) -> Principal:
        """Who is calling this entity in this task.

        ``without_user`` when no action called it (Assist, a voice satellite)
        or when the action was not started by a user (an automation). Ask
        once per call: the answer is used up.
        """
        cell = _CALLER.get()
        current = cell.pop() if cell else None  # used up: the next call may be Assist
        if current is None or current[0] != self.entity_id or current[1].user_id is None:
            return without_user
        return await principal_for_context(self.hass, household, current[1])
