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
# Lovelace cards: a tiny loader on every page, the cards themselves on demand
CARDS_LOADER_FILE: Final = "hubbub-cards-loader.js"
CARDS_FILE: Final = "hubbub-cards.js"

STORAGE_VERSION: Final = 1
SAVE_DELAY: Final = 2  # seconds

SIGNAL_SELFCHECK: Final = "hubbub_selfcheck"
# the household changed; payload: the new cursor. Survives reloads of the entry.
SIGNAL_CHANGED: Final = "hubbub_changed"
CONF_WEATHER_ENTITY: Final = "weather_entity"
# lights, switches and thermostats the phones may show and switch (picked in the panel)
CONF_HOME_ENTITIES: Final = "home_entities"
# thermostats that act as one row, switches shown with the heating, own names
CONF_HOME_GROUPS: Final = "home_groups"
CONF_HOME_HEATING: Final = "home_heating"
CONF_HOME_NAMES: Final = "home_names"
# a picked entity, or the pick, changed (debounced). Survives reloads of the entry.
SIGNAL_HOME_CHANGED: Final = "hubbub_home_changed"
# shopping list id -> the to-do entity whose items move to it (picked in the panel)
CONF_SHOPPING_SOURCES: Final = "shopping_sources"
CONF_DIGEST_TIME: Final = "digest_time"
CONF_TASKS_TIME: Final = "tasks_time"
