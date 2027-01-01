# Changelog

All notable changes are listed here. The project follows semantic versioning.

## [Unreleased]

## [1.12.0] - 2027-01-01

### Added

- **The Hof**: the garden, season by season, as a part of Hubbub a household
  switches on (an admin, in the panel's new Hof tab; it is off otherwise and
  nobody sees it). A season has crops, and each crop steps with a window:
  sow indoors, plant out, harvest, and whatever else has its time. What is
  due is worked out from the plan every time the tab is opened, and nothing
  is written to the calendar or the tasks. So leaving a crop out this year,
  moving a step or a late spring changes what is asked for at once.
  - **Now**: what is open in this half of the month, what is ready to
    harvest and what comes next, with the year's work at a glance. A step
    whose window passed is asked about once: done, or left out. What last
    year's plan left open over the new year (leeks to harvest until March)
    stays open next to the new season's.
  - **Year**: every crop's windows across the year, today and the last
    frost.
  - **Beds**: plots, beds and what grows where, along which stretch of a
    bed and when. Each bed is a strip as it is today (planted, still
    covered, free again, harvest begun), and a slider moves through the
    year. A step in the open says which bed it is for.
  - **Animals**: the groups kept and moved together, and where each is.
    Plot by plot, who is in which run or paddock and since when, and how
    long an empty one has rested. Moving a group shows which areas are
    free, taken, or still closed to animals; a group can be due to move on
    after a number of days. What comes round each year for a group
    (shearing, a vaccination, the honey) is due like a crop's steps.
    Feeding and mucking out stay ordinary tasks, with their turns and
    points: a task can say which animals it is for, and the Hof lists it
    with the group and ticks it off. What the animals give (eggs, honey)
    is noted on the group and added up for the season.
  - **Today** has a card for the Hof when something is due.
  - **The wall tablet** has a Hof tab to read from across the room: what is
    due, what is ready to harvest, where the animals are, their chores.
  - **`sensor.hubbub_hof`**: the number of jobs open today, with the jobs,
    the harvests and the animals due to move as attributes, for
    automations and dashboards.
  - **Site plan**: a plot's outline and where its beds, runs and landmarks
    lie, drawn from numbers in metres with north at the top; there is no
    picture to upload. Above the beds it shows what grows where on a day,
    among the animals who is in which run. It comes with a file, or by
    hand: a width and a length for the plot, four numbers for each area,
    or dragging it to where it lies.
  - **Diary**: ticks, harvests (set against what the plan expected), notes
    and where the animals were moved.
  - **Next year**: the plan is copied to a new season, and if you like
    every planting moves one bed on within its block.
  - Everyone ticks off, harvests and notes; the plan is an adult's.
  - A job can bring things to buy and puts them on a shopping list.
  - In the panel and the phone app, in English and German. See
    [docs/hof.md](docs/hof.md).
- **Hof files**: a plan comes in, and goes out, as a file, so nobody has to
  type an existing plan into a phone. The app checks a file in full, says
  what is wrong and where, or what it would change, and only then takes it
  over. Importing a file again changes what the first import created; where
  the animals are stays a matter of what was done, not of the file. See
  [docs/hof-file.md](docs/hof-file.md).

### Changed

- Phone app: the tabs at the bottom go by theme, so that there is room for
  each and none has to hide: **Today**, **Calendar**, **Tasks**,
  **Shopping** and **Home**. The rewards are in the Tasks tab and the meal
  plan is in the Shopping tab, each one tap away on a switch at the top; a
  tab opens at what was shown there last. The **More** tab is gone: the
  notifications, the calendar address for the phone and disconnecting are
  behind your initials at the top right. Notifications open the place they
  are about as before. In the `hubbub.notify` action the view `more` is
  now called *Rewards*, which is where it leads. A household that switched
  the Hof on has a sixth tab for it.

### Fixed

- Phone app: the household, the name and the address the phone is connected
  to were squeezed into a column one letter wide on a narrow phone, below
  the notifications. They are readable now.

## [1.11.2] - 2027-01-01

### Changed

- Month view of the calendar: the events of the day that was tapped are
  listed above the month instead of below it, and the view scrolls there if
  they are out of sight. On a wide screen they sit next to each other.
- Week view of the calendar on a phone: the days are next to each other, as
  in the month view, instead of one below the other; each event has its time
  and its whole title. On every screen an event of several days is now one
  bar across them.

### Fixed

- Calendar on a phone held sideways: it fell back to the wide layout with
  all its buttons, which left hardly any room for the days. It now has the
  phone's layout with one row at the top, in the month the chosen day is
  listed next to the month, and the tabs at the bottom are lower (in every
  tab of the app).
- The phone app's icon on Android: installed from a browser that does not
  cut the icon to the launcher's shape (Samsung Internet), it was a blue
  square with its corners cut off on a white plate. It is a tile with round
  corners there now; installed from Chrome it fills the shape as before. An
  installed app takes the new icon over after a while, or when it is
  installed again.
- Home Assistant 2027.1 comes with a newer calendar library (ical 16) than
  Hubbub allowed, so Hubbub would not have started there. It now takes
  every version from Home Assistant 2026.10's to 2027.1's.

## [1.11.1] - 2026-12-30

### Fixed

- Phone app: **Meals** and **Home** (lights and heating) are tabs in the bar
  at the bottom again, in the order from before (1.11.0 had moved them under
  More).
- Month view on a phone: events of one day show their title again instead of
  a dot.
- Calendar on a phone: the views and "Today" stay in one row in German too.

## [1.11.0] - 2026-12-29

### Changed

- Phone app: five tabs with one kind of icon (Today, Calendar, Shopping,
  Tasks, More) instead of seven; Meals and Home are under More. The bar at
  the top is lower.
- Calendar on a phone: the month is the heading, people and calendars are
  behind a filter button, import behind "⋮", and a new event starts from a
  "+" at the bottom right, so the month begins much higher on the screen.
- Month view on a phone: events of one day are dots in the colour of who
  takes part, longer ones stay bars with their title. A tap on a day shows
  its events below the month (on every screen size, instead of the sheet of
  1.10).
- Shopping list: the lists are one row to scroll sideways, ending in "+ New
  list"; renaming and deleting a list are behind "⋮". Items in the cart
  fold away under "In the cart". Next to an item only the picture of who
  added it is left.
- Shopping list in the phone app: the field for new items sits at the
  bottom above the tabs, with things often bought to tap above it, and the
  keyboard stays open for the next item. A row swiped to the left is
  removed; "Undo" brings it back (also after the "×" with a mouse).

### Fixed

- Month view in the phone app: an event bar no longer shows through the
  tab bar at the bottom.

## [1.10.0] - 2026-12-29

### Added

- Calendar: swiping left or right moves to the next or previous month, week
  or day (#13).
- Notifications for new items on a shopping list: the other adults' phones
  hear what somebody put on a list (one notification for items added one
  after the other). Each phone can switch it off under More → Notifications
  (#9).
- Month view of the calendar: a tap on a day opens that day's events in a
  sheet from the bottom of the screen, with their times, who takes part and
  until when a longer event goes. A tap on an event there opens it, "+" adds
  one on that day.

## [1.9.2] - 2026-12-23

### Changed

- Month view of the calendar: bigger days that show all their events instead
  of the first three, and an event of several days is one bar across them, so
  its title can be read.

## [1.9.1] - 2026-12-21

### Fixed

- Shopping list on the phone and in the panel: after ticking an item, the
  next item showed a tick too, although it was still to buy (and after
  unticking one in the cart, the next one there looked unticked). Each row now
  stays with its item.

## [1.9.0] - 2026-12-20

### Added

- A shopping list can take its items from another to-do list in Home
  Assistant, for example Alexa's shopping list through the Alexa Devices
  integration: "Alexa, put milk on the shopping list" puts milk on the Hubbub
  list and removes it from Alexa's. An admin picks the list in the panel
  (Shopping → Take items from). See docs/shopping.md (#8).

## [1.8.1] - 2026-12-19

### Security (second review)

Fixes for what a second security review found (G1 to G9):

- The central app moved from shared web hosting to Cloudflare Pages. The
  shared host also served other sites under `/~user/` on the app's address,
  without its headers, so a script there could have acted as the app.
  The address now serves the app alone; other paths answer 404 with the
  app's headers, and the check after each release tests that, compares
  every header exactly, and follows redirects only within the address.
  Uploads use a token that can only change Pages projects; the FTP account
  is gone. See docs/central-app.md.
- Repeat rules on a day only some months or years have (the 29th to 31st,
  a fifth weekday, 29 February, a 53rd weekday) with an interval could miss
  it in every period, and Home Assistant then searched until the year 9999,
  after every change. Such rules are now refused (one interval or, for the
  29th to 31st monthly, one that is not whole years), checked with the
  start; saved, mirrored and imported series show their first date only.
- An event from the year 1 or a mirrored one ending 9999-12-31 stopped the
  calendar, the display data and the digest. Every event and date now lies
  between 1900 and 2200; what was stored outside is left out, and one
  calendar's odd content marks only that calendar as failed.
- Subscribed calendars: Home Assistant followed redirects anywhere, so the
  calendar's server could make it send requests to devices at home. A
  redirect to another host is now followed only over https and only to
  public addresses, at most five. Plain http:// addresses only for a host
  at home; a subscription saved with another one shows "Only https://
  addresses".
- Every Home Assistant user could switch remote access on and off. Now only
  admins and automations switch it on; off also every login linked to an
  adult member, an emergency stop (not a child's login or the wall tablet's).
- A chore for "whoever is first" with names could be ticked off by anyone,
  who then got its points. Now only the named ones; without names, anyone.
- Displays: one ESPHome device could tap for every display it named;
  all displays together now get at most 60 taps a minute. Unknown senders
  are logged once each, the first 20.
- Home Assistant's calendar and to-do actions now count against the
  10,000 records per collection, as everything else does.
- The app links a feed's address only when it is an http(s) address.

### Fixed

- The display firmware of 1.8.0 could not find or fetch updates ("HTTP_CLIENT:
  Out of buffer"): GitHub sends release files on to an address of about 1000
  characters, too long for the request buffer. A display that runs the 1.8.0
  firmware needs this version once by USB (see *Setting it up* in
  docs/esp32-display.md; to keep its Wi-Fi and key, write only
  `waveshare-esp32-s3-touch-lcd-7.ota.bin` at `0x10000`); later versions it
  installs from Home Assistant.
- Shopping: "Tempos" are household things, "Maggi" goes with the dry food.

## [1.8.0] - 2026-12-19

### Added

- A ready firmware for the ESP32 display on the Waveshare 7" board comes with
  every release (`waveshare-esp32-s3-touch-lcd-7.factory.bin`, `.ota.bin` and
  `.manifest.json`), built from the signed tag, in `SHA256SUMS` and the build
  attestation. Flash it once from the browser or by USB, give it Wi-Fi from
  its "Hubbub Display" hotspot, add it in Home Assistant (which gives it its
  key), and install new versions from Home Assistant's update button. It
  takes updates only from GitHub's releases over HTTPS, nothing over the
  network. See docs/esp32-display.md and docs/security-model.md.
- Lights and heating: thermostats of one room can act as one row (− and +
  set them all), a switch can go with the heating (a heater's socket), and
  rows can have names of their own, in the panel's list. The app, the wall
  and the displays show the same.
- `sensor.hubbub_home` holds the picked lights and thermostats with their
  states for displays.
- Shopping lists show who put each item on them, in the app, the panel, on
  the wall and on ESP32 displays (#4). The display and the wall ask "Who are
  you?" (faces, no PIN) before adding; a bought item put back names whoever
  put it back. New WebSocket command `hubbub/wall/add_item`; the display's
  `add_item` event takes a `member`.
- Shopping lists come in the order of a supermarket, under headings: fruit
  and vegetables, bread, dry food and cans, drinks, frozen, meat and cheese,
  milk products, household, snacks and sweets, wine and spirits, then
  everything else (#5). Hubbub knows the group by the name (English and
  German); tap the picture next to an item in the app, or hold it on the
  wall, to pick another. ESP32 displays show the headings too (the display
  data has `g` per item and the group names in `ai`). See docs/shopping.md.

### Changed

- ESP32 displays show the lights and heating picked in Hubbub's panel instead
  of a `home:` list in the device file, and switch them through Hubbub. The
  tabs come and go as things are picked, without installing the display
  again. The display needs no permission to perform Home Assistant actions
  any more; switch it off for displays that had it. A device file with a
  `home:` list now stops with a message: move the list to the panel (see
  *Moving from the home list* in docs/esp32-display.md). Update Hubbub before
  the display.
- The panel's list is called "Lights and heating" now, as it is for the
  displays too.
- Something bought that is put on a list again from a display goes to the end
  of the list, as from the app.

## [1.7.0] - 2026-12-18

### Added

- Meals can be planned on the wall tablet: after an adult's PIN, **+** in the
  calendar offers Event, Task or Meal; a meal gets its title, day, which meal
  of the day, who cooks, and its ingredients and notes. Holding a meal in the
  overview's week, the calendar list or the Day view (which now shows the
  day's meals above the hours) changes it or, with two taps, deletes it. A
  change keeps the recipe link and anything else the wall does not show.

## [1.6.0] - 2026-12-18

### Added

- Meals can be planned at the ESP32 display: after an adult's PIN, **+** on
  Today or Week switches to **Meal**, then the title, the day, which meal and
  who cooks. Holding a meal changes or deletes it, also with an adult's PIN;
  its ingredients, notes and recipe link stay as they are. The Day view shows
  the day's meals above the hours.
- The wall tablet does what the ESP32 display does, with a tab bar along the
  bottom: Overview, Calendar, Shopping, and Lights and Heating when something
  is picked for the phones.
  - Calendar as a list, a day with a column per member (each event a block
    from start to end, side by side when they overlap, a red line for now) or
    a week with a column per day; includes the calendars from Home Assistant.
  - Shopping with the display's grid of pictures and the keyboard; an item
    already on the list is not added twice, a ticked-off one comes back. Hold
    an item to rename or delete it.
  - Adults add and change events and tasks on the wall with their PIN (hold an
    entry to change it); repeating ones are changed in the app.
  - The 🛒 next to a meal puts its ingredients on a shopping list.
  - Notes on the pinboard can be changed by tapping their text.
  - Rewards show a bar for the points saved up and how many are still to go.
- `hubbub/home/subscribe` and `hubbub/home/act` over the WebSocket: the
  lights and thermostats picked for the phones, for any Home Assistant user
  allowed to control them; switching fires `hubbub_home_action` with the
  `user_id`.

## [1.5.0] - 2026-12-18

### Added

- Lights and heating in the phone app: an admin ticks lights, switches and
  thermostats under Devices → *Lights and heating in the app*, and every
  paired phone and tablet (children's too) gets a **Home** tab with them, by
  room: tiles to switch lights and sockets, thermostats with the temperature
  and **−**/**+**. States update live. Only what is ticked can be switched,
  and only switched or set to a temperature within the thermostat's limits;
  each action is reported as `hubbub_home_action`. Needs no change to the
  proxy (the gateway's paths stay under `/api/hubbub/v1/`).
- The ESP32 display's Week tab shows the days as a list or on a time grid:
  **Day** with a column per family member, each event a block in that
  member's color from its start to its end, and **Week** with a column per
  day, each event in the color of whoever takes part. Birthdays and all-day
  events sit above the hours, a red line marks the time now, and holding an
  event changes it as in the list. Hubbub now tells displays how long each
  event lasts and who takes part in the week's events.

### Changed

- The ESP32 display shows lights and heating on two tabs: lights and switches
  on one, thermostats on the other. `tab: heating` puts a switch (a heater's
  socket, say) with the thermostats.

### Documentation

- Screenshots of the panel, the phone app, the wall and the ESP32 display in
  the README and the guides, with a made-up family
  ([#2](https://github.com/florianschuele/hubbub/issues/2)), and a guide for
  lights and heating in the app
  ([docs/lights-and-heating.md](docs/lights-and-heating.md)).

## [1.4.0] - 2026-12-18

### Added

- Tasks and rewards can have a picture, for children who cannot read yet:
  the task editor and each reward (tap the square in front of it) offer a
  small grid of emoji, 24 for chores and 23 for rewards (treats, screen time,
  toys, outings, staying up later, pocket money, ...). The picture shows in
  the task lists, on Today, on the wall tablet and in the tasks card. The
  ESP32 display shows a task's chosen picture instead of guessing one from
  the title; **Automatic** keeps guessing. The display's icon font now also
  holds the rewards' pictures, for when it shows rewards.
- Children can have their own phone or tablet with the Hubbub app. An admin
  pairs it for the child under Devices, as for an adult. It acts as the
  child, exactly like the child's own Home Assistant login: it ticks off the
  child's chores (those that need approval wait for a parent), asks for
  rewards, adds to the shopping list, shows the family calendar and plans the
  child's own tasks without points. It never approves and never acts for a
  sibling; the app hides what the server would refuse anyway.
- A child's device gets notifications about the child's own things only:
  reminders of events the child takes part in, the child's open tasks in the
  evening (**Done** ticks them off as the child), and whether a parent
  granted or declined the child's wish. Never requests to approve and never
  the morning summary.
- The ESP32 display shows the meal plan, on Today and in the week. A cart
  next to a meal puts its ingredients on a shopping list with one tap;
  what is already on the list is not added twice.
- The display shows the rewards under each member's tasks: the picture, the
  points saved up and how many are still missing. A child taps a reward
  within reach to ask for it. An adult selects themselves, taps **Wishes**,
  types their PIN and grants or declines with **Yes** or **No**. Needs the
  display package from this version.
- Changing things at the display: hold a row for a moment, and the sheet
  for adding opens filled in, with **Delete** (tap twice). Shopping items
  and notes can be renamed, recolored or deleted by anyone; tasks and
  events that do not repeat take an adult's PIN, like adding them. A moved
  event keeps its length. A short tap still ticks off as before.
- A tab for lights and heating on the ESP32 display (optional). List lights,
  switches and thermostats under `home:` in the device file; lights and
  switches are tiles to tap, thermostats show the temperature and, with a
  setpoint, **−** and **+**. Several thermostats of a room can share a row.
  Switching needs Home Assistant's permission for the device to perform
  actions (see the display guide).

### Changed

- Hubbub's "Today" sensor is called `sensor.hubbub_today` in every language
  and area, so an ESP32 display finds it without `hubbub_entity`. Only new
  setups: an existing sensor keeps its ID.
- The ESP32 display scrolls twice as smoothly on the Waveshare 7" board
  (60 instead of 120 ms a frame, measured): the example draws an eighth of
  the screen at a time, keeps Wi-Fi's buffers in the PSRAM, and runs program
  code and fonts from the PSRAM with a bigger cache. Copy the lines from the
  example into your device file (see the display guide's troubleshooting).
- A member changed from adult to child keeps their devices; from the next
  request on they have a child's rights. Before, the devices were revoked.
- Event reminders also go to the children taking part, on their own devices.
  The adults still get them as before.
- A child's device cannot make calendar feed addresses: an adult makes one in
  the panel. It can list and end its own.
- `hubbub.send_digest` sends the morning summary to adults only, also when a
  child is named.

### Fixed

- An ESP32 display with a busy week could run out of internal RAM and stop
  (abort, or Wi-Fi gone until restarted). The display component keeps its
  data in the PSRAM on boards that have it.

## [1.3.0] - 2026-12-18

### Added

- The ESP32 display pins notes: **+** on Today opens the keyboard and the
  app's paper colors. Anyone may, as with the shopping list.
- The ESP32 display adds tasks (**+** on Tasks) and events (**+** on Week)
  after an adult has typed their PIN on it: title, day, time, and for whom.
  The PIN never leaves the display: it proves the PIN with an HMAC over a
  number that changes with every try, and signs each entry with the same key
  (see [docs/security-model.md](docs/security-model.md)). Wrong PINs count
  together with the wall tablet's. Update the display's firmware and Hubbub
  together.

### Fixed

- The ESP32 display restarted when the Tasks tab was opened: drawing its
  screens needed more stack than ESPHome's default. The example device files
  now set `loop_task_stack_size: 16384`, and installing a display without it
  stops with a message that says which line to add. **If you made your device
  file from an example before, add that line** (see Troubleshooting in
  [docs/esp32-display.md](docs/esp32-display.md)).

## [1.2.0] - 2026-12-18

### Added

- The ESP32 display can add to the shopping lists: **+** opens pictures of
  things a family buys often (41 of them, for children who cannot read yet)
  and an on-screen keyboard for everything else (German or English layout,
  after Home Assistant's language). Items that have a picture show it in the
  list too. A display may only add; it cannot change or remove items. Update
  the display's firmware and Hubbub together.
- The ESP32 display has a Week tab: today and the six days after it, each
  with its events and birthdays. The tabs carry symbols (on narrow screens
  only the symbols), so children find their way without reading.
- The ESP32 display shows a picture next to a chore whose title has a word it
  knows, in English or German (a toothbrush for "Zähne putzen", a bin for
  "Take out the trash"; 24 pictures), and its Tasks tab asks "Who are you?"
  with a big colored circle for every member.

## [1.1.0] - 2026-12-17

### Added

- School and public holidays of a country or region, from the OpenHolidays
  API: an admin adds them under *Calendar → More calendars*; they sync to
  every device like other mirrored calendars and are fetched once a day.
- Calendars from an iCal address, such as Google Calendar's secret address:
  an admin pastes it under *Calendar → More calendars* and Hubbub reads it
  every half hour (series, changed and cancelled occurrences, Outlook time
  zones). The address is checked right away, stays in Home Assistant and can
  be replaced without losing the calendar's color and owner.
- Import an .ics file once (an invitation, a school's dates), in the panel
  and on the phone: a preview shows the events with their repeats and
  changed dates; pick which and for whom. They become ordinary events;
  importing the same file again updates them instead of adding them twice.
- Calendar on the phone: a private subscription address for the phone's own
  calendar app and its widgets, made in the app under *More* (for oneself) or
  by an admin in the panel under *Devices* (for anyone): one's own events and
  the family's, or all of them, with repeats, skipped and moved dates and
  birthdays. Shown once; Home Assistant keeps only a hash; can be ended at
  any time.
- Each device can switch every mirrored calendar on or off for itself, with a
  row of toggles above the calendar (also applied to the Today view, the wall
  and the dashboard cards).
- Mirrored calendars show why they could not be refreshed.

### Changed

- The ESP32 display draws its text with smooth edges, shows the chosen tab as
  a rounded button and outlines its cards; scrollbars appear only while
  scrolling.

### Fixed

- The display guide says how to point the display at the "Today" sensor when
  Home Assistant names it differently (another language, or the Hubbub device
  in an area); such a display showed nothing but "Hubbub".
- Phones split large batches of changes into requests under the gateway's
  256 KB limit; a big batch could previously keep a phone from syncing.
- Remote access: the public address can no longer be set to the phone app's
  own address (hubbub.schuele-embedded.de); phones would have synced with the
  app's web host instead of Home Assistant. The Devices tab now says which
  address belongs there and explains wrong entries instead of showing error
  codes.

### Documentation

- Remote access: a tested recipe for Home Assistant OS with the Tailscale app
  (Funnel for `/api/hubbub/v1` only), and a check that requests reach Hubbub.

## [1.0.0] - 2026-12-16

The first release. Everything below, from 0.1 on, was developed toward it.

### Security (1.0: independent review)

Fixes for what an independent security review found (F1 to F15):

- Repeating events: rules that never match, or series from year 1, kept
  Home Assistant and phones busy for minutes. Repeat rules are limited to
  the regular forms the app and Home Assistant's calendar create, series
  start between 1900 and 2200, and each expansion has a budget; server and
  app check the same lists. Rules saved before show their first date only.
- Assist and voice satellites ticked off a child's chore as approved. A
  member's to-do list now acts as that member when nobody says who asked,
  and never as whoever called it before.
- A child could check off a repeating chore again and again, or on a
  sibling's turn. Each occurrence counts once (the coming one may be done
  a little early), rotating chores go by turn, and a rejected completion
  makes the occurrence due again.
- Pairing no longer sends the secret or code: the phone proves it knows
  them (HMAC over its key; PBKDF2 for the short code) and Home Assistant
  proves it back, so whoever terminates TLS cannot pair a key of their own.
  Wrong codes use up only the code, not the QR code. Phones not confirmed
  within 30 minutes are revoked. The pairing request of earlier versions is
  not accepted.
- Requests naming a known device count only against that device's budget:
  strangers on the same address or a flood cannot stop phones. Lockouts no
  longer push pairing history out of the audit log.
- No replay after a restart from phones whose clock runs fast.
- Clients can store at most 10,000 records per collection (100,000 for
  history), malformed operations are not remembered, and remembered
  operation IDs are capped.
- Notifications: *Approve* is gone from notifications (it worked on a
  locked phone and trusted the message); requests are approved in the app.
  *Done* is sent only for a chore the phone itself knows to be open.
- Signing out of the app drops the push subscription and says when Home
  Assistant could not be told.
- `hubbub.notify` and `hubbub.send_digest` need an admin, an adult's login
  or an automation; a child's login linked to a member can open a wall
  session only for themselves or with the member's PIN; a member changed to
  a child loses their phones; locking a member after wrong PINs fires
  `hubbub_pin_locked`.
- Smaller: a NUL byte in an app path, unsupported key types and deeply
  nested JSON no longer cause tracebacks; query strings are refused; a
  public URL with `:443` works.
- Releases are made only from tags GitHub verifies as signed, on `main`;
  the central app's headers fail closed without `mod_headers`.

### Added (toward 1.0: the central app)

- Releases upload the phone app to `hubbub.schuele-embedded.de` over FTPS or
  SFTP after a maintainer approves, and then check that every served file
  matches the release and that the security headers are sent
  (`hosting/deploy.sh`, `hosting/check-deploy.sh`). Anyone can run the
  check against a release's `SHA256SUMS`.
- Build provenance for the HACS zip and every app file

### Fixed

- The release workflow would have failed at its checksum step since 0.6
  (the app folder was passed to `sha256sum`)

### Security (toward 1.0: review of our own)

- A child with their own Home Assistant login could give themselves points:
  by creating a task with points and checking it off, by editing a chore's
  points or approval, or by ticking a chore in Home Assistant's to-do panel
  or with an action (which acted as Home Assistant itself). Now chores with
  points are set up by adults only, actions and to-do lists act as the user
  who calls them, and `hubbub.adjust_points` is for admins and automations.
  The task editor hides points and approval from children.
- Wall tablet PIN guesses sent all at once were not limited; every attempt
  now counts before it is checked
- Gateway: per-address limits apply before the global one, and the body is
  read only after them; IPv6 addresses are limited by /64; loopback and
  private addresses (a proxy that hides clients, or home) are not locked out,
  so nobody can lock out a whole family; wrong methods get the uniform 404
  instead of 405; a pairing window admits one phone even for requests at the
  same moment; requests signed before a restart are refused (the replay
  cache is in memory); failed attempts can no longer push important entries
  out of the audit log; stricter host check for push endpoints
- A number with hundreds of digits left a sync batch half applied; IDs,
  dates and colors with a trailing line break were accepted
- The app served by Home Assistant itself has a content security policy
- The integration brings its own icon for Home Assistant (`brand/`)
- Tests check that every translation has every text and the same
  placeholders

### Changed (toward 1.0: upgrades)

- Saved data carries a format version, and loading brings data of every
  earlier version up to date (`domain/migrations.py`). Members saved by 0.1
  and 0.2 get `has_pin`.
- Upgrades are tested with the store files 0.1 to 0.8 wrote themselves: every
  record, tombstones included, points, PINs, and a phone paired with the old
  version that still syncs afterwards (`tests/fixtures/upgrade/`)
- A household saved by a newer Hubbub is not loaded, and so never
  overwritten, after going back to an older version
- App and server can be updated apart (the central app serves every
  version): the app ignores collections it does not know and hides the Meals
  tab and the pinboard when the household's Hubbub does not have them yet;
  the gateway ignores request fields it does not know, and settings or
  device fields a newer version saved
- `capabilities` in sync responses now include `meals` and `pinboard`

### Added (0.8: meals and pinboard)

- Meal plan: a week at a time in the app and the panel, breakfast to snack,
  with who cooks, ingredients, notes and a recipe link
- Ingredients to a shopping list with one tap; amounts and units are read
  from each line ("500 g spaghetti", "1½ cups flour", "2 Zehen Knoblauch"),
  and what is already on the list is skipped
- Pinboard: notes for everyone, in five colors, optionally until a date; on
  the Today view, the wall and the ESP32 display
- Today's meals on the Today view, the wall's week, the ESP32 display and the
  Today card; a new `hubbub-meals-card`
- `sensor.hubbub_meal_today`; `meals` and `notes` attributes on
  `sensor.hubbub_today`
- `hubbub.plan_meal` and `hubbub.add_ingredients_to_list` actions;
  docs/meals.md
- The phone app's tab bar has six tabs (Meals is new) and fits 360 px screens

### Added (0.7: ESP32 display)

- An ESPHome package and display component: today's events and everyone's
  points, each member's tasks to check off ("Who are you?"), and the shopping
  list; in the household's language; screen off after five minutes
- Example devices for the Waveshare ESP32-S3-Touch-LCD-7 (800×480) and the
  Guition ESP32-S3-4848S040 (480×480), and a desktop simulator
- `sensor.hubbub_today`: today at a glance; its `display` attribute feeds the
  displays
- Taps come back as `esphome.hubbub` events, accepted from ESPHome devices
  only and applied with the new display role, which never approves
- docs/esp32-display.md; CI builds the simulator and validates the examples

### Fixed

- Removing a reward or a member withdraws their open reward requests (they
  showed up as "? would like ?")

### Added (0.6: notifications)

- Web Push to paired phones, end-to-end encrypted (RFC 8291) with Hubbub's
  own VAPID key; no Firebase or companion app needed; works on Android and on
  iPhone for the app on the home screen
- Event reminders as set on the event; the morning summary (07:00); open
  tasks in the evening (18:00) with a *Done* button; children's requests with
  an *Approve* button; times adjustable in the panel
- Phones choose topics under More → Notifications; the panel shows each
  phone's notification state and can send a test
- `hubbub.notify` and `hubbub.send_digest` actions; `hubbub_event_reminder`
  and `hubbub_task_overdue` events
- A to-do list per member with their tasks (`todo.hubbub_tasks_<member>`)
- Gateway: `GET`/`POST /api/hubbub/v1/push/subscribe`; `"pull": false` in
  sync requests
- docs/notifications.md

### Changed

- The phone app's service worker is built as one classic script

### Added (0.5: wall)

- Today view in the phone app (the first tab) and the panel: weather, what's
  left of today's schedule, tomorrow, due tasks to check off, birthdays
- The weather of a `weather` entity an admin picks is mirrored to all devices
  (current conditions and a five-day forecast)
- Full wall mode: full screen; clock and weather, the coming week, everyone
  with chores and points, the shopping list; "your day" after tapping a name;
  night dimming with a burn-in-safe clock; settings per tablet; screen wake
  lock where the browser allows it; optional nightly refresh
- Lovelace cards: today, agenda, tasks, points and shopping list, with a
  visual editor; one sync for all cards on a page; a 1 kB loader is all that
  other pages load
- Phone app navigation: Today · Calendar · Tasks · Shopping · More (rewards
  moved under More)
- docs/wall-tablet.md

### Fixed

- Reloading or updating the integration removed and re-added the panel,
  which sent every open panel and wall tablet to the default dashboard; the
  panel now stays and is removed only with the integration
- After a reload, open panels stopped receiving live updates until the page
  was reloaded
- Clients that missed a subscription after a Home Assistant restart did not
  catch up; they now resubscribe on reconnect and sync every five minutes
- A newer bundle loaded into an open page failed on already defined elements

### Added (0.4: calendar)

- Events with participants, location, notes, category and reminder times;
  all-day and multi-day events; wall time plus time zone, so repeating events
  keep their local time across daylight saving time
- Repeating events per RFC 5545 (daily, weekly, monthly, yearly with the usual
  BY* parts, COUNT/UNTIL), with skipped and moved single occurrences
- Calendar in the panel and the phone app: list, day, week and month views,
  filter by member, editor with "only this event" or "all events"; works
  offline, expanding repeats on the device
- `calendar.hubbub_family` and one calendar entity per member, including
  create, update and delete from Home Assistant for single occurrences, the
  whole series, or this and the following occurrences
- Birthdays from member details (29 February falls on 28 February in other
  years)
- External Home Assistant calendars selected by an admin are mirrored
  read-only to all devices and refreshed when the source changes
- Shared recurrence test vectors for the server and the app

### Changed

- The household follows changes of Home Assistant's time zone without a
  restart
- The midnight refresh of the open-tasks sensors ran its callback off the
  event loop; it now runs on it

### Not yet

- Reminders are stored but not delivered; that comes with notifications
  (0.6). Writing into external calendars is not supported yet.

### Added (0.3: tasks and points)

- Tasks with assignees, fixed/rotating/open assignment, due dates, repeat rules
  (a strict RRULE subset: daily, weekly by weekday, monthly by day) and points;
  completing a repeating task moves it to the next date and person
- Completions with optional parent approval; rejecting reverses points
- Points ledger (server-written only), rewards catalog, reward requests with
  reserved points and parent approval
- Collection rules in the domain layer: clients ask, the server decides
- Wall mode in the panel with avatar selection, PIN pad and PIN lockout;
  wall sessions are short-lived and bound to the HA user
- Member PINs (PBKDF2, never sent to clients) managed by admins
- Per-member points and open-tasks sensors, four bus events, three actions
- Tasks and Rewards in the panel and the phone app, with offline check-off
  (the next date is predicted locally until the server answers)

### Changed

- A revoked phone that still signs correctly no longer counts towards the
  per-address lockout, and the app stops retrying (every 15 minutes instead)

### Added (0.2: phones)

- Sync gateway at `/api/hubbub/v1/` (pair, pair/status, sync, stream, device):
  ECDSA P-256 signed requests bound to the configured public host, replay
  protection, uniform 404 for everything unauthenticated, rate limits and
  lockouts, strict CORS, no access to `hass` (enforced by a test)
- Pairing with QR link or short code, check digits, admin confirmation;
  device management, revoke, automatic deactivation after 180 days
- `switch.hubbub_remote_access`, `sensor.hubbub_paired_devices`,
  `binary_sensor.hubbub_exposure_problem`, exposure self-check with repair issue
- Audit log and the `hubbub_device_paired` / `hubbub_auth_lockout` events
- Devices tab in the panel (remote access settings, pairing QR code, check
  digits, devices, security log)
- Phone app (PWA): non-extractable device key, IndexedDB replica and outbox,
  streamed live updates, offline use, service worker, English and German;
  served by the integration at `/hubbub-app/` with a strict CSP
- Docs: remote access recipes, security model, sync protocol, central app;
  response headers for hosting the central app

### Added (0.1: foundation)

- Domain layer: households with members, shopping lists and items; operation-based
  sync with cursors, tombstones, idempotent retries and field-level last-writer-wins
- Storage in Home Assistant's `.storage`, one file per collection
- Config flow for one household and its first member
- WebSocket commands `hubbub/info`, `hubbub/sync`, `hubbub/subscribe`, `hubbub/users`
- `todo` entity per shopping list
- Sidebar panel with shopping lists and members (English and German), live sync
  between browsers
