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
from datetime import UTC, datetime, timedelta
import logging
from typing import Any

from .ids import is_ulid
from .schema import COLLECTIONS, Collection, Role, ValidationError

_LOGGER = logging.getLogger(__name__)

DATA_VERSION = 1
MAX_OPS_PER_REQUEST = 500
TOMBSTONE_RETENTION = timedelta(days=90)

_OP_KEYS = frozenset({"id", "type", "collection", "record_id", "fields"})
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


SYSTEM = Principal(Role.SYSTEM)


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


class _Rejected(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Household:
    """In-memory household state with operation-based updates."""

    def __init__(
        self,
        data: Mapping[str, Any] | None = None,
        now: Callable[[], datetime] = _utcnow,
    ) -> None:
        """Create a household, optionally from persisted data."""
        self._now = now
        self._listeners: list[Listener] = []
        data = data or {}
        meta = data.get("meta", {})
        self.seq: int = meta.get("seq", 0)
        self.purged_seq: int = meta.get("purged_seq", 0)
        self._seen_ops: dict[str, str] = dict(meta.get("seen_ops", {}))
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

    def records(self, collection: str) -> list[dict[str, Any]]:
        """Return all live records of a collection, ordered by creation."""
        return [r for r in self._records[collection].values() if not r["deleted"]]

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
        try:
            status = self._execute(op, principal, changes)
            result = OpResult(op_id, status)
        except _Rejected as err:
            result = OpResult(op_id, "rejected", err.code)
        except ValidationError as err:
            result = OpResult(op_id, "rejected", str(err))
        self._seen_ops[op_id] = _iso(self._now())
        return result

    def _execute(self, op: Mapping[str, Any], principal: Principal, changes: list[Change]) -> str:
        if not set(op) <= _OP_KEYS:
            raise _Rejected("invalid_op")
        coll = COLLECTIONS.get(op.get("collection"))  # type: ignore[arg-type]
        if coll is None:
            raise _Rejected("unknown_collection")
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
            if spec.ref is not None and value is not None and self.get(spec.ref, value) is None:
                raise _Rejected(f"invalid_ref:{name}")
            values[name] = value

        if existing is None:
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
            return "applied"

        if any(existing.get(name) != value for name, value in values.items()):
            existing.update(values)
            self._touch(existing)
            changes.append(Change(coll.name, record_id))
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
        for name in coll.fields:
            record.pop(name, None)
        record["deleted"] = True
        self._touch(record)
        changes.append(Change(coll.name, record_id))
        return "applied"
