"""Collection schemas: which fields exist, who may write them, how they validate.

Every request that reaches the domain layer, from the HA panel or from a
paired phone, is validated against these schemas. Unknown fields are
rejected rather than ignored, so a buggy or hostile client cannot smuggle data
into the store.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
import json
import math
import re
from typing import Any

from . import agenda, recurrence
from .ids import is_ulid


class Role(StrEnum):
    """What kind of principal is acting."""

    ADMIN = "admin"  # HA admin in the panel
    MEMBER = "member"  # HA user in the panel, or a paired phone
    DISPLAY = "display"  # wall tablet
    SCREEN = "screen"  # ESP32 display: no PIN entry, so never an adult
    SYSTEM = "system"  # HA itself: entities, actions, automations


class Kind(StrEnum):
    """Field value kinds."""

    STR = "str"
    TEXT = "text"
    INT = "int"
    NUM = "num"
    BOOL = "bool"
    ENUM = "enum"
    DATE = "date"
    COLOR = "color"
    REF = "ref"
    REFS = "refs"  # list of distinct references, in order
    WHEN = "when"  # a date, or a wall-clock datetime (see agenda.py)
    WHENS = "whens"  # list of WHEN
    INTS = "ints"  # list of integers
    JSON = "json"  # a list or object, at most max_len characters as JSON


_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_REFS = 20


class Rejected(ValueError):
    """An operation is refused; ``code`` goes back to the client."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class ValidationError(ValueError):
    """A value does not match its field definition."""

    def __init__(self, code: str, field_name: str | None = None) -> None:
        super().__init__(code if field_name is None else f"{code}:{field_name}")
        self.code = code
        self.field_name = field_name


@dataclass(frozen=True)
class Field:
    """Definition of one field of a record."""

    kind: Kind
    required: bool = False
    max_len: int = 200
    choices: tuple[str, ...] = ()
    ref: str | None = None
    min_value: float | None = None
    max_value: float | None = None
    # Clients may not write the field; only the server sets it.
    server_only: bool = False
    # Never sent to any client (for example PIN hashes).
    private: bool = False
    # Extra check for STR values; raises ValueError when invalid.
    check: Callable[[str], object] | None = None
    # Maximum number of entries of list kinds.
    max_items: int = MAX_REFS

    def validate(self, name: str, value: Any) -> Any:
        """Return the normalized value or raise ValidationError."""
        if value is None:
            if self.required:
                raise ValidationError("required", name)
            return None
        match self.kind:
            case Kind.STR | Kind.TEXT:
                if not isinstance(value, str):
                    raise ValidationError("invalid", name)
                value = value.strip() if self.kind is Kind.STR else value
                if len(value) > self.max_len:
                    raise ValidationError("too_long", name)
                if self.required and not value:
                    raise ValidationError("required", name)
                if self.check is not None and value:
                    try:
                        self.check(value)
                    except ValueError:
                        raise ValidationError("invalid", name) from None
                return value
            case Kind.INT:
                if isinstance(value, bool) or not isinstance(value, int):
                    raise ValidationError("invalid", name)
                self._check_range(name, value)
                return value
            case Kind.NUM:
                if isinstance(value, bool) or not isinstance(value, int | float):
                    raise ValidationError("invalid", name)
                # a JSON number may have 400 digits; as a float it is infinite
                if isinstance(value, int) and abs(value) > 2**53:
                    raise ValidationError("invalid", name)
                if not math.isfinite(value):
                    raise ValidationError("invalid", name)
                self._check_range(name, value)
                return value
            case Kind.BOOL:
                if not isinstance(value, bool):
                    raise ValidationError("invalid", name)
                return value
            case Kind.ENUM:
                if value not in self.choices:
                    raise ValidationError("invalid", name)
                return value
            case Kind.DATE:
                if not isinstance(value, str):
                    raise ValidationError("invalid", name)
                try:
                    date.fromisoformat(value)
                except ValueError:
                    raise ValidationError("invalid", name) from None
                if len(value) != 10 or not agenda.in_years(value):
                    raise ValidationError("invalid", name)
                return value
            case Kind.COLOR:
                if not isinstance(value, str) or not _COLOR_RE.fullmatch(value):
                    raise ValidationError("invalid", name)
                return value.lower()
            case Kind.REF:
                if not is_ulid(value):
                    raise ValidationError("invalid", name)
                return value
            case Kind.WHEN:
                if not isinstance(value, str):
                    raise ValidationError("invalid", name)
                try:
                    return agenda.check_when(value)
                except ValueError:
                    raise ValidationError("invalid", name) from None
            case Kind.WHENS:
                if not isinstance(value, list) or len(value) > self.max_items:
                    raise ValidationError("invalid", name)
                try:
                    return sorted({agenda.check_when(v) for v in value if isinstance(v, str)})
                except ValueError:
                    raise ValidationError("invalid", name) from None
            case Kind.INTS:
                if (
                    not isinstance(value, list)
                    or len(value) > self.max_items
                    or not all(isinstance(v, int) and not isinstance(v, bool) for v in value)
                ):
                    raise ValidationError("invalid", name)
                for v in value:
                    self._check_range(name, v)
                return sorted(set(value))
            case Kind.REFS:
                if (
                    not isinstance(value, list)
                    or len(value) > self.max_items
                    or not all(is_ulid(v) for v in value)
                    or len(set(value)) != len(value)
                ):
                    raise ValidationError("invalid", name)
                return list(value)
            case Kind.JSON:
                if not isinstance(value, list | dict):
                    raise ValidationError("invalid", name)
                try:
                    encoded = json.dumps(value, allow_nan=False)
                except TypeError, ValueError:
                    raise ValidationError("invalid", name) from None
                if len(encoded) > self.max_len:
                    raise ValidationError("too_long", name)
                return value
        raise ValidationError("invalid", name)  # pragma: no cover

    def _check_range(self, name: str, value: float) -> None:
        if self.min_value is not None and value < self.min_value:
            raise ValidationError("out_of_range", name)
        if self.max_value is not None and value > self.max_value:
            raise ValidationError("out_of_range", name)


ALL_ROLES = frozenset(Role)
ADMIN_ROLES = frozenset({Role.ADMIN, Role.SYSTEM})
PLANNER_ROLES = frozenset({Role.ADMIN, Role.MEMBER, Role.SYSTEM})  # not the wall tablet
NOBODY: frozenset[Role] = frozenset()  # written only by server-side effects


@dataclass(frozen=True)
class Collection:
    """Definition of one collection of records."""

    name: str
    fields: Mapping[str, Field]
    write_roles: frozenset[Role] = ALL_ROLES
    # child collection name -> foreign key field; children are deleted with the parent
    cascade: Mapping[str, str] = field(default_factory=dict)
    # Fields filled in from the acting principal's member id when a record is created.
    author_field: str | None = None
    # The module the collection belongs to (see MODULES); None: always there.
    module: str | None = None

    @property
    def public_fields(self) -> list[str]:
        """Fields that may be sent to clients."""
        return [name for name, f in self.fields.items() if not f.private]


MEMBERS = Collection(
    name="members",
    write_roles=ADMIN_ROLES,
    fields={
        "name": Field(Kind.STR, required=True, max_len=60),
        "color": Field(Kind.COLOR),
        "avatar": Field(Kind.STR, max_len=100),
        "kind": Field(Kind.ENUM, required=True, choices=("adult", "child")),
        "birthday": Field(Kind.DATE),
        "ha_user_id": Field(Kind.STR, max_len=64),
        "person_entity_id": Field(Kind.STR, max_len=255),
        "pin_hash": Field(Kind.STR, max_len=255, server_only=True, private=True),
        "has_pin": Field(Kind.BOOL, server_only=True),
    },
)

SHOPPING_LISTS = Collection(
    name="shopping_lists",
    cascade={"shopping_items": "list_id"},
    fields={
        "name": Field(Kind.STR, required=True, max_len=60),
        "icon": Field(Kind.STR, max_len=64),
        "position": Field(Kind.NUM),
    },
)

SHOPPING_ITEMS = Collection(
    name="shopping_items",
    author_field="added_by",
    fields={
        "list_id": Field(Kind.REF, required=True, ref="shopping_lists"),
        "name": Field(Kind.STR, required=True, max_len=120),
        "quantity": Field(Kind.NUM, min_value=0, max_value=1_000_000),
        "unit": Field(Kind.STR, max_len=20),
        "note": Field(Kind.TEXT, max_len=500),
        "category": Field(Kind.STR, max_len=40),
        "checked": Field(Kind.BOOL),
        "added_by": Field(Kind.REF, ref="members", server_only=True),
        "position": Field(Kind.NUM),
    },
)

TASKS = Collection(
    name="tasks",
    write_roles=PLANNER_ROLES,
    author_field="created_by",
    cascade={"completions": "task_id"},
    fields={
        "title": Field(Kind.STR, required=True, max_len=120),
        "notes": Field(Kind.TEXT, max_len=1000),
        "icon": Field(Kind.STR, max_len=64),
        "assignees": Field(Kind.REFS, ref="members"),
        # fixed: every assignee; rotating: one after the other; open: whoever is first
        "assignment": Field(Kind.ENUM, choices=("fixed", "rotating", "open")),
        "due": Field(Kind.DATE),
        "repeat": Field(Kind.STR, max_len=100, check=recurrence.validate),
        "points": Field(Kind.INT, min_value=0, max_value=10_000),
        "needs_approval": Field(Kind.BOOL),
        "position": Field(Kind.NUM),
        # the group of animals a chore is for (feeding, mucking out), where the
        # household has the Hof; the Hof lists the chore with the group
        "hof_group": Field(Kind.REF, ref="hof_groups"),
        # whose turn it is (rotating tasks)
        "current_assignee": Field(Kind.REF, ref="members", server_only=True),
        # a one-off task was completed
        "done": Field(Kind.BOOL, server_only=True),
        "created_by": Field(Kind.REF, ref="members", server_only=True),
    },
)

COMPLETIONS = Collection(
    name="completions",
    fields={
        "task_id": Field(Kind.REF, required=True, ref="tasks"),
        # who did it
        "member_id": Field(Kind.REF, required=True, ref="members"),
        # the occurrence that was completed (recurring tasks must send it)
        "due": Field(Kind.DATE),
        # set by the server on creation; adults change it to decide
        "status": Field(Kind.ENUM, choices=("pending", "approved", "rejected")),
        "points": Field(Kind.INT, server_only=True),
        "decided_by": Field(Kind.REF, ref="members", server_only=True),
    },
)

POINTS = Collection(
    name="points",
    write_roles=NOBODY,
    fields={
        "member_id": Field(Kind.REF, required=True, ref="members"),
        "delta": Field(Kind.INT, required=True, min_value=-1_000_000, max_value=1_000_000),
        "reason": Field(
            Kind.ENUM, required=True, choices=("task", "reward", "adjustment", "reversal")
        ),
        "ref_id": Field(Kind.STR, max_len=40),
        "note": Field(Kind.STR, max_len=200),
        "by": Field(Kind.REF, ref="members"),
    },
)

REWARDS = Collection(
    name="rewards",
    write_roles=ADMIN_ROLES,
    fields={
        "title": Field(Kind.STR, required=True, max_len=120),
        "icon": Field(Kind.STR, max_len=64),
        "cost": Field(Kind.INT, required=True, min_value=1, max_value=1_000_000),
        "active": Field(Kind.BOOL),
        "position": Field(Kind.NUM),
    },
)

REDEMPTIONS = Collection(
    name="redemptions",
    fields={
        "reward_id": Field(Kind.REF, required=True, ref="rewards"),
        "member_id": Field(Kind.REF, required=True, ref="members"),
        "status": Field(Kind.ENUM, choices=("requested", "approved", "rejected", "cancelled")),
        "cost": Field(Kind.INT, server_only=True),
        "decided_by": Field(Kind.REF, ref="members", server_only=True),
    },
)

EVENTS = Collection(
    name="events",
    write_roles=PLANNER_ROLES,
    author_field="created_by",
    # deleting a series deletes its changed occurrences
    cascade={"events": "recurrence_of"},
    fields={
        "summary": Field(Kind.STR, required=True, max_len=200),
        "description": Field(Kind.TEXT, max_len=4000),
        "location": Field(Kind.STR, max_len=200),
        "start": Field(Kind.WHEN, required=True),
        "end": Field(Kind.WHEN, required=True),
        # IANA time zone of start/end (timed events); the household's if empty
        "tz": Field(Kind.STR, max_len=64, check=agenda.validate_tz),
        "rrule": Field(Kind.STR, max_len=300, check=agenda.validate_rrule),
        "exdates": Field(Kind.WHENS, max_items=500),
        "participants": Field(Kind.REFS, ref="members"),
        "category": Field(Kind.STR, max_len=40),
        "color": Field(Kind.COLOR),
        # minutes before the start
        "reminders": Field(Kind.INTS, max_items=5, min_value=0, max_value=40_320),
        # a changed occurrence of a series
        "recurrence_of": Field(Kind.REF, ref="events"),
        "recurrence_id": Field(Kind.WHEN),
        "created_by": Field(Kind.REF, ref="members", server_only=True),
    },
)

# Where an external calendar comes from (no source: a Home Assistant entity).
CALENDAR_SOURCES = ("entity", "ics", "school_holidays", "public_holidays")
_REGION_RE = re.compile(r"^[A-Z]{2}(-[A-Z0-9]{1,4}){0,2}$")


def validate_region(value: str) -> str:
    """A country or subdivision code as OpenHolidays uses it (DE, DE-BW, DE-BY-AU)."""
    if not _REGION_RE.match(value):
        raise ValueError("invalid region")
    return value


EXTERNAL_CALENDARS = Collection(
    name="external_calendars",
    write_roles=ADMIN_ROLES,
    cascade={"external_events": "calendar_id"},
    fields={
        "source": Field(Kind.ENUM, choices=CALENDAR_SOURCES),
        # source "entity": a calendar entity in Home Assistant, mirrored read-only
        "entity_id": Field(Kind.STR, max_len=255),
        # source "school_holidays" / "public_holidays": country or subdivision
        "region": Field(Kind.STR, max_len=16, check=validate_region),
        # source "ics": the subscribed address; it can be a secret (Google's
        # private address), so only the server knows it
        "url": Field(Kind.STR, max_len=2048, server_only=True, private=True),
        # why the last refresh failed (the previous copy stays), or None
        "error": Field(Kind.STR, max_len=40, server_only=True),
        "name": Field(Kind.STR, max_len=60),
        "color": Field(Kind.COLOR),
        "member_id": Field(Kind.REF, ref="members"),
    },
)

EXTERNAL_EVENTS = Collection(
    name="external_events",
    write_roles=NOBODY,
    fields={
        "calendar_id": Field(Kind.REF, required=True, ref="external_calendars"),
        "summary": Field(Kind.STR, max_len=255),
        "description": Field(Kind.TEXT, max_len=4000),
        "location": Field(Kind.STR, max_len=255),
        # a date (all-day, end exclusive) or an ISO datetime with offset
        "start": Field(Kind.STR, required=True, max_len=40),
        "end": Field(Kind.STR, required=True, max_len=40),
    },
)

WEATHER = Collection(
    name="weather",
    write_roles=NOBODY,
    fields={
        # the weather entity an admin picked, mirrored for devices without HA access
        "entity_id": Field(Kind.STR, required=True, max_len=255),
        "name": Field(Kind.STR, max_len=100),
        "condition": Field(Kind.STR, max_len=40),
        "temperature": Field(Kind.NUM),
        "unit": Field(Kind.STR, max_len=10),
        # [{"date", "condition", "high", "low", "precipitation_probability"}]
        "forecast": Field(Kind.JSON, max_len=4000),
    },
)


def _check_url(value: str) -> str:
    """A web link: http(s), no spaces, no credentials."""
    if not re.fullmatch(r"https?://[^\s/@]+(/\S*)?", value):
        raise ValueError("invalid url")
    return value


MEALS = Collection(
    name="meals",
    write_roles=PLANNER_ROLES,
    author_field="created_by",
    fields={
        "date": Field(Kind.DATE, required=True),
        # empty means dinner
        "slot": Field(Kind.ENUM, choices=("breakfast", "lunch", "dinner", "snack")),
        "title": Field(Kind.STR, required=True, max_len=120),
        # one per line, e.g. "500 g pasta"
        "ingredients": Field(Kind.TEXT, max_len=2000),
        "notes": Field(Kind.TEXT, max_len=1000),
        "url": Field(Kind.STR, max_len=500, check=_check_url),
        # who cooks
        "cook": Field(Kind.REF, ref="members"),
        "created_by": Field(Kind.REF, ref="members", server_only=True),
    },
)

NOTES = Collection(
    name="notes",
    # like the shopping list, the wall tablet may pin a note too
    write_roles=ALL_ROLES,
    author_field="created_by",
    fields={
        "text": Field(Kind.TEXT, required=True, max_len=500),
        "color": Field(Kind.COLOR),
        # shown up to and including this day; empty: until someone removes it
        "until": Field(Kind.DATE),
        "position": Field(Kind.NUM),
        "created_by": Field(Kind.REF, ref="members", server_only=True),
    },
)

_DAY_RE = re.compile(r"(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])")
_DAYS_IN_MONTH = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
_KEY_RE = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def _check_day(value: str) -> str:
    """A day of a season as MM-DD (29 February counts)."""
    if not _DAY_RE.fullmatch(value) or int(value[3:]) > _DAYS_IN_MONTH[int(value[:2]) - 1]:
        raise ValueError("invalid day")
    return value


def _check_key(value: str) -> str:
    """What a Hof file calls a thing: lower-case letters, digits and hyphens."""
    if not _KEY_RE.fullmatch(value):
        raise ValueError("invalid key")
    return value


# The Hof: what a household grows, season by season (docs/hof.md). A season
# is one year's plan; its crops have jobs with a window each ("sow indoors
# from 02-16 to 03-31"), and what is due is worked out from those windows,
# never stored. The log is what happened: jobs ticked off or left out,
# harvests, notes. ``key`` is the name a thing has in the Hof file it was
# imported from, so importing the file again finds it (docs/hof-file.md).
HOF_SEASONS = Collection(
    name="hof_seasons",
    module="hof",
    write_roles=PLANNER_ROLES,
    author_field="created_by",
    cascade={
        "hof_crops": "season_id",
        "hof_jobs": "season_id",
        "hof_log": "season_id",
        "hof_plantings": "season_id",
    },
    fields={
        "year": Field(Kind.INT, required=True, min_value=2000, max_value=2100),
        "name": Field(Kind.STR, required=True, max_len=120),
        # the id of the Hof file the season came from
        "plan": Field(Kind.STR, max_len=64, check=_check_key),
        # jobs marked after_frost wait for this day
        "last_frost": Field(Kind.STR, max_len=5, check=_check_day),
        # a late spring: everything that starts before July moves by so many days
        "shift_days": Field(Kind.INT, min_value=0, max_value=60),
        "created_by": Field(Kind.REF, ref="members", server_only=True),
    },
)

HOF_CROPS = Collection(
    name="hof_crops",
    module="hof",
    write_roles=PLANNER_ROLES,
    cascade={"hof_jobs": "crop_id", "hof_log": "crop_id", "hof_plantings": "crop_id"},
    fields={
        "season_id": Field(Kind.REF, required=True, ref="hof_seasons"),
        "key": Field(Kind.STR, max_len=64, check=_check_key),
        "name": Field(Kind.STR, required=True, max_len=120),
        # crops of one family share a color
        "family": Field(Kind.STR, max_len=60),
        "spacing": Field(Kind.STR, max_len=120),
        "notes": Field(Kind.TEXT, max_len=1000),
        # what the plan expects: "12 to 18 kg"
        "yield_min": Field(Kind.NUM, min_value=0, max_value=1_000_000),
        "yield_max": Field(Kind.NUM, min_value=0, max_value=1_000_000),
        "yield_unit": Field(Kind.STR, max_len=20),
        # left out this season: its jobs are not asked for
        "skipped": Field(Kind.BOOL),
        "position": Field(Kind.NUM),
    },
)

HOF_JOBS = Collection(
    name="hof_jobs",
    module="hof",
    write_roles=PLANNER_ROLES,
    cascade={"hof_log": "job_id"},
    fields={
        "season_id": Field(Kind.REF, required=True, ref="hof_seasons"),
        # empty: a job around the beds that belongs to no crop
        "crop_id": Field(Kind.REF, ref="hof_crops"),
        # a job about a group of animals instead (shearing, a vaccination)
        "group_id": Field(Kind.REF, ref="hof_groups"),
        "key": Field(Kind.STR, max_len=64, check=_check_key),
        "kind": Field(Kind.ENUM, required=True, choices=("indoors", "outdoors", "harvest", "care")),
        # a harvest window needs none
        "title": Field(Kind.STR, max_len=120),
        # the window, both days included; "to" before "from" runs into the next year
        "from": Field(Kind.STR, required=True, max_len=5, check=_check_day),
        "to": Field(Kind.STR, required=True, max_len=5, check=_check_day),
        "note": Field(Kind.STR, max_len=200),
        "optional": Field(Kind.BOOL),
        "after_frost": Field(Kind.BOOL),
        # [{"name", "quantity"}]: offered for a shopping list when the job is due
        "shopping": Field(Kind.JSON, max_len=8000),
        "position": Field(Kind.NUM),
    },
)

HOF_LOG = Collection(
    name="hof_log",
    module="hof",
    write_roles=PLANNER_ROLES,
    author_field="created_by",
    fields={
        "season_id": Field(Kind.REF, required=True, ref="hof_seasons"),
        "day": Field(Kind.DATE, required=True),
        # done, skipped: a job. harvest: a crop or a group, and an amount. note: a text.
        # plan: a note that came with the plan and stays at the top.
        "kind": Field(
            Kind.ENUM, required=True, choices=("done", "skipped", "harvest", "note", "plan")
        ),
        "job_id": Field(Kind.REF, ref="hof_jobs"),
        "crop_id": Field(Kind.REF, ref="hof_crops"),
        # what a group of animals gave (eggs, honey, wool) instead of a crop
        "group_id": Field(Kind.REF, ref="hof_groups"),
        "amount": Field(Kind.NUM, min_value=0, max_value=1_000_000),
        "unit": Field(Kind.STR, max_len=20),
        "title": Field(Kind.STR, max_len=120),
        "text": Field(Kind.TEXT, max_len=1000),
        "key": Field(Kind.STR, max_len=64, check=_check_key),
        "created_by": Field(Kind.REF, ref="members", server_only=True),
    },
)

# Where things grow. A household has plots, a plot has areas, and both stay
# from season to season: a bed is the same bed next year. A bed can lie in
# a block (what one fence encloses). A planting says what is in a bed in one
# season: where along it, and from when to when.
HOF_PLOTS = Collection(
    name="hof_plots",
    module="hof",
    write_roles=PLANNER_ROLES,
    cascade={"hof_areas": "plot_id"},
    fields={
        "key": Field(Kind.STR, max_len=64, check=_check_key),
        "name": Field(Kind.STR, required=True, max_len=120),
        "notes": Field(Kind.TEXT, max_len=1000),
        "position": Field(Kind.NUM),
        # the plot's boundary on its site plan: [[x, y], ...] in metres, north up
        "outline": Field(Kind.JSON, max_len=3000),
    },
)

HOF_AREAS = Collection(
    name="hof_areas",
    module="hof",
    write_roles=PLANNER_ROLES,
    cascade={"hof_areas": "parent_id", "hof_plantings": "area_id"},
    fields={
        "plot_id": Field(Kind.REF, required=True, ref="hof_plots"),
        "key": Field(Kind.STR, max_len=64, check=_check_key),
        "name": Field(Kind.STR, required=True, max_len=120),
        # bed: takes plantings. block: a group of beds. run, stall: for animals.
        # feature: what is only there to find one's way by (a tree, a shed).
        "kind": Field(
            Kind.ENUM,
            required=True,
            choices=("bed", "block", "run", "stall", "feature", "other"),
        ),
        # the block a bed lies in, on the same plot
        "parent_id": Field(Kind.REF, ref="hof_areas"),
        # what the area is for this season, such as a bed's theme
        "label": Field(Kind.STR, max_len=120),
        "length_m": Field(Kind.NUM, min_value=0.01, max_value=1000),
        "width_m": Field(Kind.NUM, min_value=0.01, max_value=1000),
        # where it lies on the site plan, in metres: a rectangle {"x", "y",
        # "w", "h"}, a circle {"cx", "cy", "radius"} or {"points": [[x, y], ...]}
        "shape": Field(Kind.JSON, max_len=3000),
        # animals may enter from this day on
        "animals_from": Field(Kind.STR, max_len=5, check=_check_day),
        "notes": Field(Kind.TEXT, max_len=1000),
        "position": Field(Kind.NUM),
    },
)

HOF_PLANTINGS = Collection(
    name="hof_plantings",
    module="hof",
    write_roles=PLANNER_ROLES,
    fields={
        "season_id": Field(Kind.REF, required=True, ref="hof_seasons"),
        "area_id": Field(Kind.REF, required=True, ref="hof_areas"),
        # empty: something that is no crop of the plan (green manure); then the label says what
        "crop_id": Field(Kind.REF, ref="hof_crops"),
        "label": Field(Kind.STR, max_len=120),
        # metres from the start of the bed; both empty: the whole bed
        "from_m": Field(Kind.NUM, min_value=0, max_value=1000),
        "to_m": Field(Kind.NUM, min_value=0.01, max_value=1000),
        # in the ground, both days included; "to" before "from" stays into the next year
        "from": Field(Kind.STR, required=True, max_len=5, check=_check_day),
        "to": Field(Kind.STR, required=True, max_len=5, check=_check_day),
        "harvest_from": Field(Kind.STR, max_len=5, check=_check_day),
        "amount": Field(Kind.STR, max_len=120),
        "notes": Field(Kind.TEXT, max_len=1000),
        # the id of the Hof file it came from (a planting has no key of its
        # own); empty: made by hand, and no import removes it
        "plan": Field(Kind.STR, max_len=64, check=_check_key),
    },
)

# The animals. A group is the animals kept and moved together; like plots
# and beds it stays from season to season. Where a group is, is a matter of
# record: every move is kept, so a run knows how long it has rested.
HOF_GROUPS = Collection(
    name="hof_groups",
    module="hof",
    write_roles=PLANNER_ROLES,
    cascade={"hof_moves": "group_id", "hof_jobs": "group_id", "hof_log": "group_id"},
    fields={
        "key": Field(Kind.STR, max_len=64, check=_check_key),
        "name": Field(Kind.STR, required=True, max_len=120),
        # one emoji
        "picture": Field(Kind.STR, max_len=16),
        "count": Field(Kind.INT, min_value=1, max_value=100_000),
        # what is counted when it is not animals ("colonies")
        "unit": Field(Kind.STR, max_len=30),
        # where the group may be put, in the order it moves on
        "areas": Field(Kind.REFS, ref="hof_areas"),
        # move on after so many days
        "rotate_days": Field(Kind.INT, min_value=1, max_value=366),
        "notes": Field(Kind.TEXT, max_len=1000),
        "position": Field(Kind.NUM),
    },
)

HOF_MOVES = Collection(
    name="hof_moves",
    module="hof",
    write_roles=PLANNER_ROLES,
    author_field="created_by",
    fields={
        "group_id": Field(Kind.REF, required=True, ref="hof_groups"),
        # from this day on the group is in these areas (several at once: the
        # ducks on the meadow and among the beds)
        "day": Field(Kind.DATE, required=True),
        "areas": Field(Kind.REFS, required=True, ref="hof_areas"),
        "created_by": Field(Kind.REF, ref="members", server_only=True),
    },
)

# What a server offers, sent with every sync response as "capabilities": an
# app shows only features its server has (the central app serves every
# version). Add a name with every new feature; never remove one.
# What clients may offer. From 1.1: "ics_import" (.ics files are read for
# importing) and "calendar_feeds" (subscription addresses for phone calendars).
# "push_shopping": phones can ask to hear about new items on a shopping list.
FEATURES = (
    "members",
    "shopping",
    "tasks",
    "points",
    "calendar",
    "meals",
    "pinboard",
    "ics_import",
    "calendar_feeds",
    "push_shopping",
)

COLLECTIONS: dict[str, Collection] = {
    c.name: c
    for c in (
        MEMBERS,
        SHOPPING_LISTS,
        SHOPPING_ITEMS,
        TASKS,
        COMPLETIONS,
        POINTS,
        REWARDS,
        REDEMPTIONS,
        EVENTS,
        EXTERNAL_CALENDARS,
        EXTERNAL_EVENTS,
        WEATHER,
        MEALS,
        NOTES,
        HOF_SEASONS,
        HOF_CROPS,
        HOF_JOBS,
        HOF_LOG,
        HOF_PLOTS,
        HOF_AREAS,
        HOF_PLANTINGS,
        HOF_GROUPS,
        HOF_MOVES,
    )
}

# Parts of Hubbub a household switches on (an admin, in the panel). An off
# module is not among the capabilities, so no app offers it, and writes to
# its collections are refused. "hof": the garden, season by season.
MODULES = ("hof",)
