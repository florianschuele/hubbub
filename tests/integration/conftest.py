"""Shared fixtures."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
import pytest

from tests.integration.helpers import PUBLIC_URL, Admin


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Allow loading custom_components/hubbub in every test."""


@pytest.fixture
async def setup_hubbub(hass):
    """Set up Hubbub with one household and return the config entry."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.hubbub.const import CONF_FIRST_MEMBER, CONF_HOUSEHOLD_NAME, DOMAIN

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="The Millers",
        data={CONF_HOUSEHOLD_NAME: "The Millers", CONF_FIRST_MEMBER: "Anna"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture
async def admin(hass: HomeAssistant, setup_hubbub, hass_ws_client, aioclient_mock) -> Admin:
    for path in ("/", "/auth/authorize", "/api/"):
        aioclient_mock.get(PUBLIC_URL + path, status=404)
    return Admin(await hass_ws_client(hass))


@pytest.fixture
async def client(hass: HomeAssistant, hass_client_no_auth):
    return await hass_client_no_auth()


@pytest.fixture
async def enabled(admin: Admin) -> Admin:
    await admin.call("hubbub/gateway/update", public_url=PUBLIC_URL, enabled=True)
    return admin
