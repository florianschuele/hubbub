"""Shared entity helpers."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import DOMAIN, NAME

if TYPE_CHECKING:
    from . import HubbubConfigEntry


def device_info(entry: HubbubConfigEntry) -> DeviceInfo:
    """The one service device that groups all Hubbub entities."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=NAME,
        entry_type=DeviceEntryType.SERVICE,
        manufacturer="Hubbub",
    )
