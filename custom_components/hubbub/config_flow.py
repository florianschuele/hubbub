"""Config flow: set up one household."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
import voluptuous as vol

from .const import CONF_FIRST_MEMBER, CONF_HOUSEHOLD_NAME, DOMAIN

STEP_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOUSEHOLD_NAME, default="Family"): str,
        vol.Required(CONF_FIRST_MEMBER): str,
    }
)


class HubbubConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the household name and the first adult member."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the only step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input[CONF_HOUSEHOLD_NAME].strip()
            first = user_input[CONF_FIRST_MEMBER].strip()
            if not name or len(name) > 60:
                errors[CONF_HOUSEHOLD_NAME] = "invalid_name"
            if not first or len(first) > 60:
                errors[CONF_FIRST_MEMBER] = "invalid_name"
            if not errors:
                return self.async_create_entry(
                    title=name,
                    data={CONF_HOUSEHOLD_NAME: name, CONF_FIRST_MEMBER: first},
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(STEP_USER_SCHEMA, user_input),
            errors=errors,
        )
