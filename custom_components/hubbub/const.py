"""Constants for the Hubbub integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "hubbub"
NAME: Final = "Hubbub"

CONF_HOUSEHOLD_NAME: Final = "household_name"
CONF_FIRST_MEMBER: Final = "first_member"
CONF_BOOTSTRAPPED: Final = "bootstrapped"

PANEL_URL_PATH: Final = "hubbub"
PANEL_COMPONENT: Final = "hubbub-panel"
PANEL_TITLE: Final = "Hubbub"
PANEL_ICON: Final = "mdi:home-heart"
STATIC_URL: Final = "/hubbub_static"
PANEL_FILE: Final = "hubbub-panel.js"

STORAGE_VERSION: Final = 1
SAVE_DELAY: Final = 2  # seconds

SIGNAL_SELFCHECK: Final = "hubbub_selfcheck"
