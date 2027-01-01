# Sync protocol

Every client keeps a full replica of the household and an outbox of pending
*operations*. A sync round trip pushes the outbox and pulls everything that
changed since the client's cursor. The HA panel speaks this over the
WebSocket (`hubbub/sync`); phones speak it over the gateway
(`POST /api/hubbub/v1/sync`).

## Operations

```json
{"id": "<ULID>", "type": "put", "collection": "shopping_items",
 "record_id": "<ULID>", "fields": {"name": "Milk", "list_id": "<ULID>"}}
{"id": "<ULID>", "type": "delete", "collection": "shopping_items", "record_id": "<ULID>"}
```

- Clients generate record and operation IDs (ULIDs) offline.
- `put` creates the record or changes only the listed fields.
- Each result is `applied`, `duplicate` (seen this operation ID before),
  `ignored` (the record was deleted) or `rejected` with an error code.

## Rules

- The server applies operations in arrival order and gives every changed
  record the next sequence number (`seq`).
- Last writer wins per field; deletions win over edits; operation IDs make
  retries idempotent.
- Deleting a shopping list deletes its items.
- Unknown fields, wrong types, references to missing records and writes the
  principal may not make are rejected, never silently dropped.
- Tombstones and remembered operation IDs are kept for 90 days. A client whose
  cursor is older gets `"full": true` and replaces its replica.

## Collections

`members`, `shopping_lists`, `shopping_items`, `tasks`, `completions`,
`points`, `rewards`, `redemptions`, `events`, `external_calendars`,
`external_events`, `weather`, `meals`, `notes`, and for the Hof module
`hof_seasons`, `hof_crops`, `hof_jobs`, `hof_log`, `hof_plots`, `hof_areas`,
`hof_plantings`, `hof_groups`, `hof_moves`. Field definitions live in
`custom_components/hubbub/domain/schema.py`.

A collection can belong to a *module* that a household switches on (an admin,
with `hubbub/modules/update` over the WebSocket; there is no way to do it
through the gateway). While its module is off, every operation on it is
rejected with `module_off`; its records stay where they are.

Some collections have rules beyond field validation
(`custom_components/hubbub/domain/rules.py`). Clients *ask*, the server
*decides*:

- A client checks off a task by creating a `completions` record with
  `task_id`, `member_id` and, for repeating tasks, the `due` date it saw. The
  server sets `status` (`approved`, or `pending` if the task needs a parent's
  approval and the actor is not an adult), snapshots `points`, writes a
  `points` entry, and moves the task on (next date and next person, or
  `done`). A completion for an occurrence that was already completed is
  rejected with `already_done`.
- Adults decide by writing `status` on a completion or redemption. Allowed
  changes: pending → approved/rejected, approved → rejected (points are
  reversed), requested → approved/rejected/cancelled.
- `points` cannot be written by any client; it changes only as a consequence
  of the above, or through the admin command `hubbub/points/adjust`.
- Completions and redemptions are never deleted (history).
- `events` store *wall time*, not instants: `start`/`end` are
  `YYYY-MM-DDTHH:MM:SS` plus an IANA `tz`, or `YYYY-MM-DD` for all-day events
  (end exclusive, no `tz`). A repeating event has an RFC 5545 `rrule`
  (`FREQ` daily to yearly; a UTC `UNTIL` is read in the event's zone) and is
  expanded in wall time, so "every Monday 08:00" stays at 08:00 across daylight
  saving time. Skipped occurrences are listed in `exdates` (their original
  wall-time start). A changed occurrence is its own event with
  `recurrence_of` (the series) and `recurrence_id` (the original start); it
  has no rule and its series must be a live series. Deleting a series deletes
  its changed occurrences. Clients and the server expand with the same rules
  (python-dateutil and rrule.js, checked against
  `tests/fixtures/rrule_vectors.json`).
- `external_calendars` (admins only) are other calendars shown read-only.
  `source` says where they come from: a Home Assistant calendar entity
  (`entity`, also when `source` is missing; needs `entity_id`), school or
  public holidays (`school_holidays`, `public_holidays`; need `region`, a
  country or subdivision code such as `DE` or `DE-BW`), or a subscribed .ics
  address (`ics`; the address is private: only the server sees it, and
  admins set it with `hubbub/calendars/subscribe`). The server copies their
  events into
  `external_events`, which no client can write, and sets `error` when a
  source cannot be read (the previous copy stays). Record IDs are derived from
  the source event, so an unchanged copy produces no changes; removing a
  calendar deletes its copy. Which calendars a device shows is the device's
  own choice and not synced.
- `weather` holds at most one record, written only by the server: the
  current conditions and a five-day forecast of the `weather` entity an admin
  picked (`hubbub/weather/select`). It changes only when the values change.

Clients may predict these effects for an offline user (the app moves a
repeating task to its next date right away); the next sync replaces the
prediction with the server's records.

## Request and response

```json
// request
{"cursor": 41, "ops": [ ... at most 500 ... ]}
// response
{"results": [{"id": "...", "status": "applied"}],
 "changes": [{"collection": "shopping_items", "record": {"id": "...", "seq": 42, ...}}],
 "full": false, "cursor": 42, "capabilities": ["completions", "events", "meals", ...]}
```

`capabilities` names the features the server offers: `members`, `shopping`,
`tasks`, `points`, `calendar`, `meals` (from 1.0), `pinboard` (from 1.0),
`ics_import` and `calendar_feeds` (from 1.1), and `push` through the gateway.

## Importing an .ics file

The server reads the file; the client writes the events. `POST
/api/hubbub/v1/calendar/read` (signed, `{"text": "<the file>"}`, at most the
gateway's 256 KB a request, five files at once and then one a minute per
phone) or the WebSocket command `hubbub/calendar/read_ics` (up to 1 MB)
answers `{"events": [<draft>, ...], "skipped": n}` and writes nothing. Each
draft has the fields of an `events` record that pass its checks (texts
shortened, a repeat rule outside the grammar dropped with `rule_dropped`), an
`id` derived from the event's UID and `known`: `live` (the household has it:
writing it updates it), `deleted` (writing that ID would be ignored, so take a
new one) or `null`. Changed occurrences come after their series and point at
its draft `id`. Errors: `not_a_calendar`, `too_large`, and over the gateway
`too_many_requests` (429). Clients split big imports so that a sync request
stays under 256 KB.

## Versions

Phones get the app from the central origin, which serves every household,
whatever version of Hubbub runs at home. App and server are therefore
updated independently, and the protocol is forward-compatible both ways:

- The server ignores request fields it does not know.
- The app ignores changes for collections it does not know, and offers only
  what the server's `capabilities` include (the meal plan needs `meals`, the
  pinboard `pinboard`). The app remembers them for starts without a network.
- An operation on a collection the server does not know is rejected
  (`unknown_collection`) and reported like any other rejection.
- A module that is on is among the `capabilities` too (`hof`). Unlike a
  feature, an app assumes a module is off until the server says otherwise.
  Switching one gives the household a new sequence number although no record
  changed, so every client asks again and learns of it.
- New fields in records are added, never renamed; a record from an older
  version simply lacks them (see `domain/migrations.py` for stored data).

A request may say `"pull": false`: the operations are applied and the
response holds only `results`, no changes and no cursor. Phones use this for
the buttons in notifications, where the service worker has no replica.

## Screens that stay open

A wall tablet or a dashboard may stay open for weeks. Clients therefore
sync on every nudge, after the transport reconnects, when the page becomes
visible again, and every five minutes as a safety net. The HA WebSocket
subscription (`hubbub/subscribe`) survives reloads of the integration and
starts with the current cursor, so a client that missed something catches up
right away.

## Live updates

`hubbub/subscribe` (WebSocket) and `GET /api/hubbub/v1/stream` (newline-
delimited JSON over a streamed response) send `{"cursor": n}` whenever
something changed; the client then runs a round trip. The stream ends after
five minutes and the client reconnects with a fresh signature. The stream
also sends `{"home": true}` when a light or thermostat picked for the phones
changed, or the pick did (see below); clients that do not show them ignore it.

## Lights and heating

What an admin picked in the panel (Devices → *Lights and heating in the
app*; `hubbub/home/get` and `hubbub/home/select` over the WebSocket, admins
only). `GET /api/hubbub/v1/home` (signed) answers
`{"things": [...]}`, sorted by area and name. Each thing has `id` (the entity
ID), `name`, `area` (or `null`), `kind` (`light`, `switch` or `climate`) and
`reachable`; lights and switches add `on`; thermostats add `mode`,
`action` (`"heating"`, `"idle"`, ... or `null`), `current`, `target` (`null`:
it only measures), `min`, `max`, `step` and `unit`.

`POST` to the same path with `{"entity_id": ..., "on": true | false}` or
`{"entity_id": ..., "temperature": 21.5}` switches or sets one of them and
answers with the things as above. Errors (`400`): `unknown_entity` (not
picked), `unsupported_action` (switching a thermostat, setting one that only
measures), `out_of_range`, `failed` (Home Assistant could not do it within
10 seconds), `invalid_request`; `429 too_many_requests` after 30 actions a
minute. Every device may, a child's too. Each action fires
`hubbub_home_action` with `member_id`, `device_id`, `entity_id` and `on` or
`temperature`. Servers that offer this list `home` in `capabilities`.

Home Assistant users (the wall tablet) get the same over the WebSocket, as
any user, not only admins. `hubbub/home/subscribe` answers and then sends
`{"things": [...]}` (as above) at once and whenever a picked thing or the pick
changes; things the user may not read are left out. `hubbub/home/act` with
`entity_id` and either `on` or `temperature` answers `{"things": [...]}`.
Errors have the code `invalid` and one of the reasons above as the message
(`unknown_entity`, `unsupported_action`, `out_of_range`, `failed`, or
`invalid_request` without exactly one of `on` and `temperature`), or the code
`unauthorized` if the user may not control the entity. It fires `hubbub_home_action` with `user_id`, `entity_id`
and `on` or `temperature`, in a context with that user.

## Calendar feeds

`GET /api/hubbub/v1/feeds` (signed) lists the phone's member's feeds
(`{"feeds": [{"id", "member_id", "scope", "created_at", "device_id", "name",
"last_used"}]}`); `POST` with `{"scope": "mine" | "family", "name": ...}`
makes one and answers `{"feed": {...}, "url": "https://.../feed/<secret>.ics"}`
(the only time the address is shown); a child's device gets
`400 {"error": "adults_only"}` instead. `DELETE` with `{"id": ...}` ends one.
Admins use `hubbub/feeds/list`, `hubbub/feeds/create` (with `member_id`) and
`hubbub/feeds/revoke` over the WebSocket. Calendar apps read the address
itself without a signature (see [security-model.md](security-model.md)).

## Push subscriptions

`GET /api/hubbub/v1/push/subscribe` returns
`{"public_key": "<VAPID key, base64url>", "endpoint": "<current or null>", "topics": {...}}`.
`POST` to the same path with
`{"subscription": <PushSubscription.toJSON()> | null, "topics": {"reminders": true, "digest": true, "tasks": true, "approvals": true}}`
stores or removes the phone's subscription (both signed). Topics left out are
on. On a child's device, `approvals` stands for the answers to the child's own
reward requests (`{"k": "answer", ...}`), and `digest` is never sent. Only
endpoints of the known push services are accepted. Message formats
are in `custom_components/hubbub/domain/notifications.py`; see also
[notifications.md](notifications.md).

## Gateway authentication

See [security-model.md](security-model.md). Every gateway request is signed:

```
HUBBUB1\n<host>\n<METHOD>\n<path>\n<timestamp ms>\n<nonce>\n<sha256(body) hex>
```

with ECDSA P-256 / SHA-256, signature as raw `r||s` in base64url, in the
headers `X-Hubbub-Device`, `X-Hubbub-Timestamp`, `X-Hubbub-Nonce` and
`X-Hubbub-Signature`. `<host>` is the host of the public address configured
in Home Assistant.
