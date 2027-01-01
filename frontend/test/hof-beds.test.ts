import { describe, expect, it } from "vitest";

import plan from "../../tests/fixtures/hof/gartenplan-2027.hof.json";
import { cropsOf } from "../src/data/hof";
import { bedGroups, bedsFor, lengthOf, placesOf, plantingsOf, plotsOf, remarksOf, rotation, segmentsOf, themeOf } from "../src/data/hof-beds";
import { applyImport, type HofFile, planImport } from "../src/data/hof-file";
import { Replica } from "../src/data/replica";

function garden() {
  const replica = new Replica();
  const seasonId = applyImport(planImport(plan as HofFile, replica), replica, false);
  const season = () => replica.get("hof_seasons", seasonId)!;
  const bed = (key: string) => replica.list("hof_areas").find((a) => a.key === key)!;
  /** "Frühkohl 0-1 | covered 1-5" */
  const on = (key: string, day: string) =>
    segmentsOf(replica, season(), bed(key), day)
      .map((s) => `${s.planting?.label ?? s.state} ${s.from}-${s.to}${s.harvest ? " ripe" : ""}`)
      .join(" | ");
  return { replica, seasonId, season, bed, on };
}

describe("the beds of a plot", () => {
  it("come block by block, in the plan's order", () => {
    const { replica } = garden();
    const [plot] = plotsOf(replica);
    expect(bedGroups(replica, plot.id).map((g) => [g.block?.name, g.beds.map((b) => b.name).join()])).toEqual([
      ["Block A", "Beet 1,Beet 2,Beet 3,Beet 4,Beet 5"],
      ["Block B", "Beet 6,Beet 7,Beet 8"],
    ]);
  });

  it("lists beds outside any block after the blocks", () => {
    const { replica } = garden();
    const [plot] = plotsOf(replica);
    replica.create("hof_areas", { plot_id: plot.id, name: "Kräuter", kind: "bed", position: 99 });
    const groups = bedGroups(replica, plot.id);
    expect(groups).toHaveLength(3);
    expect([groups[2].block, groups[2].beds[0].name]).toEqual([undefined, "Kräuter"]);
  });
});

describe("a bed on a day", () => {
  it("is covered until something is planted, and free when it is cleared", () => {
    const { on } = garden();
    expect(on("beet-1", "2027-01-10")).toBe("covered 0-5");
    expect(on("beet-1", "2027-05-20")).toBe("Frühkohl 0-1 | covered 1-5");
    expect(on("beet-1", "2027-06-20")).toBe("Frühkohl 0-1 ripe | Lagerkohl 1-3 | Rosenkohl 3-5");
    expect(on("beet-1", "2027-08-01")).toBe("free 0-1 | Lagerkohl 1-3 | Rosenkohl 3-5");
    expect(on("beet-1", "2027-12-10")).toBe("free 0-3 | Rosenkohl 3-5 ripe");
  });

  it("shows what follows what on the same ground", () => {
    const { on } = garden();
    expect(on("beet-4", "2027-03-01")).toBe("Dicke Bohnen 0-2.5 | covered 2.5-5");
    expect(on("beet-4", "2027-05-20")).toBe("Dicke Bohnen 0-2.5 | Zuckerschoten 2.5-5");
    // after the beans: winter leeks on the first metre and a half, salad on the rest
    expect(on("beet-4", "2027-08-01")).toBe("Winterlauch 0-1.5 | Spätsommersalat 1.5-5");
    expect(on("beet-4", "2027-11-15")).toBe("Winterlauch 0-1.5 ripe | free 1.5-5");
    expect(on("beet-5", "2027-08-20")).toBe("Salat 0-2.5 ripe | Gründüngung 2.5-5");
  });

  it("follows a late spring and a crop that is left out", () => {
    const { replica, seasonId, on } = garden();
    expect(on("beet-6", "2027-04-20")).toBe("Lagerkartoffeln 0-5");
    replica.put("hof_seasons", seasonId, { shift_days: 14 });
    expect(on("beet-6", "2027-04-20")).toBe("covered 0-5");
    replica.put("hof_seasons", seasonId, { shift_days: null });
    const potato = cropsOf(replica, seasonId).find((c) => c.key === "kartoffeln")!;
    replica.put("hof_crops", potato.id, { skipped: true });
    expect(on("beet-6", "2027-04-20")).toBe("free 0-5");
    expect(on("beet-5", "2027-05-20")).toBe("Salat 0-2.5 ripe | covered 2.5-5"); // the green manure is still to come
  });

  it("takes a bed without a length as one stretch", () => {
    const { replica, seasonId, season } = garden();
    const [plot] = plotsOf(replica);
    const id = replica.create("hof_areas", { plot_id: plot.id, name: "Hochbeet", kind: "bed" });
    const raised = replica.get("hof_areas", id)!;
    expect(segmentsOf(replica, season(), raised, "2027-06-01").map((s) => [s.state, s.from, s.to])).toEqual([["free", 0, 1]]);
    replica.create("hof_plantings", { season_id: seasonId, area_id: id, label: "Erdbeeren", from: "04-01", to: "10-31" });
    expect(segmentsOf(replica, season(), raised, "2027-06-01").map((s) => [s.planting?.label, s.from, s.to])).toEqual([["Erdbeeren", 0, 1]]);
    expect(lengthOf(raised, plantingsOf(replica, seasonId, id))).toBe(1);
  });
});

describe("what a bed is for, and where a crop grows", () => {
  it("names a bed by the families in it", () => {
    const { replica, seasonId, bed } = garden();
    expect(themeOf(replica, seasonId, bed("beet-1"))).toBe("Kohl");
    expect(themeOf(replica, seasonId, bed("beet-3"))).toBe("Lauchgewächse");
    expect(themeOf(replica, seasonId, bed("beet-8"))).toBe("Mais · Kürbisgewächse");
    expect(themeOf(replica, seasonId, bed("beet-4"))).toBe("Hülsenfrüchte · Lauchgewächse"); // at most two
  });

  it("finds a crop's beds", () => {
    const { replica, seasonId } = garden();
    const crop = (key: string) => cropsOf(replica, seasonId).find((c) => c.key === key)!.id;
    expect(placesOf(replica, seasonId, crop("lauch")).map((p) => [p.area.name, p.planting.label])).toEqual([
      ["Beet 3", "Herbstlauch"],
      ["Beet 4", "Winterlauch"],
    ]);
    expect(placesOf(replica, seasonId, crop("mais")).map((p) => p.area.name)).toEqual(["Beet 7", "Beet 8"]);
  });

  it("knows the next bed in the rotation", () => {
    const { replica, bed } = garden();
    const next = rotation(replica);
    expect(next.get(bed("beet-1").id)).toBe(bed("beet-2").id);
    expect(next.get(bed("beet-5").id)).toBe(bed("beet-1").id);
    expect(next.get(bed("beet-8").id)).toBe(bed("beet-6").id);
    expect(next.has(bed("block-a").id)).toBe(false);
  });
});

describe("the beds a job is for", () => {
  it("is the planting that starts with the job, else where the crop stands", () => {
    const { replica, seasonId, season } = garden();
    const jobs = replica.list("hof_jobs").filter((j) => j.season_id === seasonId);
    const beds = (title: string) => bedsFor(replica, season(), jobs.find((j) => j.title === title)!).map((b) => b.name);
    expect(beds("Herbstlauch pflanzen")).toEqual(["Beet 3"]);
    expect(beds("Winterlauch pflanzen")).toEqual(["Beet 4"]);
    expect(beds("Kartoffeln legen")).toEqual(["Beet 5", "Beet 6"]);
    expect(beds("Salat Satz 3 pflanzen")).toEqual(["Beet 5"]); // the salad bed is planted since March
    expect(beds("Salat Satz 5 pflanzen")).toEqual(["Beet 4"]); // the late summer salad starts then
    expect(beds("Mulchen")).toEqual([]);
  });

  it("keeps what was noted about a planting with the bed it is in", () => {
    const { replica, seasonId, bed } = garden();
    expect(remarksOf(replica, seasonId, bed("beet-3"))).toEqual(["Je 3 Reihen."]);
    expect(remarksOf(replica, seasonId, bed("beet-6"))).toEqual(["1 Reihe."]);
  });
});
