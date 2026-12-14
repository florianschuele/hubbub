# Changelog

All notable changes are listed here. The project follows semantic versioning.

## [Unreleased]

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
