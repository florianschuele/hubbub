# ESP32 display

A small touch screen for the kitchen or the children's room: the family's day,
everyone's tasks to check off, and the shopping list to tick off and add to.
It runs [ESPHome](https://esphome.io) and talks to Home Assistant like any
other ESPHome device. It is made for a quick tap in passing, children
included; planning happens in the app.

| Today | Week | Tasks | Shopping |
|---|---|---|---|
| Today's events, birthdays, meals and pinned notes, and every member with points and open tasks; **+** to pin a note | Today and the six days after it, each with its events and birthdays, as a list or on a time grid; **+** to add an event | "Who are you?", then that member's tasks; tap to check one off; **+** to add a task | Everything left to buy, list by list, with who put it there; tap to tick it off, **+** to add |

<p>
  <img src="screenshots/display-today.png" alt="Today: events, dinner, notes, and everyone with points and tasks" width="400">
  <img src="screenshots/display-tasks.png" alt="Tasks: a child's chores with pictures and points, rewards below" width="400">
  <img src="screenshots/display-day.png" alt="Week tab, Day: a column for each member, events in their color" width="400">
  <img src="screenshots/display-week-grid.png" alt="Week tab, Week: a column for each day, with a bar for each person taking part" width="400">
  <img src="screenshots/display-shopping.png" alt="Shopping: pictures for children, the keyboard for everything else" width="400">
</p>

The 7-inch screen, taken on a computer (see
[Trying it without hardware](#trying-it-without-hardware)) with a made-up
family.

- Texts, dates and times follow Home Assistant's language (English and German).
- Every tab has a symbol next to its name, so children find their way without
  reading; on screens narrower than 700 pixels the tabs show the symbol only.
- The week needs Hubbub 1.2 or newer; with an older one the tab is not shown.
- **List**, **Day** and **Week** at the top of the Week tab show the days as
  a list or on a time grid, in everyone's color:
  - **Day**: a column for each member (and one in front for what is for
    nobody in particular), each event a block in that member's color from its
    start to its end. An event for several people is in each of their
    columns; events at the same time sit side by side. Birthdays (with a
    cake) and all-day events are above the hours. The arrows step through the
    week; a red line marks the time now.
  - **Week**: a column for each day, each event in the color of the first
    person taking part, with a narrow bar for each of the others. Tap a day's
    name or an event to see that day.
  - The hours scroll up and down; they start a little before the first event,
    today an hour before now. Hold an event to change it, as in the list. The
    **+** sits next to the switch, so it covers nothing. The display keeps the
    choice until it restarts.
  - How long events last needs a Hubbub newer than 1.4; with an older one an
    event takes an hour on the grid.
- The Tasks tab asks "Who are you?" with a big colored circle for every
  member, so a child finds itself by color and first letter.
- Chores get a picture: the one chosen for the task in the app (**Picture**
  when editing it), or else, with **Automatic**, one for a word in its title
  that Hubbub knows, in English or German: a toothbrush for "Zähne putzen" or
  "Brush your teeth", a bin for "Müll rausbringen", books for "Hausaufgaben".
  There are 24 pictures: teeth, trash, laundry, bed, table and dishes, school
  bag, homework, instrument, dog, cat, rabbit, fish, plants, sweeping,
  tidying, shower, bath, washing hands, getting dressed, shoes, medicine,
  mail, shopping, cooking. A task without a chosen picture or such a word has
  none. Guessing needs Hubbub 1.2 or newer.
- **+** on the shopping tab opens pictures of things a family buys often:
  children who cannot read yet tap the banana. The keyboard button next to
  them is for everything else. Something that is already on the list is
  marked and not added twice; something that was bought comes back. With
  several lists, the list is chosen at the top. Needs Hubbub 1.2 or newer.
- Before adding, the sheet asks "Who are you?" with the same faces as the
  Tasks tab (whoever just picked theirs there is chosen already; tap the face
  at the top to change it). Every item then shows the name and face of whoever
  put it on the list, here, in the app and on the wall: children like to
  press every button. No PIN: it is a name on the list, not a permission.
- The list comes in the order of the shop, with a small heading where the
  next group starts (see [shopping](shopping.md)). Headings need Hubbub 1.8 or
  newer; with older firmware the order is the same, without headings.
  Showing the names needs Hubbub 1.8 or newer; items added on a display before
  that, by Home Assistant or with a meal's ingredients have no name.
- **+** on Today pins a note, like the app's pinboard: type it, pick one of
  the paper colors. Anyone may, as with the shopping list.
- **+** on Week adds an event and **+** on Tasks adds a task, but only after
  an adult has typed their PIN (the one set in Hubbub under Members; an adult
  without one cannot). Then: the title on the keyboard, then the day (for a
  task also "no date"), for an event all day or an hour and minutes, and for
  whom ("everyone" if nobody in particular), and the green check mark. The
  display stays open for further entries until it is closed or two minutes
  have passed without one; the next person types their own PIN. A task added
  here has no points, approval or repeat; an event lasts an hour. Change them
  in the app if needed. Checking the PIN takes about a second.
- Notes, tasks and events need a Hubbub newer than 1.2; with an older one
  the **+** on those tabs is not shown.
- Hold a row for a moment to change it: the same sheet as for adding opens,
  filled in, with **Delete** at the top (tap it twice). A short tap still
  ticks off as before. Shopping items and notes anyone may rename, recolor or
  delete. A task or an event takes an adult's PIN, like adding one, and only
  one that does not repeat; events from other calendars cannot be changed
  here. Change the rest in the app. A changed event keeps its length. Needs a
  Hubbub newer than 1.3.
- Meals from the meal plan show on Today and in the week, and in the Day view
  above the hours. A meal with ingredients has a cart: tap it, pick the list
  (with more than one), and the green check mark puts the ingredients on it,
  with their quantities. What is already on the list is not added twice.
  Anyone may, as with the shopping list.
- Meals can be planned at the display too, after an adult's PIN, like an
  event: **+** on Today or on Week, then **Meal** at the top of the sheet
  (next to **Note** or **Event**). Then the title on the keyboard, the day,
  which meal (breakfast, lunch, dinner or snack) and who cooks (or nobody),
  and the green check mark. Hold a meal to change it or delete it, also with
  an adult's PIN. The ingredients, notes and recipe link stay in the app,
  and changing a meal at the display keeps them. Needs a Hubbub newer than
  1.5; with an older one there is no **Meal** on the sheet.
- Under a member's tasks are the rewards, cheapest first: the picture, a bar
  for the points saved up and "3 to go" until there are enough. A reward
  within reach says **Ask for it**; a tap asks for it, and its points are put
  aside until an adult decides (the tile then says "Waiting for OK"). Points
  already put aside for another wish do not count twice.
- With an adult selected, **Wishes** lists what the children asked for. After
  the adult's PIN, **Yes** grants a wish and **No** declines it; the points
  come off only when it is granted. The phones of the adults also get every
  wish ([notifications.md](notifications.md)), and the child's phone the
  answer.
- Meals, rewards and wishes need a Hubbub newer than 1.3.
- A child's chore that needs approval goes to the parents; their phones get
  the request ([notifications.md](notifications.md)). The display cannot
  approve chores.
- After two minutes without a touch, the display forgets who was using it and
  goes back to Today. After five minutes the screen switches off; a tap wakes it.
- A red dot next to the clock means there is no connection to Home Assistant.

## Hardware

Two boards are ready to use, both with an ESP32-S3, PSRAM and a capacitive
touch screen:

| Board | Screen | Configuration |
|---|---|---|
| Waveshare ESP32-S3-Touch-LCD-7 | 7", 800×480 | [waveshare-esp32-s3-touch-lcd-7.yaml](../esphome/examples/waveshare-esp32-s3-touch-lcd-7.yaml) |
| Guition ESP32-S3-4848S040 | 4", 480×480 | [guition-esp32-s3-4848s040.yaml](../esphome/examples/guition-esp32-s3-4848s040.yaml) |

Other ESPHome touch displays work too if ESPHome supports them with LVGL and
they have PSRAM; 480 pixels in each direction is about the minimum. Start from
one of the examples and replace the display, touchscreen and backlight parts.

## Setting it up

For the Waveshare 7" board there is a ready firmware with every release; for
other boards, or to change anything, [build your own](#building-your-own).
You need Hubbub 1.8 or newer and a Home Assistant that sets the key of new
ESPHome devices itself (2026.10 does).

1. **Flash it once.** Download `waveshare-esp32-s3-touch-lcd-7.factory.bin`
   from the [latest release](https://github.com/florianschuele/hubbub/releases/latest).
   Connect the board's USB-C socket labelled **UART** to a computer, open
   [web.esphome.io](https://web.esphome.io) in Chrome or Edge, **Connect**,
   choose the board's port, **Install** and pick the file. (Or by USB from a
   terminal: `esptool --chip esp32s3 write-flash 0x0 waveshare-esp32-s3-touch-lcd-7.factory.bin`.)
   A display that had another firmware before: erase it first (web.esphome.io
   asks), so nothing of the old one stays.
2. **Give it your Wi-Fi.** It opens a hotspot named **Hubbub Display**. Join it
   with a phone; a page opens (or go to `http://192.168.4.1`): pick your
   network and type the password. Right after flashing, web.esphome.io can
   do this over USB too.
3. **Add it in Home Assistant.** It shows up under **Settings → Devices &
   services** as a discovered ESPHome device (`hubbub-display-` and six
   characters). **Add** it; Home Assistant gives it its encryption key. No
   key to type, no permission to perform actions to allow.
4. **Pick lights and heating**, if you like: in Hubbub's panel under
   **Devices → Lights and heating** (see below).

Steps 2 and 3 have to happen within 15 minutes after the display is switched
on; after that it waits to be unplugged and plugged in again (see
[security-model.md](security-model.md), *ESP32 display firmware*).

The display reads `sensor.hubbub_today` and `sensor.hubbub_home`. If Hubbub
was set up before 1.4, its "Today" sensor may have another name (for example
`sensor.kitchen_hubbub_heute`); rename it to `sensor.hubbub_today` under
**Settings → Devices & services → Hubbub → Entities**, as the firmware cannot
be told another name.

## Updating

The display has an update entity, **Firmware**. When a new Hubbub release is
out (it looks every six hours), Home Assistant shows the update under
**Settings → Updates**; **Install** downloads it from GitHub over HTTPS and
installs it. The display restarts and keeps its Wi-Fi and key. Update Hubbub
itself first, so the display finds the version of Hubbub it was made for.

Nothing can be pushed to this firmware over the network, not even from the
ESPHome Device Builder: it installs only what the release on GitHub offers,
after checking it (see [security-model.md](security-model.md)). If an update
does not start, the display goes back to the firmware it had.

## Building your own

Any board, any change: start from an example in
[esphome/examples](../esphome/examples). You need ESPHome 2026.11 or newer (for
example the ESPHome Device Builder add-on).

1. Copy the example for your board into your ESPHome folder.
2. Add to your `secrets.yaml`: `wifi_ssid`, `wifi_password`,
   `hubbub_display_api_key` (a random key; the Device Builder makes one for
   new devices, or run `openssl rand -base64 32`) and
   `hubbub_display_ota_password`.
3. If Hubbub's "Today" sensor has another name (see above), add it to the
   `substitutions:` of the device file as `hubbub_entity`.
4. Install it: over USB the first time, wirelessly after that. The first build
   takes a while. On the Waveshare board use the USB-C socket labelled UART;
   on the other one the board drops off the computer a second after it starts.
5. Home Assistant finds the new device: **Settings → Devices & services →
   ESPHome → Add**, with the API key from step 2.

Such a display updates the way you install it, not from Hubbub's releases. To
work on the official firmware itself, build
[esphome/firmware](../esphome/firmware) from a checkout and flash it over USB
(`esphome run esphome/firmware/waveshare-esp32-s3-touch-lcd-7.yaml --device /dev/ttyACM0`):
it takes no updates over the network.

## Adjusting it

Set these in the `substitutions:` of your device file:

| Substitution | Default | |
|---|---|---|
| `hubbub_entity` | `sensor.hubbub_today` | Hubbub's "Today" sensor in your Home Assistant |
| `hubbub_home_entity` | `sensor.hubbub_home` | Hubbub's lights and heating |
| `hubbub_dark` | `"false"` (the firmware: `"true"`) | dark colors |
| `hubbub_accent` | `"#3f88c5"` | the accent color |
| `hubbub_font` | `Roboto` | any Google font |
| `hubbub_font_small` / `_body` / `_large` | `"18"` / `"22"` / `"28"` | text sizes |
| `hubbub_font_icons` | `"44"` | size of the pictures of things to buy and of chores |
| `hubbub_reset_after` | `2min` | when the display forgets who was using it |
| `screen_off_after` | `5min` | when the screen switches off (in the examples) |

The screen is a normal ESPHome light (`Backlight`), so automations can switch
it off at night or dim it (the Guition board can dim, the Waveshare board can
only switch).

The examples load the package and the display component from the `main`
branch. To keep a display on a known version, replace `@main` with a release
tag in the `packages:` line and add
`hubbub_components: github://florianschuele/hubbub@<tag>` to the substitutions.

## Lights and heating

The display can also switch lights and set thermostats, on a tab for lights
and switches and one for heating. They are the ones picked in Hubbub's panel
under **Devices → Lights and heating**, the same as in the app and on the
wall:

<p>
  <img src="screenshots/display-lights.png" alt="Lights: a tile for each light and socket, by room" width="400">
  <img src="screenshots/display-heating.png" alt="Heating: each room's temperature with − and +" width="400">
</p>

- Tick lights, switches, fans, `input_boolean`s and thermostats. Under
  **Names, groups and the heating** a row can get a name of its own,
  thermostats of one room can act as one (**Together with …**; − and + set
  them all, within the narrowest limits), and a switch can go with the
  heating (a heater's socket).
- Lights, switches, fans and `input_boolean`s are tiles: a tap switches them
  on or off. A thermostat shows how warm it is and, if it has a setpoint, the
  setpoint between **−** and **+** (half a degree a tap, or the thermostat's
  own step if larger, sent a moment after the last tap). One that reports no
  setpoint (some KNX room controllers) only shows the temperature.
- Headings are the rooms (areas) in Home Assistant. A tab with nothing on it
  is left out, and comes back when something is picked for it, without
  installing the display again. With five or six tabs, the tab bar shows only
  the symbols on screens narrower than 1000 pixels.
- Hubbub switches them for the display: the display sends `home_switch` or
  `home_temperature` events, and Hubbub acts only on what is picked. Anyone
  at the display may use the tabs, without a PIN, as anyone with the app may.
  The display needs no permission to perform Home Assistant actions.

### Moving from the home list

Displays built before Hubbub 1.8 listed their lights and heating in the device
file (`home:` under `hubbub_display:`). That list is gone; ESPHome now stops
with a message pointing here. To move:

1. Update Hubbub to 1.8 or newer.
2. In Hubbub's panel, **Devices → Lights and heating**, tick the same lights,
   switches and thermostats. Give rows the names they had in the list; for
   entries with several thermostats (`entity: climate.a, climate.b`) choose
   **Together with …** on the first; for `tab: heating` tick **With the
   heating**. The headings are now the rooms in Home Assistant, not the
   `section:` of the list.
3. Remove `home:` from the device file (and, if you copied them, the
   `on_home_switch` and `on_home_temperature` actions) and install it again,
   or switch to the [ready firmware](#setting-it-up).
4. Switch off **Allow the device to perform Home Assistant actions** for the
   display (**Settings → Devices & services → ESPHome**, the display's
   **Configure**). It is not needed any more.

## Trying it without hardware

[desktop.yaml](../esphome/examples/desktop.yaml) runs the same interface in a
window on a Linux or macOS computer (needs SDL2):

```sh
cd esphome/examples
esphome run desktop.yaml
```

Add it in Home Assistant like a device (ESPHome, host: the computer's address).
The mouse is the finger.

## How it works

- The display reads `sensor.hubbub_today`. Its `display` attribute holds the
  day as compact JSON, ready to show: texts in the household's language,
  members, events, meals, pinboard notes, open tasks with whom they are open
  for, the shopping lists, and the events and birthdays of the week ahead
  (up to five events a day). ESPHome devices can read any entity without extra permission.
- A tap is sent as an `esphome.hubbub` event (`action: complete` with `task`,
  `member` and `due`, `action: check` with `item`, `action: add_item` with
  `list`, `name` and `member` (who tapped their face), `action: add_note` with `text` and `color`,
  `action: add_ingredients` with `meal` and `list`, `action: wish` with
  `reward` and `member`, `action: edit_item` with `item` and `name`,
  `action: edit_note` with `note`, `text` and `color` (no name or text
  deletes), and for an adult `unlock`, `add_task`, `add_event`, `edit_task`,
  `edit_event`, `decide` and `lock`, see below; `action: home_switch` with
  `entity` and `on`, `action: home_temperature` with `entity` and
  `temperature`). Home Assistant forwards these from every ESPHome device and
  adds the device's ID.
- Hubbub accepts them only from enabled devices of the ESPHome integration
  (devices an admin added), at most 30 a minute per device, and applies them as
  a display: it may check off a task for a member it is open for, tick off
  shopping items, put new items on a shopping list (a name of up to 60
  characters) or a meal's ingredients, rename or delete shopping items, pin,
  change or delete a note, and ask for a reward for a member with enough
  points, switch a picked light or set a picked thermostat (a group all at
  once; reported as `hubbub_home_action` with the device's ID), nothing else.
  It cannot approve or change plans, and it never counts as a parent; what an
  adult does at it is signed with their PIN.
- Lights and heating come from `sensor.hubbub_home`: its `display` attribute
  holds the picked rows with their names, rooms and states (on or off; the
  temperature, setpoint and limits of a thermostat). Hubbub updates it half a
  second after one of them changes, apart from the household, so a light
  switched does not redraw the other tabs.
- The PIN never leaves the display. Hubbub stores a PIN as a salted PBKDF2
  hash; the sensor carries the salt and rounds of each adult's hash (not the
  hash) and a random number that changes with every try. The display derives
  the hash from the typed PIN (on the ESP32-S3 with its SHA unit, about half a
  second), sends an HMAC of that number made with it (`unlock`), and signs
  every task and event after that with the same key and a rising counter
  (`auth`). Hubbub checks both against the stored hash. Wrong PINs count
  together with those at the wall tablet: after five, that adult waits a
  minute, then longer. See [security-model.md](security-model.md).
- The pictures are emoji drawn from a font on the display (Noto Emoji), in
  one color each. Hubbub sends which ones to offer and their names; the
  display can only draw those its font holds, which is why the list is fixed,
  and why the app offers only these for tasks and rewards. The font also
  holds the rewards' pictures, for when the display shows rewards.
- What `sensor.hubbub_today` contains is visible to everyone with access to
  Home Assistant, as any entity is. It holds today's overview and the
  events and birthdays of the six days after it, nothing further ahead.

The other attributes of `sensor.hubbub_today` are handy in templates:
`day` (the date as text), `events` (time and title), `birthdays`, `meals`
(slot and title), `notes`, and `open_tasks` and `shopping_items` (counts).

## Troubleshooting

- **Nothing but "Hubbub" on the screen:** the display has no data yet. Check
  that the device is added in Home Assistant and that the sensor it reads
  exists under exactly that name (`hubbub_entity`, see step 3 above); the
  device's log says "Unexpected data" if Hubbub and the display package do
  not fit together (update both).
- **"The Hubbub display needs more stack" when installing, or a display that
  restarts when a tab is opened:** drawing Hubbub's screens takes more stack
  than the 8192 bytes ESPHome gives its loop on an ESP32. Add
  `loop_task_stack_size: 16384` under `esp32:` → `framework:` → `advanced:`
  in your device file, as the example files have it, and install again.
  Device files copied from an example before this was found lack the line.
- **Scrolling stutters, or a 7" display drops off the network or restarts
  once a busy week is shown:** an ESP32-S3 has little internal RAM, and
  ESPHome puts the drawing buffer there. The Waveshare example now draws an
  eighth of the screen at a time (`buffer_size: 12%` under `lvgl:`), keeps
  Wi-Fi's buffers in the PSRAM (`use_psram: true` under `wifi:`) and runs
  program code and fonts from the PSRAM with a bigger cache
  (`sdkconfig_options` under `esp32:` → `framework:`). Copy these lines into
  a device file made from an older example. On that board scrolling takes
  60 ms a frame instead of 120, and about 90 KB of internal RAM stay free
  instead of 30. Hubbub itself keeps its data in the PSRAM on any board
  with PSRAM.
- **Installed again, but nothing new on the screen:** ESPHome keeps its copy
  of the package and fetches a new one only after a day. Delete the folders
  `.esphome/packages` and `.esphome/external_components` next to your device
  file and install again. What is new on the screen also needs the Hubbub
  version it came with (the **+**, the week and the pictures: 1.2).
- **No log over USB on the Waveshare board:** ESPHome logs on the board's
  other USB socket by default. Add `hardware_uart: UART0` under `logger:` to
  read the log on the socket labelled UART.
- **Taps do nothing:** look at Home Assistant's log for "Ignoring
  esphome.hubbub": the device is disabled or not an ESPHome device. A light
  that does not switch: the display shows it as tapped for ten seconds, then
  as it is; Hubbub logs why (for example not picked any more).
- **No tabs for lights and heating:** nothing is picked in Hubbub's panel, or
  the display reads another sensor than `sensor.hubbub_home` (Hubbub older
  than 1.8 has none).
- **"The list of lights and heating moved" when installing:** see [Moving
  from the home list](#moving-from-the-home-list).
- **No "Hubbub Display" hotspot:** it is there only while the display has no
  Wi-Fi it can reach, and, until it is set up, for 15 minutes after it is
  switched on. Unplug it and plug it in again. A display that is set up and
  cannot reach its network restarts every 15 minutes until it can.
- **Home Assistant asks for an encryption key:** the display already has one
  from an earlier Home Assistant. Flash it again with erasing (step 1), or
  remove it from the old Home Assistant first, which clears the key.
- **The update fails:** the display needs to reach github.com and
  release-assets.githubusercontent.com over HTTPS. Its log says why (a
  checksum that does not match, no connection); it keeps running the firmware
  it had.
- **Boxes instead of letters:** the font lacks those characters; the examples
  include Latin letters with accents and umlauts.
