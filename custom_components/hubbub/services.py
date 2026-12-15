"""Actions for automations and scripts.

Members can be given by ID or by name (case-insensitive), tasks by ID or by
title, so automations stay readable.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
import voluptuous as vol

from .const import DOMAIN
from .domain import SYSTEM, Household, Rejected, new_ulid
from .notifier import Notifier, notifier_of

SERVICE_ADD_TASK = "add_task"
SERVICE_COMPLETE_TASK = "complete_task"
SERVICE_ADJUST_POINTS = "adjust_points"
SERVICE_NOTIFY = "notify"
SERVICE_SEND_DIGEST = "send_digest"
VIEWS = ("today", "calendar", "tasks", "shopping", "more")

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


def _apply(household: Household, op: dict[str, Any]) -> None:
    [result] = household.apply([op], SYSTEM)
    if result.status != "applied":
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="rejected",
            translation_placeholders={"error": result.error or result.status},
        )


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""

    async def add_task(call: ServiceCall) -> dict[str, Any]:
        household = _household(hass)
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

    async def notify(call: ServiceCall) -> dict[str, Any]:
        household = _household(hass)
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
        members = None
        if "members" in call.data:
            members = [_find(household, "members", "name", m)["id"] for m in call.data["members"]]
        return {"sent": await _notifier(hass).async_send_digest(members)}

    hass.services.async_register(
        DOMAIN, SERVICE_ADD_TASK, add_task, ADD_TASK_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, SERVICE_NOTIFY, notify, NOTIFY_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SEND_DIGEST, send_digest, SEND_DIGEST_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(DOMAIN, SERVICE_COMPLETE_TASK, complete_task, COMPLETE_TASK_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_ADJUST_POINTS, adjust_points, ADJUST_POINTS_SCHEMA)
