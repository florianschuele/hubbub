"""Calendar entities: the family calendar and one calendar per member.

They show Hubbub's own events and birthdays, and support creating, changing
and deleting events (including single occurrences and "this and following")
from Home Assistant's calendar UI, automations and Assist.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.components.calendar import (
    CalendarEntity,
    CalendarEntityFeature,
    CalendarEvent,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import HubbubConfigEntry
from .const import DOMAIN
from .domain import HA_ACTION, Change, Household, new_ulid
from .domain.agenda import (
    Occurrence,
    birthdays,
    expand,
    format_when,
    from_rfc_id,
    parse_when,
    to_rfc_id,
    truncate_rrule,
)
from .entity import device_info

RANGE_THIS_AND_FUTURE = "THISANDFUTURE"
_NEXT_EVENT_HORIZON = timedelta(days=366)
_RELEVANT = {"events", "members"}
BIRTHDAY_PREFIX = "birthday-"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HubbubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the family calendar and keep one calendar per member."""
    household = entry.runtime_data.household
    family = HubbubCalendar(entry, household, None)
    async_add_entities([family])
    members: dict[str, HubbubCalendar] = {}

    @callback
    def reconcile(changes: list[Change]) -> None:
        live = {m["id"] for m in household.records("members")}
        new = [HubbubCalendar(entry, household, member_id) for member_id in live - set(members)]
        for entity in new:
            members[entity.member_id] = entity  # type: ignore[index]
        if new:
            async_add_entities(new)
        registry = er.async_get(hass)
        for member_id in set(members) - live:
            entity = members.pop(member_id)
            if entity.entity_id and registry.async_get(entity.entity_id):
                registry.async_remove(entity.entity_id)
            elif entity.hass is not None:
                hass.async_create_task(entity.async_remove())
        if not changes or any(c.collection in _RELEVANT for c in changes):
            for entity in (family, *members.values()):
                entity.refresh()

    reconcile([])
    entry.async_on_unload(household.subscribe(reconcile))


class HubbubCalendar(CalendarEntity):
    """Hubbub's events, for everyone or for one member."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_supported_features = (
        CalendarEntityFeature.CREATE_EVENT
        | CalendarEntityFeature.DELETE_EVENT
        | CalendarEntityFeature.UPDATE_EVENT
    )

    def __init__(
        self, entry: HubbubConfigEntry, household: Household, member_id: str | None
    ) -> None:
        """Bind to the household and optionally one member."""
        self._household = household
        self.member_id = member_id
        self._attr_device_info = device_info(entry)
        if member_id is None:
            self._attr_unique_id = f"{entry.entry_id}_calendar"
            self._attr_translation_key = "family"
        else:
            self._attr_unique_id = f"{entry.entry_id}_{member_id}_calendar"
            self._attr_translation_key = "member"
            member = household.get("members", member_id)
            self._attr_translation_placeholders = {"member": member["name"] if member else "?"}
        self._event: CalendarEvent | None = None

    @callback
    def refresh(self) -> None:
        """Recompute the current/next event and write the state."""
        if self.hass is None or not self.entity_id:
            return
        now = dt_util.now()
        upcoming = self._events(now, now + _NEXT_EVENT_HORIZON)
        self._event = upcoming[0] if upcoming else None
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        """Compute the first state."""
        await super().async_added_to_hass()
        self.refresh()

    @property
    def event(self) -> CalendarEvent | None:
        """The current or next event."""
        return self._event

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Events in a time range."""
        return self._events(start_date, end_date)

    # ------------------------------------------------------------- reading

    def _events(self, start: datetime, end: datetime) -> list[CalendarEvent]:
        tz = self._household.tz
        events = self._household.records("events")
        if self.member_id is not None:
            series = {e["id"] for e in events if self.member_id in (e["participants"] or [])}
            events = [e for e in events if e["id"] in series or (e["recurrence_of"] in series)]
        result = [self._to_ha(o) for o in expand(events, start, end, tz)]
        members = self._household.records("members")
        if self.member_id is not None:
            members = [m for m in members if m["id"] == self.member_id]
        for member, day, age in birthdays(members, start - timedelta(days=1), end, tz):
            calendar_event = CalendarEvent(
                start=day,
                end=day + timedelta(days=1),
                summary=f"🎂 {member['name']} ({age})" if age > 0 else f"🎂 {member['name']}",
                uid=f"{BIRTHDAY_PREFIX}{member['id']}",
                rrule="FREQ=YEARLY",
                recurrence_id=day.strftime("%Y%m%d"),
            )
            if (
                dt_util.start_of_local_day(day) < end
                and dt_util.start_of_local_day(day + timedelta(days=1)) > start
            ):
                result.append(calendar_event)
        result.sort(key=lambda e: e.start_datetime_local)
        return result

    def _to_ha(self, occurrence: Occurrence) -> CalendarEvent:
        event = occurrence.event
        series = (
            self._household.get("events", event["recurrence_of"])
            if event["recurrence_of"]
            else event
        )
        return CalendarEvent(
            start=occurrence.start,
            end=occurrence.end,
            summary=event["summary"],
            description=event["description"],
            location=event["location"],
            uid=series["id"] if series else event["id"],
            recurrence_id=(
                to_rfc_id(occurrence.recurrence_id) if occurrence.recurrence_id else None
            ),
            rrule=series["rrule"] if series else None,
        )

    # ------------------------------------------------------------- writing

    def _apply(self, *ops: dict[str, Any]) -> None:
        # any Home Assistant user may call calendar actions: the record limits apply
        for result in self._household.apply(list(ops), HA_ACTION):
            if result.status == "rejected":
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="rejected",
                    translation_placeholders={"error": result.error or ""},
                )

    def _fields(self, data: dict[str, Any]) -> dict[str, Any]:
        """HA's event dict → Hubbub fields."""
        fields: dict[str, Any] = {}
        for key in ("summary", "description", "location"):
            if key in data:
                fields[key] = data[key] or None
        if "dtstart" in data:
            fields["start"], fields["tz"] = self._when(data["dtstart"])
        if "dtend" in data:
            fields["end"], _ = self._when(data["dtend"])
        if "rrule" in data:
            fields["rrule"] = data["rrule"] or None
        return fields

    def _when(self, value: date | datetime) -> tuple[str, str | None]:
        if isinstance(value, datetime):
            tz = self._household.tz
            local = value.astimezone(tz) if value.tzinfo else value
            return format_when(local.replace(tzinfo=None)), str(tz)
        return format_when(value), None

    @staticmethod
    def _put(record_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": new_ulid(),
            "type": "put",
            "collection": "events",
            "record_id": record_id,
            "fields": fields,
        }

    @staticmethod
    def _delete(record_id: str) -> dict[str, Any]:
        return {"id": new_ulid(), "type": "delete", "collection": "events", "record_id": record_id}

    def _series(self, uid: str) -> dict[str, Any]:
        if uid.startswith(BIRTHDAY_PREFIX):
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="birthday")
        event = self._household.get("events", uid)
        if event is None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="unknown_event")
        return event

    def _override(self, series_id: str, recurrence_id: str) -> dict[str, Any] | None:
        return next(
            (
                e
                for e in self._household.records("events")
                if e["recurrence_of"] == series_id and e["recurrence_id"] == recurrence_id
            ),
            None,
        )

    def _overrides_from(self, series_id: str, recurrence_id: str) -> list[dict[str, Any]]:
        return [
            e
            for e in self._household.records("events")
            if e["recurrence_of"] == series_id and e["recurrence_id"] >= recurrence_id
        ]

    async def async_create_event(self, **kwargs: Any) -> None:
        """Create an event (in a member's calendar: with that member)."""
        fields = self._fields(kwargs)
        if self.member_id is not None:
            fields["participants"] = [self.member_id]
        self._apply(self._put(new_ulid(), fields))

    async def async_delete_event(
        self,
        uid: str,
        recurrence_id: str | None = None,
        recurrence_range: str | None = None,
    ) -> None:
        """Delete an event, one occurrence, or this and the following ones."""
        series = self._series(uid)
        if not recurrence_id or not series["rrule"]:
            self._apply(self._delete(series["id"]))
            return
        when = from_rfc_id(recurrence_id)
        if recurrence_range == RANGE_THIS_AND_FUTURE:
            if when <= series["start"]:
                self._apply(self._delete(series["id"]))
                return
            ops = [self._put(series["id"], {"rrule": truncate_rrule(series["rrule"], when)})]
            ops += [self._delete(e["id"]) for e in self._overrides_from(series["id"], when)]
            self._apply(*ops)
            return
        ops = [self._put(series["id"], {"exdates": [*(series["exdates"] or []), when]})]
        if (override := self._override(series["id"], when)) is not None:
            ops.append(self._delete(override["id"]))
        self._apply(*ops)

    async def async_update_event(
        self,
        uid: str,
        event: dict[str, Any],
        recurrence_id: str | None = None,
        recurrence_range: str | None = None,
    ) -> None:
        """Change an event, one occurrence, or this and the following ones."""
        series = self._series(uid)
        fields = self._fields(event)
        if not recurrence_id or not series["rrule"]:
            self._apply(self._put(series["id"], fields))
            return
        when = from_rfc_id(recurrence_id)
        if recurrence_range == RANGE_THIS_AND_FUTURE:
            if when <= series["start"]:
                self._apply(self._put(series["id"], fields))
                return
            new_series = {
                key: series[key]
                for key in (
                    "summary",
                    "description",
                    "location",
                    "tz",
                    "rrule",
                    "participants",
                    "category",
                    "color",
                    "reminders",
                )
            }
            ops = [self._put(series["id"], {"rrule": truncate_rrule(series["rrule"], when)})]
            ops += [self._delete(e["id"]) for e in self._overrides_from(series["id"], when)]
            ops.append(self._put(new_ulid(), {**new_series, **fields}))
            self._apply(*ops)
            return
        fields.pop("rrule", None)
        override = self._override(series["id"], when)
        if override is not None:
            self._apply(self._put(override["id"], fields))
            return
        # an occurrence keeps the series' details and times unless they change
        base_start, base_end = parse_when(series["start"]), parse_when(series["end"])
        occurrence_start = parse_when(when)
        inherited = {
            "summary": series["summary"],
            "description": series["description"],
            "location": series["location"],
            "tz": series["tz"],
            "participants": series["participants"],
            "start": when,
            "end": format_when(occurrence_start + (base_end - base_start)),  # type: ignore[operator]
        }
        self._apply(
            self._put(
                new_ulid(),
                {**inherited, **fields, "recurrence_of": series["id"], "recurrence_id": when},
            )
        )
