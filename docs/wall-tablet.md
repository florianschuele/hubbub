# The wall tablet

Hubbub's wall mode turns any tablet into the family's hub: the time and the
weather, the coming week, everyone with their chores and points, and the
shopping list. Children tap their name (and PIN) to check off chores and ask
for rewards; parents approve with their PIN.

![The wall: the week, everyone with their chores and points, the shopping list and the pinboard](screenshots/wall.png)

## Setting it up

1. Create a Home Assistant user for the tablet (for example "Kitchen"). It
   does not need to be an admin, and it does not need to belong to a member:
   on the wall, people act as themselves after tapping their name.
2. On the tablet, sign in to Home Assistant as that user, open **Hubbub** in
   the sidebar and tap **Wall**. The address is `/hubbub/wall`; make it the
   start page of the tablet's browser.
3. Give adults a PIN (panel → Members) so only they can approve rewards.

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
