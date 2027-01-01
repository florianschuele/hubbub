"""Actions for automations and scripts.

Members can be given by ID or by name (case-insensitive), tasks by ID or by
title, so automations stay readable.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .callers import principal_for_context
from .const import DOMAIN
from .domain import Household, Principal, Rejected, is_adult, meals, new_ulid
from .notifier import Notifier, notifier_of

SERVICE_ADD_TASK = "add_task"
SERVICE_COMPLETE_TASK = "complete_task"
SERVICE_ADJUST_POINTS = "adjust_points"
SERVICE_NOTIFY = "notify"
SERVICE_SEND_DIGEST = "send_digest"
SERVICE_PLAN_MEAL = "plan_meal"
SERVICE_ADD_INGREDIENTS = "add_ingredients_to_list"
VIEWS = ("today", "calendar", "tasks", "meals", "shopping", "more", "hof")

ADD_TASK_SCHEMA = vol.Schema(
    {
        vol.Required("title"): cv.string,
        vol.Optional("assignees"): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional("due"): cv.date,
        vol.Optional("points"): vol.All(vol.Coerce(int), vol.Range(min=0, max=10_000)),
        vol.Optional("needs_approval"): cv.boolean,
    }
)
COMPLETE_TASK_SCHEMA = vol.Schema(
    {vol.Required("task"): cv.string, vol.Optional("member"): cv.string}
)
ADJUST_POINTS_SCHEMA = vol.Schema(
    {
        vol.Required("member"): cv.string,
        vol.Required("points"): vol.All(vol.Coerce(int), vol.Range(min=-100_000, max=100_000)),
        vol.Optional("note"): vol.All(cv.string, vol.Length(max=200)),
    }
)
NOTIFY_SCHEMA = vol.Schema(
    {
        vol.Required("message"): vol.All(cv.string, vol.Length(min=1, max=500)),
        vol.Optional("title"): vol.All(cv.string, vol.Length(max=100)),
        vol.Optional("members"): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional("view"): vol.In(VIEWS),
    }
)
SEND_DIGEST_SCHEMA = vol.Schema({vol.Optional("members"): vol.All(cv.ensure_list, [cv.string])})
PLAN_MEAL_SCHEMA = vol.Schema(
    {
        vol.Required("date"): cv.date,
        vol.Required("title"): vol.All(cv.string, vol.Length(min=1, max=120)),
        vol.Optional("slot"): vol.In(meals.SLOTS),
        vol.Optional("ingredients"): vol.Any(
            vol.All(cv.string, vol.Length(max=2000)),
            vol.All(cv.ensure_list, [cv.string], vol.Length(max=meals.MAX_INGREDIENTS)),
        ),
        vol.Optional("cook"): cv.string,
        vol.Optional("notes"): vol.All(cv.string, vol.Length(max=1000)),
        vol.Optional("url"): vol.All(cv.string, vol.Length(max=500)),
    }
)
ADD_INGREDIENTS_SCHEMA = vol.Schema(
    {
        vol.Optional("meal"): cv.string,
        vol.Optional("date"): cv.date,
        vol.Optional("slot"): vol.In(meals.SLOTS),
        vol.Optional("list"): cv.string,
    }
)


def _household(hass: HomeAssistant) -> Household:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")
    household: Household = entries[0].runtime_data.household
    return household


def _notifier(hass: HomeAssistant) -> Notifier:
    notifier = notifier_of(hass)
    if notifier is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")
    return notifier


def _find(household: Household, collection: str, key: str, value: str) -> dict[str, Any]:
    record = household.get(collection, value)
    if record is None:
        matches = [
            r for r in household.records(collection) if r[key].casefold() == value.casefold()
        ]
        record = matches[0] if len(matches) == 1 else None
    if record is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key=f"unknown_{collection}",
            translation_placeholders={"value": value},
        )
    return record


def _apply(household: Household, principal: Principal, *ops: dict[str, Any]) -> None:
    for result in household.apply(list(ops), principal):
        if result.status != "applied":
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="rejected",
                translation_placeholders={"error": result.error or result.status},
            )


def _meal(household: Household, data: dict[str, Any]) -> dict[str, Any]:
    """The meal an action means: by ID, else by day and slot (default: today's main meal)."""
    meal: Mapping[str, Any] | None
    if "meal" in data:
        meal = household.get("meals", data["meal"])
    else:
        day = data.get("date") or dt_util.now().astimezone(household.tz).date()
        on_day = meals.on_day(household, day)
        if "slot" in data:
            on_day = [m for m in on_day if meals.slot(m) == data["slot"]]
        meal = meals.main_meal(on_day)
    if meal is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="unknown_meal")
    return dict(meal)


def _shopping_list(household: Household, value: str | None) -> dict[str, Any]:
    if value is not None:
        return _find(household, "shopping_lists", "name", value)
    lists = sorted(
        household.records("shopping_lists"), key=lambda r: (r["position"] or 0, r["created_at"])
    )
    if not lists:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_list")
    return lists[0]


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""

    async def add_task(call: ServiceCall) -> dict[str, Any]:
        household = _household(hass)
        caller = await principal_for_context(hass, household, call.context)
        fields: dict[str, Any] = {"title": call.data["title"]}
        if "assignees" in call.data:
            fields["assignees"] = [
                _find(household, "members", "name", m)["id"] for m in call.data["assignees"]
            ]
        if "due" in call.data:
            fields["due"] = call.data["due"].isoformat()
        for key in ("points", "needs_approval"):
            if key in call.data:
                fields[key] = call.data[key]
        task_id = new_ulid()
        _apply(
            household,
            caller,
            {
                "id": new_ulid(),
                "type": "put",
                "collection": "tasks",
                "record_id": task_id,
                "fields": fields,
            },
        )
        return {"task_id": task_id}

    async def complete_task(call: ServiceCall) -> None:
        household = _household(hass)
        caller = await principal_for_context(hass, household, call.context)
        task = _find(household, "tasks", "title", call.data["task"])
        if "member" in call.data:
            member_id = _find(household, "members", "name", call.data["member"])["id"]
        elif task["current_assignee"]:
            member_id = task["current_assignee"]
        elif len(task["assignees"] or []) == 1:
            member_id = task["assignees"][0]
        else:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="member_needed")
        _apply(
            household,
            caller,
            {
                "id": new_ulid(),
                "type": "put",
                "collection": "completions",
                "record_id": new_ulid(),
                "fields": {"task_id": task["id"], "member_id": member_id, "due": task["due"]},
            },
        )

    async def adjust_points(call: ServiceCall) -> None:
        household = _household(hass)
        member = _find(household, "members", "name", call.data["member"])
        try:
            household.adjust_points(member["id"], call.data["points"], call.data.get("note"), None)
        except Rejected as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="rejected",
                translation_placeholders={"error": err.code},
            ) from err

    async def _adults_only(household: Household, call: ServiceCall) -> None:
        # Notifications land on parents' phones with any text Hubbub shows as
        # its own: not for a child's login (automations, without a user, may).
        caller = await principal_for_context(hass, household, call.context)
        if not is_adult(household, caller):
            raise Unauthorized(context=call.context)

    async def notify(call: ServiceCall) -> dict[str, Any]:
        household = _household(hass)
        await _adults_only(household, call)
        members = None
        if "members" in call.data:
            members = [_find(household, "members", "name", m)["id"] for m in call.data["members"]]
        message: dict[str, Any] = {"k": "message", "body": call.data["message"]}
        if call.data.get("title"):
            message["title"] = call.data["title"]
        if call.data.get("view"):
            message["view"] = call.data["view"]
        sent = await _notifier(hass).async_send(members, message, topic=None)
        return {"sent": sent}

    async def send_digest(call: ServiceCall) -> dict[str, Any]:
        household = _household(hass)
        await _adults_only(household, call)
        members = None
        if "members" in call.data:
            members = [_find(household, "members", "name", m)["id"] for m in call.data["members"]]
        return {"sent": await _notifier(hass).async_send_digest(members)}

    async def plan_meal(call: ServiceCall) -> dict[str, Any]:
        household = _household(hass)
        caller = await principal_for_context(hass, household, call.context)
        day = call.data["date"]
        slot = call.data.get("slot", "dinner")
        fields: dict[str, Any] = {
            "date": day.isoformat(),
            "slot": slot,
            "title": call.data["title"],
        }
        if "ingredients" in call.data:
            value = call.data["ingredients"]
            fields["ingredients"] = value if isinstance(value, str) else "\n".join(value)
        for key in ("notes", "url"):
            if key in call.data:
                fields[key] = call.data[key] or None
        if "cook" in call.data:
            fields["cook"] = _find(household, "members", "name", call.data["cook"])["id"]
        # Planning the same slot again replaces the meal, so automations can rerun.
        same = [m for m in meals.on_day(household, day) if meals.slot(m) == slot]
        meal_id = same[0]["id"] if len(same) == 1 else new_ulid()
        _apply(
            household,
            caller,
            {
                "id": new_ulid(),
                "type": "put",
                "collection": "meals",
                "record_id": meal_id,
                "fields": fields,
            },
        )
        return {"meal_id": meal_id}

    async def add_ingredients(call: ServiceCall) -> dict[str, Any]:
        household = _household(hass)
        caller = await principal_for_context(hass, household, call.context)
        meal = _meal(household, dict(call.data))
        shopping_list = _shopping_list(household, call.data.get("list"))
        ops, skipped = meals.shopping_ops(household, meal, shopping_list["id"])
        if ops:
            _apply(household, caller, *ops)
        return {"added": len(ops), "already_on_list": skipped, "list": shopping_list["name"]}

    hass.services.async_register(
        DOMAIN, SERVICE_ADD_TASK, add_task, ADD_TASK_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, SERVICE_PLAN_MEAL, plan_meal, PLAN_MEAL_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_ADD_INGREDIENTS,
        add_ingredients,
        ADD_INGREDIENTS_SCHEMA,
        SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_NOTIFY, notify, NOTIFY_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SEND_DIGEST, send_digest, SEND_DIGEST_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(DOMAIN, SERVICE_COMPLETE_TASK, complete_task, COMPLETE_TASK_SCHEMA)
    # Points by hand are an admin's (as in the panel); automations may too.
    async_register_admin_service(
        hass, DOMAIN, SERVICE_ADJUST_POINTS, adjust_points, ADJUST_POINTS_SCHEMA
    )
