import { describe, expect, it } from "vitest";

import plan from "../../tests/fixtures/hof/gartenplan-2027.hof.json";
import { cropsOf, jobsOf, logOf, seasons } from "../src/data/hof";
import {
  applyImport,
  changesAnything,
  exportHofFile,
  type HofFile,
  MAX_FILE_BYTES,
  planImport,
  readHofFile,
  rotateBeds,
} from "../src/data/hof-file";
import schema from "../src/data/hof-file.schema.json";
import { checkJson } from "../src/data/json-check";
import { groupsOf, stayNow } from "../src/data/hof-animals";
import { Replica } from "../src/data/replica";

const areaKeys = (replica: Replica, ids: string[] | null) => (ids ?? []).map((id) => replica.get("hof_areas", id)?.key);

const text = (change?: (file: HofFile) => void): string => {
  const file = structuredClone(plan) as HofFile;
  change?.(file);
  return JSON.stringify(file);
};
const problems = (change: (file: HofFile) => void) =>
  readHofFile(text(change)).problems.map((p) => `${p.path}: ${p.code}`);
const read = (change?: (file: HofFile) => void): HofFile => {
  const result = readHofFile(text(change));
  expect(result.problems).toEqual([]);
  return result.file!;
};

describe("reading a Hof file", () => {
  it("reads the Gartenplan 2027", () => {
    const file = read();
    expect([file.id, file.season, file.crops?.length, file.jobs?.length]).toEqual(["gartenplan", 2027, 16, 14]);
  });

  it("says what is wrong with the shape, and where", () => {
    expect(readHofFile("{ not json").problems).toEqual([{ path: "", code: "not_json" }]);
    expect(readHofFile(`{"x":"${"a".repeat(MAX_FILE_BYTES)}"}`).problems[0].code).toBe("too_big");
    expect(problems((f) => ((f as unknown as Record<string, unknown>).colour = "red"))).toEqual(["colour: unknown"]);
    expect(problems((f) => (f.version = 2 as 1))).toEqual(["version: value"]);
    expect(problems((f) => (f.crops![3].steps![1].from = "13-01"))).toEqual(["crops[3].steps[1].from: pattern"]);
    expect(problems((f) => delete f.crops![0].steps![0].title)).toEqual(["crops[0].steps[0].title: required"]);
    // a harvest window needs no title
    expect(problems((f) => delete f.crops![0].steps!.find((s) => s.kind === "harvest")!.title)).toEqual([]);
    expect(problems((f) => (f.crops![0].key = "Dicke Bohnen"))).toEqual(["crops[0].key: pattern"]);
    expect(problems((f) => (f.crops![0].name = "x".repeat(121)))).toEqual(["crops[0].name: too_long"]);
    expect(problems((f) => (f.season = 2027.5))).toEqual(["season: type"]);
    expect(problems((f) => (f.jobs![0].shopping = [{ name: "" }]))).toEqual(["jobs[0].shopping[0].name: too_short"]);
    expect(problems((f) => (f.plantings![0] = { area: "beet-1", from: "04-01", to: "07-15" }))).toEqual([
      "plantings[0]: one_of",
    ]);
    expect(problems((f) => (f.animals![0].areas = ["wiese", "wiese"]))).toEqual(["animals[0].areas: duplicate"]);
    expect(problems((f) => (f.plots![0].areas![1].kind = "field" as "bed"))).toEqual(["plots[0].areas[1].kind: value"]);
  });

  it("says what does not hang together", () => {
    expect(problems((f) => (f.jobs![0].to = "02-30"))).toEqual(["jobs[0].to: not_a_day"]);
    expect(problems((f) => (f.last_frost = "04-31"))).toEqual(["last_frost: not_a_day"]);
    expect(problems((f) => f.crops!.push(structuredClone(f.crops![0])))).toEqual(["crops[16].key: duplicate_key"]);
    expect(problems((f) => (f.crops![5].steps![1].key = f.crops![5].steps![0].key))).toEqual([
      "crops[5].steps[1].key: duplicate_key",
    ]);
    expect(problems((f) => (f.plantings![0].crop = "spinat"))).toEqual(["plantings[0].crop: unknown_ref"]);
    expect(problems((f) => (f.plantings![0].area = "block-a"))).toEqual(["plantings[0].area: not_a_bed"]);
    expect(problems((f) => (f.plantings![0].to_m = 6))).toEqual(["plantings[0].to_m: beyond_bed"]);
    expect(problems((f) => delete f.plantings![0].to_m)).toEqual(["plantings[0]: pair"]);
    expect(
      problems((f) =>
        f.plantings!.push({ label: "Spinat", area: "beet-1", from_m: 0.5, to_m: 1.5, from: "04-10", to: "05-10" }),
      ),
    ).toEqual(["plantings[22]: overlap"]);
    expect(problems((f) => (f.plots![0].areas![2].parent = "block-z"))).toEqual(["plots[0].areas[2].parent: unknown_ref"]);
    // one level: an area lies in a block, and a block in nothing
    expect(
      problems((f) => {
        const areas = f.plots![0].areas!;
        const blocks = areas.filter((a) => a.kind === "block");
        const bed = areas.find((a) => a.kind === "bed" && a.parent === blocks[0].key)!;
        areas.find((a) => a.kind === "bed" && a !== bed)!.parent = bed.key; // in a bed
        blocks[1].parent = blocks[0].key; // a block in a block
      }).map((p) => p.split(": ")[1]),
    ).toEqual(["unknown_ref", "unknown_ref"]);
    expect(problems((f) => (f.animals![0].at = ["weide"]))).toEqual([
      "animals[0].at[0]: unknown_ref",
      "animals[0].at[0]: unknown_ref",
    ]);
    expect(problems((f) => (f.crops![9].yield = { min: 18, max: 12, unit: "kg" }))).toEqual(["crops[9].yield.max: yield"]);
    // one bed after the other is fine, also into the next year
    read((f) => f.plantings!.push({ label: "Feldsalat", area: "beet-6", from: "10-01", to: "02-28" }));
  });

  it("stops listing at a bound", () => {
    const broken = { format: "x", crops: Array.from({ length: 200 }, () => ({ nope: 1 })) };
    expect(checkJson(broken, schema).length).toBe(40);
  });
});

describe("importing a Hof file", () => {
  const imported = () => {
    const replica = new Replica();
    const first = planImport(read(), replica, "2027-01-01");
    const seasonId = applyImport(first, replica, false);
    return { replica, first, seasonId };
  };

  it("brings in the season, its crops with their steps, the jobs and the notes", () => {
    const { replica, first, seasonId } = imported();
    expect(first.known).toBeUndefined();
    expect(first.counts).toEqual({
      crops: { added: 16, changed: 0, same: 0, gone: 0 },
      jobs: { added: 72, changed: 0, same: 0, gone: 0 },
      notes: { added: 6, changed: 0, same: 0, gone: 0 },
      areas: { added: 14, changed: 0, same: 0, gone: 0 },
      plantings: { added: 22, changed: 0, same: 0, gone: 0 },
      animals: { added: 2, changed: 0, same: 0, gone: 0 },
    });
    // the ducks are where the file says, from the day of the import; the hens are nowhere yet
    const [ducks, hens] = groupsOf(replica);
    expect([ducks.name, hens.name, hens.count]).toEqual(["Laufenten", "Hühner", 10]);
    expect(areaKeys(replica, ducks.areas)).toEqual(["wiese", "block-b", "block-a"]);
    const stay = stayNow(replica, ducks.id, "2027-01-01")!;
    expect([stay.from, areaKeys(replica, stay.areas)]).toEqual(["2027-01-01", ["wiese"]]);
    expect(stayNow(replica, hens.id, "2027-01-01")).toBeUndefined();
    const [plot] = replica.list("hof_plots");
    expect([plot.key, plot.name]).toEqual(["obstwiese", "Obstwiese"]);
    const areas = replica.list("hof_areas");
    const bed4 = areas.find((a) => a.key === "beet-4")!;
    expect([bed4.kind, bed4.length_m, areas.find((a) => a.id === bed4.parent_id)?.key]).toEqual(["bed", 5, "block-a"]);
    const inBed4 = replica.list("hof_plantings").filter((p) => p.area_id === bed4.id);
    expect(inBed4.map((p) => [p.label, p.from_m, p.to_m, p.plan]).sort()).toEqual([
      ["Dicke Bohnen", 0, 2.5, "gartenplan"],
      ["Spätsommersalat", 1.5, 5, "gartenplan"],
      ["Winterlauch", 0, 1.5, "gartenplan"],
      ["Zuckerschoten", 2.5, 5, "gartenplan"],
    ]);
    expect(inBed4.every((p) => p.season_id === seasonId && replica.get("hof_crops", p.crop_id!))).toBe(true);
    const [season] = seasons(replica);
    expect([season.id, season.year, season.name, season.plan, season.last_frost]).toEqual([
      seasonId, 2027, "Gartenplan 2027", "gartenplan", "05-15",
    ]);
    const crops = cropsOf(replica, seasonId);
    expect(crops.map((c) => c.key).slice(0, 3)).toEqual(["dicke-bohnen", "knoblauch", "zwiebeln"]);
    const leek = crops.find((c) => c.key === "lauch")!;
    expect([leek.family, leek.yield_min, leek.yield_max ?? null, leek.yield_unit]).toEqual(["Lauchgewächse", 60, null, "Stangen"]);
    expect(jobsOf(replica, seasonId, leek.id).map((j) => [j.kind, j.from, j.to])).toEqual([
      ["indoors", "02-16", "03-31"],
      ["indoors", "04-01", "04-30"],
      ["outdoors", "05-01", "05-31"],
      ["outdoors", "06-16", "07-15"],
      ["harvest", "09-01", "03-31"],
    ]);
    const around = jobsOf(replica, seasonId, null);
    expect(around).toHaveLength(14);
    expect(around.find((j) => j.key === "material-besorgen")!.shopping).toHaveLength(5);
    expect(logOf(replica, seasonId).filter((e) => e.kind === "plan").map((e) => e.title)).toContain("Laufenten");
  });

  it("writes a crop before its jobs, and the season first", () => {
    const { first } = imported();
    expect(first.puts[0].collection).toBe("hof_seasons");
    const at = new Map(first.puts.map((p, index) => [p.id, index]));
    for (const p of first.puts) {
      if (p.collection === "hof_jobs" && p.fields.crop_id) expect(at.get(p.fields.crop_id as string)).toBeLessThan(at.get(p.id)!);
      if (p.collection === "hof_areas") {
        expect(at.get(p.fields.plot_id as string)).toBeLessThan(at.get(p.id)!);
        if (p.fields.parent_id) expect(at.get(p.fields.parent_id as string)).toBeLessThan(at.get(p.id)!);
      }
      if (p.collection === "hof_plantings") {
        expect(at.get(p.fields.area_id as string)).toBeLessThan(at.get(p.id)!);
        if (p.fields.crop_id) expect(at.get(p.fields.crop_id as string)).toBeLessThan(at.get(p.id)!);
      }
    }
    // nothing is sent that says nothing
    expect(first.puts.every((p) => Object.values(p.fields).every((v) => v !== null))).toBe(true);
  });

  it("lets the beds leave a block before it stops being one", () => {
    // the server keeps what holds beds a block, so the order decides whether the file goes through
    const { replica } = imported();
    const again = planImport(
      read((f) => {
        for (const area of f.plots![0].areas!) {
          if (area.key === "block-b") area.kind = "other";
          if (area.parent === "block-b") delete area.parent;
        }
      }),
      replica,
      "2027-01-01",
    );
    const areas = again.puts.filter((p) => p.collection === "hof_areas");
    const key = (id: string) => replica.get("hof_areas", id)!.key;
    expect(areas.map((p) => key(p.id))).toEqual(["beet-6", "beet-7", "beet-8", "block-b"]);
    expect(areas[3].fields).toEqual({ kind: "other" });
  });

  it("changes nothing when the same file comes again", () => {
    const { replica, seasonId } = imported();
    const again = planImport(read(), replica);
    expect(again.known?.id).toBe(seasonId);
    expect(changesAnything(again)).toBe(false);
    expect(again.counts.crops).toEqual({ added: 0, changed: 0, same: 16, gone: 0 });
    expect(again.counts.jobs.same).toBe(72);
    expect([again.counts.areas.same, again.counts.plantings.same]).toEqual([14, 22]);
  });

  it("changes what the first import created, and leaves the household's own alone", () => {
    const { replica, seasonId } = imported();
    const leek = cropsOf(replica, seasonId).find((c) => c.key === "lauch")!;
    // in the app: a crop left out, a job ticked off, a crop of their own
    replica.put("hof_crops", leek.id, { skipped: true });
    const sow = jobsOf(replica, seasonId, leek.id)[0];
    const tick = replica.create("hof_log", { season_id: seasonId, day: "2027-02-20", kind: "done", job_id: sow.id });
    const own = replica.create("hof_crops", { season_id: seasonId, name: "Erdbeeren" });
    const bed6 = replica.list("hof_areas").find((a) => a.key === "beet-6")!;
    const ownPlanting = replica.create("hof_plantings", { season_id: seasonId, area_id: bed6.id, label: "Feldsalat", from: "10-01", to: "02-28" });

    const file = read((f) => {
      f.crops!.find((c) => c.key === "lauch")!.steps![0].to = "03-15"; // a window moved
      f.crops!.find((c) => c.key === "lauch")!.notes = "Nur winterharte Sorten."; // a text changed
      f.crops = f.crops!.filter((c) => c.key !== "mais"); // a crop gone
      f.crops.push({ key: "spinat", name: "Spinat", steps: [{ key: "saeen", kind: "outdoors", title: "Spinat säen", from: "03-01", to: "04-15" }] });
      f.jobs = f.jobs!.filter((j) => j.key !== "mulchen");
      f.notes!.pop();
      f.plantings = f.plantings!.filter((p) => p.crop !== "mais");
      f.plantings.find((p) => p.label === "Kürbis")!.from_m = 0; // where the maize was
      f.plots![0].areas!.find((a) => a.key === "beet-1")!.label = "Kohl und Salat";
      f.plots![0].areas = f.plots![0].areas!.filter((a) => a.key !== "wiese");
      f.animals![0].areas = ["block-b", "block-a"];
      f.animals![0].at = ["block-b"];
    });
    const next = planImport(file, replica);
    expect(next.counts.crops).toEqual({ added: 1, changed: 1, same: 14, gone: 1 });
    expect(next.counts.jobs).toMatchObject({ added: 1, changed: 1, gone: 4 }); // three steps of the maize, one job
    expect(next.counts.notes).toMatchObject({ same: 5, gone: 1 });
    expect(next.counts.areas).toEqual({ added: 0, changed: 1, same: 12, gone: 1 });
    // A planting is known by its bed, where it starts and when: the pumpkin now starts where and
    // when the maize did, so the maize's record becomes the pumpkin, and the old pumpkin is gone.
    expect(next.counts.plantings).toEqual({ added: 0, changed: 1, same: 19, gone: 2 });

    applyImport(next, replica, false);
    expect(cropsOf(replica, seasonId).map((c) => c.key)).toContain("mais"); // kept unless asked
    applyImport(planImport(file, replica), replica, true);
    const keys = cropsOf(replica, seasonId).map((c) => c.key);
    expect(keys).not.toContain("mais");
    expect(keys).toContain("spinat");
    expect(replica.list("hof_jobs").some((j) => j.key === "mulchen")).toBe(false);
    expect(replica.list("hof_jobs").filter((j) => j.season_id === seasonId)).toHaveLength(72 - 4 + 1);

    const after = replica.get("hof_crops", leek.id)!;
    expect([after.notes, after.skipped]).toEqual(["Nur winterharte Sorten.", true]); // the file's text, the app's choice
    expect(replica.get("hof_jobs", sow.id)!.to).toBe("03-15");
    expect(replica.get("hof_log", tick)).toBeDefined();
    expect(replica.get("hof_crops", own)).toBeDefined();
    expect(replica.get("hof_plantings", ownPlanting)).toBeDefined(); // made by hand: no import removes it
    expect(replica.list("hof_areas").map((a) => a.key)).not.toContain("wiese");
    expect(replica.list("hof_plantings").filter((p) => p.season_id === seasonId)).toHaveLength(22 - 2 + 1);
    expect(changesAnything(planImport(file, replica))).toBe(false);
  });

  it("keeps another year, and another plan of the same year, apart", () => {
    const { replica, seasonId } = imported();
    const next = planImport(read((f) => (f.season = 2028)), replica);
    expect(next.known).toBeUndefined();
    expect(next.seasonId).not.toBe(seasonId);
    applyImport(next, replica, false);
    applyImport(planImport(read((f) => (f.id = "balkon")), replica), replica, false);
    expect(seasons(replica).map((s) => [s.year, s.plan])).toEqual([
      [2028, "gartenplan"],
      [2027, "gartenplan"],
      [2027, "balkon"],
    ]);
  });
});

describe("crop rotation", () => {
  it("moves every planting one bed on within its block", () => {
    const rotated = rotateBeds(read());
    const beds = (file: HofFile, label: string) => file.plantings!.filter((p) => p.label === label).map((p) => p.area);
    expect(beds(rotated, "Frühkohl")).toEqual(["beet-2"]);
    expect(beds(rotated, "Salat")).toEqual(["beet-1"]); // from the last bed of block A round to the first
    expect(beds(rotated, "Lagerkartoffeln")).toEqual(["beet-7"]);
    expect(beds(rotated, "Kürbis")).toEqual(["beet-6"]); // block B keeps to itself
    expect(rotated.plots).toEqual(read().plots);
    expect(readHofFile(JSON.stringify(rotated)).problems).toEqual([]);
  });

  it("makes next year's plan from this year's", () => {
    const replica = new Replica();
    applyImport(planImport(read(), replica), replica, false);
    const [season] = seasons(replica);
    const next = planImport({ ...rotateBeds(exportHofFile(replica, season)), season: 2028 }, replica);
    expect(next.known).toBeUndefined();
    expect(next.counts.areas).toEqual({ added: 0, changed: 0, same: 14, gone: 0 }); // the beds are the same beds
    expect(next.counts.plantings.added).toBe(22);
    const id = applyImport(next, replica, false);
    const bed = (key: string) => replica.list("hof_areas").find((a) => a.key === key)!.id;
    const labels = (seasonId: string, key: string) =>
      replica.list("hof_plantings").filter((p) => p.season_id === seasonId && p.area_id === bed(key)).map((p) => p.label).sort();
    expect(labels(season.id, "beet-1")).toEqual(["Frühkohl", "Lagerkohl", "Rosenkohl"]);
    expect(labels(id, "beet-2")).toEqual(["Frühkohl", "Lagerkohl", "Rosenkohl"]);
    expect(labels(id, "beet-1")).toEqual(["Frühkartoffeln", "Gründüngung", "Salat"]);
  });
});

describe("exporting a season", () => {
  it("writes a file that reads back to the same records", () => {
    const replica = new Replica();
    const seasonId = applyImport(planImport(read(), replica), replica, false);
    const [season] = seasons(replica);
    const exported = exportHofFile(replica, season);
    const result = readHofFile(JSON.stringify(exported));
    expect(result.problems).toEqual([]);
    expect(changesAnything(planImport(result.file!, replica))).toBe(false);
    expect(exported.animals).toEqual((plan as HofFile).animals);
    expect(exported.plots).toEqual((plan as HofFile).plots);
    const sorted = (list: unknown[] | undefined) => (list ?? []).map((item) => JSON.stringify(item, Object.keys(item as object).sort())).sort();
    expect(sorted(exported.plantings)).toEqual(sorted((plan as HofFile).plantings));
    expect(exported.crops).toEqual((plan as HofFile).crops);
    expect(exported.jobs).toEqual((plan as HofFile).jobs);
    expect(exported.notes).toEqual((plan as HofFile).notes);
    expect(seasonId).toBe(season.id);
  });

  it("gives keys to what was made by hand", () => {
    const replica = new Replica();
    const season = replica.create("hof_seasons", { year: 2027, name: "Balkon & Töpfe" });
    for (const [position, name] of ["Tomaten", "Tomaten", "Süßkartoffel"].entries()) {
      const crop = replica.create("hof_crops", { season_id: season, name, position });
      replica.create("hof_jobs", { season_id: season, crop_id: crop, kind: "outdoors", title: "Pflanzen", from: "05-16", to: "05-31" });
      replica.create("hof_jobs", { season_id: season, crop_id: crop, kind: "harvest", from: "07-15", to: "09-30" });
    }
    replica.create("hof_jobs", { season_id: season, kind: "care", title: "Töpfe waschen", from: "03-01", to: "03-31" });
    const exported = exportHofFile(replica, replica.get("hof_seasons", season)!);
    expect(exported.id).toBe("balkon-toepfe");
    expect(exported.crops!.map((c) => c.key)).toEqual(["tomaten", "tomaten-2", "suesskartoffel"]);
    expect(exported.crops![0].steps!.map((s) => s.key)).toEqual(["pflanzen", "harvest"]);
    expect(exported.jobs![0].key).toBe("toepfe-waschen");
    expect(readHofFile(JSON.stringify(exported)).problems).toEqual([]);
  });
});
