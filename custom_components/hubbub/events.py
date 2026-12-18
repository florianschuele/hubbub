"""Events on the Home Assistant bus, for automations.

* ``hubbub_task_completed``: a chore was checked off (also when it still
  awaits approval; see ``status``)
* ``hubbub_points_changed``: a member's points changed
* ``hubbub_reward_requested``: a child asked for a reward
* ``hubbub_reward_approved``: a reward was granted
* ``hubbub_pin_locked``: wrong PINs on the wall tablet locked a member
  (``member_id``, ``name``, ``seconds``); fired by websocket_api
* ``hubbub_home_action``: a picked light or thermostat was switched or set,
  from a phone (``member_id``, ``device_id``) or the wall (``user_id``)
* ``hubbub_device_paired``, ``hubbub_auth_lockout``: from the gateway
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant, callback

from .domain import Change, Household

EVENT_TASK_COMPLETED = "hubbub_task_completed"
EVENT_POINTS_CHANGED = "hubbub_points_changed"
EVENT_REWARD_REQUESTED = "hubbub_reward_requested"
EVENT_REWARD_APPROVED = "hubbub_reward_approved"
EVENT_PIN_LOCKED = "hubbub_pin_locked"
EVENT_HOME_ACTION = "hubbub_home_action"


@callback
def async_setup_events(hass: HomeAssistant, household: Household) -> Callable[[], None]:
    """Fire bus events for new completions, ledger entries and reward decisions."""
    known: set[str] = {
        r["id"] for name in ("completions", "points") for r in household.records(name)
    }
    redemption_status: dict[str, str] = {
        r["id"]: r["status"] for r in household.records("redemptions")
    }

    def name_of(member_id: str | None) -> str | None:
        member = household.get("members", member_id) if member_id else None
        return member["name"] if member else None

    @callback
    def on_change(changes: list[Change]) -> None:
        for change in changes:
            record = household.get(change.collection, change.record_id)
            if record is None:
                continue
            match change.collection:
                case "completions" if record["id"] not in known:
                    known.add(record["id"])
                    task = household.get("tasks", record["task_id"])
                    fire(
                        EVENT_TASK_COMPLETED,
                        {
                            "task_id": record["task_id"],
                            "title": task["title"] if task else None,
                            "member_id": record["member_id"],
                            "member_name": name_of(record["member_id"]),
                            "points": record["points"],
                            "status": record["status"],
                        },
                    )
                case "points" if record["id"] not in known:
                    known.add(record["id"])
                    fire(
                        EVENT_POINTS_CHANGED,
                        {
                            "member_id": record["member_id"],
                            "member_name": name_of(record["member_id"]),
                            "delta": record["delta"],
                            "reason": record["reason"],
                            "balance": household.balance(record["member_id"]),
                        },
                    )
                case "redemptions":
                    before = redemption_status.get(record["id"])
                    redemption_status[record["id"]] = record["status"]
                    if before == record["status"]:
                        continue
                    if record["status"] in ("requested", "approved"):
                        reward = household.get("rewards", record["reward_id"])
                        fire(
                            EVENT_REWARD_REQUESTED
                            if record["status"] == "requested"
                            else EVENT_REWARD_APPROVED,
                            {
                                "redemption_id": record["id"],
                                "reward": reward["title"] if reward else None,
                                "cost": record["cost"],
                                "member_id": record["member_id"],
                                "member_name": name_of(record["member_id"]),
                            },
                        )

    def fire(event_type: str, data: dict[str, Any]) -> None:
        hass.bus.async_fire(event_type, data)

    return household.subscribe(on_change)
