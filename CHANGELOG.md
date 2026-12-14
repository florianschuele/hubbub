# Changelog

All notable changes are listed here. The project follows semantic versioning.

## [Unreleased]

### Added

- Domain layer: households with members, shopping lists and items; operation-based
  sync with cursors, tombstones, idempotent retries and field-level last-writer-wins
- Storage in Home Assistant's `.storage`, one file per collection
- Config flow for one household and its first member
- WebSocket commands `hubbub/info`, `hubbub/sync`, `hubbub/subscribe`, `hubbub/users`
- `todo` entity per shopping list
- Sidebar panel with shopping lists and members (English and German), live sync
  between browsers
