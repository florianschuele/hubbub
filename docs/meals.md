# Meal plan and pinboard

## Meal plan

The meal plan shows one week at a time: in the panel under **Meals**, in the
phone app in the **Shopping** tab, with the switch at its top on *Meals*.
Each day can have breakfast, lunch, dinner and a snack; a meal has a title,
who cooks, its ingredients, notes and a link to the recipe.

![The meal plan in the panel; the cart puts a meal's ingredients on a shopping list](screenshots/panel-meals.png)

Meals are planned there, and also with an adult's PIN at the
[ESP32 display](esp32-display.md) (title, day, which meal and who cooks) and
on the [wall tablet](wall-tablet.md#meals) (the same plus ingredients and
notes). A change made there keeps what that screen does not show, such as the
recipe link.

Ingredients are written one per line, the way recipes list them:

```text
500 g spaghetti
400 g minced meat
1 onion
2 cloves garlic
½ tsp salt
- olive oil
```

The 🛒 button puts them on a shopping list: the list the Shopping tab shows
last, or another one picked in the meal's editor. A leading amount becomes
the item's quantity and unit ("500 g spaghetti" → spaghetti, 500 g), and
anything already on the list (unchecked, same name) is skipped, so tapping
twice does no harm. Amounts can be written as `1,5`, `1.5`, `1/2`, `1 1/2`,
`½` or `1½`; common English and German units are recognized (g, kg, ml, l,
tsp, tbsp, cup, can, clove, EL, TL, Prise, Dose, Bund, Zehe, Stück, …). A
line without an amount goes on the list as it is.

Today's meals appear on the Today view, the wall (in the week, the calendar
list and the Day view, with 🍽), the
ESP32 display and the `hubbub-meals-card` and `hubbub-today-card` dashboard
cards.

## Pinboard

Notes for the whole family ("Swim bag tomorrow!", the Wi-Fi password): pinned
on the Today view, the wall or the phone, in one of five paper colors, and
shown on the Today view, the wall and the ESP32 display. A note can have an
end date ("until Friday") and disappears after it; otherwise it stays until
someone takes it down. Anyone can pin and take down notes, the wall tablet
included.

## In automations

`sensor.hubbub_meal_today` is today's main meal: dinner, else lunch, else the
first one. Its attributes are `slot`, `cook`, `ingredients` (names only),
`notes` and `url`. `sensor.hubbub_today` lists all of today's `meals` and the
pinboard's `notes`.

**`hubbub.plan_meal`** puts a meal on the plan. Planning the same day and slot
again replaces it, so an automation can run twice without doubling it. It
returns the meal's ID (`meal_id`).

```yaml
# Pizza every Friday
triggers:
  - trigger: time
    at: "08:00:00"
conditions:
  - condition: time
    weekday: fri
actions:
  - action: hubbub.plan_meal
    data:
      date: "{{ now().date() }}"
      title: Pizza
      ingredients: |
        2 pizza bases
        1 can tomatoes
        200 g mozzarella
```

| Field | |
|---|---|
| `date` (required) | the day |
| `title` (required) | what there is to eat |
| `slot` | `breakfast`, `lunch`, `dinner` (default) or `snack` |
| `ingredients` | text, one per line, or a list |
| `cook` | a member, by name or ID |
| `notes`, `url` | free text; a web link (`https://…`) |

**`hubbub.add_ingredients_to_list`** puts a meal's ingredients on a shopping
list, the same way the 🛒 button does. Without fields it takes today's main
meal and the first list. It returns `added`, `already_on_list` and the
`list`'s name.

| Field | |
|---|---|
| `meal` | the meal's ID; or else: |
| `date`, `slot` | the meal of that day (default today) and slot (default dinner, else the day's first) |
| `list` | a shopping list, by name or ID (default: the first) |

```yaml
# Everything for tonight on the list at 14:00
triggers:
  - trigger: time
    at: "14:00:00"
conditions:
  - condition: template
    value_template: "{{ has_value('sensor.hubbub_meal_today') }}"
actions:
  - action: hubbub.add_ingredients_to_list
    data:
      list: Groceries
```
