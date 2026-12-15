"""Setup, persistence and unload."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.hubbub.domain import SYSTEM, new_ulid


def put_list(name: str) -> dict:
    return {
        "id": new_ulid(),
        "type": "put",
        "collection": "shopping_lists",
        "record_id": new_ulid(),
        "fields": {"name": name},
    }


async def test_setup_registers_panel(hass: HomeAssistant, setup_hubbub) -> None:
    assert setup_hubbub.state is ConfigEntryState.LOADED
    panels = hass.data["frontend_panels"]
    assert "hubbub" in panels
    assert panels["hubbub"].config["_panel_custom"]["name"] == "hubbub-panel"


async def test_data_survives_reload(hass: HomeAssistant, setup_hubbub, hass_storage) -> None:
    household = setup_hubbub.runtime_data.household
    household.apply([put_list("Groceries")], SYSTEM)
    assert await hass.config_entries.async_reload(setup_hubbub.entry_id)
    await hass.async_block_till_done()
    household = setup_hubbub.runtime_data.household
    assert [r["name"] for r in household.records("shopping_lists")] == ["Groceries"]
    # first member was created once, not again on reload
    assert len(household.records("members")) == 1
    key = f"hubbub.{setup_hubbub.entry_id}.shopping_lists"
    assert key in hass_storage


async def test_delayed_save(hass: HomeAssistant, setup_hubbub, hass_storage, freezer) -> None:
    household = setup_hubbub.runtime_data.household
    household.apply([put_list("Hardware")], SYSTEM)
    freezer.tick(timedelta(seconds=10))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    stored = hass_storage[f"hubbub.{setup_hubbub.entry_id}.shopping_lists"]["data"]
    assert [r["name"] for r in stored.values()] == ["Hardware"]
    meta = hass_storage[f"hubbub.{setup_hubbub.entry_id}.meta"]["data"]
    assert meta["seq"] == household.seq


async def test_panel_outlives_reloads_and_goes_with_the_entry(
    hass: HomeAssistant, setup_hubbub
) -> None:
    """Removing the panel on reload would send open wall tablets to the dashboard."""
    assert await hass.config_entries.async_reload(setup_hubbub.entry_id)
    await hass.async_block_till_done()
    assert "hubbub" in hass.data["frontend_panels"]
    assert await hass.config_entries.async_unload(setup_hubbub.entry_id)
    await hass.async_block_till_done()
    assert setup_hubbub.state is ConfigEntryState.NOT_LOADED
    assert "hubbub" in hass.data["frontend_panels"]
    cards = [u for u in hass.data["frontend_extra_module_url"].urls if "hubbub-cards-loader" in u]
    assert len(cards) == 1
    assert await hass.config_entries.async_remove(setup_hubbub.entry_id)
    await hass.async_block_till_done()
    assert "hubbub" not in hass.data["frontend_panels"]
    assert not [u for u in hass.data["frontend_extra_module_url"].urls if "hubbub" in u]


async def test_remove_deletes_storage(hass: HomeAssistant, setup_hubbub, hass_storage) -> None:
    setup_hubbub.runtime_data.household.apply([put_list("Groceries")], SYSTEM)
    entry_id = setup_hubbub.entry_id
    assert await hass.config_entries.async_remove(entry_id)
    await hass.async_block_till_done()
    assert not [k for k in hass_storage if k.startswith(f"hubbub.{entry_id}")]


async def test_home_assistant_shows_hubbubs_icon(hass, setup_hubbub, hass_client) -> None:
    """The icon comes with the integration (brand/), not from a CDN."""
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "brands", {})
    client = await hass_client()
    for image in ("icon.png", "icon@2x.png", "logo.png"):
        resp = await client.get(f"/api/brands/integration/hubbub/{image}")
        assert resp.status == 200, image
        assert (await resp.read()).startswith(b"\x89PNG")
