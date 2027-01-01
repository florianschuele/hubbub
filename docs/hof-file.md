# The Hof file

A Hof file carries one season's plan into the [Hof](hof.md) and out of it
again: the plots and their areas, the crops with their windows, what grows
where, the jobs around the beds and the animal groups.

- [`hof-file.schema.json`](../frontend/src/data/hof-file.schema.json): the
  format as a JSON Schema. It is the file the app itself checks with.
- [`gartenplan-2027.hof.json`](../tests/fixtures/hof/gartenplan-2027.hof.json):
  a plan for a market garden of eight beds, as an example.

## Why a file

A plan usually exists already, as a document, a spreadsheet or a page of
notes. Typing it into a phone is an evening's work and the reason such
features stay empty. A file can be written by an assistant from what
exists, checked before anything is stored, imported again after a
correction, and handed to another household.

Hubbub does not convert anything itself. That would need a language model,
and with it a key and family data leaving Home Assistant. The conversion
happens outside, with whatever tool the household likes; Hubbub checks the
result and says what it would change before anything is taken over.

## The smallest file

```json
{
  "format": "hubbub-hof",
  "version": 1,
  "id": "gartenplan",
  "name": "Gartenplan 2027",
  "season": 2027,
  "crops": [
    {
      "key": "knoblauch",
      "name": "Knoblauch",
      "steps": [
        { "key": "stecken", "kind": "outdoors", "title": "Knoblauch stecken", "from": "02-16", "to": "03-15" },
        { "key": "ernte", "kind": "harvest", "from": "07-01", "to": "07-31" }
      ]
    }
  ]
}
```

It is JSON, in UTF-8. Every list is optional: a file may hold crops only,
or animals only.

## Top level

| Field | | |
|---|---|---|
| `format` | required | Always `"hubbub-hof"`. |
| `version` | required | `1`. |
| `id` | required | Names the plan (a key, see below). |
| `name` | required | Shown in the preview. |
| `season` | required | The year all windows belong to. |
| `language` | | Two letters, such as `"de"`. |
| `last_frost` | | A day. Steps marked `after_frost` wait for it. |
| `notes` | | `title` and `text`; they become notes in the diary. |
| `plots`, `crops`, `plantings`, `jobs`, `animals` | | See below. |

## Days and windows

A day is `MM-DD` within the season: `"05-15"`. A window is `from` and `to`,
both included. A window whose `to` lies before its `from` runs into the
next year: leeks harvested `"09-01"` to `"03-31"`.

The app shows half months, but the file keeps days, so "from about the
20th of May" stays what it was.

## Plots and areas

A household can have several plots. Each area belongs to one plot.

```json
"plots": [
  {
    "key": "obstwiese",
    "name": "Obstwiese",
    "areas": [
      { "key": "wiese", "name": "Wiese", "kind": "run" },
      { "key": "block-b", "name": "Block B", "kind": "block", "animals_from": "06-25" },
      { "key": "beet-6", "name": "Beet 6", "kind": "bed", "parent": "block-b",
        "label": "Kartoffeln", "length_m": 5, "width_m": 0.75 }
    ]
  },
  {
    "key": "hangweide",
    "name": "Hangweide",
    "areas": [
      { "key": "koppel-1", "name": "Koppel 1", "kind": "run" },
      { "key": "koppel-2", "name": "Koppel 2", "kind": "run" }
    ]
  }
]
```

| `kind` | |
|---|---|
| `bed` | Takes plantings. `length_m` lets them be placed by the metre. |
| `block` | A group of beds, such as what one fence encloses. |
| `run` | Where animals are kept: a run, a paddock, a pasture. |
| `stall` | Their house. |
| `feature` | A landmark on the site plan: a tree, a shed. |
| `other` | Anything else worth naming. |

`parent` puts an area inside a block on the same plot; a block itself lies
in nothing. `label` is what
the area is for this season (a bed's theme). `animals_from` closes an area
to animals until that day: the ducks stay out of the beds while the plants
are small.

### The site plan

A plot can carry its site plan, drawn from numbers. Everything is in
metres, `x` to the east and `y` to the south of an origin you choose (the
north-west corner of the plot is a good one), so north is at the top.

```json
{
  "key": "obstwiese",
  "name": "Obstwiese",
  "outline": [[0, 0], [16, 0], [16, 24], [0, 24]],
  "areas": [
    { "key": "beet-1", "name": "Beet 1", "kind": "bed", "length_m": 5, "width_m": 0.75,
      "shape": { "x": 1.5, "y": 1.5, "w": 0.75, "h": 5 } },
    { "key": "block-a", "name": "Block A", "kind": "block",
      "shape": { "points": [[1, 1], [8, 1], [8, 7], [1, 7]] } },
    { "key": "apfelbaum", "name": "Apfelbaum", "kind": "feature",
      "shape": { "cx": 12, "cy": 3.5, "radius": 1.8 } }
  ]
}
```

`outline` is the plot's boundary, corner by corner. An area's `shape` is
one of three: a rectangle (`x`, `y` of its north-west corner, `w` from west
to east, `h` from north to south), a circle (`cx`, `cy`, `radius`), or an
outline of its own (`points`). An area of the kind `feature` is only there
to find one's way by: a tree, a shed, a pond. Nothing grows in it and no
animals are put there. Both are optional; a plot or an area without them is
simply not on the plan.

There is no picture in a file, and none in Hubbub: a plan is a handful of
shapes.

## Crops and their steps

```json
{
  "key": "lauch",
  "name": "Lauch",
  "family": "Lauchgewächse",
  "spacing": "30 × 15 cm, tief setzen",
  "notes": "Nur winterharte Sorten bleiben über Winter stehen.",
  "yield": { "min": 60, "unit": "Stangen" },
  "steps": [
    { "key": "herbstlauch-vorziehen", "kind": "indoors", "title": "Herbstlauch vorziehen", "from": "02-16", "to": "03-31" },
    { "key": "herbstlauch-pflanzen", "kind": "outdoors", "title": "Herbstlauch pflanzen", "from": "05-01", "to": "05-31", "note": "tief setzen" },
    { "key": "ernte", "kind": "harvest", "from": "09-01", "to": "03-31" }
  ]
}
```

A step is one thing to do within a window. Its `kind` decides the color
and the group it appears under:

| `kind` | |
|---|---|
| `indoors` | Sowing and raising in the house. |
| `outdoors` | Sowing, setting and planting in the bed. |
| `harvest` | The harvest window. It is not ticked off; harvests are noted. `title` may be left out. |
| `care` | Anything else that has its time: earthing up, a net, a treatment. |

`optional` marks a step that may be left out without asking.
`after_frost` makes a step wait for `last_frost`. Crops of one `family`
share a color and count as the same when beds rotate. `yield` is what the
plan expects (`min`, optionally `max`, and a `unit`); the diary sets the
harvest against it.

Sowing in sets is written out, one step per set ("Salat Satz 3 säen").

## Plantings

A planting says what is in which bed, where along it, and from when to
when.

```json
{ "crop": "lauch", "label": "Winterlauch", "area": "beet-4",
  "from_m": 0, "to_m": 1.5, "from": "07-16", "to": "03-31",
  "harvest_from": "11-01", "amount": "30 Pflanzen" }
```

`from_m` and `to_m` are metres from the start of the bed; without them the
planting takes the whole bed. `notes` is for what is about this planting
("all under one net"): it is shown with the bed, and moves on with the
planting when the beds rotate next year. A bed's own `notes` are for what
is true of the bed every year. `label` names the planting on the bed when
it differs from the crop ("Winterlauch"), and stands alone for what is no
crop of the plan (green manure). Two plantings may use the same ground one
after the other, never at the same time.

## Jobs

What has its time but belongs to no crop.

```json
{ "key": "material-besorgen", "title": "Material besorgen", "from": "01-01", "to": "02-15",
  "shopping": [ { "name": "Vlies" }, { "name": "Steckzwiebeln", "quantity": "250 g" } ] }
```

`shopping` is offered for a shopping list when the job is due.

## Animals

A group is the animals that are kept and moved together.

```json
{
  "key": "ziegen",
  "name": "Ziegen",
  "picture": "🐐",
  "count": 3,
  "areas": ["koppel-1", "koppel-2"],
  "at": ["koppel-1"],
  "rotate_days": 21,
  "steps": [
    { "key": "klauen-fruehjahr", "kind": "care", "title": "Klauen schneiden", "from": "03-01", "to": "03-31" }
  ]
}
```

`areas` is where the group may be put, on any plot, in the order it moves
on. `at` is where it is when the file is imported; a group can be in
several areas at once (the ducks on the meadow and in Block B). A group
that is nowhere yet is put there on the day of the import. One that
already is somewhere stays where it is, whatever the file says: where the
animals are is a matter of record in the app, not of the plan. With
`rotate_days` the app says when a move is due. A group without areas (a
dog, a cat) has only its steps. `unit` names what is counted when it is
not animals (`"count": 2, "unit": "Völker"`).

Feeding and mucking out are not in the file. They are chores, and chores
are Hubbub's tasks; in the app a task says which group it is for.

## Keys, and importing a file again

A key is lower-case letters, digits and hyphens: `beet-4`,
`herbstlauch-pflanzen`. Keys are how the parts of a file point at each
other (`"crop": "lauch"`), and how Hubbub knows a thing again.

- Area keys are unique across all plots; crop, job and animal keys each in
  their list; step keys within their crop or group.
- A plan is known by `id` and `season`. Importing a file with the same two
  again changes what the first import created and adds what is new. For
  everything the file says (names, windows, notes), the file's word
  replaces what is there.
- What the earlier import created and the file no longer has is counted,
  and removed only if the user ticks that.
- What a file does not say stays as it is: whether a crop is left out this
  year, a late spring, and everything in the diary (ticks, harvests,
  notes).
- What was added by hand in the app has no key and is never touched.
- Plots, areas and groups of animals are the household's, not a season's:
  a file for another year finds the same beds and the same hens by their
  keys. A file without an `animals` list says nothing about the animals,
  and none count as missing.
- A planting has no key. It is known by its area, its `from_m` and its
  `from`; one that changes any of the three is a new planting, and the old
  one counts as no longer in the file. Only plantings a file of this plan
  brought can be removed by an import, never one made by hand.
- The same `id` with another `season` is a new year next to the old one.

So a key must stay the same when the file is corrected. Rename the title,
not the key.

## What an import does

1. The file is checked in full, first its shape against the schema, then
   what a schema cannot say: keys are unique, references lead somewhere, a
   planting fits its bed and shares no ground with another at the same
   time. Anything wrong refuses the whole file, with the place
   (`crops[3].steps[1].from`) and the reason; nothing is dropped silently
   and nothing is half imported.
2. The app says what would happen: how many crops, steps, notes, areas,
   plantings and groups of animals are new, changed, the same, or no longer
   in the file.
3. Only *Take over* stores it, as ordinary operations through the same
   rules as any other change. The app that imports does the reading; the
   file itself is never sent to Home Assistant.

Importing and exporting are for adults (tap the season's name). A file may
be 240 KB, as for .ics files. *Export as a file* writes the season back
out; a file Hubbub exported reads back to the same plan.

## Not in the file

- The diary, harvests and ticks (an export for safekeeping would add them).
- Chores. They stay tasks.
- A catalogue of crops. Windows depend on the place; every file brings its
  own.

## Writing one with an assistant

Give the assistant the plan, the schema (linked at the top) and this text:

> Write this plan as a Hubbub Hof file that is valid against the schema.
> Keep the wording of the plan for titles and notes, in its language. Use
> one crop per row of the plan and one step per thing to do, with the days
> the plan gives ("Mitte Februar" is 02-16, "Ende März" is 03-31, "Anfang
> Mai" is 05-01). Write sowing in sets as one step per set. Put a planting
> for everything the plan places in a bed, in metres from the end the plan
> starts at, in the ground from planting to the end of the harvest. Do not
> invent amounts, animals or areas the plan does not name. After the file,
> list every place where you had to decide something the plan does not
> say.

Then import the file: the app says what is wrong and where, or what it
would take over. Read the assistant's list too; those are the places where
the plan in Hubbub may differ from what you meant.

## Open points

- Whether one file may hold several seasons (for an export of everything).
- How a bed's history is kept across seasons when beds are renamed.
- Whether `rotate_days` is enough, or a group needs a written-out plan of
  moves for the year.
