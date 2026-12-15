"""Who is asking: Home Assistant users and automations as planner principals.

The panel, actions and to-do lists give an HA user the same rights: an admin
acts as ADMIN, anyone else as the member they are linked to (with that
member's rights, so a child's chores still wait for a parent). Automations
and scripts no user started act as SYSTEM.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.core import Context, HomeAssistant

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
