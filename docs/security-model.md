# Security model

A living document: update it with every change to the gateway, pairing or the
central app.

## What we protect

- Family data and the ability to change it.
- Above all, **Home Assistant itself**: states, services, devices.

Trusted: the HA host, HA admins, the wall tablet at home. Semi-trusted: paired
phones (planner data only, revocable). Untrusted: the internet, the network
path, the content of every request.

## The gateway (`custom_components/hubbub/gateway/`)

The only Hubbub code reachable from the internet. It runs inside Home
Assistant, so a bug in it is a bug in Home Assistant.

| Layer | What is implemented |
|---|---|
| Edge | Path allowlist at the tunnel/proxy ([remote-access.md](remote-access.md)); exposure self-check with repair issue and `binary_sensor.hubbub_exposure_problem` |
| Invisibility | Anything not a valid signed request (or a pairing request during an open window, or a calendar feed's secret address) gets the same bare `404: Not Found` as an unknown path, whatever the method (no `405`). Also while remote access is off. |
| Authentication | ECDSA P-256 signatures with non-extractable WebCrypto keys; signed over the configured public host, method, path, timestamp, nonce and body hash; ±5 min timestamp window; nonce cache against replay; since the cache is in memory, requests signed before the gateway (re)started are refused, and so is anything not newer than the newest request each phone had sent before (saved, for phones whose clock runs fast); unknown device IDs cost the same verification work |
| Pairing | `/pair` exists only while an admin has a window open (10 min, one device); 128-bit secret in the QR link fragment; 8-character code for manual entry with 5 attempts per window, after which only the QR code works; the phone never sends either, only an HMAC of its public key with them (the code stretched with PBKDF2 first), and Home Assistant answers with a proof of its own, so whoever terminates TLS (a tunnel provider) cannot pair a key of their own; one registration per window even for requests that arrive at the same moment; four check digits derived from credential and public key, compared on phone and in HA before an admin confirms (against someone who photographed the QR code and was quicker); a phone not confirmed within 30 minutes is revoked |
| Authorization | A device acts as exactly one member, adult or child, with the `member` role: no member administration, no access to devices, settings or audit log. Whether it counts as an adult is looked up with every request. Outside the planner it may only switch the lights and switches and set the thermostats an admin picked for the phones; no other entity, no other action, nothing to read but their states |
| Isolation | The gateway package imports nothing from Home Assistant and never sees `hass`; it gets a narrow facade over the household and over the picked lights and thermostats (`home.py` checks every entity and action against the pick). `tests/test_architecture.py` enforces this; `tests/integration/test_gateway.py` checks that device credentials open no HA API |
| Input | Body limit 256 KB, at most 500 operations, schema validation of every field, unknown fields rejected; at most 10,000 records per collection from clients and Home Assistant's calendar and to-do actions (100,000 for history: completions, redemptions, meals), tombstones included; operation IDs are remembered for 90 days against applying one twice, at most 50,000, and malformed operations not at all |
| Rate limits | A request naming a known device (IDs are unguessable) counts only against that device's budget, so strangers cannot use up a phone's share: not from the same address (carrier NAT, café Wi-Fi), not by flooding. Everything else (pairing, unknown IDs) counts per address (IPv6 by /64) and then globally; CORS preflights have a per-address budget of their own. The request body is read only after these checks; pairing 5/min per address; 20 failed authentications in 10 min lock a public address out for 15 min, for everything but known devices. Switching lights and thermostats: 30 actions a minute per device. Loopback and private addresses are never locked out: there they stand for a proxy that does not pass on client addresses, or for everyone at home. A *revoked* phone that still signs correctly does not count either, so a forgotten phone cannot lock out a household behind one NAT address |
| CORS | Only the central app origin, if enabled; never a wildcard; no credentials. Hygiene, not authentication |
| Storage | Public keys and hashes of feed secrets only; a leaked backup can neither impersonate a device nor read a feed |
| Visibility | Audit log (pairing, confirmation, revocation, failed authentication, replay, lockout, on/off) in the Devices tab, 500 entries; failed attempts and lockouts are dropped first, so a flood of them cannot push out who paired or revoked a phone; `hubbub_device_paired`, `hubbub_auth_lockout` and, for every light switched or temperature set from a phone, `hubbub_home_action` events (member and device) |
| Hygiene | Devices unused for 180 days are revoked automatically; one-click revoke; deleting a member revokes their devices and ends their calendar feeds, and a device whose member is gone is refused |
| Kill switch | `switch.hubbub_remote_access`; admins, automations and Home Assistant logins linked to an adult member may switch it off, only admins and automations on again |

## Calendars

- Phones never read Home Assistant calendars themselves. Only calendars an
  admin selects are copied, and only their summary, description, location and
  times, for two weeks back and six months ahead. The copy is readable by
  every member device like any other household data, so don't select a
  calendar the whole family should not see.
- Hubbub's own calendar entities are never mirrored back into Hubbub.
- Calendars from an .ics address (Google's "secret address in iCal format",
  a school's feed): the address is a bearer secret, so it is kept in Home
  Assistant's storage only. It is a server-only, private field: no client
  can read or write it, it is never synced or logged (fetch errors log only
  the error type), and the panel can only replace it. Only admins add
  addresses; Home Assistant fetches them (https, plain http only for a host at
  home: a private address, a name without a dot or under .local, .lan,
  .home.arpa; no user name or password in the address, at most 5 MB, 30
  seconds) every half hour, and their events go through the same parser
  limits (5000 events) and the same expansion limits as the household's own.
  An admin can point Home Assistant at any address its network reaches,
  which an admin can do anyway; the calendar's server cannot: redirects are
  followed at most five times, on the same host never from https to http,
  to another host only over https and only to public addresses (checked on
  the addresses the connection uses, so DNS rebinding does not get past).
  Events outside 1900 to 2200 are left out.
- Importing an .ics file: Home Assistant only reads it and answers with
  drafts; the client writes them as ordinary events, so the same permissions
  and checks apply as to every other change. Phones send at most 256 KB a
  request and five files at once, then one a minute; the panel up to 1 MB.
  Parsing runs in an executor with the same event limit as subscriptions.
- School and public holidays come from the OpenHolidays API. Home Assistant
  sends it the country or region code and the language, once a day per
  calendar; nothing about the household.
- Repeat rules are limited to the regular forms the app and Home Assistant's
  calendar create: daily to yearly, by weekday, day of the month, nth weekday
  or month; no hours, minutes, seconds, week numbers or days of the year, no
  combinations that may never occur (30 February, Friday the 13th), at most
  1000 repetitions. A day only some months or years have (the 29th to 31st,
  a fifth weekday, 29 February, a 53rd weekday) only with interval 1: every
  second year from an odd year has no 29 February. The one exception, the
  29th to 31st monthly, keeps meeting long months unless the interval is
  whole years. A yearly rule in given months without a day takes the start's
  day, so the start is checked with the rule. Expansion libraries walk a
  series from its start and only stop at a matching date (up to the year
  9999), so these limits are what keeps a hostile client from stalling Home
  Assistant or other phones. Every event, exception date and other date
  lies between 1900 and 2200; times near the years 1 and 9999 overflow when
  moved into a time zone, and stopped the calendar, the display data and the
  digest before 1.8.1. Each expansion also has a budget
  (10,000 dates over all events, 2000 per event in a window); daily and
  weekly series skip ahead to the window. Rules saved before these limits
  show only their first date. The server and the app check the same lists
  (`tests/fixtures/rrule_policy.json`).

## Dashboard cards

- Home Assistant loads Hubbub's card loader (about 1 kB, no dependencies) on
  every page for every user; the cards themselves load only where a Hubbub
  card is shown. Cards talk to Home Assistant with the viewing user's own
  session, exactly like the panel, so they show and allow what that user may
  see and do.
- The weather an admin picks is copied to every device of the household
  (condition, temperature, five-day forecast). Location is not part of it.

## Notifications

- Web Push (RFC 8030/8291/8292) is the only connection Hubbub opens to the
  internet by itself, and only while remote access is on. Push services see
  timing and size; payloads are encrypted for the phone and contain no more
  than the notification shows.
- Subscriptions come from authenticated phones but are still untrusted input:
  only HTTPS endpoints of Google (`fcm.googleapis.com`), Apple
  (`*.push.apple.com`), Mozilla (`*.push.services.mozilla.com`) and Microsoft
  (`*.notify.windows.com`) are accepted, without credentials or other ports, so
  a phone cannot point Home Assistant at the home network. Redirects are not
  followed.
- The VAPID private key lives in the gateway store (`.storage`). Someone with
  a backup could send notifications to the phones whose subscriptions are in
  the same backup (with any text), but could not read or change planner data
  through them.
- The panel shows which push service a phone uses and whether delivery works;
  endpoints and keys are not shown.
- The only button in a notification is *Done* on an open chore. It is a
  normal signed operation of the phone's member and passes the same rules as
  in the app; the service worker sends it only for a chore its own copy of
  the data shows as open for that member on that date, never for what the
  push message alone names. On a child's device it completes as the child,
  so a chore that needs approval waits for a parent. Requests are approved
  in the app, behind the phone's lock; a notification has nothing like the
  wall tablet's PIN.
- A child's device gets only the child's own things: reminders of events the
  child takes part in, the child's open chores, and a parent's answer to the
  child's own reward requests. Never requests to approve, never the morning
  summary of the family's day, never another member's events or chores.
  Who gets a message is worked out when it is sent, from the members' kinds
  at that moment.

## The Hof

- The Hof is a module: off until an admin switches it on in the panel
  (`hubbub/modules/update`, an admin command over Home Assistant's
  WebSocket). The gateway has no such command, so no phone can switch a
  module. While it is off, the server refuses every write to its
  collections (`module_off`), whoever asks, and tells no app that it exists.
- Its data is planner data like the rest: every member's device gets it,
  a child's included. There is nothing in it an adult would keep from a
  child (crops, windows, harvests, notes).
- The plan (seasons, crops, steps, plots, beds, plantings, groups of
  animals) is written by adults only; the server
  decides who is one with every request, as for chores. Everyone may tick a
  step off, note a harvest, write a note and move a group of animals, and
  take back what they noted or moved themselves; an adult may take back
  anyone's. Who noted something is set by
  the server, never by the client. A Home Assistant login that is linked to
  no member has made nothing of its own: it can note and move, and what
  nobody made (an admin without a member, Home Assistant itself) is an
  adult's to take back, not everybody's. The wall tablet and the ESP32 displays
  cannot write any of it.
- A chore can name the group of animals it is for. That changes nothing
  about the chore: who may set it up, tick it off and earn its points is
  decided by the rules for tasks, also when it is ticked off in the Hof.
- A Hof file is read and checked by the app that imports it and arrives at
  the server as ordinary operations, each validated like any other: there
  is no upload, no parser for it in Home Assistant and no new gateway
  endpoint. What it can make Home Assistant store is bounded as every
  collection is (10,000 records, field lengths, 500 operations a request).
- For the gateway the change is one line of behavior: the capabilities it
  reports come from the household (features and the modules that are on)
  instead of a constant.

## Points, approvals and the wall tablet

- Points are written only by the server, as a consequence of an approved
  completion or reward, or by an admin. Clients cannot write the ledger, the
  completion status on creation, or the points a completion is worth.
- Chores with points or approval are set up by adults. Anyone else (a child
  with their own Home Assistant login, an HA user who is no member) may add
  and change only their own tasks without points, and cannot change or
  delete anyone else's, so nobody can give themselves points.
- "Adult" means: an HA admin, an HA user or a paired phone linked to an adult
  member, or the wall tablet while an adult with a PIN is selected. Only
  adults approve.
- The wall tablet acts as the member who was selected (`Role.DISPLAY`), not as
  the HA user logged in there. Selecting returns a random session token that
  is bound to that HA user and expires after two minutes without activity.
  `Role.DISPLAY` may check off and ask for rewards but not plan: events,
  tasks and meals are refused (rewards are for admins anyway). Only an adult
  who has a PIN (and so typed it to be selected) acts as themselves
  (`Role.MEMBER`), like on their own phone or the ESP32 display after the
  PIN, and may add and change events, tasks and meals there. An adult
  without a PIN stays `Role.DISPLAY`, since anyone at the wall could tap
  them. `test_chores.py` checks both.
  An HA login linked to a child is not a wall tablet: there the child can
  select only themselves, or a member whose PIN they enter. Logins linked to
  no member (the tablet's own) can select anyone, so link every family
  member's own login to their member.
- Lights and heating on the wall (`hubbub/home/subscribe`, `hubbub/home/act`)
  go through the same pick as the phones (`home.py`: only picked entities,
  only switching and setting a temperature) and run as the tablet's HA user,
  with that user's permissions: an entity the user may not read is left out,
  one it may not control is refused (`unauthorized`; a read-only user cannot
  switch anything). Any HA user can already call any service, so these
  commands, open to all users rather than admins only, grant nothing new;
  they only spare the tablet the entity list. Each action fires
  `hubbub_home_action` with the user and runs in a context with that user,
  so the logbook shows who it was. Ticking off shopping and notes on the
  wall are written as the tablet's HA user, as before; neither needs a PIN.
  New shopping items go through `hubbub/wall/add_item` with the member whose
  face was tapped, also without a PIN: the name on the item says who claims
  to have added it, it grants nothing. The item is built as at the display
  (existing list, nothing twice, a bought item comes back). An HA login
  linked to a child may name only that child, as for `hubbub/wall/unlock`.
- Member PINs are 4–8 digits, stored as PBKDF2-SHA256 hashes and never sent
  to clients (`has_pin` is). Five wrong PINs lock the member for a minute,
  doubling with every further failure up to an hour. An attempt counts before
  it is checked, so guesses sent all at once are limited the same way. The
  lock is per member: someone with Home Assistant access can keep a parent's
  PIN locked by guessing wrong on purpose (the parent can still approve on
  their phone or in the panel). A 4-digit PIN keeps a
  child from approving their own rewards; it does not protect against an
  attacker with Home Assistant access. Each lock fires `hubbub_pin_locked`
  (member, name, seconds), so an automation can tell a parent that someone
  is guessing. The counters live in memory and a correct PIN resets them,
  so after each unlock by the parent about ten more guesses fit into the
  first hour.
- Children may have a phone or tablet of their own. An admin pairs it for
  the child in the panel, as for an adult; nobody else can open a pairing
  window, so a child cannot pair a device for anyone. The device acts as the
  child, exactly like the child's own Home Assistant login (`Role.MEMBER`
  with the child's member, never an admin): it ticks off the child's chores
  (one that needs approval waits for a parent), asks for rewards, adds to
  the shopping list, sees and adds to the family calendar, and plans the
  child's own tasks without points. It never approves, never sets up chores
  with points and never acts for a sibling. Like every member's device it
  gets the whole household's planner data, which the child also sees on the
  wall tablet or with their own login. `test_child_devices.py` sends the
  same requests from a child's login and from a child's device and checks
  that both get the same answers.
- Whether a device counts as an adult is never stored on the device or in
  the gateway: the rules look up the member's kind with every request. A
  member changed from adult to child keeps their devices, and from the next
  request on they have a child's rights; changed back, an adult's. Only
  admins (and automations) change members, so a device cannot make its member
  an adult. Deleting a member revokes their devices.
- A child's device cannot make calendar feed addresses: an address opens the
  family's calendar to whoever gets it, and a child might pass it on. An
  adult makes one for the child in the panel; the child's device can list
  and end its own.
- The phone app hides on a child's device what the server would refuse
  anyway (approving, points and approval on chores, ticking off a sibling's
  chore). That is for convenience only; the server decides.

## Home Assistant actions and entities

- Actions (`hubbub.*`) and the to-do lists act as the Home Assistant user who
  called them, with the same rights as in the panel: an admin as an admin,
  anyone else as the member they are linked to. A child's chore ticked off
  in Home Assistant's to-do panel waits for a parent, as it does on the wall.
- Assist and voice satellites call a to-do list without saying who spoke.
  A member's task list then acts as that member, so a chore ticked off by
  voice waits for a parent even if a parent said it; approve it in the app.
  The same goes for an automation that ticks off through the to-do list
  (`todo.update_item`); `hubbub.complete_task` from an automation approves
  directly.
- A child checks off each occurrence of a repeating chore once: the one that
  is due, or the coming one a little early, but not the ones after it; a
  rotating chore only on their turn. A rejected completion makes the
  occurrence due again.
- Automations and scripts that no user started act as Home Assistant itself
  and may do anything an admin may. A script a user starts from a dashboard
  acts as that user. Home Assistant drops the user when an automation runs,
  so this covers whoever can *trigger* one: an automation that calls
  `hubbub.complete_task` when a button is pressed approves for anyone who can
  press the button, a child included. Build such automations with that in
  mind.
- `hubbub.adjust_points` is for admins (and automations) only.
  `hubbub.notify` and `hubbub.send_digest` are for admins, users linked to
  an adult member, and automations: they put any text on parents' phones.
  `hubbub.notify` reaches a child's device only when the child is named in
  `members`; the morning summary never goes to a child's device.
- Calendar changes from Home Assistant's calendar panel carry no user; they
  act as Home Assistant itself. Events have no adult-only parts, so this
  grants nothing a member could not do anyway. Moving an item in a shopping
  list in the to-do panel is the same: it only changes the order.

## ESP32 displays

- Displays are ESPHome devices. They read `sensor.hubbub_today` and
  `sensor.hubbub_home` like any ESPHome device reads a state, and report taps
  as `esphome.hubbub` events. They need no permission to perform Home
  Assistant actions.
- Hubbub accepts these events only from enabled devices that belong to the
  ESPHome integration, i.e. devices an admin added with their API key. The
  device ID comes from Home Assistant's ESPHome integration. A device with
  modified firmware can claim to be another display; that gains it nothing,
  because all displays have the same rights.
- A display acts as `Role.SCREEN`: it may check off a task for a member the
  task is open for, tick off shopping items, put new items or a meal's
  ingredients on a shopping list, pin a note, and ask for a reward for a
  member. It never counts as an adult, so a child's chore that needs approval
  stays pending, a wish waits for an adult, and it cannot change members or
  rewards. At most 30 taps a minute per device are applied.
- Pinning a note is open to whoever stands at the display, like adding to a
  shopping list: a text of at most 120 characters in one of the app's colors,
  without an author. Changing a note's text or color and deleting a note are
  open too, as on the paper pinboard in a hallway; the worst is a lost
  note.
- Adding a task, an event or a meal needs an adult's PIN, typed at the display. The
  PIN must not travel: integrations can listen to the event bus, and the
  recorder writes events to its database. So the sensor carries, per adult
  with a PIN, the salt and rounds of the stored PBKDF2 hash (not the hash)
  and a random number that changes with every try. The display derives the
  stored hash from the typed PIN and sends an HMAC over that number, the
  adult's ID and a tag it chose. Hubbub checks it with the stored hash, counts
  it with the wall tablet's `PinGuard` (counted before the check), and opens
  a session under that tag for two minutes after its last use.
- Each task, event, meal or decision after that carries `auth`: the tag, a counter that must
  rise, and an HMAC with the same key over the tag, the counter, the action
  and every field with its length. Home Assistant lets an ESPHome device put
  any device ID into its events, so the device ID proves nothing; the
  signature does. A request that was sent before, that was changed, or that
  does not come with the key is refused; a bad signature also ends the
  session, as does `lock` (anyone who sees a tag can make that display ask
  for the PIN again, nothing more). A new PIN ends every session.
- What an adult can add this way is narrow: a title of at most 60
  characters, members of the household, a day from yesterday to 60 days
  ahead, and for an event an hour, for a meal which meal of the day and who
  cooks; no points, approval, repeat, ingredients or links. It is applied as
  that adult. The other signed requests grant or decline a wish that is
  waiting, and change or delete a task, an event or a meal, again as that
  adult with the rules of the app. Only tasks and events that do not repeat
  can be changed there, Hubbub's own events only, and only in the fields a
  display can add (title, members, day, time; for a meal title, day, which
  meal and cook, while its ingredients, notes and link stay); deleting a task
  also deletes its completions, as in the app.
- The limit, stated plainly: anyone who can read the event bus or the
  recorder's database sees an `unlock` and could try all PINs against it
  offline, as they could against the stored hash in `.storage`. A four-digit
  PIN does not withstand that. What protects it is that only Home Assistant
  admins and integrations get that far; the PIN keeps out the children at
  the display, not an admin.
- Adding to a shopping list is open to whoever stands at the display, without
  a PIN: that is the point (a child adds bananas). What it can do is narrow:
  a name of at most 60 characters on an existing list, nothing with that name
  twice, no quantity, note or category. Renaming and deleting an item is open
  the same way (a child who misspelled "Banane" fixes it). Since 1.8 the
  display asks "Who are you?" first and sends that member with the item,
  which becomes its `added_by` if that member exists (otherwise the item has
  no name). Hubbub cannot know who tapped: anyone can tap any face, so the
  name is a claim, not proof.
  Displays without that send none, and the item has no author. A bought item
  put back names whoever put it back, also from the app. The worst a
  display can do is fill a list with up to 30 unwanted items a minute, which
  anyone can tick off again, or delete up to 30 items a minute, which the app
  cannot bring back.
- A meal's ingredients go on a list the same way, without a PIN: the
  ingredients of a meal in the plan, on an existing list, nothing that is
  already on it twice. The display names the meal and the list, not the items.
- Asking for a reward is open too, like checking off a chore for someone: a
  display names an active reward and a member, and Hubbub creates the wish
  as the app would for that member, only if their points not yet put aside
  cover it. The points are put aside until an adult decides; nothing is
  paid out without one. A prank wish ties up a child's points until an adult
  declines it, and the adults' phones hear of each one.
- `sensor.hubbub_today` holds today's overview (events, meals with the
  number of their ingredients, pinboard notes, members with points, open
  tasks, shopping lists, the active rewards and the wishes waiting for an
  answer) and, for the display's Week tab, the titles and times of the
  events, the meals and the birthdays of the six days after it. Like every entity it is visible to all Home
  Assistant users and devices; it is kept out of the recorder's history.

- Lights and heating at a display are the ones an admin picked in the panel,
  the same list as for the phones and the wall. The display asks Hubbub
  (`home_switch`, `home_temperature`); Hubbub switches only a picked row (a
  group of thermostats all at once, within the limits every one of them
  takes), counts it with the display's other taps (30 a minute, 60 for all
  displays together, since a device can name any display's ID), and reports
  it as `hubbub_home_action` with the display's device ID. Turning a light on
  or off does not touch the household, so it wakes no display's overview.
  The display no longer needs Home Assistant's "Allow the device to perform
  Home Assistant actions", which would let it call any action on any entity;
  displays set up before 1.8 can switch it off.
- The tabs have no PIN, like the wall and the phones: anyone at a display may
  switch what is picked. And any device of the ESPHome integration can send
  these events, not only a display: a compromised ESPHome device on the same
  Home Assistant could switch the picked lights and thermostats, as it could
  already shop and pin notes. It cannot reach anything that is not picked.
  Pick only what anyone in the family may switch.

## ESP32 display firmware

Each release builds one firmware per supported board (now the Waveshare
ESP32-S3-Touch-LCD-7) from the release's signed tag, with nothing of a
household in it, and installs updates only from there.

- **From tag to release.** `release.yml` runs only for a tag that GitHub
  verifies as signed and that is on `main`. It checks that the firmware's
  version (the package's `hubbub_version`) is the tag's, builds
  `esphome/firmware/<board>.yaml` from that checkout with a pinned ESPHome
  (no `github://` packages, no build cache), and attaches `<board>.factory.bin`,
  `<board>.ota.bin` and `<board>.manifest.json` to the release. Their SHA-256
  are in the release's `SHA256SUMS`, which the build-provenance attestation
  covers: `gh attestation verify <file> -R florianschuele/hubbub` ties each
  file to the workflow run and the tag. A failed firmware build fails the
  release.
- **From release to display.** The display's update entity reads
  `releases/latest/download/<board>.manifest.json` from GitHub every six
  hours. Home Assistant shows an update when the manifest's version differs
  from the display's; installing it is an admin's tap in Home Assistant. The
  display downloads the `ota.path` the manifest names (the tag's own
  download, not "latest") and flashes it only if its MD5 matches the
  manifest's. Both downloads go over HTTPS with the certificate checked
  against ESP-IDF's bundle of root certificates (github.com and
  release-assets.githubusercontent.com, following GitHub's redirects).
  ESP-IDF's rollback starts the previous firmware again if the new one does
  not come up.
- **What this rests on.** The MD5 only guards against a broken download; the
  trust is TLS to GitHub and whoever can publish a release there. Someone who
  can publish releases in this repository (or break into GitHub) can ship a
  firmware the displays would install once an admin presses **Install**. The
  firmware is not signed and the displays have no secure boot: someone with
  the display in their hands, at the USB port, can flash anything, and read
  the Wi-Fi password and the API key from its flash. ESP-IDF can verify
  signed updates; that would need a signing key kept outside GitHub and is
  not done.
- **Nothing over the network.** The firmware has no ESPHome OTA and no web
  server on the home network (the setup page runs only on the hotspot, and
  takes a network, not a firmware): nobody on the network can push a
  firmware to it, and the ESPHome Device Builder cannot either. Development
  flashes over USB.
- **Wi-Fi.** Without a network it can reach, the display opens an open
  hotspot, "Hubbub Display", with a page to enter one (and Improv over USB).
  Whoever is in range while it is open can give it another network; with
  that they get nothing from it (the API needs the key, updates come from
  GitHub over TLS) but can cut it off. The hotspot and Improv close 15
  minutes after it is switched on if it is not set up by then (ESPHome's
  `provisioning:` window), and open again only after it is unplugged. A
  display that has its key but did not reach its network in that time (a
  router still starting) restarts and tries again, as ESPHome would without
  the window; one without a key stays closed.
- **The encryption key, trust on first use.** The firmware has no API key.
  While it has none, anyone on the network can connect to it and give it a
  key (ESPHome encrypts that exchange against eavesdroppers, but it
  authenticates nobody). Home Assistant does this when the display is added:
  it makes a random key, sends it, and keeps it; from then on only that Home
  Assistant can talk to it. Someone on the network faster than Home
  Assistant would own the display (and could send taps as it, which gains
  nothing over any other display) until it is flashed again; Home Assistant
  would then ask for a key. The window is the same 15 minutes after power-on
  as for Wi-Fi. Removing the display from Home Assistant while it is
  reachable clears its key; otherwise flashing with erasing does.

## Calendar feeds

A phone's own calendar app (iOS Calendar, ICSx⁵ on Android) cannot sign
requests, so `GET /api/hubbub/v1/feed/<secret>.ics` is the gateway's one
endpoint that a bearer secret opens:

- The secret is 256 bits from `secrets.token_urlsafe`. Home Assistant keeps
  only its SHA-256 and compares in constant time; the address is shown once,
  when it is made (by an admin in the panel, or by an adult's phone for its
  own member), and can be ended there at any time, effective at once.
  Deleting a member ends their feeds; switching remote access off stops all
  of them.
- A feed is read-only and holds only the household's own events (for one
  member: theirs and the family's, or everyone's, as chosen) and the
  members' birthdays: no mirrored calendars, no tasks, points or devices.
  Anyone who learns the address can read that until it is ended, which is
  why the panel and the app say so when they show it.
- Unknown addresses get the uniform 404 and count as failed attempts of the
  address they come from; the audit log records `feed_unknown` without the
  path, so the log never holds a secret or a guess at one. A valid feed is
  read at most 30 times an hour (then `429`), and every request passes the
  per-address and global limits first. Query strings are refused.
- Phones make and end feeds only with signed requests, only for their own
  member, five changes an hour; at most five feeds per member. A child's
  device only lists and ends its own.
- The secret ends up in the calendar app's settings and, if the app syncs its
  subscriptions, in that app's cloud (iCloud for iOS subscriptions). That is
  the trade-off for a calendar app reading it on its own; households that
  mind it do not make feeds.

## The phone

- The app served by Home Assistant itself (`/hubbub-app/`) carries its
  content security policy in the page, since Home Assistant sets no such
  headers for it; the central app gets it as a header as well.
- The private key is created non-extractable and stored in IndexedDB; scripts
  can sign with it but cannot export it.
- The pairing secret travels in the URL fragment, which browsers do not send to
  servers, and is removed from the address bar after pairing.
- A phone that is revoked (or whose gateway is switched off) stops syncing and
  retries only every 15 minutes; its data stays until the user disconnects it.

## The central app

See [central-app.md](central-app.md).

## Known residual risks

- A vulnerability in a gateway handler is a vulnerability in Home Assistant.
  Defense: tiny surface, isolation, tests, review before 1.0.
- The uniform 404 keeps generic scanners from finding Hubbub and tells nobody
  which devices exist, whether a signature was nearly right, or whether a
  pairing window is open. Someone probing for Hubbub specifically can still
  tell that something answers: a CORS preflight from the central app origin
  is answered while remote access is on, Home Assistant's own request filter
  answers 400 to some suspicious query strings before Hubbub sees them, and
  Home Assistant's 404 may look different from the proxy's.
- Answers from the gateway are protected by TLS only; requests are signed,
  answers are not. Whoever ends TLS for the public address (a tunnel or
  proxy provider) can read the planner data and change what a phone shows;
  they cannot forge a phone's requests or pair a device of their own. With
  Tailscale Funnel TLS ends on the household's own machine.
- The central app's origin must belong to the app alone: whatever else the
  host serves on it (in 1.8.0, other sites under `/~user/` on shared hosting)
  could run scripts as the app, without its headers. It is now on Cloudflare
  Pages, and `hosting/check-deploy.sh` checks after each release that other
  paths answer 404 with the app's headers.
- Users of the central app trust its maintainers and hosting. A
  compromised central app could act as every phone that uses it: read and
  change the planner as that phone's member, and approve, and switch the
  lights and thermostats picked for the phones. It could not reach Home
  Assistant beyond the gateway. Households that do not want this switch
  the central app off and use `/hubbub-app/` (Devices tab).
- A pairing link can name any gateway. Someone who sends a family member a
  link to their own Home Assistant could pair that phone there; it would show
  the other household, not give access to the family's own. The app names
  the host before pairing.
- Behind a proxy that does not pass on client addresses, all phones share
  one address, and a flood from one attacker uses up their common rate
  limit ([remote-access.md](remote-access.md) shows how to set it up).
- Every paired device may switch the lights and set the thermostats an admin
  picked for the phones, a child's too, and from anywhere, like the wall
  display does at home without a PIN. A lost phone can do so until it is
  revoked. Pick only what anyone in the family may switch; heating that
  must not be turned up stays off the list.
- Phone clocks more than 5 minutes off cannot sync (requests are refused like
  any other invalid request).
