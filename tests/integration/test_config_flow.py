"""Config flow tests."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.hubbub.const import CONF_FIRST_MEMBER, CONF_HOUSEHOLD_NAME, DOMAIN


async def test_user_flow_creates_household(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOUSEHOLD_NAME: "  ", CONF_FIRST_MEMBER: "Anna"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_HOUSEHOLD_NAME: "invalid_name"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOUSEHOLD_NAME: " The Millers ", CONF_FIRST_MEMBER: "Anna"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "The Millers"
    await hass.async_block_till_done()

    entry = hass.config_entries.async_entries(DOMAIN)[0]
    members = entry.runtime_data.household.records("members")
    assert [(m["name"], m["kind"]) for m in members] == [("Anna", "adult")]


async def test_only_one_household(hass: HomeAssistant, setup_hubbub) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"
