"""ESP32 displays: taps come in as ESPHome events.

A display runs the ``hubbub-display`` ESPHome package. It reads
``sensor.hubbub_today`` like any ESPHome device reads a Home Assistant state,
and reports a tap as an ``esphome.hubbub`` event. Home Assistant's ESPHome
integration forwards such events for every adopted device and adds the
device's ID, also when the device is not allowed to perform actions, so a
display needs no extra permission.

Only devices that belong to the ESPHome integration are listened to (an HA
admin adopted them), and they act as ``Role.SCREEN``: they can check off a
task for the member it is open for, tick off shopping items, put new items
on a shopping list and pin a note, nothing else. A child's chore that needs
approval stays pending until a parent approves it. Who puts something on a
shopping list taps their face first, so the list shows who it was (anyone
may tap any face: it is a name on the list, not a permission).

A task, a calendar event or a meal can be added, changed or deleted at a
display once an adult has typed their PIN there. The display proves that with
``pin.display_proof`` (the PIN itself never leaves it) and then signs each
request with the same key (``pin.display_request``), for two minutes after its
last use, like the wall tablet. Shopping items and notes it may change freely.

Lights and thermostats picked in the panel are on the display too: it reads
them from ``sensor.hubbub_home`` and asks Hubbub to switch them
(``home_switch``, ``home_temperature``), like everyone else, without a PIN.
Hubbub switches only what is picked, so the display needs no permission to
perform Home Assistant actions.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
import hmac
import logging
import re
import secrets
import time
from typing import Any

from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from .domain import Household, Principal, RequestError, Role, new_ulid
from .domain import display as display_format
from .domain.pin import PinGuard, display_proof, display_request
from .events import EVENT_HOME_ACTION, EVENT_PIN_LOCKED
from .home import HomeControl, HomeError

_LOGGER = logging.getLogger(__name__)

EVENT_TYPE = "esphome.hubbub"
ESPHOME_DOMAIN = "esphome"
# A person taps a few times a minute; anything faster is a stuck button or a bug.
MAX_TAPS = 30
PER_SECONDS = 60.0
# All displays together: one ESPHome node can name any display's device ID.
MAX_TAPS_ALL = 2 * MAX_TAPS
# Senders that are not ESPHome devices are logged once each, up to this many.
MAX_WARNED = 20
MAX_ID = 64
# An adult's PIN opens one display for this long after its last use (as on the wall).
SESSION_IDLE_SECONDS = 120.0
# How a try went is shown to the displays for this long, and not more than this many.
RESULT_SECONDS = 60.0
MAX_RESULTS = 16
MAX_TEXT = 600  # of any text a display sends (20 member IDs); the operations have their own limits
MAX_SESSIONS = 8  # displays open with a PIN at the same time
# What a display chooses for a try (and then its session), and what it signs with.
_TAG = re.compile(r"[0-9a-f]{16}")
_MAC = re.compile(r"[0-9a-f]{64}")
_AUTH = re.compile(r"([0-9a-f]{16}):([1-9][0-9]{0,8}):([0-9a-f]{64})")


@dataclass
class PinSession:
    """An adult's PIN typed at a display: who, until when, the last request's number."""

    member_id: str
    expires: float
    counter: int = 0


@dataclass
class DisplayInfo:
    """What Hubbub knows about one display (not persisted; for logs and tests)."""

    device_id: str
    name: str
    last_seen: float
    version: str | None = None
    last_error: str | None = None
    taps: deque[float] = field(default_factory=deque)


class Displays:
    """Listens to displays and applies what they ask for."""

    def __init__(
        self,
        hass: HomeAssistant,
        household: Household,
        guard: PinGuard | None = None,
        clock: Callable[[], float] | None = None,
        home: HomeControl | None = None,
    ) -> None:
        """Bind to the household; call ``async_start`` to listen.

        ``guard`` counts wrong PINs; pass the wall tablet's, so that guessing
        at a display and at the wall count together.
        """
        self._hass = hass
        self._household = household
        self._home = home
        # looked up at each call, not bound once, so tests can move the time
        self._clock = clock or (lambda: time.monotonic())
        self._guard = guard or PinGuard()
        self.seen: dict[str, DisplayInfo] = {}
        self._warned: set[str] = set()
        self._all_taps: deque[float] = deque()
        # PIN entry: the number the next proof must contain, how the last tries and
        # requests went, and the open sessions; all by the tag the display chose.
        self._nonce = secrets.token_hex(16)
        self._results: dict[str, tuple[str, float]] = {}
        self._sessions: dict[str, PinSession] = {}
        # sessions that ended lately: their displays are told when they still send
        self._ended: dict[str, float] = {}
        self._listeners: list[Callable[[], None]] = []

    def listen(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call ``listener`` when ``unlock_info`` changes; returns how to stop."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def unlock_info(self) -> dict[str, Any]:
        """What the displays need for PIN entry (see ``display.overview``)."""
        now = self._clock()
        self._results = {
            tag: (result, at)
            for tag, (result, at) in self._results.items()
            if at > now - RESULT_SECONDS
        }
        return {
            "nonce": self._nonce,
            "results": {tag: result for tag, (result, _at) in self._results.items()},
        }

    def _unlock(self, info: DisplayInfo, data: Any) -> None:
        """An adult typed their PIN at a display."""
        member_id, proof, tag = _text(data, "member"), _text(data, "proof"), _text(data, "tag")
        if not _TAG.fullmatch(tag):
            raise RequestError("invalid:tag")
        if not _MAC.fullmatch(proof):
            raise RequestError("invalid:proof")
        member = self._household.get("members", member_id)
        pin_hash = member.get("pin_hash") if member else None
        if member is None or member["kind"] != "adult" or not pin_hash:
            raise RequestError("invalid:member")
        if _text(data, "nonce", required=False) != self._nonce:
            # Another display took this number a moment ago: not a wrong PIN, and not
            # a try either. The display signs the new number and sends again.
            self._report(tag, "again")
            return
        nonce, self._nonce = self._nonce, secrets.token_hex(16)  # one try per number
        if (retry := self._guard.retry_after(member_id)) > 0:
            result = f"wait:{int(retry) + 1}"
        else:
            # Counted before the check, as on the wall: guesses sent at once all count.
            locked_for = self._guard.failed(member_id)
            expected = display_proof(pin_hash, nonce, member_id, tag)
            if expected is not None and hmac.compare_digest(expected, proof):
                self._guard.succeeded(member_id)
                self._open(tag, member_id)
                result = "ok"
            else:
                result = f"wait:{int(locked_for)}" if locked_for else "no"
                if locked_for:
                    # someone is guessing: let automations tell a parent
                    self._hass.bus.async_fire(
                        EVENT_PIN_LOCKED,
                        {
                            "member_id": member_id,
                            "name": member["name"],
                            "seconds": int(locked_for),
                        },
                    )
        self._report(tag, result)
        info.last_error = None if result == "ok" else result

    def _report(self, tag: str, result: str) -> None:
        """Tell the displays how a try or a request went (through the sensor)."""
        if tag not in self._results and len(self._results) >= MAX_RESULTS:
            del self._results[min(self._results, key=lambda t: self._results[t][1])]
        self._results[tag] = (result, self._clock())
        for listener in list(self._listeners):
            listener()

    def _open(self, tag: str, member_id: str) -> None:
        now = self._clock()
        for old in [t for t, s in self._sessions.items() if s.expires <= now]:
            self._end(old)
        if tag not in self._sessions and len(self._sessions) >= MAX_SESSIONS:
            self._end(min(self._sessions, key=lambda t: self._sessions[t].expires))
        self._sessions[tag] = PinSession(member_id, now + SESSION_IDLE_SECONDS)

    def _end(self, tag: str) -> None:
        if self._sessions.pop(tag, None) is None:
            return
        if len(self._ended) >= MAX_SESSIONS:
            del self._ended[min(self._ended, key=self._ended.__getitem__)]
        self._ended[tag] = self._clock()

    def _adult(self, data: Any, action: str, fields: list[str]) -> tuple[Principal, str, int]:
        """The adult whose PIN signed this request; extends their two minutes.

        Returns the principal, the session's tag and the request's number.
        """
        found = _AUTH.fullmatch(_long(data, "auth"))
        if found is None:
            raise RequestError("invalid:auth")
        tag, counter, mac = found[1], int(found[2]), found[3]
        session = self._sessions.get(tag)
        now = self._clock()
        if session is not None and session.expires <= now:
            self._end(tag)
            session = None
        if session is None:
            # Only a display whose session just ended hears about it; a made-up tag
            # gets nothing into the sensor.
            if tag in self._ended:
                raise _Refused(tag, counter, "locked")
            raise RequestError("invalid:auth")
        member = self._household.get("members", session.member_id)
        pin_hash = member.get("pin_hash") if member else None
        expected = (
            display_request(pin_hash, tag, counter, action, fields)
            if member is not None and member["kind"] == "adult" and pin_hash
            else None
        )
        if expected is None or not hmac.compare_digest(expected, mac):
            # The PIN changed since (or someone who knows the tag is guessing, which
            # gets them no more than "lock" does): the PIN has to be typed again.
            self._end(tag)
            raise _Refused(tag, counter, "locked")
        if counter <= session.counter:
            raise RequestError("invalid:auth")  # sent before
        session.counter = counter
        session.expires = now + SESSION_IDLE_SECONDS
        # As that adult, like their own phone: Hubbub builds the operation itself, so
        # all the display decides is a title, a day and for whom.
        return Principal(Role.MEMBER, session.member_id), tag, counter

    @callback
    def async_start(self) -> Any:
        """Listen to display events; returns the function that stops listening."""
        return self._hass.bus.async_listen(EVENT_TYPE, self._on_event)

    def _device_name(self, device_id: Any) -> str | None:
        """The device's name if it is an enabled ESPHome device, else None."""
        if not isinstance(device_id, str):
            return None
        device = dr.async_get(self._hass).async_get(device_id)
        if device is None or device.disabled:
            return None
        entry_id = device.config_entry_id
        entry = self._hass.config_entries.async_get_entry(entry_id) if entry_id else None
        if entry is None or entry.domain != ESPHOME_DOMAIN:
            return None
        return device.name_by_user or device.name or device_id

    @callback
    def _on_event(self, event: Event) -> None:
        data = event.data
        device_id = data.get("device_id")
        name = self._device_name(device_id)
        if name is None:
            key = str(device_id)[:MAX_ID]
            if key not in self._warned and len(self._warned) < MAX_WARNED:
                self._warned.add(key)
                more = " (not logged again for others)" if len(self._warned) == MAX_WARNED else ""
                _LOGGER.warning(
                    "Ignoring %s from %s: not an ESPHome device%s", EVENT_TYPE, key, more
                )
            return
        assert isinstance(device_id, str)
        now = self._clock()
        info = self.seen.get(device_id)
        if info is None:
            info = self.seen[device_id] = DisplayInfo(device_id, name, now)
        info.name, info.last_seen = name, now
        while info.taps and info.taps[0] <= now - PER_SECONDS:
            info.taps.popleft()
        while self._all_taps and self._all_taps[0] <= now - PER_SECONDS:
            self._all_taps.popleft()
        if len(info.taps) >= MAX_TAPS or len(self._all_taps) >= MAX_TAPS_ALL:
            info.last_error = "too_many_taps"
            return
        info.taps.append(now)
        self._all_taps.append(now)
        self._handle(info, data)

    def _handle(self, info: DisplayInfo, data: Any) -> None:
        action = data.get("action")
        if action == "hello":
            version = data.get("version")
            info.version = version[:MAX_ID] if isinstance(version, str) else None
            return
        session, counter = "", 0
        try:
            match action:
                case "complete":
                    task_id, member_id = _text(data, "task"), _text(data, "member")
                    due = _text(data, "due", required=False)
                    op = display_format.complete_op(task_id, member_id, due, new_ulid(), new_ulid())
                    principal = Principal(Role.SCREEN, member_id)
                case "check":
                    op = display_format.check_op(_text(data, "item"), new_ulid())
                    principal = Principal(Role.SCREEN)
                case "add_item":
                    name = data.get("name")
                    if not isinstance(name, str):
                        raise RequestError("invalid:name")
                    # who tapped their face first; displays before 1.8 do not say, and a
                    # member removed meanwhile is no reason to lose the item
                    adder = _text(data, "member", required=False) or None
                    if adder is not None and self._household.get("members", adder) is None:
                        adder = None
                    op = display_format.add_item_op(
                        self._household, _text(data, "list"), name, new_ulid(), new_ulid()
                    )
                    principal = Principal(Role.SCREEN, adder)
                case "wish":
                    member_id = _text(data, "member")
                    op = display_format.wish_op(
                        _text(data, "reward"), member_id, new_ulid(), new_ulid()
                    )
                    principal = Principal(Role.SCREEN, member_id)
                case "decide":
                    fields = [_text(data, "wish"), _text(data, "answer")]
                    principal, session, counter = self._adult(data, action, fields)
                    wish, answer = fields
                    op = display_format.decide_op(self._household, wish, answer, new_ulid())
                case "add_ingredients":
                    ops = display_format.ingredients_ops(
                        self._household, _text(data, "meal"), _text(data, "list")
                    )
                    self._household.apply(ops, Principal(Role.SCREEN))
                    return
                case "add_note":
                    op = display_format.add_note_op(
                        self._household,
                        _long(data, "text"),
                        _text(data, "color", required=False),
                        new_ulid(),
                        new_ulid(),
                    )
                    principal = Principal(Role.SCREEN)
                case "home_switch" | "home_temperature":
                    self._home_act(info, action, data)
                    return
                case "unlock":
                    self._unlock(info, data)
                    return
                case "lock":
                    # Anyone may close a session early; that only costs a PIN.
                    self._end(_text(data, "session"))
                    return
                case "add_task":
                    fields = [
                        _long(data, "title"),
                        _long(data, "members", required=False),
                        _text(data, "due", required=False),
                    ]
                    principal, session, counter = self._adult(data, action, fields)
                    title, members, due = fields
                    op = display_format.add_task_op(
                        self._household, title, members, due, new_ulid(), new_ulid()
                    )
                case "add_event":
                    fields = [
                        _long(data, "title"),
                        _text(data, "date"),
                        _text(data, "time", required=False),
                        _long(data, "members", required=False),
                    ]
                    principal, session, counter = self._adult(data, action, fields)
                    title, day, at, members = fields
                    op = display_format.add_event_op(
                        self._household, title, day, at, members, new_ulid(), new_ulid()
                    )
                case "edit_item":
                    # renaming or deleting (no name) is open to all, like adding
                    op = display_format.edit_item_op(
                        self._household,
                        _text(data, "item"),
                        _long(data, "name", required=False),
                        new_ulid(),
                    )
                    principal = Principal(Role.SCREEN)
                case "edit_note":
                    op = display_format.edit_note_op(
                        self._household,
                        _text(data, "note"),
                        _long(data, "text", required=False),
                        _text(data, "color", required=False),
                        new_ulid(),
                    )
                    principal = Principal(Role.SCREEN)
                case "edit_task":
                    fields = [
                        _text(data, "task"),
                        _long(data, "title", required=False),
                        _long(data, "members", required=False),
                        _text(data, "due", required=False),
                    ]
                    principal, session, counter = self._adult(data, action, fields)
                    task, title, members, due = fields
                    op = display_format.edit_task_op(
                        self._household, task, title, members, due, new_ulid()
                    )
                case "edit_event":
                    fields = [
                        _text(data, "event"),
                        _long(data, "title", required=False),
                        _text(data, "date", required=False),
                        _text(data, "time", required=False),
                        _long(data, "members", required=False),
                    ]
                    principal, session, counter = self._adult(data, action, fields)
                    event, title, day, at, members = fields
                    op = display_format.edit_event_op(
                        self._household, event, title, day, at, members, new_ulid()
                    )
                case "add_meal":
                    fields = [
                        _long(data, "title"),
                        _text(data, "date"),
                        _text(data, "slot"),
                        _text(data, "cook", required=False),
                    ]
                    principal, session, counter = self._adult(data, action, fields)
                    title, day, slot, cook = fields
                    op = display_format.add_meal_op(
                        self._household, title, day, slot, cook, new_ulid(), new_ulid()
                    )
                case "edit_meal":
                    fields = [
                        _text(data, "meal"),
                        _long(data, "title", required=False),
                        _text(data, "date", required=False),
                        _text(data, "slot", required=False),
                        _text(data, "cook", required=False),
                    ]
                    principal, session, counter = self._adult(data, action, fields)
                    meal, title, day, slot, cook = fields
                    op = display_format.edit_meal_op(
                        self._household, meal, title, day, slot, cook, new_ulid()
                    )
                case _:
                    raise RequestError("unknown_action")
            [result] = self._household.apply([op], principal)
        except _Refused as err:
            # the display thinks it is open: tell it to ask for the PIN again
            info.last_error = err.reason
            self._report(err.tag, f"{err.counter}:{err.reason}")
            return
        except RequestError as err:
            info.last_error = str(err)
            _LOGGER.debug("Display %s sent an invalid request: %s", info.name, err)
            if session:
                self._report(session, f"{counter}:error")  # signed, but not something Hubbub takes
            return
        if session:
            self._report(session, f"{counter}:{'ok' if result.status == 'applied' else 'error'}")
        info.last_error = result.error
        if result.status == "rejected":
            # already_done is the usual case: someone else was quicker.
            _LOGGER.debug("Display %s: %s rejected (%s)", info.name, action, result.error)

    def _home_act(self, info: DisplayInfo, action: str, data: Any) -> None:
        """A light or a thermostat tapped at a display: only what is picked."""
        if self._home is None:
            raise RequestError("unavailable")
        row_id = _long(data, "entity")
        try:
            self._home.members(row_id)
        except HomeError as err:
            raise RequestError(str(err)) from err
        change: dict[str, Any]
        if action == "home_switch":
            on = data.get("on")
            if on not in ("on", "off"):
                raise RequestError("invalid:on")
            change = {"on": on == "on"}
        else:
            try:
                temperature = float(_text(data, "temperature"))
            except ValueError as err:
                raise RequestError("invalid:temperature") from err
            change = {"temperature": temperature}
        self._hass.async_create_task(self._async_home_act(info, row_id, change))

    async def _async_home_act(self, info: DisplayInfo, row_id: str, change: dict[str, Any]) -> None:
        assert self._home is not None
        context = Context()
        try:
            if "on" in change:
                await self._home.async_switch(row_id, change["on"], context)
            else:
                await self._home.async_set_temperature(row_id, change["temperature"], context)
        except HomeError as err:
            info.last_error = str(err)
            _LOGGER.debug("Display %s: %s not switched (%s)", info.name, row_id, err)
            return
        info.last_error = None
        self._hass.bus.async_fire(
            EVENT_HOME_ACTION,
            {"device_id": info.device_id, "entity_id": row_id, **change},
            context=context,
        )


def _text(data: Any, key: str, *, required: bool = True) -> str:
    value = data.get(key)
    if value in (None, "") and not required:
        return ""
    if not isinstance(value, str) or not 0 < len(value) <= MAX_ID:
        raise RequestError(f"invalid:{key}")
    return value


class _Refused(RequestError):
    """A signed request for a session that is over: the display is told."""

    def __init__(self, tag: str, counter: int, reason: str) -> None:
        super().__init__(reason)
        self.tag, self.counter, self.reason = tag, counter, reason


def _long(data: Any, key: str, *, required: bool = True) -> str:
    """A text typed on the display, or a list of IDs (longer than one ID)."""
    value = data.get(key)
    if value in (None, "") and not required:
        return ""
    if not isinstance(value, str) or not 0 < len(value) <= MAX_TEXT:
        raise RequestError(f"invalid:{key}")
    return value
