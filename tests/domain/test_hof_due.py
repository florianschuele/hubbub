"""What the Hof asks for on a day, worked out on the server (domain/hof.py).

The cases in tests/fixtures/hof/due.json are shared with the app
(frontend/test/hof.test.ts), so both reckon alike.
"""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
from typing import Any

import pytest

from custom_components.hubbub.domain import Household, hof, new_ulid

from .test_hof import farm, make
from .test_household import put
from .test_notifications import ADMIN

FIXTURES = Path(__file__).parents[1] / "fixtures" / "hof"
PLAN = json.loads((FIXTURES / "gartenplan-2027.hof.json").read_text(encoding="utf-8"))
CASES = json.loads((FIXTURES / "due.json").read_text(encoding="utf-8"))["cases"]


def load(hh: Household, plan: dict[str, Any]) -> dict[str, Any]:
    """Put a Hof file's season, crops and jobs into a household, as the app's import does."""
    season, _ = make(
        hh, "hof_seasons", year=plan["season"], name=plan["name"], last_frost=plan["last_frost"]
    )
    ids: dict[str, Any] = {"season": season, "crops": {}, "jobs": {}}

    def job(crop_key: str | None, step: dict[str, Any], **more: Any) -> None:
        fields = {k: step[k] for k in ("key", "from", "to") if k in step}
        fields |= {k: step[k] for k in ("title", "note", "optional", "after_frost") if k in step}
        job_id, status = make(hh, "hof_jobs", season_id=season, **fields, **more)
        assert status == "applied", (step, status)
        ids["jobs"][(crop_key, step["key"])] = job_id

    for position, crop in enumerate(plan["crops"]):
        crop_id, status = make(
            hh, "hof_crops", season_id=season, key=crop["key"], name=crop["name"], position=position
        )
        assert status == "applied"
        ids["crops"][crop["key"]] = crop_id
        for step in crop.get("steps", []):
            job(crop["key"], step, crop_id=crop_id, kind=step["kind"])
    for step in plan["jobs"]:
        job(None, step, kind="care")
    return ids


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_cases_shared_with_the_app(case: dict[str, Any]) -> None:
    hh, _ = farm()
    ids = load(hh, PLAN)
    for step in case.get("added", []):  # more jobs around the beds, in the plan's year
        job_id, status = make(hh, "hof_jobs", season_id=ids["season"], kind="care", **step)
        assert status == "applied"
        ids["jobs"][(None, step["key"])] = job_id
    if case.get("next_year"):  # the plan once more, as the season after
        load(hh, PLAN | {"season": PLAN["season"] + 1, "name": "Gartenplan 2028"})
    if case.get("season"):
        assert (
            hh.apply([put("hof_seasons", ids["season"], **case["season"])], ADMIN)[0].error is None
        )
    for key in case.get("skipped", []):
        hh.apply([put("hof_crops", ids["crops"][key], skipped=True)], ADMIN)
    for kind, refs in (("done", case.get("done", [])), ("skipped", case.get("left_out", []))):
        for crop_key, job_key in refs:
            _, status = make(
                hh, "hof_log", season_id=ids["season"], day=case["today"], kind=kind,
                job_id=ids["jobs"][(crop_key, job_key)],
            )  # fmt: skip
            assert status == "applied"
    result = hof.due(hh, date.fromisoformat(case["today"]))
    assert sorted(result.jobs) == case["jobs"]
    assert result.harvest == case["harvest"]
    assert result.season == ("Gartenplan 2028" if case.get("next_year") else "Gartenplan 2027")


def test_the_job_that_runs_out_first_comes_first() -> None:
    hh, _ = farm()
    load(hh, PLAN)
    jobs = hof.due(hh, date(2027, 5, 20)).jobs
    assert jobs[:2] == ["Herbstlauch pflanzen", "Kartoffeln anhäufeln"]  # both until 31 May
    assert jobs.index("Sellerie pflanzen") < jobs.index("Stangenbohnen säen")  # 15 June, 30 June


def test_windows() -> None:
    season = {"year": 2027, "last_frost": "05-15", "shift_days": 14}
    assert hof.window_of(season, {"from": "02-16", "to": "03-31"}) == (
        date(2027, 3, 2),
        date(2027, 4, 14),
    )
    assert hof.window_of(season, {"from": "09-01", "to": "03-31"}) == (
        date(2027, 9, 1),
        date(2028, 3, 31),
    )
    plain = {"year": 2027, "last_frost": "05-15", "shift_days": None}
    tender = {"from": "05-10", "to": "05-31", "after_frost": True}
    assert hof.window_of(plain, tender)[0] == date(2027, 5, 16)
    assert hof.window_of(plain, {"from": "02-29", "to": "03-10"})[0] == date(2027, 3, 1)
    assert hof.window_of({"year": 2028}, {"from": "02-29", "to": "03-10"})[0] == date(2028, 2, 29)


def test_nothing_without_a_season_and_the_season_to_go_by() -> None:
    hh, _ = farm()
    assert hof.due(hh, date(2027, 5, 20)) == hof.Due()
    old, _ = make(hh, "hof_seasons", year=2026, name="2026")
    new, _ = make(hh, "hof_seasons", year=2028, name="2028")
    assert hof.season_on(hh, date(2027, 6, 1))["id"] == old  # type: ignore[index]
    assert hof.season_on(hh, date(2028, 1, 1))["id"] == new  # type: ignore[index]
    assert hof.season_on(hh, date(2025, 1, 1))["id"] == old  # type: ignore[index]


def test_what_last_season_left_open_over_the_new_year() -> None:
    hh, _ = farm()
    old, _ = make(hh, "hof_seasons", year=2027, name="2027")
    leek, _ = make(hh, "hof_crops", season_id=old, name="Lauch")
    make(
        hh,
        "hof_jobs",
        season_id=old,
        crop_id=leek,
        kind="harvest",
        **{"from": "09-01", "to": "03-31"},
    )
    cover, _ = make(
        hh, "hof_jobs", season_id=old, kind="care", title="Winterschutz prüfen",
        **{"from": "12-01", "to": "01-31"},
    )  # fmt: skip
    make(
        hh,
        "hof_jobs",
        season_id=old,
        kind="care",
        title="Bestellen",
        **{"from": "01-01", "to": "02-15"},
    )
    assert hof.due(hh, date(2028, 1, 10)).jobs == ["Winterschutz prüfen"]  # 2027 still goes

    new, _ = make(hh, "hof_seasons", year=2028, name="2028")
    salad, _ = make(hh, "hof_crops", season_id=new, name="Feldsalat")
    make(
        hh,
        "hof_jobs",
        season_id=new,
        crop_id=salad,
        kind="harvest",
        **{"from": "01-01", "to": "02-28"},
    )
    make(
        hh,
        "hof_jobs",
        season_id=new,
        kind="care",
        title="Bestellen",
        **{"from": "01-01", "to": "02-15"},
    )
    assert hof.season_before(hh, hh.get("hof_seasons", new), date(2028, 1, 10))["id"] == old  # type: ignore[arg-type,index]
    assert hof.season_before(hh, hh.get("hof_seasons", old), date(2028, 1, 10)) is None  # type: ignore[arg-type]
    now = hof.due(hh, date(2028, 1, 10))
    assert now.season == "2028"
    assert now.jobs == ["Winterschutz prüfen", "Bestellen"]  # until 31 January, until 15 February
    assert now.harvest == ["Lauch", "Feldsalat"]  # last season's first
    assert hof.due(hh, date(2028, 2, 1)).jobs == ["Bestellen"]
    assert hof.due(hh, date(2028, 4, 1)).harvest == []
    # ticked off in the new year, it is done: the tick is the old season's, like the job
    _, status = make(hh, "hof_log", season_id=old, day="2028-01-10", kind="done", job_id=cover)
    assert status == "applied"
    assert hof.due(hh, date(2028, 1, 10)).jobs == ["Bestellen"]
    # the year after, 2027 is long over
    make(hh, "hof_seasons", year=2029, name="2029")
    assert hof.due(hh, date(2029, 1, 10)) == hof.Due(season="2029")


def test_animals_that_are_due_to_move() -> None:
    hh, _ = farm()
    plot, _ = make(hh, "hof_plots", name="Hangweide")
    one, _ = make(hh, "hof_areas", plot_id=plot, name="Koppel 1", kind="run")
    two, _ = make(hh, "hof_areas", plot_id=plot, name="Koppel 2", kind="run")
    goats, _ = make(hh, "hof_groups", name="Ziegen", areas=[one, two], rotate_days=21, position=1)
    ducks, _ = make(hh, "hof_groups", name="Enten", areas=[one], position=2)  # they do not rotate
    dog, _ = make(hh, "hof_groups", name="Hund", rotate_days=5)  # never put anywhere
    make(hh, "hof_moves", group_id=goats, day="2027-05-01", areas=[one])
    make(hh, "hof_moves", group_id=ducks, day="2027-01-01", areas=[one])
    assert hof.moves_due(hh, date(2027, 5, 21)) == []  # 20 days
    assert hof.moves_due(hh, date(2027, 5, 22)) == ["Ziegen"]
    assert hof.due(hh, date(2027, 5, 22)).move == ["Ziegen"]  # also without a season
    make(hh, "hof_moves", group_id=goats, day="2027-05-22", areas=[two])
    assert hof.moves_due(hh, date(2027, 5, 22)) == []
    assert hof.moves_due(hh, date(2027, 4, 1)) == []  # before they were put anywhere
    assert new_ulid() != dog
