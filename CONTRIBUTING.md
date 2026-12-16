# Contributing

Thanks for helping! A few ground rules:

- Code, docs, commits and issues are in English. The UI is English and German.
- Sign off your commits (`git commit -s`, Developer Certificate of Origin).
- Run the checks from the README before opening a pull request.
- The domain layer (`custom_components/hubbub/domain/`) must not import Home
  Assistant; `tests/test_architecture.py` enforces this.
- Changes to anything internet-facing (the gateway, from 0.2 on) need a review
  by a second maintainer.
- Only add dependencies with licenses compatible with Apache-2.0; no GPL.

## Releasing

1. Set the version in `custom_components/hubbub/manifest.json`,
   `pyproject.toml`, `frontend/package.json` (and `npm install` for the lock
   file) and `esphome/packages/hubbub-display.yaml`.
2. Move the CHANGELOG entries from *Unreleased* to the new version.
3. If the saved data format changed, raise `DATA_VERSION` and add a step in
   `domain/migrations.py`.
4. After tagging, add an upgrade fixture for the release
   (`tests/fixtures/upgrade/<version>.json`, see the docstring of
   `tests/integration/upgrade_fixture.py`), so every later version is tested
   against what this one saved.
5. Push a signed tag `v<version>`; the release workflow builds the frontend,
   checks the version against the tag and attaches `hubbub.zip` and
   `SHA256SUMS`. Then it waits for approval to upload the phone app to the
   central host ([docs/central-app.md](docs/central-app.md#deployment)).
