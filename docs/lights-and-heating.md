# Lights and heating

The phone app can switch lights and sockets and turn the heating up or down,
for whoever holds a paired phone or tablet, children included. The
[wall tablet](wall-tablet.md) and the [ESP32 displays](esp32-display.md#lights-and-heating)
show the same things under their **Lights** and **Heating** tabs. An admin
decides which lights, switches and thermostats appear, in one list for all of
them; nothing else in Home Assistant can be reached this way.

<p>
  <img src="screenshots/app-home.png" alt="Home, under More: lights and switches as tiles, by room" width="260">
  <img src="screenshots/app-home-heating.png" alt="Home, under More: thermostats with − and +" width="260">
</p>

## Setting it up

In Home Assistant, open **Hubbub → Devices** and scroll to **Lights and
heating**. Tick what the family may switch. The list shows every light,
switch, fan, `input_boolean` and thermostat, by area, with a search field.
Each tick is saved at once.

Below it, **Names, groups and the heating** arranges what is ticked:

- **Name**: a name of its own instead of the one in Home Assistant (up to 40
  characters; empty for Home Assistant's).
- **Together with …** (thermostats): several thermostats of one room become
  one row. **−** and **+** set them all, within the narrowest limits of them;
  the row shows the first one's temperature and **heating** when any of them
  heats. **Separate** splits them again.
- **With the heating** (switches): the switch shows on the heating tab
  instead of the lights, for example a heater's socket.

![The list in the panel](screenshots/panel-home-picker.png)

Phones get a **Home** page under **More** as soon as something is ticked
(right away if the app is open). Untick everything, and the page goes away
the next time the app starts or the page is opened.

## Using it

- **Lights** shows lights and switches as tiles, by area: tap to switch. A tile
  shows the new state at once and goes back if Home Assistant does not follow
  within ten seconds.
- **Heating** shows each thermostat with its temperature, **heating** when it
  heats, and the temperature it aims for between **−** and **+**: half a
  degree a tap, within the thermostat's own limits, sent a moment after the
  last tap. A thermostat that only measures (some KNX room controllers) shows
  the temperature only. Switches put with the heating come after the
  thermostats, as tiles.
- States update by themselves while the tab is open, also when someone
  switches a light elsewhere.

## Who may do what

Every paired phone and tablet may switch what is ticked, adults' and
children's alike, from home and from anywhere, like the wall and the
[ESP32 displays](esp32-display.md#lights-and-heating) at home. There
is no PIN. So tick only what anyone in the family may switch, and leave
heating that must not be turned up off the list.

Each switch and each temperature from a phone fires a `hubbub_home_action`
event with the member and the device (from the wall tablet: its Home
Assistant user; from an ESP32 display: its device), for the logbook or an
automation. A phone or a display may do 30 of these a minute. Revoking a phone (Devices) ends it at
once. The [security model](security-model.md) has the details.
