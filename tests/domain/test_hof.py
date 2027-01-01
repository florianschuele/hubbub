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
    assert job(**{"from": "03-1\u0665"}) == "invalid:from"  # a digit, but not one of ours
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


def test_nobodys_entries_are_not_everybodys() -> None:
    """A login that is no member made nothing, so it undoes nothing (unless it is an admin)."""
    hh, ids = farm()
    plan_ids = plan(hh)
    season = plan_ids["season"]
    plot, _ = make(hh, "hof_plots", name="Hangweide")
    run, _ = make(hh, "hof_areas", plot_id=plot, name="Koppel 1", kind="run")
    goats, _ = make(hh, "hof_groups", name="Ziegen", areas=[run])
    # made by an admin who is no member: nobody's
    tick, _ = make(
        hh, "hof_log", season_id=season, day="2027-02-20", kind="done", job_id=plan_ids["sow"]
    )
    move, _ = make(hh, "hof_moves", group_id=goats, day="2027-05-01", areas=[run])
    assert hh.get("hof_log", tick)["created_by"] is None  # type: ignore[index]
    assert hh.get("hof_moves", move)["created_by"] is None  # type: ignore[index]

    guest = Principal(Role.MEMBER, member_id=None)  # a Home Assistant login linked to no member
    assert hh.apply([put("hof_log", tick, day="2027-02-21")], guest)[0].error == "forbidden"
    assert hh.apply([delete("hof_log", tick)], guest)[0].error == "forbidden"
    assert hh.apply([delete("hof_moves", move)], guest)[0].error == "forbidden"
    # its own entries are nobody's either: it notes, and an adult tidies up
    note, status = make(
        hh, "hof_log", guest, season_id=season, day="2027-02-20", kind="note", text="x"
    )
    assert status == "applied"
    assert hh.apply([delete("hof_log", note)], guest)[0].error == "forbidden"
    assert hh.apply([delete("hof_log", note)], Principal(Role.MEMBER, ids["tom"]))[0].error is None

    # the wall tablet and an ESP32 display write nothing of the Hof
    for screen in (WALL, Principal(Role.DISPLAY, ids["mia"]), Principal(Role.SCREEN)):
        assert (
            make(hh, "hof_log", screen, season_id=season, day="2027-02-20", kind="note", text="x")[
                1
            ]
            == "forbidden"
        )
        assert make(hh, "hof_moves", screen, group_id=goats, day="2027-06-01", areas=[run])[1] == (
            "forbidden"
        )
        assert hh.apply([delete("hof_log", tick)], screen)[0].error == "forbidden"


def test_a_tick_follows_its_job_to_another_crop() -> None:
    hh, _ = farm()
    ids = plan(hh)
    season = ids["season"]
    tick, _ = make(
        hh, "hof_log", season_id=season, day="2027-02-20", kind="done", job_id=ids["sow"]
    )
    kale, _ = make(hh, "hof_crops", season_id=season, key="kohl", name="Grünkohl")
    assert hh.apply([put("hof_jobs", ids["sow"], crop_id=kale)], ADMIN)[0].error is None
    assert hh.get("hof_log", tick)["crop_id"] == kale  # type: ignore[index]
    # so the crop it left takes nothing of the job along
    hh.apply([delete("hof_crops", ids["leek"])], ADMIN)
    assert hh.get("hof_jobs", ids["sow"]) is not None
    assert hh.get("hof_log", tick) is not None
    # a job around the beds is about no crop, and neither is its tick
    assert hh.apply([put("hof_jobs", ids["sow"], crop_id=None)], ADMIN)[0].error is None
    assert hh.get("hof_log", tick)["crop_id"] is None  # type: ignore[index]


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


def beds(hh: Household) -> dict[str, str]:
    """A plot with a block of two beds and a meadow."""
    plot, _ = make(hh, "hof_plots", key="obstwiese", name="Obstwiese")
    block, _ = make(hh, "hof_areas", plot_id=plot, key="block-a", name="Block A", kind="block")
    bed1, _ = make(
        hh, "hof_areas", plot_id=plot, key="beet-1", name="Beet 1", kind="bed",
        parent_id=block, length_m=5, width_m=0.75, label="Kohl",
    )  # fmt: skip
    bed2, _ = make(
        hh, "hof_areas", plot_id=plot, key="beet-2", name="Beet 2", kind="bed",
        parent_id=block, length_m=5,
    )  # fmt: skip
    meadow, _ = make(hh, "hof_areas", plot_id=plot, key="wiese", name="Wiese", kind="run")
    return {"plot": plot, "block": block, "bed1": bed1, "bed2": bed2, "meadow": meadow}


def test_plots_areas_and_what_grows_where() -> None:
    hh, ids = farm()
    plan_ids = plan(hh)
    where = beds(hh)
    season, leek = plan_ids["season"], plan_ids["leek"]
    mia = Principal(Role.MEMBER, ids["mia"])

    def plant(principal: Principal = ADMIN, **fields: object) -> str:
        base = {"season_id": season, "area_id": where["bed1"], "crop_id": leek} | fields
        window = {"from": "05-01", "to": "11-15"} | {
            k: base.pop(k) for k in ("from", "to") if k in base
        }
        return make(hh, "hof_plantings", principal, **base, **window)[1]

    assert plant(from_m=3.5, to_m=5, amount="30 Pflanzen") == "applied"
    assert plant() == "applied"  # the whole bed (whether two share ground is the app's to say)
    assert plant(crop_id=None, label="Gründüngung", **{"from": "08-01", "to": "10-31"}) == "applied"
    assert plant(crop_id=None) == "required:label"
    assert plant(from_m=1) == "invalid:to_m"  # from and to come together
    assert plant(from_m=3, to_m=3) == "invalid:to_m"
    assert plant(from_m=3, to_m=6) == "invalid:to_m"  # the bed is 5 m long
    assert plant(area_id=where["block"]) == "invalid_ref:area_id"  # not a bed
    assert plant(area_id=where["meadow"]) == "invalid_ref:area_id"
    assert plant(**{"to": "02-30"}) == "invalid:to"
    assert plant(**{"from": "10-01", "to": "03-31"}) == "applied"  # stays over winter
    assert plant(mia) == "forbidden"
    other, _ = make(hh, "hof_seasons", year=2028, name="2028")
    assert plant(season_id=other) == "invalid_ref:crop_id"  # the crop is 2027's

    # areas: on their plot, a bed in a block, never deeper
    plot2, _ = make(hh, "hof_plots", name="Hangweide")
    assert make(hh, "hof_plots", mia, name="Mias Beet")[1] == "forbidden"
    area = {"plot_id": plot2, "name": "Koppel 1", "kind": "run"}
    assert make(hh, "hof_areas", **area, parent_id=where["block"])[1] == "invalid_ref:parent_id"
    assert make(hh, "hof_areas", **area)[1] == "applied"
    bed = {"plot_id": where["plot"], "name": "Beet 9", "kind": "bed"}
    assert make(hh, "hof_areas", **bed, parent_id=where["bed1"])[1] == "invalid_ref:parent_id"
    assert make(hh, "hof_areas", **bed, length_m=0)[1] == "out_of_range:length_m"
    assert make(hh, "hof_areas", **(bed | {"kind": "field"}))[1] == "invalid:kind"
    assert make(hh, "hof_areas", **bed, animals_from="06-31")[1] == "invalid:animals_from"
    assert (
        hh.apply([put("hof_areas", where["block"], parent_id=where["block"])], ADMIN)[0].error
        == "invalid_ref:parent_id"
    )
    assert hh.apply([put("hof_areas", where["bed1"], plot_id=plot2)], ADMIN)[0].error == (
        "read_only:plot_id"
    )
    assert hh.apply([put("hof_areas", where["bed1"], label="Wurzeln")], mia)[0].error == "forbidden"


def test_areas_nest_one_level_and_no_deeper() -> None:
    hh, _ = farm()
    where = beds(hh)
    plot = where["plot"]

    def change(area: str, **fields: object) -> str | None:
        return hh.apply([put("hof_areas", area, **fields)], ADMIN)[0].error

    other, _ = make(hh, "hof_areas", plot_id=plot, name="Block B", kind="block")
    # a block lies in nothing: not in a block, and not by becoming one later
    assert change(where["block"], parent_id=other) == "invalid_ref:parent_id"
    assert make(hh, "hof_areas", plot_id=plot, name="Block C", kind="block", parent_id=other)[
        1
    ] == ("invalid_ref:parent_id")
    assert change(where["bed1"], kind="block") == "invalid_ref:parent_id"
    # only a block holds anything
    assert change(where["bed2"], parent_id=where["meadow"]) == "invalid_ref:parent_id"
    assert change(where["meadow"], parent_id=other) is None  # a run inside a fence
    # and what holds something stays a block
    assert change(where["block"], kind="run") == "invalid:kind"
    assert change(where["block"], name="Block A, am Zaun") is None
    assert change(where["bed1"], parent_id=other) is None  # a bed moves to another block
    assert change(where["bed2"], parent_id=None) is None
    assert change(where["block"], kind="other") is None  # empty now
    # however it is tried, deleting never goes deeper than a block and its beds
    assert all(
        hh.get("hof_areas", a["parent_id"])["parent_id"] is None  # type: ignore[index]
        for a in hh.records("hof_areas")
        if a["parent_id"]
    )


def test_a_shorter_bed_leaves_its_plantings_editable() -> None:
    hh, _ = farm()
    plan_ids = plan(hh)
    where = beds(hh)
    planting, status = make(
        hh, "hof_plantings", season_id=plan_ids["season"], area_id=where["bed1"],
        crop_id=plan_ids["leek"], from_m=3.5, to_m=5, **{"from": "05-01", "to": "11-15"},
    )  # fmt: skip
    assert status == "applied"

    def change(**fields: object) -> str | None:
        return hh.apply([put("hof_plantings", planting, **fields)], ADMIN)[0].error

    assert hh.apply([put("hof_areas", where["bed1"], length_m=4)], ADMIN)[0].error is None
    assert change(notes="Spät gepflanzt") is None
    assert change(notes="Spät gepflanzt", area_id=where["bed1"], from_m=3.5, to_m=5) is None
    assert change(to_m=4.5) == "invalid:to_m"  # moved, it has to fit
    assert change(from_m=2.5, to_m=4) is None
    # a bed that is no bed any more: its plantings wait, and cannot be moved there
    assert hh.apply([put("hof_areas", where["bed1"], kind="other")], ADMIN)[0].error is None
    assert change(amount="30 Pflanzen") is None
    assert change(to_m=3.5) == "invalid_ref:area_id"


def test_beds_and_plantings_go_with_what_holds_them() -> None:
    hh, _ = farm()
    plan_ids = plan(hh)
    where = beds(hh)
    season, leek = plan_ids["season"], plan_ids["leek"]
    window = {"from": "05-01", "to": "11-15"}
    for bed in ("bed1", "bed2"):
        make(hh, "hof_plantings", season_id=season, area_id=where[bed], crop_id=leek, **window)
    make(hh, "hof_plantings", season_id=season, area_id=where["bed2"], label="Phacelia", **window)
    assert len(hh.records("hof_plantings")) == 3

    # a crop takes its plantings, the beds stay
    hh.apply([delete("hof_crops", leek)], ADMIN)
    assert [p["label"] for p in hh.records("hof_plantings")] == ["Phacelia"]
    assert len(hh.records("hof_areas")) == 4
    # a block takes its beds, and they theirs
    hh.apply([delete("hof_areas", where["block"])], ADMIN)
    assert [a["key"] for a in hh.records("hof_areas")] == ["wiese"]
    assert hh.records("hof_plantings") == []
    # a season takes its plantings; a plot its areas
    make(hh, "hof_areas", plot_id=where["plot"], name="Beet 3", kind="bed")
    bed3 = hh.records("hof_areas")[-1]["id"]
    make(hh, "hof_plantings", season_id=season, area_id=bed3, label="Salat", **window)
    hh.apply([delete("hof_seasons", season)], ADMIN)
    assert hh.records("hof_plantings") == []
    hh.apply([delete("hof_plots", where["plot"])], ADMIN)
    assert hh.records("hof_areas") == []


def test_animals_and_where_they_are() -> None:
    hh, ids = farm()
    plan_ids = plan(hh)
    where = beds(hh)
    north, _ = make(hh, "hof_areas", plot_id=where["plot"], name="Auslauf Nord", kind="run")
    east, _ = make(hh, "hof_areas", plot_id=where["plot"], name="Auslauf Ost", kind="run")
    mia, tom = Principal(Role.MEMBER, ids["mia"]), Principal(Role.MEMBER, ids["tom"])

    hens, status = make(
        hh, "hof_groups", tom, key="huehner", name="Hühner", picture="🐔", count=10,
        areas=[north, east], rotate_days=42,
    )  # fmt: skip
    assert status == "applied"
    assert make(hh, "hof_groups", mia, name="Hamster")[1] == "forbidden"
    assert make(hh, "hof_groups", name="Bienen", count=0)[1] == "out_of_range:count"
    assert make(hh, "hof_groups", name="Bienen", rotate_days=0)[1] == "out_of_range:rotate_days"
    assert make(hh, "hof_groups", name="Ziegen", areas=[new_ulid()])[1] == "invalid_ref:areas"
    assert hh.apply([put("hof_groups", hens, count=12)], mia)[0].error == "forbidden"

    # everyone moves the animals; a move says where
    move, status = make(hh, "hof_moves", mia, group_id=hens, day="2027-05-07", areas=[north])
    assert status == "applied"
    assert hh.get("hof_moves", move)["created_by"] == ids["mia"]  # type: ignore[index]
    assert make(hh, "hof_moves", mia, group_id=hens, day="2027-06-18", areas=[])[1] == (
        "required:areas"
    )
    assert make(hh, "hof_moves", mia, group_id=hens, day="2027-06-18")[1] == "required:areas"
    assert make(hh, "hof_moves", mia, group_id=new_ulid(), day="2027-06-18", areas=[east])[1] == (
        "invalid_ref:group_id"
    )
    second, _ = make(hh, "hof_moves", tom, group_id=hens, day="2027-06-18", areas=[east])
    # what was, stays: only an adult corrects a move, and only the one who made it takes it back
    assert hh.apply([put("hof_moves", move, day="2027-05-08")], mia)[0].error == "forbidden"
    assert hh.apply([put("hof_moves", move, day="2027-05-08")], tom)[0].status == "applied"
    assert hh.apply([delete("hof_moves", second)], mia)[0].error == "forbidden"
    assert hh.apply([delete("hof_moves", move)], mia)[0].status == "applied"

    # what comes round each year for a group is a job of the season, about them and no crop
    window = {"from": "05-16", "to": "05-31"}
    job = {"season_id": plan_ids["season"], "kind": "care", "title": "Stall kalken"}
    lime, status = make(hh, "hof_jobs", group_id=hens, **job, **window)
    assert status == "applied"
    both = make(hh, "hof_jobs", group_id=hens, crop_id=plan_ids["leek"], **job, **window)[1]
    assert both == "invalid:group_id"
    tick = {"season_id": plan_ids["season"], "day": "2027-05-20", "kind": "done", "job_id": lime}
    assert make(hh, "hof_log", mia, **tick)[1] == "applied"

    # an area that goes is forgotten as a place; a group that goes takes its moves and jobs
    hh.apply([delete("hof_areas", east)], ADMIN)
    assert hh.get("hof_groups", hens)["areas"] == [north]  # type: ignore[index]
    assert hh.get("hof_moves", second)["areas"] == []  # type: ignore[index]
    # the move happened all the same: its day can still be corrected, to nowhere it cannot be set
    assert hh.apply([put("hof_moves", second, day="2027-06-19")], tom)[0].error is None
    third, _ = make(hh, "hof_moves", mia, group_id=hens, day="2027-07-30", areas=[north])
    assert hh.apply([put("hof_moves", third, areas=[])], tom)[0].error == "required:areas"
    hh.apply([delete("hof_groups", hens)], ADMIN)
    assert hh.records("hof_moves") == []
    assert hh.get("hof_jobs", lime) is None
    assert [e["kind"] for e in hh.records("hof_log")] == []


def test_a_site_plan_is_drawn_in_metres() -> None:
    hh, ids = farm()
    where = beds(hh)
    mia = Principal(Role.MEMBER, ids["mia"])

    def outline(value: object, principal: Principal = ADMIN) -> str:
        result = hh.apply([put("hof_plots", where["plot"], outline=value)], principal)[0]
        return result.error or result.status

    def shape(value: object) -> str:
        result = hh.apply([put("hof_areas", where["bed1"], shape=value)], ADMIN)[0]
        return result.error or result.status

    square = [[0, 0], [16, 0], [16, 30.5], [0, 30.5]]
    assert outline(square) == "applied"
    assert outline(square, mia) == "forbidden"
    assert outline(None) == "applied"
    assert outline([[0, 0], [16, 0]]) == "invalid:outline"  # two corners enclose nothing
    assert outline([[0, 0], [16, 0], [16, "30"]]) == "invalid:outline"
    assert outline([[0, 0], [16, 0], [16, 30, 1]]) == "invalid:outline"
    assert outline([[0, 0], [16, 0], [16, 1e9]]) == "invalid:outline"
    assert outline([[0, 0]] * 61) == "invalid:outline"
    assert outline({"points": square}) == "invalid:outline"

    assert shape({"x": 1.5, "y": 2, "w": 0.75, "h": 5}) == "applied"
    assert shape({"cx": 8, "cy": 6, "radius": 1.8}) == "applied"
    assert shape({"points": [[0, 0], [3, 0], [3, 10.5], [0, 10.5]]}) == "applied"
    assert shape({"x": -3, "y": -2, "w": 1, "h": 1}) == "applied"  # left of and above the origin
    assert shape({"x": 1, "y": 2, "w": 0, "h": 5}) == "invalid:shape"
    assert shape({"x": 1, "y": 2, "w": -1, "h": 5}) == "invalid:shape"
    assert shape({"x": 1, "y": 2, "w": 1}) == "invalid:shape"
    assert shape({"x": 1, "y": 2, "w": 1, "h": 5, "fill": "red"}) == "invalid:shape"
    assert shape({"cx": 8, "cy": 6, "radius": True}) == "invalid:shape"
    assert shape({"points": [[0, 0], [1, 1]]}) == "invalid:shape"
    assert shape([1, 2, 3, 4]) == "invalid:shape"
    assert shape(None) == "applied"

    # something to find one's way by is an area too, of a kind of its own
    tree = {"plot_id": where["plot"], "name": "Apfelbaum", "kind": "feature"}
    assert make(hh, "hof_areas", **tree, shape={"cx": 8, "cy": 6, "radius": 1.8})[1] == "applied"


def test_chores_and_yields_of_a_group() -> None:
    hh, ids = farm()
    plan_ids = plan(hh)
    season = plan_ids["season"]
    mia = Principal(Role.MEMBER, ids["mia"])
    hens, _ = make(hh, "hof_groups", name="Hühner", picture="🐔", count=10)

    # feeding is a chore like any other, and says which animals it is for
    feed, status = make(
        hh, "tasks", title="Hühner füttern", assignees=[ids["mia"]], due="2027-05-20",
        repeat="FREQ=DAILY", points=3, hof_group=hens,
    )  # fmt: skip
    assert status == "applied"
    assert make(hh, "tasks", title="Füttern", hof_group=new_ulid())[1] == "invalid_ref:hof_group"
    _, status = make(hh, "completions", mia, task_id=feed, member_id=ids["mia"], due="2027-05-20")
    assert status == "applied"
    assert hh.get("tasks", feed)["due"] == "2027-05-21"  # type: ignore[index]
    assert hh.balance(ids["mia"]) == 3  # a chore for the animals earns points like any other

    # what the animals give is noted like a harvest, for the group instead of a crop
    def log(principal: Principal = mia, **fields: object) -> str:
        fields = {"season_id": season, "day": "2027-05-20", "kind": "harvest"} | fields
        return make(hh, "hof_log", principal, **fields)[1]

    assert log(group_id=hens, amount=7, unit="Eier") == "applied"
    assert log(group_id=hens) == "required:amount"
    assert log(amount=7) == "required:crop_id"
    assert log(group_id=hens, crop_id=plan_ids["leek"], amount=1) == "invalid:group_id"
    assert log(group_id=new_ulid(), amount=1) == "invalid_ref:group_id"
    assert log(kind="note", text="Fuchs am Zaun", group_id=hens) == "invalid:group_id"
    eggs = next(e for e in hh.records("hof_log") if e["group_id"] == hens)
    assert eggs["created_by"] == ids["mia"]
    other, _ = make(hh, "hof_groups", name="Enten")
    assert hh.apply([put("hof_log", eggs["id"], group_id=other)], ADMIN)[0].error == (
        "read_only:group_id"
    )

    # with the Hof switched off a chore keeps its animals, but gets none
    hh.set_modules([])
    assert make(hh, "tasks", title="Enten füttern", hof_group=other)[1] == "module_off"
    assert hh.apply([put("tasks", feed, hof_group=other)], ADMIN)[0].error == "module_off"
    assert (
        hh.apply([put("tasks", feed, title="Hühner füttern", hof_group=hens)], ADMIN)[0].error
        is None
    )
    assert hh.apply([put("tasks", feed, hof_group=None)], ADMIN)[0].error is None
    hh.set_modules(["hof"])
    assert hh.apply([put("tasks", feed, hof_group=hens)], ADMIN)[0].error is None

    # a group that goes takes what it gave; its chores stay chores, for no group
    hh.apply([delete("hof_groups", hens)], ADMIN)
    assert [e for e in hh.records("hof_log") if e["kind"] == "harvest"] == []
    task = hh.get("tasks", feed)
    assert task is not None and task["hof_group"] is None and task["title"] == "Hühner füttern"
