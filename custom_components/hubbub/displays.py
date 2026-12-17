"""ESP32 displays: taps come in as ESPHome events.

A display runs the ``hubbub-display`` ESPHome package. It reads
``sensor.hubbub_today`` like any ESPHome device reads a Home Assistant state,
and reports a tap as an ``esphome.hubbub`` event. Home Assistant's ESPHome
integration forwards such events for every adopted device and adds the
device's ID, also when the device is not allowed to perform actions, so a
display needs no extra permission.

Only devices that belong to the ESPHome integration are listened to (an HA
admin adopted them), and they act as ``Role.SCREEN``: they can check off a
task for the member it is open for, tick off shopping items and put new items
on a shopping list, nothing else. A child's chore that needs approval stays
pending until a parent approves it.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import logging
import time
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from .domain import Household, Principal, RequestError, Role, new_ulid
from .domain import display as display_format

_LOGGER = logging.getLogger(__name__)

EVENT_TYPE = "esphome.hubbub"
ESPHOME_DOMAIN = "esphome"
# A person taps a few times a minute; anything faster is a stuck button or a bug.
MAX_TAPS = 30
PER_SECONDS = 60.0
MAX_ID = 64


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

    def __init__(self, hass: HomeAssistant, household: Household, clock: Any = time.time) -> None:
        """Bind to the household; call ``async_start`` to listen."""
        self._hass = hass
        self._household = household
        self._clock = clock
        self.seen: dict[str, DisplayInfo] = {}
        self._warned: set[str] = set()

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
            key = str(device_id)
            if key not in self._warned:
                self._warned.add(key)
                _LOGGER.warning("Ignoring %s from %s: not an ESPHome device", EVENT_TYPE, device_id)
            return
        assert isinstance(device_id, str)
        now = self._clock()
        info = self.seen.get(device_id)
        if info is None:
            info = self.seen[device_id] = DisplayInfo(device_id, name, now)
        info.name, info.last_seen = name, now
        while info.taps and info.taps[0] <= now - PER_SECONDS:
            info.taps.popleft()
        if len(info.taps) >= MAX_TAPS:
            info.last_error = "too_many_taps"
            return
        info.taps.append(now)
        self._handle(info, data)

    def _handle(self, info: DisplayInfo, data: Any) -> None:
        action = data.get("action")
        if action == "hello":
            version = data.get("version")
            info.version = version[:MAX_ID] if isinstance(version, str) else None
            return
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
                    op = display_format.add_item_op(
                        self._household, _text(data, "list"), name, new_ulid(), new_ulid()
                    )
                    principal = Principal(Role.SCREEN)
                case _:
                    raise RequestError("unknown_action")
            [result] = self._household.apply([op], principal)
        except RequestError as err:
            info.last_error = str(err)
            _LOGGER.debug("Display %s sent an invalid request: %s", info.name, err)
            return
        info.last_error = result.error
        if result.status == "rejected":
            # already_done is the usual case: someone else was quicker.
            _LOGGER.debug("Display %s: %s rejected (%s)", info.name, action, result.error)


def _text(data: Any, key: str, *, required: bool = True) -> str:
    value = data.get(key)
    if value in (None, "") and not required:
        return ""
    if not isinstance(value, str) or not 0 < len(value) <= MAX_ID:
        raise RequestError(f"invalid:{key}")
    return value
