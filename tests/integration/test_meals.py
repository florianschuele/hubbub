"""Meal plan actions, sensor.hubbub_meal_today and the pinboard on sensor.hubbub_today."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
import pytest

from custom_components.hubbub.const import DOMAIN
from custom_components.hubbub.domain import new_ulid

from .helpers import Admin, put

MEAL = "sensor.hubbub_meal_today"


@pytest.fixture
async def ws(hass: HomeAssistant, setup_hubbub, hass_ws_client) -> Admin:
    return Admin(await hass_ws_client(hass))


async def call(hass: HomeAssistant, service: str, **data: object) -> dict:
    response = await hass.services.async_call(
        DOMAIN, service, data, blocking=True, return_response=True
    )
    assert isinstance(response, dict)
    return response


async def test_plan_dinner_and_shop_for_it(hass: HomeAssistant, setup_hubbub, ws) -> None:
    household = setup_hubbub.runtime_data.household
    anna = household.records("members")[0]
    today = dt_util.now().date()
    assert hass.states.get(MEAL).state == "unknown"

    response = await call(
        hass,
        "plan_meal",
        date=today,
        title="Spaghetti bolognese",
        ingredients="500 g spaghetti\n400 g minced meat\n1 onion",
        cook="anna",
        url="https://example.com/bolognese",
    )
    meal_id = response["meal_id"]
    await hass.async_block_till_done()
    state = hass.states.get(MEAL)
    assert state.state == "Spaghetti bolognese"
    assert state.attributes["cook"] == "Anna"
    assert state.attributes["slot"] == "dinner"
    assert state.attributes["ingredients"] == ["spaghetti", "minced meat", "onion"]
    meals_today = hass.states.get("sensor.hubbub_today").attributes["meals"]
    assert meals_today == [{"slot": "dinner", "title": "Spaghetti bolognese"}]

    # planning the same slot again replaces it
    again = await call(hass, "plan_meal", date=today, title="Spaghetti", ingredients=["2 onions"])
    assert again["meal_id"] == meal_id
    meal = household.get("meals", meal_id)
    assert (meal["title"], meal["ingredients"], meal["cook"]) == (
        "Spaghetti",
        "2 onions",
        anna["id"],
    )
    await call(hass, "plan_meal", date=today, slot="lunch", title="Soup")
    assert len(household.records("meals")) == 2

    groceries = new_ulid()
    await ws.call(
        "hubbub/sync", cursor=None, ops=[put("shopping_lists", groceries, name="Groceries")]
    )
    response = await call(hass, "add_ingredients_to_list")
    assert response == {"added": 1, "already_on_list": 0, "list": "Groceries"}
    [item] = household.records("shopping_items")
    assert (item["name"], item["quantity"], item["list_id"]) == ("onions", 2, groceries)
    response = await call(hass, "add_ingredients_to_list", meal=meal_id, list="groceries")
    assert response == {"added": 0, "already_on_list": 1, "list": "Groceries"}


async def test_meal_action_errors(hass: HomeAssistant, setup_hubbub, ws) -> None:
    today = dt_util.now().date()
    with pytest.raises(ServiceValidationError, match="No meal"):
        await call(hass, "add_ingredients_to_list")
    await call(hass, "plan_meal", date=today, title="Soup", ingredients="1 leek")
    with pytest.raises(ServiceValidationError, match="no shopping list"):
        await call(hass, "add_ingredients_to_list")
    with pytest.raises(ServiceValidationError, match="Bakery"):
        await call(hass, "add_ingredients_to_list", list="Bakery")
    with pytest.raises(ServiceValidationError, match="No member"):
        await call(hass, "plan_meal", date=today, title="Soup", cook="Nobody")
    with pytest.raises(ServiceValidationError, match="invalid:url"):
        await call(hass, "plan_meal", date=today, title="Soup", url="javascript:alert(1)")


async def test_notes_and_meals_on_the_today_sensor(hass: HomeAssistant, setup_hubbub, ws) -> None:
    await ws.call(
        "hubbub/sync",
        cursor=None,
        ops=[
            put("notes", new_ulid(), text="Swim bag!"),
            put("meals", new_ulid(), date=dt_util.now().date().isoformat(), title="Pizza"),
        ],
    )
    await hass.async_block_till_done()
    attributes = hass.states.get("sensor.hubbub_today").attributes
    assert attributes["notes"] == ["Swim bag!"]
    assert attributes["meals"] == [{"slot": "dinner", "title": "Pizza"}]
    assert hass.states.get(MEAL).state == "Pizza"
