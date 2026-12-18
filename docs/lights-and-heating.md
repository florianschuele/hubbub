# Lights and heating in the app

The phone app can switch lights and sockets and turn the heating up or down,
for whoever holds a paired phone or tablet, children included. The
[wall tablet](wall-tablet.md) shows the same things under its **Lights** and
**Heating** tabs. An admin
decides which lights, switches and thermostats appear; nothing else in Home
Assistant can be reached this way.

<p>
  <img src="screenshots/app-home.png" alt="The Home tab: lights and switches as tiles, by room" width="260">
  <img src="screenshots/app-home-heating.png" alt="The Home tab: thermostats with − and +" width="260">
</p>

## Setting it up

In Home Assistant, open **Hubbub → Devices** and scroll to **Lights and
heating in the app**. Tick what the family may switch. The list shows every
light, switch, fan, `input_boolean` and thermostat, by area, with a search
field. Each tick is saved at once.

![The list in the panel](screenshots/panel-home-picker.png)

Phones get a **Home** tab as soon as something is ticked (right away if the
app is open). Untick everything, and the tab goes away the next time the app
starts or the tab is opened.

## Using it

- **Lights** shows lights and switches as tiles, by area: tap to switch. A tile
  shows the new state at once and goes back if Home Assistant does not follow
  within ten seconds.
- **Heating** shows each thermostat with its temperature, **heating** when it
  heats, and the temperature it aims for between **−** and **+**: half a
  degree a tap, within the thermostat's own limits, sent a moment after the
  last tap. A thermostat that only measures (some KNX room controllers) shows
  the temperature only.
- States update by themselves while the tab is open, also when someone
  switches a light elsewhere.

## Who may do what

Every paired phone and tablet may switch what is ticked, adults' and
children's alike, from home and from anywhere, like the
[ESP32 display](esp32-display.md#tabs-for-lights-and-heating) at home. There
is no PIN. So tick only what anyone in the family may switch, and leave
heating that must not be turned up off the list.

Each switch and each temperature from a phone fires a `hubbub_home_action`
event with the member and the device (from the wall tablet: its Home
Assistant user), for the logbook or an automation. A
phone may do 30 of these a minute. Revoking a phone (Devices) ends it at
once. The [security model](security-model.md) has the details.
