# Hubbub

**A family planner for Home Assistant.** Shared calendar, chores with points and
rewards, shopping lists and a meal plan. All data stays inside your own Home
Assistant. Phones get an installable web app that works offline and syncs from
anywhere, without being part of your home network and without access to Home
Assistant itself.

> **Status: early development (0.1).** Members, shopping lists and the Home
> Assistant panel work. Phones, tasks, points and the calendar are next.
> Don't rely on it for your family's data yet.

## What works today

- Set up a household in the Home Assistant UI
- **Hubbub panel** in the sidebar: shopping lists and household members, live
  across every open browser
- Each shopping list is a **`todo` entity** (`todo.hubbub_<list>`), so it works
  with Assist ("add milk to groceries"), the stock to-do card and automations
- Typing "2 kg Flour" or "Eggs 10" fills in quantity and unit
- Data is stored in Home Assistant's `.storage` and is part of every backup

## Installation

Hubbub is not in the HACS default list yet.

1. In HACS, open *Custom repositories* and add
   `https://github.com/florianschuele/hubbub` as an *Integration*.
2. Install **Hubbub** and restart Home Assistant.
3. *Settings → Devices & services → Add integration → Hubbub*.

Hubbub needs Home Assistant 2026.10 or newer.

## How it is built

- `custom_components/hubbub/domain/`: planner data and its rules, in plain
  Python without Home Assistant imports. Every change is an *operation*; the
  household applies operations in order, gives each changed record a sequence
  number and lets clients pull what changed since their cursor.
- `custom_components/hubbub/`: the Home Assistant glue: storage, config flow,
  WebSocket commands, entities and the panel.
- `frontend/`: Lit + TypeScript. A local replica with an outbox of pending
  operations, so the UI never waits for the network. The same code will power
  the phone app.

## Development

```bash
# Python 3.14 (as required by current Home Assistant)
uv venv --python 3.14
uv pip install -r requirements_test.txt
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/mypy

# Frontend
cd frontend
npm ci
npm test
npm run build   # writes custom_components/hubbub/frontend/hubbub-panel.js
```

To try it in a real instance, symlink `custom_components/hubbub` into the
`custom_components` folder of a development Home Assistant config and run
`npm run watch` in `frontend/`.

## License

Apache-2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE).
