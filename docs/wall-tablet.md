# The wall tablet

Hubbub's wall mode turns any tablet into the family's hub: the time and the
weather, the coming week, everyone with their chores and points, the shopping
list and the pinboard. It does what the [ESP32 display](esp32-display.md) does, on a
bigger screen, with a tab for each part along the bottom:

- **Overview**: the coming week with the meals, everyone with their chores and
  points, the shopping list and the pinboard. Children tap their name (and
  PIN) to check off chores and ask for rewards, and see how many points each
  reward still needs; parents approve with their PIN.
- **Calendar**: a list of the coming seven days, a day with a column for each
  member, or a week with a column for each day.
- **Shopping**: the lists to tick off, and **+** for a grid of pictures (or
  the keyboard) to add things.
- **Lights** and **Heating**: the lights, switches and thermostats an admin
  picked for the phones (see [lights and heating](lights-and-heating.md)).
  These tabs show only when something is picked.

After a minute without a touch the wall forgets who was using it and goes
back to the overview.

![The wall: the week, everyone with their chores and points, the shopping list and the pinboard](screenshots/wall.png)

## Who may do what

The same rules as on the ESP32 display:

- **Anyone** can tick off and add shopping, add, change (tap the text) and
  remove notes on the pinboard, put a meal's ingredients on a shopping list
  (🛒 next to the meal), and switch the lights and set the heating.
- **Adding or changing events, tasks and meals** takes an adult's PIN: tap
  **+** in the calendar (then Event, Task or Meal) or **+ New task** on the
  overview, choose the adult and type their PIN. Hold an event, a task or a
  meal to change or delete it. While an adult
  is on, the header says so; **Done** ends it, and so does a minute without a
  touch. Repeating events and tasks, and entries from other calendars, are
  changed in the app.
- **Checking off chores and asking for rewards** happens after tapping your
  name, as before; only adults with a PIN approve.

## The calendar

**Day** shows one column per member, plus one for "everyone" when something
is for nobody in particular. Each event is a block in the member's colour
from its start to its end; events at the same time sit side by side.
All-day events, birthdays and the day's meals are above the hours, and a
red line marks now.
**Week** shows one column per day; an event has the colour of its first
participant and a thin bar for each of the others. Tap a day (or an event)
to open that day. The arrows step through the days, **Today** jumps back.
Calendars from Home Assistant are included unless hidden in the panel.

![The day: one column per member, the events as blocks from start to end, a red line for now](screenshots/wall-calendar-day.png)

![The week: one column per day, each event in its first participant's colour with bars for the others](screenshots/wall-calendar-week.png)

## Meals

The meals show in the overview's week, in the calendar's list and above the
hours in the Day view. **+** in the calendar, then **Meal**, plans one after
an adult's PIN: what, the day, which meal (breakfast, lunch, dinner or a
snack), who cooks, and, with the tablet's keyboard, the ingredients (one per
line) and notes. Hold a meal to change it, or tap **Delete** twice to remove
it; a change keeps what the wall does not show, such as the recipe link. The
🛒 next to a meal puts its ingredients on a shopping list, without a PIN.

![Planning a meal on the wall: the day, which meal, who cooks, ingredients and notes](screenshots/wall-meal.png)

## Shopping

Tap an item to tick it off; hold it to rename or delete it. **+** asks "Who
are you?" first (whoever tapped their name on the overview is chosen
already), then opens a grid of pictures for children (the same as on the
ESP32 display) and a field for the keyboard. Things already on the list have
a green tick and are not added twice; something ticked off before comes back.
Every item shows who put it on the list, here, in the app and on the
display. Picking a face needs no PIN: it is a name on the list, not a
permission.

The list comes in the order of the shop, under headings (fruit and
vegetables first, wine and spirits last; see [shopping](shopping.md)). If
Hubbub put something in the wrong group, hold it and pick the right one.

![Adding to the shopping list: pictures to tap, or the keyboard](screenshots/wall-shopping.png)

## Lights and heating

The same tiles and thermostats as in the app: tap a light or a switch, set
a thermostat with − and +. Only what an admin picked shows and can be
switched, and the wall's Home Assistant user needs permission to control it.

![The lights by room](screenshots/wall-lights.png)

## Setting it up

1. Create a Home Assistant user for the tablet (for example "Kitchen"). It
   does not need to be an admin, and it does not need to belong to a member:
   on the wall, people act as themselves after tapping their name.
2. On the tablet, sign in to Home Assistant as that user, open **Hubbub** in
   the sidebar and tap **Wall**. The address is `/hubbub/wall`; make it the
   start page of the tablet's browser.
3. Give adults a PIN (panel → Members) so only they can approve rewards and
   add or change events and tasks on the wall.
4. To have lights and heating on the wall, tick them in the panel under
   **Devices → Lights and heating** (the same list as for the phones and the
   ESP32 displays).

## Keeping it running

The wall is built to run for weeks without anyone touching it:

- It reconnects by itself after Home Assistant restarts or Hubbub is updated
  or reloaded, and catches up on everything it missed. It also checks for
  changes every five minutes, so it never stays out of date.
- The day rolls over at midnight; the clock and "today" follow.
- Between 22:00 and 06:30 (adjustable under ⚙ on the tablet) it dims to a
  dark screen with a small clock that moves a little every minute, so nothing
  burns in. A tap wakes it for two minutes.
- Once a night, at 03:00 while dimmed, it reloads the page (can be turned
  off under ⚙). That picks up new versions of Hubbub and clears anything a
  long-running browser accumulates.
- If the connection to Home Assistant is lost, the header says so.

The settings under ⚙ are stored on the tablet itself, so two tablets can be
set up differently.

## Tips for the tablet

- A kiosk browser such as Fully Kiosk Browser keeps the screen on, starts the
  page after a reboot and hides the browser's own controls. In a normal
  browser, Hubbub asks the browser to keep the screen on, which works only if
  Home Assistant is reached over HTTPS.
- Turn off the tablet's own screen timeout and battery optimisation for the
  browser, and keep it on its charger.
- Landscape at 1280×800 or more shows all three columns; smaller or portrait
  screens stack them.
