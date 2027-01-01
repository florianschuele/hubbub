"""What the Hof asks for on a day, for Home Assistant's own use.

The apps work out what is due themselves, from the plan's windows
(``frontend/src/data/hof.ts``). This is the same reckoning on the server,
for ``sensor.hubbub_hof``, automations and dashboards. Both run the cases in
``tests/fixtures/hof/due.json``, so they cannot drift apart.

A job of a season has a window, ``from`` and ``to`` as MM-DD, both included;
a window whose end lies before its start runs into the next year. A late
spring (the season's ``shift_days``) moves what starts before July, and a
job marked ``after_frost`` does not start before the day after
``last_frost``. A job is open on a day inside its window unless the log
says it was done or left out.

A year's plan does not end its work on 31 December: while this year's
season is the one to go by, last year's windows that ran over the new year
(leeks to harvest until March) are still open, and are reported with it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from .household import Household


def _day(year: int, month_day: str) -> date:
    """A day of a year; 29 February in a year that has none is 1 March."""
    return date(year, int(month_day[:2]), 1) + timedelta(days=int(month_day[3:]) - 1)


def window_of(season: Mapping[str, Any], job: Mapping[str, Any]) -> tuple[date, date]:
    """The first and the last day a job can be done in its season."""
    year: int = season["year"]
    start, end = _day(year, job["from"]), _day(year, job["to"])
    if end < start:
        end = _day(year + 1, job["to"])
    if int(job["from"][:2]) < 7:
        shift = timedelta(days=season.get("shift_days") or 0)
        start, end = start + shift, end + shift
    if job.get("after_frost") and season.get("last_frost"):
        frost = _day(year, season["last_frost"]) + timedelta(days=1)
        if frost > start:
            start = min(frost, end)
    return start, end


def _seasons(household: Household) -> list[dict[str, Any]]:
    """The seasons, the newest year first."""
    return sorted(
        household.records("hof_seasons"),
        key=lambda s: (-s["year"], s["created_at"], s["id"]),
    )


def season_on(household: Household, today: date) -> dict[str, Any] | None:
    """The season to go by on a day: this year's, else the last before, else the next."""
    seasons = _seasons(household)
    this_year = [s for s in seasons if s["year"] == today.year]
    earlier = [s for s in seasons if s["year"] < today.year]
    for found in (this_year, earlier, seasons[-1:]):
        if found:
            return found[0]
    return None


def season_before(
    household: Household, season: Mapping[str, Any], today: date
) -> dict[str, Any] | None:
    """Last year's season, while ``season`` is this year's: its open windows still count."""
    if season["year"] != today.year:
        return None
    return next((s for s in _seasons(household) if s["year"] == today.year - 1), None)


@dataclass(frozen=True)
class Due:
    """What the Hof asks for on a day."""

    season: str | None = None
    # the jobs that are open, the one whose window closes first first
    jobs: list[str] = field(default_factory=list)
    # the crops whose harvest window is open, last season's first
    harvest: list[str] = field(default_factory=list)
    # the groups of animals that have been where they are for their days
    move: list[str] = field(default_factory=list)


def _position(record: Mapping[str, Any]) -> tuple[float, str, str]:
    return (record.get("position") or 0, record["created_at"], record["id"])


def moves_due(household: Household, today: date) -> list[str]:
    """The groups that are due to move on, in their order."""
    day = today.isoformat()
    due: list[str] = []
    for group in sorted(household.records("hof_groups"), key=_position):
        if not group.get("rotate_days"):
            continue
        moves = [
            m
            for m in household.records("hof_moves")
            if m["group_id"] == group["id"] and m["day"] <= day
        ]
        if not moves:
            continue
        last = max(moves, key=lambda m: (m["day"], m["created_at"], m["id"]))
        if (today - date.fromisoformat(last["day"])).days >= group["rotate_days"]:
            due.append(group["name"])
    return due


def due(household: Household, today: date) -> Due:
    """What is open on a day: jobs, harvests and animals to move."""
    season = season_on(household, today)
    if season is None:
        return Due(move=moves_due(household, today))
    before = season_before(household, season, today)
    # last season's come first where the order is the plan's
    going = {s["id"]: (rank, s) for rank, s in enumerate((before, season)) if s is not None}
    crops = {c["id"]: c for c in household.records("hof_crops")}
    groups = {g["id"] for g in household.records("hof_groups")}
    marked = {
        entry["job_id"]
        for entry in household.records("hof_log")
        if entry["season_id"] in going and entry["kind"] in ("done", "skipped")
    }
    jobs: list[tuple[date, date, str]] = []
    ripe: list[tuple[int, tuple[float, str, str], str]] = []
    for job in household.records("hof_jobs"):
        if job["season_id"] not in going:
            continue
        rank, of = going[job["season_id"]]
        crop = crops.get(job["crop_id"]) if job["crop_id"] else None
        if job["crop_id"] and (crop is None or crop.get("skipped")):
            continue
        if job.get("group_id") and job["group_id"] not in groups:
            continue
        start, end = window_of(of, job)
        if not start <= today <= end:
            continue
        if job["kind"] == "harvest":
            if crop is not None:
                ripe.append((rank, _position(crop), crop["name"]))
        elif job["id"] not in marked:
            jobs.append((end, start, job["title"] or job["kind"]))
    return Due(
        season=season["name"],
        jobs=[title for _, _, title in sorted(jobs)],
        harvest=list(dict.fromkeys(name for _, _, name in sorted(ripe))),
        move=moves_due(household, today),
    )
