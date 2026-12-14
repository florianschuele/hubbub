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
