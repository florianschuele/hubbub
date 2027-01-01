"""The household: all planner data and the rules for changing it.

Every change, whether it comes from the HA panel, a paired phone or an HA
action, is an *operation*. The household applies operations in arrival order,
assigns each changed record a new sequence number (``seq``) and lets clients
pull everything that changed since their cursor. This module has no Home
Assistant imports; persistence and transports live outside.

Conflict rules (see DESIGN.md, section 7.1):

* last writer wins per field (operations carry only the fields they change),
* deletions win over edits (a tombstone is never revived),
* operation IDs make retries idempotent.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
import copy
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
import logging
from typing import Any

from .agenda import in_years, stable_ulid
from .ids import is_ulid, new_ulid
from .migrations import DATA_VERSION, migrate
from .rules import RULES
from .schema import (
    COLLECTIONS,
    FEATURES,
    MODULES,
    Collection,
    Kind,
    Rejected,
    Role,
    ValidationError,
)

_LOGGER = logging.getLogger(__name__)

MAX_OPS_PER_REQUEST = 500
TOMBSTONE_RETENTION = timedelta(days=90)
# Bounds on what clients can make Home Assistant store. Records count with
# their tombstones; collections that keep history get more room. Home
# Assistant's own writes (mirrored calendars, points) are not limited.
MAX_RECORDS = 10_000
MAX_HISTORY_RECORDS = 100_000
_HISTORY = frozenset({"completions", "points", "redemptions", "meals"})
# Operation IDs remembered against applying an operation twice (90 days, or
# fewer if there are more than this many).
MAX_SEEN_OPS = 50_000

_OP_KEYS = frozenset({"id", "type", "collection", "record_id", "fields"})
# rejections that do not depend on the household's state
_MALFORMED = (
    "invalid_op",
    "unknown_collection",
    "invalid_record_id",
    "unknown_field:",
    "read_only:",
)
_META_KEYS = ("id", "seq", "created_at", "updated_at", "deleted")


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Principal:
    """Who is acting."""

    role: Role
    member_id: str | None = None
    # SYSTEM writing for whoever calls a Home Assistant action: the record limits still apply
    limited: bool = False


SYSTEM = Principal(Role.SYSTEM)
HA_ACTION = Principal(Role.SYSTEM, limited=True)


@dataclass(frozen=True)
class OpResult:
    """Outcome of one operation."""

    op_id: str
    status: str  # applied | duplicate | ignored | rejected
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """Serialize for transports."""
        result: dict[str, Any] = {"id": self.op_id, "status": self.status}
        if self.error is not None:
            result["error"] = self.error
        return result


class RequestError(ValueError):
    """The request as a whole is invalid (not a single operation)."""


@dataclass(frozen=True)
class Change:
    """A record that changed in one batch."""

    collection: str
    record_id: str


Listener = Callable[[list[Change]], None]


_Rejected = Rejected


class Household:
    """In-memory household state with operation-based updates."""

    def __init__(
        self,
        data: Mapping[str, Any] | None = None,
        now: Callable[[], datetime] = _utcnow,
        tz: tzinfo = UTC,
    ) -> None:
        """Create a household, optionally from persisted data of any version.

        ``tz`` is the household's time zone; it decides what "today" is for
        due dates.
        """
        self._now = now
        self.tz = tz
        self._listeners: list[Listener] = []
        data = migrate(data or {})  # raises NewerDataError for data of a newer version
        meta = data.get("meta", {})
        self.seq: int = meta.get("seq", 0)
        self.purged_seq: int = meta.get("purged_seq", 0)
        self._seen_ops: dict[str, str] = dict(meta.get("seen_ops", {}))
        self._modules: frozenset[str] = frozenset(meta.get("modules") or ()) & frozenset(MODULES)
        self._records: dict[str, dict[str, dict[str, Any]]] = {
            name: copy.deepcopy(dict(data.get(name, {}))) for name in COLLECTIONS
        }

    # ----------------------------------------------------------------- reading

    def get(self, collection: str, record_id: str) -> dict[str, Any] | None:
        """Return a live (non-deleted) record, or None."""
        record = self._records[collection].get(record_id)
        if record is None or record["deleted"]:
            return None
        return record

    def known(self, collection: str, record_id: str) -> str | None:
        """``live``, ``deleted`` (a put would be ignored) or None (never seen)."""
        record = self._records[collection].get(record_id)
        if record is None:
            return None
        return "deleted" if record["deleted"] else "live"

    def records(self, collection: str) -> list[dict[str, Any]]:
        """Return all live records of a collection, ordered by creation."""
        return [r for r in self._records[collection].values() if not r["deleted"]]

    @property
    def modules(self) -> list[str]:
        """The modules that are switched on, in the order of ``MODULES``."""
        return [name for name in MODULES if name in self._modules]

    def set_modules(self, modules: Iterable[str]) -> None:
        """Switch modules on and off (an admin's decision; nothing is deleted)."""
        wanted = frozenset(modules)
        if not wanted <= frozenset(MODULES):
            raise ValueError("unknown_module")
        if wanted != self._modules:
            self._modules = wanted
            # No record changed, but what the household offers did: a new
            # sequence number makes every client ask again.
            self.seq += 1
            self._notify([])

    def capabilities(self) -> list[str]:
        """What this household offers its apps: every feature, and the modules that are on."""
        return [*FEATURES, *self.modules]

    def today(self) -> date:
        """The current date in the household's time zone."""
        return self._now().astimezone(self.tz).date()

    def balance(self, member_id: str) -> int:
        """Points balance of a member: the sum of their ledger."""
        return sum(p["delta"] for p in self.records("points") if p["member_id"] == member_id)

    def reserved(self, member_id: str) -> int:
        """Points promised to reward requests that await a decision."""
        return sum(
            r["cost"] or 0
            for r in self.records("redemptions")
            if r["member_id"] == member_id and r["status"] == "requested"
        )

    def public(self, collection: str, record: Mapping[str, Any]) -> dict[str, Any]:
        """Return a copy of a record without private fields."""
        coll = COLLECTIONS[collection]
        if record["deleted"]:
            return {key: record[key] for key in _META_KEYS}
        result = {key: record[key] for key in _META_KEYS}
        for name in coll.public_fields:
            result[name] = record.get(name)
        return result

    def changes_since(self, cursor: int | None) -> tuple[list[dict[str, Any]], bool]:
        """Return (changes, full) for a client at ``cursor``.

        ``full`` means the client must replace its replica: its cursor is from
        before purged tombstones, from another server, or missing.
        """
        full = cursor is None or cursor < self.purged_seq or cursor > self.seq
        since = 0 if cursor is None else cursor
        changes: list[dict[str, Any]] = []
        for name, records in self._records.items():
            for record in records.values():
                if full:
                    if record["deleted"]:
                        continue
                elif record["seq"] <= since:
                    continue
                changes.append({"collection": name, "record": self.public(name, record)})
        changes.sort(key=lambda c: c["record"]["seq"])
        return changes, full

    # ----------------------------------------------------------------- writing

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        """Call listener after every batch that changed something."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def apply(self, ops: Iterable[Any], principal: Principal) -> list[OpResult]:
        """Apply operations in order and notify listeners once."""
        ops = list(ops)
        if len(ops) > MAX_OPS_PER_REQUEST:
            raise RequestError("too_many_ops")
        changes: list[Change] = []
        results = [self._apply_one(op, principal, changes) for op in ops]
        if changes:
            self._notify(changes)
        return results

    def sync(self, cursor: int | None, ops: Iterable[Any], principal: Principal) -> dict[str, Any]:
        """Push operations and pull changes: the one sync round trip."""
        if cursor is not None and (isinstance(cursor, bool) or not isinstance(cursor, int)):
            raise RequestError("invalid_cursor")
        results = self.apply(ops, principal)
        changes, full = self.changes_since(cursor)
        return {
            "results": [r.as_dict() for r in results],
            "changes": changes,
            "full": full,
            "cursor": self.seq,
        }

    def set_private_field(self, collection: str, record_id: str, name: str, value: Any) -> None:
        """Set a server-only field directly (for example a PIN hash)."""
        record = self.get(collection, record_id)
        if record is None:
            raise KeyError(record_id)
        if record.get(name) == value:
            return
        record[name] = value
        self._touch(record)
        self._notify([Change(collection, record_id)])

    def set_pin_hash(self, member_id: str, pin_hash: str | None) -> None:
        """Store or clear a member's PIN hash (hashing happens outside)."""
        record = self.get("members", member_id)
        if record is None:
            raise KeyError(member_id)
        record["pin_hash"] = pin_hash
        record["has_pin"] = pin_hash is not None
        self._touch(record)
        self._notify([Change("members", member_id)])

    def adjust_points(
        self, member_id: str, delta: int, note: str | None, by: str | None
    ) -> dict[str, Any]:
        """Correct a member's points by hand (admins, HA actions)."""
        if self.get("members", member_id) is None:
            raise Rejected("invalid_ref:member_id")
        if by is not None and self.get("members", by) is None:
            by = None
        values = {"member_id": member_id, "delta": delta, "reason": "adjustment", "note": note}
        values = {k: COLLECTIONS["points"].fields[k].validate(k, v) for k, v in values.items()}
        changes: list[Change] = []
        record_id = self.create("points", {**values, "by": by}, changes)
        self._notify(changes)
        return self.public("points", self._records["points"][record_id])

    def mirror_external(self, calendar_id: str, items: list[Mapping[str, Any]]) -> bool:
        """Replace the mirrored events of an external calendar.

        ``items`` are occurrences with ``summary``, ``start``, ``end`` and
        optionally ``description`` and ``location``. Records get stable IDs, so
        an unchanged occurrence keeps its record and costs nothing to sync.
        Returns whether anything changed.
        """
        if self.get("external_calendars", calendar_id) is None:
            return False
        limits = COLLECTIONS["external_events"].fields
        wanted: dict[str, dict[str, Any]] = {}

        def text(item: Mapping[str, Any], name: str) -> str | None:
            value = item.get(name)
            return str(value)[: limits[name].max_len] if value else None

        for item in items:
            summary, start, end = (
                text(item, "summary") or "",
                str(item["start"])[:40],
                str(item["end"])[:40],
            )
            if not (in_years(start) and in_years(end)):
                continue  # year 9999 breaks every reader that moves it into a zone
            values = {
                "calendar_id": calendar_id,
                "summary": summary,
                "description": text(item, "description"),
                "location": text(item, "location"),
                "start": start,
                "end": end,
            }
            key = "\0".join((calendar_id, start, end, summary))
            record_id = stable_ulid(key)
            while record_id in wanted:  # identical twins
                key += "\0"
                record_id = stable_ulid(key)
            wanted[record_id] = values

        changes: list[Change] = []
        table = self._records["external_events"]
        for record_id, record in list(table.items()):
            if record["deleted"] or record["calendar_id"] != calendar_id:
                continue
            if record_id not in wanted:
                self._delete(COLLECTIONS["external_events"], record_id, changes)
        for record_id, values in wanted.items():
            existing = table.get(record_id)
            if existing is not None and not existing["deleted"]:
                self.update("external_events", record_id, values, changes)
                continue
            if existing is not None:  # an old tombstone with the same key: revive it
                del table[record_id]
            self._create_with_id("external_events", record_id, values, changes)
        if changes:
            self._notify(changes)
        return bool(changes)

    def subscribe_calendar(
        self, url: str, values: Mapping[str, Any], calendar_id: str | None = None
    ) -> str:
        """Add a calendar read from an .ics address, or give one a new address.

        The address stays on the server (it is the key to someone's calendar);
        ``values`` may set ``name``, ``color`` and ``member_id``.
        """
        fields = COLLECTIONS["external_calendars"].fields
        clean = {
            name: fields[name].validate(name, values[name])
            for name in ("name", "color", "member_id")
            if name in values
        }
        member_id = clean.get("member_id")
        if member_id is not None and self.get("members", member_id) is None:
            raise Rejected("invalid_ref:member_id")
        clean["url"] = fields["url"].validate("url", url)
        changes: list[Change] = []
        if calendar_id is None:
            calendar_id = self.create("external_calendars", {**clean, "source": "ics"}, changes)
        else:
            record = self.get("external_calendars", calendar_id)
            if record is None or record.get("source") != "ics":
                raise Rejected("not_found")
            self.update("external_calendars", calendar_id, {**clean, "error": None}, changes)
        if changes:
            self._notify(changes)
        return calendar_id

    def mirror_weather(self, values: Mapping[str, Any] | None) -> bool:
        """Set (or with None remove) the household's weather record."""
        record_id = stable_ulid("weather")
        changes: list[Change] = []
        existing = self._records["weather"].get(record_id)
        if values is None:
            if existing is not None and not existing["deleted"]:
                self._delete(COLLECTIONS["weather"], record_id, changes)
        else:
            fields = COLLECTIONS["weather"].fields
            clean = {name: fields[name].validate(name, values.get(name)) for name in fields}
            if existing is not None and not existing["deleted"]:
                self.update("weather", record_id, clean, changes)
            else:
                if existing is not None:
                    del self._records["weather"][record_id]
                self._create_with_id("weather", record_id, clean, changes)
        if changes:
            self._notify(changes)
        return bool(changes)

    # ------------------------------------------------- server-side effects

    def create(self, collection: str, values: Mapping[str, Any], changes: list[Change]) -> str:
        """Create a record without permission checks (derived records only)."""
        record_id = new_ulid()
        self._create_with_id(collection, record_id, values, changes)
        return record_id

    def _create_with_id(
        self, collection: str, record_id: str, values: Mapping[str, Any], changes: list[Change]
    ) -> None:
        record: dict[str, Any] = {
            "id": record_id,
            "seq": 0,
            "created_at": _iso(self._now()),
            "updated_at": "",
            "deleted": False,
        }
        record.update(dict.fromkeys(COLLECTIONS[collection].fields))
        record.update(values)
        self._records[collection][record_id] = record
        self._touch(record)
        changes.append(Change(collection, record_id))

    def update(
        self, collection: str, record_id: str, values: Mapping[str, Any], changes: list[Change]
    ) -> None:
        """Change a live record without permission checks (derived changes only)."""
        record = self.get(collection, record_id)
        if record is None or all(record.get(k) == v for k, v in values.items()):
            return
        record.update(values)
        self._touch(record)
        changes.append(Change(collection, record_id))

    def compact(self) -> None:
        """Drop tombstones and remembered operation IDs past the retention period."""
        horizon = _iso(self._now() - TOMBSTONE_RETENTION)
        changed = False
        for records in self._records.values():
            for record_id, record in list(records.items()):
                if record["deleted"] and record["updated_at"] < horizon:
                    self.purged_seq = max(self.purged_seq, record["seq"])
                    del records[record_id]
                    changed = True
        for op_id, seen_at in list(self._seen_ops.items()):
            if seen_at < horizon:
                del self._seen_ops[op_id]
                changed = True
        if changed:
            self._notify([])

    # ------------------------------------------------------------- persisting

    def meta_data(self) -> dict[str, Any]:
        """Persistable metadata (sequence counter, seen operations)."""
        return {
            "version": DATA_VERSION,
            "seq": self.seq,
            "purged_seq": self.purged_seq,
            "seen_ops": dict(self._seen_ops),
            "modules": self.modules,
        }

    def collection_data(self, collection: str) -> dict[str, Any]:
        """Persistable records of one collection, including tombstones."""
        return copy.deepcopy(self._records[collection])

    # --------------------------------------------------------------- internal

    def _notify(self, changes: list[Change]) -> None:
        for listener in list(self._listeners):
            try:
                listener(changes)
            except Exception:
                _LOGGER.exception("Error in household listener")

    def _touch(self, record: dict[str, Any]) -> None:
        self.seq += 1
        record["seq"] = self.seq
        record["updated_at"] = _iso(self._now())

    def _apply_one(self, op: Any, principal: Principal, changes: list[Change]) -> OpResult:
        if not isinstance(op, Mapping) or not is_ulid(op.get("id")):
            return OpResult(
                str(op.get("id")) if isinstance(op, Mapping) else "", "rejected", "invalid_op"
            )
        op_id: str = op["id"]
        if op_id in self._seen_ops:
            return OpResult(op_id, "duplicate")
        malformed = False
        try:
            status = self._execute(op, principal, changes)
            result = OpResult(op_id, status)
        except _Rejected as err:
            result = OpResult(op_id, "rejected", err.code)
            malformed = err.code.startswith(_MALFORMED)
        except ValidationError as err:
            result = OpResult(op_id, "rejected", str(err))
            malformed = True
        except Exception:
            # A bug must not end the batch half applied, unsaved and unannounced.
            _LOGGER.exception("Hubbub could not apply %s", op_id)
            result = OpResult(op_id, "rejected", "internal")
        if not malformed:
            # A malformed operation is refused the same way whenever it comes
            # again; remembering it would only let a client fill the store.
            self._seen_ops[op_id] = _iso(self._now())
            if len(self._seen_ops) > MAX_SEEN_OPS:
                del self._seen_ops[next(iter(self._seen_ops))]  # the oldest
        return result

    def _execute(self, op: Mapping[str, Any], principal: Principal, changes: list[Change]) -> str:
        if not set(op) <= _OP_KEYS:
            raise _Rejected("invalid_op")
        coll = COLLECTIONS.get(op.get("collection"))  # type: ignore[arg-type]
        if coll is None:
            raise _Rejected("unknown_collection")
        if coll.module is not None and coll.module not in self._modules:
            raise _Rejected("module_off")
        if principal.role not in coll.write_roles:
            raise _Rejected("forbidden")
        record_id = op.get("record_id")
        if not isinstance(record_id, str) or not is_ulid(record_id):
            raise _Rejected("invalid_record_id")
        match op.get("type"):
            case "put":
                fields = op.get("fields", {})
                if not isinstance(fields, Mapping):
                    raise _Rejected("invalid_op")
                return self._put(coll, record_id, fields, principal, changes)
            case "delete":
                if "fields" in op:
                    raise _Rejected("invalid_op")
                rules = RULES.get(coll.name)
                record = self.get(coll.name, record_id)
                if rules is not None and record is not None:
                    rules.check_delete(self, record, principal)
                return self._delete(coll, record_id, changes)
        raise _Rejected("invalid_op")

    def _put(
        self,
        coll: Collection,
        record_id: str,
        fields: Mapping[str, Any],
        principal: Principal,
        changes: list[Change],
    ) -> str:
        records = self._records[coll.name]
        existing = records.get(record_id)
        if existing is not None and existing["deleted"]:
            return "ignored"  # deletions win over edits

        values: dict[str, Any] = {}
        for name, raw in fields.items():
            spec = coll.fields.get(name)
            if spec is None:
                raise _Rejected(f"unknown_field:{name}")
            if spec.server_only and principal.role is not Role.SYSTEM:
                raise _Rejected(f"read_only:{name}")
            value = spec.validate(name, raw)
            if spec.ref is not None and value is not None:
                targets = value if spec.kind is Kind.REFS else [value]
                if any(self.get(spec.ref, target) is None for target in targets):
                    raise _Rejected(f"invalid_ref:{name}")
            values[name] = value

        rules = RULES.get(coll.name)
        if rules is not None:
            values = rules.check_put(self, existing, values, principal)

        if existing is None:
            limit = MAX_HISTORY_RECORDS if coll.name in _HISTORY else MAX_RECORDS
            exempt = principal.role is Role.SYSTEM and not principal.limited
            if not exempt and len(records) >= limit:
                raise _Rejected("limit")
            if (
                coll.author_field is not None
                and coll.author_field not in values
                and principal.member_id is not None
            ):
                values[coll.author_field] = principal.member_id
            for name, spec in coll.fields.items():
                if spec.required and values.get(name) is None:
                    raise _Rejected(f"required:{name}")
            record: dict[str, Any] = {
                "id": record_id,
                "seq": 0,
                "created_at": _iso(self._now()),
                "updated_at": "",
                "deleted": False,
            }
            record.update(dict.fromkeys(coll.fields))
            record.update(values)
            records[record_id] = record
            self._touch(record)
            changes.append(Change(coll.name, record_id))
            if rules is not None:
                rules.after_put(self, record, None, principal, changes)
            return "applied"

        if any(existing.get(name) != value for name, value in values.items()):
            previous = dict(existing)
            existing.update(values)
            self._touch(existing)
            changes.append(Change(coll.name, record_id))
            if rules is not None:
                rules.after_put(self, existing, previous, principal, changes)
        return "applied"

    def _delete(self, coll: Collection, record_id: str, changes: list[Change]) -> str:
        record = self._records[coll.name].get(record_id)
        if record is None or record["deleted"]:
            return "ignored"
        for child_name, foreign_key in coll.cascade.items():
            child = COLLECTIONS[child_name]
            for child_id, child_record in list(self._records[child_name].items()):
                if not child_record["deleted"] and child_record.get(foreign_key) == record_id:
                    self._delete(child, child_id, changes)
        previous = dict(record)
        for name in coll.fields:
            record.pop(name, None)
        record["deleted"] = True
        self._touch(record)
        changes.append(Change(coll.name, record_id))
        rules = RULES.get(coll.name)
        if rules is not None:
            rules.after_delete(self, previous, changes)
        return "applied"
