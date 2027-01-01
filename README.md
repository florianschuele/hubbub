# Hubbub

**A family planner for Home Assistant.** Shared calendar, chores with points and
rewards, shopping lists and a meal plan. All data stays inside your own Home
Assistant. Phones get an installable web app that works offline and syncs from
anywhere, without being part of your home network and without access to Home
Assistant itself.

> **Status: 1.0.** Members, the family calendar, shopping lists, chores with
> points and rewards, the meal plan, the pinboard, the Today view, the wall
> tablet, dashboard cards, the phone app, notifications and ESP32 displays.
> 1.0 had an independent security review, and upgrades from every earlier
> version are tested. Hubbub is not in the HACS default list yet (see
> Installation). The ESP32 display firmware runs on the Waveshare 7" board; the
> Guition board's configuration has not been tried on the hardware yet.

## Screenshots

![The Hubbub panel in Home Assistant: today's schedule, chores, meals, pinboard and birthdays](docs/screenshots/panel-today.png)

<p>
  <img src="docs/screenshots/app-today.png" alt="The phone app: today" width="200">
  <img src="docs/screenshots/app-tasks.png" alt="The phone app: tasks with pictures and points" width="200">
  <img src="docs/screenshots/app-calendar.png" alt="The phone app: the family calendar" width="200">
  <img src="docs/screenshots/app-shopping.png" alt="The phone app: a shopping list in the order of the shop" width="200">
</p>

<p>
  <img src="docs/screenshots/display-today.png" alt="The ESP32 display: today" width="400">
  <img src="docs/screenshots/display-week-grid.png" alt="The ESP32 display: the week on a time grid, in everyone's color" width="400">
</p>

More in the guides: [the wall tablet](docs/wall-tablet.md), [the meal
plan](docs/meals.md), [the Hof](docs/hof.md), [lights and
heating](docs/lights-and-heating.md) and [the ESP32
display](docs/esp32-display.md). All names and data in them are made up.

## What works today

- Set up a household in the Home Assistant UI
- **Hubbub panel** in the sidebar: today, tasks, calendar, meals, shopping lists,
  rewards and household members, live across every open browser
- **Family calendar** with list, day, week and month views and a filter per
  person; a swipe moves on or back, and a tap on a day of the month lists
  its events: all-day and multi-day events, repeating events (RFC 5545 rules, with
  single occurrences skipped or moved), participants, location, notes and
  categories. Birthdays come from the members' details. **.ics files** (an
  invitation, a school's dates) can be imported once, on the phone too: pick
  which events and for whom; importing the same file again updates them
  instead of adding them twice.
- **Other calendars** can be shown to the whole family, phones included, as a
  read-only copy from two weeks ago to six months ahead. An admin adds them in
  the panel; everyone can switch each one off on their own device:
  - calendars from Home Assistant (Google, CalDAV, Local Calendar…), updated as
    soon as the source changes;
  - **calendar addresses (iCal)**, such as Google Calendar's secret address,
    a school's or a sports club's calendar: read every half hour, without
    setting up an integration. The address stays in Home Assistant and is
    never sent to the phones;
  - **school and public holidays** of a country or region, from the
    [OpenHolidays API](https://www.openholidaysapi.org) (data under the Open
    Database License). Home Assistant asks it once a day, sending only the
    region and the language.
- **Calendar on the phone:** a private subscription address per person for
  the phone's own calendar app and its widgets (iPhone Calendar, ICSx⁵ on
  Android): their events and the family's, or everyone's, read-only, through
  the same remote access as the app
- `calendar.hubbub_family` and one `calendar.hubbub_<member>` per person, so
  Hubbub events work with HA's calendar page, calendar triggers and the
  `calendar.*` actions; events created or changed there (including "only this
  one" and "this and following") are Hubbub events everywhere
- Each shopping list is a **`todo` entity** (`todo.hubbub_<list>`), so it works
  with Assist ("add milk to groceries"), the stock to-do card and automations
- Typing "2 kg Flour" or "Eggs 10" fills in quantity and unit
- Lists come in the order of a supermarket, under headings: fruit and
  vegetables, bread, dry food and cans, drinks, frozen, meat and cheese, milk
  products, household, snacks and sweets, wine and spirits. Hubbub knows the
  group by the name, in English and German ("Vollkornbrot", "TK Erbsen",
  "orange juice"); tap the picture next to an item to move it to another
  group. See [docs/shopping.md](docs/shopping.md).
- **Alexa**: a list can take its items from Alexa's shopping list (or any
  other to-do list in Home Assistant, such as Bring!), so "Alexa, put milk on
  the shopping list" lands in Hubbub. See
  [docs/shopping.md](docs/shopping.md#alexa-and-other-voice-assistants).
- **Tasks and chores**: one-off or repeating (daily, weekly on chosen days,
  monthly), for one person, everyone, taking turns or whoever is first; overdue
  chores move on to the next date when done instead of piling up. Each can
  have a picture, for children who cannot read yet
- **Meal plan**: a week at a time, breakfast to snack, with who cooks, the
  ingredients and the recipe link. One tap puts the ingredients on a shopping
  list ("500 g spaghetti" arrives as spaghetti, 500 g; what is already on the
  list is skipped). See [docs/meals.md](docs/meals.md).
- **Pinboard**: notes for everyone, optionally until a date, on the Today view,
  the wall and the ESP32 display
- **Hof** (off until you switch it on): the garden and the animals, season
  by season. What to sow, plant and harvest when is worked out from your own
  plan each day, nothing is written to the calendar; a crop left out or a
  late spring moves everything with it. Beds show what is in the ground
  where, through the year, and rotate for the next one. Groups of animals
  have their runs and paddocks, with who is where since when and how long a
  run has rested. With a diary of what was done and harvested. A plan you
  already have comes in as a file. See [docs/hof.md](docs/hof.md).
- **Points and rewards**: chores can earn points, optionally confirmed by a
  parent first; children ask for rewards (each can have a picture), parents
  approve. Points are only ever credited by Home Assistant, from a ledger that
  keeps every change
- **Today**: weather, what's left of today's schedule, tomorrow, what's due,
  today's meals, the pinboard and upcoming birthdays, on the phone (the first tab) and in the panel. The
  weather comes from any `weather` entity an admin picks.
- **Wall mode** (`/hubbub/wall`) for a shared tablet, full screen, with tabs
  like the ESP32 display: clock and weather, the coming week with its meals,
  everyone with their chores and points, the shopping list and the pinboard;
  the calendar as a list, a day with a column per member or a week; the
  shopping list with pictures to tap; and the lights and heating picked for
  the phones. Tap your name (and PIN) to check off chores, see your day and
  ask for rewards; parents approve with their PIN, and add or change events
  and tasks with it. Dims to a slowly moving
  clock at night and keeps running for weeks on its own (reconnects after
  restarts, optional nightly refresh). See
  [docs/wall-tablet.md](docs/wall-tablet.md).
- **Dashboard cards** for any Home Assistant dashboard: `hubbub-today-card`,
  `hubbub-agenda-card`, `hubbub-tasks-card`, `hubbub-points-card`,
  `hubbub-meals-card` and `hubbub-shopping-card`, with a visual editor. For example:

  ```yaml
  type: custom:hubbub-tasks-card
  member: me        # or a name; leave out for everyone
  upcoming: true    # also the next seven days
  ```
- **ESP32 touch display** with ESPHome: today with its meals and notes, the
  week ahead, everyone's tasks and rewards, the shopping list to tick off and add to
  (with pictures to tap for children), notes to pin, tasks and events to add or
  change after an adult's PIN, and tabs for the lights and heating picked in
  the panel, on a Waveshare 7" or Guition 4" board, or in a window on your
  computer. For the Waveshare board every release comes with a ready
  firmware: flash it once from the browser, give it Wi-Fi, add it in Home
  Assistant, and update it from there. It needs no permission to perform Home
  Assistant actions; approving a wish takes an adult's PIN. See
  [docs/esp32-display.md](docs/esp32-display.md).
- `sensor.hubbub_today` (today at a glance), `sensor.hubbub_meal_today`,
  `sensor.hubbub_hof` (what the garden and the animals ask for today),
  `sensor.hubbub_<member>_points` and `sensor.hubbub_<member>_open_tasks`,
  events (`hubbub_task_completed`, `hubbub_task_overdue`,
  `hubbub_points_changed`, `hubbub_reward_requested`, `hubbub_reward_approved`,
  `hubbub_event_reminder`, `hubbub_pin_locked`) and actions (`hubbub.add_task`,
  `hubbub.complete_task`, `hubbub.adjust_points`, `hubbub.plan_meal`,
  `hubbub.add_ingredients_to_list`, `hubbub.notify`, `hubbub.send_digest`) for
  automations; a to-do list per member with their
  tasks (`todo.hubbub_tasks_<member>`). Actions and to-do lists act with the
  rights of the user who uses them; automations may do anything an admin may.
- Data is stored in Home Assistant's `.storage` and is part of every backup
- **Phone app**: an installable web app (from `https://hubbub.schuele-embedded.de`
  or served by your own Home Assistant at `/hubbub-app/`) that works offline and
  syncs from anywhere through a small, signed gateway. Phones never get access
  to Home Assistant itself. Children can have one too: their phone or tablet
  acts as the child, ticks off their chores and asks for rewards, and never
  approves anything.
- **Lights and heating**: an admin ticks lights, switches and thermostats in
  the panel (Devices), names them, groups the thermostats of a room into one
  row and puts a heater's socket with the heating; every paired phone and
  tablet then has a *Home* tab to switch them and turn the heating up or
  down, by room, with live states, and the wall and the ESP32 displays show
  the same. Nothing else in Home Assistant can be reached this way
  ([docs/lights-and-heating.md](docs/lights-and-heating.md)).
- **Notifications** on paired phones, on Android and on iPhone (from the home
  screen): event reminders, a morning summary, open tasks in the evening with a
  *Done* button, children's requests to approve, and messages
  from automations. A child's device hears only about the child's own events
  and chores, and whether a wish was granted. End-to-end encrypted with
  standard Web Push; see [docs/notifications.md](docs/notifications.md).
- **Pairing** with a QR code or a short code, confirmed in Home Assistant by
  comparing four check digits; revoke devices any time
- **Remote access safety**: a kill switch (`switch.hubbub_remote_access`), an
  exposure self-check with a repair issue, rate limiting, lockouts and an audit
  log. See [docs/remote-access.md](docs/remote-access.md) and
  [docs/security-model.md](docs/security-model.md).

## Connecting phones

1. Set up an HTTPS address that exposes **only** `/api/hubbub/v1/`
   ([recipes](docs/remote-access.md)).
2. In the Hubbub panel, open *Devices*, enter the public address and turn on
   remote access. Check that the exposure check says everything is fine.
3. *Add device*, pick the family member (a child too), and scan the QR code
   with the phone.
   On iPhone, first add the app to the home screen and pair inside it.
4. Compare the four digits on the phone with the ones in Home Assistant and
   confirm.
5. For notifications, tap your initials at the top right of the app and turn
   them on under *Notifications*.

## Installation

Hubbub is not in the HACS default list yet.

1. In HACS (or Home Assistant's marketplace), open *Custom repositories* and
   add `https://github.com/florianschuele/hubbub` as an *Integration*.
2. Install **Hubbub** (the newest release) and restart Home Assistant.
3. *Settings → Devices & services → Add integration → Hubbub*.

Hubbub needs Home Assistant 2026.10 or newer.

## How it is built

- `custom_components/hubbub/domain/`: planner data and its rules, in plain
  Python without Home Assistant imports. Every change is an *operation*; the
  household applies operations in order, gives each changed record a sequence
  number and lets clients pull what changed since their cursor.
- `custom_components/hubbub/gateway/`: the internet-facing sync gateway. It
  imports nothing from Home Assistant and never sees `hass`
  (enforced by `tests/test_architecture.py`).
- `custom_components/hubbub/`: the Home Assistant glue: storage, config flow,
  WebSocket commands, entities, the panel and the self-check.
- `esphome/`: the ESP32 display: an ESPHome package, a component that draws
  the interface with LVGL, example devices, and the firmware each release
  builds (`esphome/firmware/`).
- `frontend/`: Lit + TypeScript. A local replica with an outbox of pending
  operations, so the UI never waits for the network. The same code powers the
  HA panel and the phone app (`frontend/src/app/`).

## Development

```bash
# Python 3.14 (as required by current Home Assistant)
uv venv --python 3.14
uv pip install -r requirements_test.txt
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/mypy

# Frontend
cd frontend
npm ci
npm test
npm run build   # panel bundle and phone app into custom_components/hubbub/frontend/

# ESP32 display (ESPHome 2026.11+; the simulator needs SDL2)
cd ..
esphome/check-examples.sh
esphome run esphome/examples/desktop.yaml
```

To try it in a real instance, symlink `custom_components/hubbub` into the
`custom_components` folder of a development Home Assistant config and run
`npm run watch` in `frontend/`.

## License

Apache-2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE).
