"""Delivers notifications to paired phones over Web Push (DESIGN.md 10.6).

What to send comes from ``domain/notifications.py``; this module decides when,
encrypts for every phone that wants it, talks to the push services and
remembers what went out, so a restart or a reload never sends twice.

Nothing is sent while remote access is off: the kill switch silences phones
in both directions.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from datetime import datetime, time, timedelta
import logging
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_DIGEST_TIME, CONF_TASKS_TIME, DOMAIN, SAVE_DELAY, STORAGE_VERSION
from .domain import Change, Household
from .domain import notifications as plan
from .domain.rules import open_tasks
from .gateway.state import GatewayState
from .gateway.webpush import Subscription, build_request

_LOGGER = logging.getLogger(__name__)

EVENT_EVENT_REMINDER = "hubbub_event_reminder"
EVENT_TASK_OVERDUE = "hubbub_task_overdue"

DEFAULT_DIGEST_TIME = "07:00"
DEFAULT_TASKS_TIME = "18:00"
# a reminder that is late (Home Assistant was restarting) still goes out this long
GRACE = timedelta(minutes=15)
LOOKAHEAD = timedelta(hours=36)
REPLAN_DELAY = 2.0
SEND_TIMEOUT = 15
KEEP_SENT = timedelta(days=3)
MAX_TASK_MESSAGES = 3
# new shopping items are told together, this long after the last one was added
SHOPPING_DELAY = 30.0
DAY_TTL = 24 * 3600


def parse_time(value: str | None) -> time | None:
    """'07:00' → 07:00; empty or None → off."""
    if not value:
        return None
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


class Notifier:
    """Reminders, the morning summary, open tasks, approvals, answers, shopping and messages."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, household: Household, state: GatewayState
    ) -> None:
        """Set up; call async_start to begin."""
        self.hass = hass
        self.entry = entry
        self.household = household
        self.state = state
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.notifications", private=True
        )
        self._sent: dict[str, str] = {}
        self._unsubscribers: list[CALLBACK_TYPE] = []
        self._daily: list[CALLBACK_TYPE] = []
        self._timer: CALLBACK_TYPE | None = None
        self._timer_at: datetime | None = None
        self._replan: asyncio.TimerHandle | None = None
        self._pending: set[str] = set()
        self._redemptions: dict[str, str] = {}
        self._shopping_known: set[str] = set()
        # new items by (list, who added them), until they are told
        self._shopping_new: dict[tuple[str, str | None], list[str]] = {}
        self._shopping_timer: asyncio.TimerHandle | None = None
        self._stopped = False

    # ------------------------------------------------------------- settings

    @property
    def digest_time(self) -> str | None:
        """When the morning summary goes out (None: never)."""
        value: str | None = self.entry.options.get(CONF_DIGEST_TIME, DEFAULT_DIGEST_TIME)
        return value

    @property
    def tasks_time(self) -> str | None:
        """When open tasks are sent (None: never)."""
        value: str | None = self.entry.options.get(CONF_TASKS_TIME, DEFAULT_TASKS_TIME)
        return value

    @callback
    def async_update_settings(self, **values: str | None) -> None:
        """Change the times (an admin did, in the panel)."""
        for value in values.values():
            parse_time(value)  # raises ValueError for nonsense
        options = {**self.entry.options}
        for key, value in values.items():
            options[{"digest_time": CONF_DIGEST_TIME, "tasks_time": CONF_TASKS_TIME}[key]] = value
        self.hass.config_entries.async_update_entry(self.entry, options=options)
        self._schedule_daily()

    # -------------------------------------------------------------- lifetime

    async def async_start(self) -> None:
        """Load what was sent, then watch the clock and the household."""
        stored = await self._store.async_load() or {}
        self._sent = dict(stored.get("sent", {}))
        self._pending = {
            c["id"] for c in self.household.records("completions") if c["status"] == "pending"
        }
        self._redemptions = {r["id"]: r["status"] for r in self.household.records("redemptions")}
        self._shopping_known = {i["id"] for i in self.household.records("shopping_items")}
        self._unsubscribers.append(self.household.subscribe(self._on_change))
        self._unsubscribers.append(
            async_track_time_interval(self.hass, self._hourly, timedelta(hours=1))
        )
        self._unsubscribers.append(
            async_track_time_change(self.hass, self._midnight, hour=0, minute=0, second=30)
        )
        self._schedule_daily()
        self._plan()
        self._catch_up()

    async def async_stop(self) -> None:
        """Stop all timers and save what was sent (before a reload loads it again)."""
        self._stopped = True
        for unsubscribe in (*self._unsubscribers, *self._daily):
            unsubscribe()
        self._unsubscribers.clear()
        self._daily.clear()
        if self._timer:
            self._timer()
            self._timer = None
        if self._replan:
            self._replan.cancel()
        if self._shopping_timer:
            self._shopping_timer.cancel()
        await self._store.async_save(self._data())

    def _data(self) -> dict[str, Any]:
        horizon = (dt_util.utcnow() - KEEP_SENT).isoformat()
        self._sent = {k: v for k, v in self._sent.items() if v >= horizon}
        return {"sent": self._sent}

    def _mark(self, key: str, at: datetime) -> None:
        self._sent[key] = dt_util.as_utc(at).isoformat()
        self._store.async_delay_save(self._data, SAVE_DELAY)

    # ------------------------------------------------------------- planning

    @callback
    def _on_change(self, changes: list[Change]) -> None:
        if any(c.collection == "events" for c in changes) and not self._stopped:
            if self._replan:
                self._replan.cancel()
            self._replan = self.hass.loop.call_later(REPLAN_DELAY, self._plan)
        for change in changes:
            if change.collection in ("completions", "redemptions"):
                self._check_request(change.collection, change.record_id)
            elif change.collection == "shopping_items":
                self._check_shopping(change.record_id)

    @callback
    def _hourly(self, _now: datetime) -> None:
        self._plan()

    @callback
    def _plan(self) -> None:
        """Set one timer for the next reminder that has not gone out yet."""
        self._replan = None
        if self._stopped:
            return
        now = dt_util.utcnow()
        upcoming = [
            r
            for r in plan.reminders_between(
                self.household.records("events"), now - GRACE, now + LOOKAHEAD, self.household.tz
            )
            if r.key not in self._sent
        ]
        if not upcoming:
            return
        if upcoming[0].at <= now:
            # due already (Home Assistant was restarting): now, not on the next tick
            self._reminders_due(now)
            return
        at = upcoming[0].at
        if self._timer is not None and self._timer_at == at:
            return
        if self._timer is not None:
            self._timer()
        self._timer_at = at
        self._timer = async_track_point_in_utc_time(self.hass, self._reminders_due, at)

    @callback
    def _reminders_due(self, now: datetime) -> None:
        self._timer = None
        for reminder in plan.reminders_between(
            self.household.records("events"),
            now - GRACE,
            now + timedelta(seconds=1),
            self.household.tz,
        ):
            if reminder.key in self._sent:
                continue
            self._mark(reminder.key, reminder.at)
            self.hass.bus.async_fire(EVENT_EVENT_REMINDER, reminder.bus_data(self.household))
            ttl = int(max(60, (reminder.start - now).total_seconds()))
            self._send_in_background(
                plan.recipients(self.household, reminder.event.get("participants")),
                reminder.message(self.household),
                topic="reminders",
                ttl=min(ttl, DAY_TTL),
                urgency="high" if reminder.minutes <= 60 else "normal",
                push_topic=reminder.key,
            )
        self._plan()

    # ---------------------------------------------------------------- daily

    def _daily_actions(self) -> list[tuple[str | None, Callable[[datetime], None]]]:
        return [(self.digest_time, self._digest_due), (self.tasks_time, self._tasks_due)]

    @callback
    def _schedule_daily(self) -> None:
        for unsubscribe in self._daily:
            unsubscribe()
        self._daily.clear()
        for value, action in self._daily_actions():
            if (at := parse_time(value)) is not None:
                self._daily.append(
                    async_track_time_change(
                        self.hass, action, hour=at.hour, minute=at.minute, second=0
                    )
                )

    @callback
    def _catch_up(self) -> None:
        """After a restart: what should have gone out in the last minutes."""
        now = dt_util.now(self.household.tz)
        for value, action in self._daily_actions():
            at = parse_time(value)
            if at is None:
                continue
            planned = datetime.combine(now.date(), at, tzinfo=self.household.tz)
            if planned <= now < planned + GRACE:
                action(now)
        self._midnight(now)

    @callback
    def _digest_due(self, now: datetime) -> None:
        key = f"digest|{now.astimezone(self.household.tz).date()}"
        if key in self._sent:
            return
        self._mark(key, now)
        self._background(self.async_send_digest(), "hubbub digest")

    @callback
    def _tasks_due(self, now: datetime) -> None:
        key = f"tasks|{now.astimezone(self.household.tz).date()}"
        if key in self._sent:
            return
        self._mark(key, now)
        self._background(self.async_send_open_tasks(), "hubbub open tasks")

    @callback
    def _midnight(self, now: datetime) -> None:
        """Tasks that were due yesterday became overdue."""
        today = now.astimezone(self.household.tz).date()
        for task in plan.newly_overdue(self.household, today):
            key = f"overdue|{task['id']}|{task['due']}"
            if key in self._sent:
                continue
            self._mark(key, now)
            self.hass.bus.async_fire(
                EVENT_TASK_OVERDUE,
                {
                    "task_id": task["id"],
                    "title": task["title"],
                    "due": task["due"],
                    "assignees": list(task["assignees"] or []),
                    "assignee_names": plan.names(self.household, task["assignees"] or []),
                },
            )

    async def async_send_digest(self, member_ids: Iterable[str] | None = None) -> int:
        """Send the morning summary now; returns how many phones got it.

        Only to adults: it tells the whole family's day, and a child's device
        hears only about the child's own things.
        """
        sent = 0
        now = dt_util.utcnow()
        adults = plan.adults(self.household)
        for member_id in [m for m in member_ids or adults if m in adults]:
            message = plan.digest(self.household, member_id, now)
            if message is not None:
                sent += await self.async_send(
                    [member_id], message, topic="digest", ttl=12 * 3600, push_topic="digest"
                )
        return sent

    async def async_send_open_tasks(self) -> int:
        """Each member's own open tasks, with "Done" on the phone (children's too)."""
        sent = 0
        for member in self.household.records("members"):
            member_id = member["id"]
            tasks = open_tasks(self.household, member_id)
            if len(tasks) > MAX_TASK_MESSAGES:
                sent += await self.async_send(
                    [member_id], plan.tasks_summary(tasks), topic="tasks", ttl=6 * 3600
                )
                continue
            for task in tasks:
                sent += await self.async_send(
                    [member_id],
                    plan.task_message(task),
                    topic="tasks",
                    ttl=6 * 3600,
                    push_topic=f"t{task['id']}",
                )
        return sent

    # ------------------------------------------------------------- requests

    @callback
    def _check_request(self, collection: str, record_id: str) -> None:
        """A child asked for approval: tell the adults. An adult decided: tell the child."""
        record = self.household.get(collection, record_id)
        if record is None:
            return
        if collection == "completions":
            if record["status"] != "pending" or record_id in self._pending:
                if record["status"] != "pending":
                    self._pending.discard(record_id)
                return
            self._pending.add(record_id)
        else:
            before = self._redemptions.get(record_id)
            self._redemptions[record_id] = record["status"]
            if before == "requested" and (answer := plan.answer_message(self.household, record)):
                # only to whoever asked; withdrawn requests need no answer
                self._send_in_background(
                    [record["member_id"]],
                    answer,
                    topic="approvals",
                    ttl=DAY_TTL,
                    push_topic=f"a{record_id}",
                )
            if record["status"] != "requested" or before == "requested":
                return
        message = plan.approval_message(self.household, collection, record)
        if message is not None:
            self._send_in_background(
                plan.adults(self.household),
                message,
                topic="approvals",
                ttl=DAY_TTL,
                push_topic=f"a{record_id}",
            )

    # ------------------------------------------------------------- shopping

    @callback
    def _check_shopping(self, item_id: str) -> None:
        """Someone put a new item on a list: tell the other adults, soon."""
        item = self.household.get("shopping_items", item_id)
        if item is None:
            self._shopping_known.discard(item_id)
            return
        if item_id in self._shopping_known or self._stopped:
            return
        self._shopping_known.add(item_id)
        self._shopping_new.setdefault((item["list_id"], item["added_by"]), []).append(item_id)
        # one message for a list typed in one go, not one per item
        if self._shopping_timer:
            self._shopping_timer.cancel()
        self._shopping_timer = self.hass.loop.call_later(SHOPPING_DELAY, self._shopping_due)

    @callback
    def _shopping_due(self) -> None:
        self._shopping_timer = None
        added, self._shopping_new = self._shopping_new, {}
        for (list_id, added_by), item_ids in added.items():
            message = plan.shopping_message(self.household, list_id, added_by, item_ids)
            if message is not None:
                self._send_in_background(
                    [m for m in plan.adults(self.household) if m != added_by],
                    message,
                    topic="shopping",
                    ttl=DAY_TTL,
                )

    # ------------------------------------------------------------- delivery

    def _background(self, coro: Any, name: str) -> None:
        self.entry.async_create_background_task(self.hass, coro, name)

    def _send_in_background(
        self, member_ids: Iterable[str], message: dict[str, Any], **kw: Any
    ) -> None:
        self._background(self.async_send(list(member_ids), message, **kw), "hubbub push")

    async def async_send(
        self,
        member_ids: Iterable[str] | None,
        message: dict[str, Any],
        *,
        topic: str | None,
        ttl: int = DAY_TTL,
        urgency: str = "normal",
        push_topic: str | None = None,
        device_ids: Iterable[str] | None = None,
    ) -> int:
        """Send to the phones of these members (None: every adult); returns how many got it."""
        if not self.state.settings.enabled or self.state.vapid_key is None:
            return 0
        members = set(member_ids) if member_ids is not None else set(plan.adults(self.household))
        wanted = set(device_ids) if device_ids is not None else None
        devices = [
            d
            for d in self.state.devices.values()
            if (d.id in wanted if wanted is not None else d.member_id in members) and d.wants(topic)
        ]
        results = await asyncio.gather(
            *(self._deliver(d.id, message, ttl, urgency, push_topic) for d in devices)
        )
        return sum(results)

    async def _deliver(
        self,
        device_id: str,
        message: dict[str, Any],
        ttl: int,
        urgency: str,
        push_topic: str | None,
    ) -> bool:
        device = self.state.devices.get(device_id)
        key = self.state.vapid_key
        if device is None or device.push is None or key is None:
            return False
        push = device.push
        request = build_request(
            Subscription(push["endpoint"], push["p256dh"], push["auth"]),
            {"v": 1, **message},
            key,
            ttl=ttl,
            urgency=urgency,
            topic=push_topic,
        )
        session = async_get_clientsession(self.hass)
        try:
            async with asyncio.timeout(SEND_TIMEOUT):
                response = await session.post(
                    request.url,
                    data=request.body,
                    headers=request.headers,
                    allow_redirects=False,
                )
                status = response.status
                detail = (await response.text())[:200]
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug("Push to %s failed: %s", device.name, err)
            self.state.push_result(device_id, False, "unreachable")
            return False
        if status in (200, 201, 202):
            self.state.push_result(device_id, True)
            return True
        if status in (404, 410):
            self.state.push_gone(device_id)
            return False
        _LOGGER.debug("Push service refused a message for %s: %s %s", device.name, status, detail)
        self.state.push_result(device_id, False, f"http_{status}")
        return False


def notifier_of(hass: HomeAssistant) -> Notifier | None:
    """The notifier of the loaded household."""
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        return None
    notifier: Notifier = entries[0].runtime_data.notifier
    return notifier
