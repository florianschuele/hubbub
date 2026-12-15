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
| Invisibility | Anything not a valid signed request (or a pairing request during an open window) gets the same bare `404: Not Found` as an unknown path. Also while remote access is off. |
| Authentication | ECDSA P-256 signatures with non-extractable WebCrypto keys; signed over the configured public host, method, path, timestamp, nonce and body hash; ±5 min timestamp window; nonce cache against replay; unknown device IDs cost the same verification work |
| Pairing | `/pair` exists only while an admin has a window open (10 min, one device); 128-bit secret in the QR link fragment; 8-character code for manual entry with 5 attempts per window; four check digits derived from credential and public key, compared on phone and in HA before an admin confirms |
| Authorization | A device acts as exactly one adult member, with the `member` role: no member administration, no access to devices, settings or audit log |
| Isolation | The gateway package imports nothing from Home Assistant and never sees `hass`; it gets a narrow facade over the household. `tests/test_architecture.py` enforces this; `tests/integration/test_gateway.py` checks that device credentials open no HA API |
| Input | Body limit 256 KB, at most 500 operations, schema validation of every field, unknown fields rejected |
| Rate limits | Global, per address and per device; pairing 5/min per address; 20 failed authentications in 10 min lock the address out for 15 min. A *revoked* phone that still signs correctly does not count, so a forgotten phone cannot lock out a household behind one NAT address |
| CORS | Only the central app origin, if enabled; never a wildcard; no credentials. Hygiene, not authentication |
| Storage | Public keys only; a leaked backup cannot impersonate a device |
| Visibility | Audit log (pairing, confirmation, revocation, failed authentication, replay, lockout, on/off) in the Devices tab; `hubbub_device_paired` and `hubbub_auth_lockout` events |
| Hygiene | Devices unused for 180 days are revoked automatically; one-click revoke; deleting a member revokes their devices |
| Kill switch | `switch.hubbub_remote_access` |

## Calendars

- Phones never read Home Assistant calendars themselves. Only calendars an
  admin selects are copied, and only their summary, description, location and
  times, for two weeks back and six months ahead. The copy is readable by
  every member device like any other household data, so don't select a
  calendar the whole family should not see.
- Hubbub's own calendar entities are never mirrored back into Hubbub.
- Repeat rules are limited (frequency daily to yearly, at most 300
  characters, at most 2000 occurrences per event and window) so that a
  hostile client cannot make the server or other devices expand huge series.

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
  the same backup, but could not read or change planner data through them.
- The panel shows which push service a phone uses and whether delivery works;
  endpoints and keys are not shown.
- *Done* and *Approve* in a notification are normal signed operations of the
  phone's member and pass the same rules as in the app. The service worker
  only turns the two message kinds that offer a button into operations.

## Points, approvals and the wall tablet

- Points are written only by the server, as a consequence of an approved
  completion or reward, or by an admin. Clients cannot write the ledger, the
  completion status on creation, or the points a completion is worth.
- "Adult" means: an HA admin, a paired phone (phones belong to adult members),
  an HA user linked to an adult member, or the wall tablet while an adult with
  a PIN is selected. Only adults approve.
- The wall tablet acts as the member who was selected (`Role.DISPLAY`), not as
  the HA user logged in there. Selecting returns a random session token that
  is bound to that HA user and expires after two minutes without activity.
- Member PINs are 4–8 digits, stored as PBKDF2-SHA256 hashes and never sent
  to clients (`has_pin` is). Five wrong PINs lock the member for a minute,
  doubling with every further failure up to an hour. A 4-digit PIN keeps a
  child from approving their own rewards; it does not protect against an
  attacker with Home Assistant access.

## ESP32 displays

- Displays are ESPHome devices. They read `sensor.hubbub_today` like any
  ESPHome device reads a state, and report taps as `esphome.hubbub` events.
  They need no permission to perform Home Assistant actions.
- Hubbub accepts these events only from enabled devices that belong to the
  ESPHome integration, i.e. devices an admin added with their API key. The
  device ID comes from Home Assistant's ESPHome integration. A device with
  modified firmware can claim to be another display; that gains it nothing,
  because all displays have the same rights.
- A display acts as `Role.SCREEN`: it may check off a task for a member the
  task is open for, and tick off shopping items. It never counts as an adult
  (it has no PIN entry), so a child's chore that needs approval stays pending,
  and it cannot write tasks, events, members or rewards. At most 30 taps a
  minute per device are applied.
- `sensor.hubbub_today` holds today's overview (events, meals, pinboard
  notes, members with points, open tasks, shopping lists). Like every entity it is visible to all Home
  Assistant users and devices; it is kept out of the recorder's history.

## The phone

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
- A CORS preflight from the central app origin is answered while remote access
  is on, which tells a scanner that sends exactly that `Origin` that something
  answers. It reveals nothing else.
- Users of the central app trust its maintainers and hosting.
- Phone clocks more than 5 minutes off cannot sync (requests are refused like
  any other invalid request).
