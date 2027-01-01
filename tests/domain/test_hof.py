"""The Hof module: switched on per household, a plan of seasons, crops and jobs, and a diary."""

from __future__ import annotations

from custom_components.hubbub.domain import Household, Principal, Role, new_ulid
from custom_components.hubbub.domain.schema import COLLECTIONS, FEATURES, MODULES

from .test_household import delete, put
from .test_notifications import ADMIN, family

WALL = Principal(Role.DISPLAY)


def farm() -> tuple[Household, dict[str, str]]:
    hh, ids = family()
    hh.set_modules(["hof"])
    return hh, ids


def make(
    hh: Household, collection: str, principal: Principal = ADMIN, **fields: object
) -> tuple[str, str]:
    record_id = new_ulid()
    [result] = hh.apply([put(collection, record_id, **fields)], principal)
    return record_id, result.error or result.status


def plan(hh: Household) -> dict[str, str]:
    """A season with leeks (sow, plant, harvest) and one job around the beds."""
    season, _ = make(hh, "hof_seasons", year=2027, name="Gartenplan 2027", plan="gartenplan")
    leek, _ = make(hh, "hof_crops", season_id=season, key="lauch", name="Lauch")
    sow, _ = make(
        hh, "hof_jobs", season_id=season, crop_id=leek, key="vorziehen", kind="indoors",
        title="Herbstlauch vorziehen", **{"from": "02-16", "to": "03-31"},
    )  # fmt: skip
    harvest, _ = make(
        hh, "hof_jobs", season_id=season, crop_id=leek, key="ernte", kind="harvest",
        **{"from": "09-01", "to": "03-31"},
    )  # fmt: skip
    fleece, _ = make(
        hh, "hof_jobs", season_id=season, key="material", kind="care", title="Material besorgen",
        shopping=[{"name": "Vlies"}, {"name": "Steckzwiebeln", "quantity": "250 g"}],
        **{"from": "01-01", "to": "02-15"},
    )  # fmt: skip
    return {"season": season, "leek": leek, "sow": sow, "harvest": harvest, "fleece": fleece}


def test_the_module_is_off_until_an_admin_switches_it_on() -> None:
    hh, _ = family()
    assert hh.modules == []
    assert hh.capabilities() == list(FEATURES)
    assert make(hh, "hof_seasons", year=2027, name="Garten")[1] == "module_off"

    seq = hh.seq
    told: list[int] = []
    hh.subscribe(lambda changes: told.append(hh.seq))
    hh.set_modules(["hof"])
    assert hh.capabilities() == [*FEATURES, "hof"]
    assert told == [seq + 1]  # a new number: every client asks again and learns of it
    hh.set_modules(["hof"])
    assert told == [seq + 1]  # nothing changed, nobody is told
    assert make(hh, "hof_seasons", year=2027, name="Garten")[1] == "applied"


def test_switching_off_keeps_the_data_and_refuses_writes() -> None:
    hh, _ = farm()
    ids = plan(hh)
    hh.set_modules([])
    assert "hof" not in hh.capabilities()
    assert make(hh, "hof_crops", season_id=ids["season"], name="Salat")[1] == "module_off"
    assert hh.apply([delete("hof_crops", ids["leek"])], ADMIN)[0].error == "module_off"
    assert hh.get("hof_crops", ids["leek"]) is not None
    hh.set_modules(["hof"])
    assert make(hh, "hof_crops", season_id=ids["season"], name="Salat")[1] == "applied"


def test_modules_survive_saving_and_unknown_ones_are_refused() -> None:
    hh, _ = farm()
    data = {"meta": hh.meta_data(), **{name: hh.collection_data(name) for name in COLLECTIONS}}
    assert Household(data).modules == ["hof"]
    # saved by a Hubbub that knew a module this one does not
    data["meta"]["modules"] = ["hof", "budget"]
    assert Household(data).modules == ["hof"]
    try:
        hh.set_modules(["budget"])
    except ValueError as err:
        assert str(err) == "unknown_module"
    else:
        raise AssertionError("an unknown module was accepted")
    assert set(MODULES) == {c.module for c in COLLECTIONS.values() if c.module}


def test_only_adults_write_the_plan() -> None:
    hh, ids = farm()
    tom, mia = Principal(Role.MEMBER, ids["tom"]), Principal(Role.MEMBER, ids["mia"])
    assert make(hh, "hof_seasons", mia, year=2027, name="Mias Garten")[1] == "forbidden"
    season, status = make(hh, "hof_seasons", tom, year=2027, name="Garten")
    assert status == "applied"
    assert hh.get("hof_seasons", season)["created_by"] == ids["tom"]  # type: ignore[index]
    crop, _ = make(hh, "hof_crops", tom, season_id=season, name="Salat")
    assert make(hh, "hof_crops", mia, season_id=season, name="Erdbeeren")[1] == "forbidden"
    assert hh.apply([put("hof_crops", crop, skipped=True)], mia)[0].error == "forbidden"
    assert hh.apply([delete("hof_crops", crop)], mia)[0].error == "forbidden"
    assert make(hh, "hof_seasons", WALL, year=2028, name="Wand")[1] == "forbidden"


def test_windows_keys_and_amounts_are_checked() -> None:
    hh, _ = farm()
    ids = plan(hh)

    def job(**fields: object) -> str:
        window = {"from": "03-01", "to": "03-31"} | {
            k: fields.pop(k) for k in ("from", "to") if k in fields
        }
        base = {"season_id": ids["season"], "kind": "outdoors", "title": "Säen"} | fields
        return make(hh, "hof_jobs", **base, **window)[1]

    assert job() == "applied"
    assert job(**{"from": "02-29"}) == "applied"  # a leap year's day
    assert job(**{"to": "02-30"}) == "invalid:to"
    assert job(**{"from": "13-01"}) == "invalid:from"
    assert job(**{"from": "3-1"}) == "invalid:from"
    assert job(**{"from": "11-01", "to": "02-28"}) == "applied"  # into the next year
    assert job(kind="watering") == "invalid:kind"
    assert job(key="Kohl früh") == "invalid:key"
    assert job(key="kohl-frueh") == "applied"
    assert job(shopping=[{"name": "Vlies", "price": 3}]) == "invalid:shopping"
    assert job(shopping=[{"name": ""}]) == "invalid:shopping"
    assert job(shopping=[{"name": "Vlies", "quantity": "10 m"}]) == "applied"
    assert make(hh, "hof_seasons", year=1999, name="Früher")[1] == "out_of_range:year"
    assert make(hh, "hof_seasons", year=2028, name="Garten", last_frost="05-32")[1] == (
        "invalid:last_frost"
    )
    assert make(hh, "hof_seasons", year=2028, name="Garten", shift_days=61)[1] == (
        "out_of_range:shift_days"
    )
    crop = {"season_id": ids["season"], "name": "Kartoffel", "yield_unit": "kg"}
    assert make(hh, "hof_crops", **crop, yield_min=18, yield_max=12)[1] == "invalid:yield_max"
    assert make(hh, "hof_crops", **crop, yield_min=12, yield_max=18)[1] == "applied"


def test_a_job_and_its_crop_are_of_one_season() -> None:
    hh, _ = farm()
    ids = plan(hh)
    other, _ = make(hh, "hof_seasons", year=2028, name="Gartenplan 2028")
    window = {"from": "03-01", "to": "03-31"}
    assert (
        make(
            hh,
            "hof_jobs",
            season_id=other,
            crop_id=ids["leek"],
            kind="care",
            title="Netz",
            **window,
        )[1]
        == "invalid_ref:crop_id"
    )
    assert hh.apply([put("hof_crops", ids["leek"], season_id=other)], ADMIN)[0].error == (
        "read_only:season_id"
    )
    nowhere = make(hh, "hof_crops", season_id=new_ulid(), name="Nirgends")[1]
    assert nowhere == "invalid_ref:season_id"


def test_everyone_keeps_the_diary() -> None:
    hh, ids = farm()
    plan_ids = plan(hh)
    season = plan_ids["season"]
    leo_id = new_ulid()
    hh.apply([put("members", leo_id, name="Leo", kind="child")], ADMIN)
    mia, leo = Principal(Role.MEMBER, ids["mia"]), Principal(Role.MEMBER, leo_id)

    # a child ticks a job off; the crop is the job's, whatever the phone says
    tick, status = make(
        hh, "hof_log", mia, season_id=season, day="2027-02-20", kind="done",
        job_id=plan_ids["sow"],
    )  # fmt: skip
    assert status == "applied"
    entry = hh.get("hof_log", tick)
    assert entry is not None
    assert (entry["created_by"], entry["crop_id"]) == (ids["mia"], plan_ids["leek"])
    assert hh.apply([put("hof_log", tick, created_by=leo_id)], mia)[0].error == (
        "read_only:created_by"
    )

    def log(principal: Principal = mia, **fields: object) -> str:
        fields = {"season_id": season, "day": "2027-09-04"} | fields
        return make(hh, "hof_log", principal, **fields)[1]

    assert log(kind="done") == "invalid_ref:job_id"
    assert log(kind="done", job_id=plan_ids["harvest"]) == "invalid_ref:job_id"  # not ticked off
    assert log(kind="skipped", job_id=plan_ids["fleece"]) == "applied"
    assert log(kind="harvest", crop_id=plan_ids["leek"]) == "required:amount"
    assert log(kind="harvest", amount=12, unit="Stangen") == "required:crop_id"
    assert log(kind="harvest", crop_id=plan_ids["leek"], amount=12, unit="Stangen") == "applied"
    assert log(kind="harvest", crop_id=plan_ids["leek"], amount=-1) == "out_of_range:amount"
    assert log(kind="note", text="  ") == "required:text"
    assert log(kind="note", text="Erste Wühlmaus bei Beet 2.") == "applied"
    assert log(kind="note", text="Netz gerissen", job_id=plan_ids["sow"]) == "invalid:job_id"
    assert log(kind="plan", title="Grundlage", text="400 bis 500 m Höhe") == "forbidden"
    assert log(ADMIN, kind="plan", title="Grundlage", text="400 bis 500 m Höhe") == "applied"
    assert log(day="27-09-04", kind="note", text="x") == "invalid:day"

    # undoing: one's own, or an adult
    assert hh.apply([delete("hof_log", tick)], leo)[0].error == "forbidden"
    assert hh.apply([put("hof_log", tick, day="2027-02-21")], leo)[0].error == "forbidden"
    assert hh.apply([put("hof_log", tick, day="2027-02-21")], mia)[0].status == "applied"
    assert hh.apply([put("hof_log", tick, kind="skipped")], mia)[0].error == "read_only:kind"
    assert hh.apply([delete("hof_log", tick)], mia)[0].status == "applied"
    note = next(r for r in hh.records("hof_log") if r["kind"] == "plan")
    assert hh.apply([delete("hof_log", note["id"])], mia)[0].error == "forbidden"
    assert hh.apply([delete("hof_log", note["id"])], ADMIN)[0].status == "applied"


def test_what_goes_takes_what_hangs_on_it() -> None:
    hh, _ = farm()
    ids = plan(hh)
    season = ids["season"]
    make(hh, "hof_log", season_id=season, day="2027-02-20", kind="done", job_id=ids["sow"])
    make(
        hh, "hof_log", season_id=season, day="2027-09-04", kind="harvest", crop_id=ids["leek"],
        amount=12, unit="Stangen",
    )  # fmt: skip
    make(hh, "hof_log", season_id=season, day="2027-01-09", kind="note", text="Folie gelegt")
    make(hh, "hof_log", season_id=season, day="2027-01-12", kind="done", job_id=ids["fleece"])

    # a job: its ticks
    assert hh.apply([delete("hof_jobs", ids["fleece"])], ADMIN)[0].status == "applied"
    assert sorted(r["kind"] for r in hh.records("hof_log")) == ["done", "harvest", "note"]
    # a crop: its jobs, their ticks and its harvests; the note stays
    assert hh.apply([delete("hof_crops", ids["leek"])], ADMIN)[0].status == "applied"
    assert hh.records("hof_jobs") == []
    assert [r["kind"] for r in hh.records("hof_log")] == ["note"]
    # a season: everything
    assert hh.apply([delete("hof_seasons", season)], ADMIN)[0].status == "applied"
    assert hh.records("hof_log") == []
