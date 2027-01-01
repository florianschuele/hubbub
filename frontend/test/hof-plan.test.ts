import { describe, expect, it } from "vitest";

import plan from "../../tests/fixtures/hof/gartenplan-2027.hof.json";
import { seasons } from "../src/data/hof";
import { applyImport, changesAnything, exportHofFile, type HofFile, planImport, readHofFile } from "../src/data/hof-file";
import schema from "../src/data/hof-file.schema.json";
import {
  boundsOf,
  centerOf,
  hasPlan,
  moved,
  outlineOf,
  pointsAttr,
  rectOf,
  rectOutline,
  roomOf,
  shapeOf,
  shortLabel,
  snap,
} from "../src/data/hof-plan";
import { checkJson } from "../src/data/json-check";
import { Replica } from "../src/data/replica";

const problems = (change: (file: HofFile) => void) => {
  const file = structuredClone(plan) as HofFile;
  change(file);
  return readHofFile(JSON.stringify(file)).problems.map((p) => `${p.path}: ${p.code}`);
};

describe("a site plan in numbers", () => {
  it("knows the room everything drawn takes", () => {
    const plot = { outline: rectOutline(16, 24) };
    expect(boundsOf(plot, [])).toEqual({ x: 0, y: 0, w: 16, h: 24 });
    // a tree that overhangs the boundary, and a bed
    const areas = [{ shape: { cx: 17, cy: -1, radius: 2 } }, { shape: { x: 1.5, y: 1.5, w: 0.75, h: 5 } }, { shape: null }];
    expect(boundsOf(plot, areas)).toEqual({ x: 0, y: -3, w: 19, h: 27 });
    // no outline: the areas alone
    expect(boundsOf({ outline: null }, areas)).toEqual({ x: 1.5, y: -3, w: 17.5, h: 9.5 });
    expect(boundsOf({ outline: null }, [{ shape: null }])).toBeUndefined();
    expect([hasPlan({ outline: null }, []), hasPlan(plot, [])]).toEqual([false, true]);
  });

  it("finds the middle and the room of each kind of shape", () => {
    expect([centerOf({ x: 1, y: 2, w: 4, h: 6 }), roomOf({ x: 1, y: 2, w: 4, h: 6 })]).toEqual([[3, 5], [4, 6]]);
    expect([centerOf({ cx: 8, cy: 6, radius: 1.5 }), roomOf({ cx: 8, cy: 6, radius: 1.5 })]).toEqual([[8, 6], [3, 3]]);
    const fence = { points: [[1, 1], [8, 1], [8, 7], [1, 7]] as [number, number][] };
    expect([centerOf(fence), roomOf(fence)]).toEqual([[4.5, 4], [7, 6]]);
    expect(pointsAttr(fence.points)).toBe("1,1 8,1 8,7 1,7");
  });

  it("takes nothing for a shape that is none", () => {
    expect(shapeOf({ shape: null })).toBeUndefined();
    expect(shapeOf({ shape: { x: 1, y: 1, w: 0, h: 5 } })).toBeUndefined();
    expect(shapeOf({ shape: { points: [[0, 0], [1, 1]] } })).toBeUndefined();
    expect(shapeOf({ shape: { cx: 1, cy: 1, radius: 2 } })).toEqual({ cx: 1, cy: 1, radius: 2 });
    expect(outlineOf({ outline: [[0, 0], [1, 0]] })).toBeUndefined();
  });

  it("knows a plain rectangle of a plot, and gives beds a short name", () => {
    expect(rectOf(rectOutline(16, 24))).toEqual({ width: 16, length: 24 });
    expect(rectOf([[0, 0], [16, 1], [16, 24], [0, 24]])).toBeUndefined();
    expect(rectOf(undefined)).toBeUndefined();
    expect(["Beet 1", "Beet 12", "Hochbeet", "Beet 3 Süd"].map(shortLabel)).toEqual(["1", "12", "Ho", "Be"]);
  });
});

describe("a site plan in a Hof file", () => {
  it("is checked like everything else", () => {
    const area = (f: HofFile) => f.plots![0].areas!.find((a) => a.key === "beet-1")!;
    expect(problems(() => undefined)).toEqual([]);
    expect(problems((f) => (area(f).shape = { x: 1, y: 1, w: 0, h: 5 }))).toEqual(["plots[0].areas[2].shape.w: range"]);
    expect(problems((f) => (area(f).shape = { x: 1, y: 1 } as never))).toEqual(["plots[0].areas[2].shape: one_of"]);
    expect(problems((f) => (area(f).shape = { x: 1, y: 1, w: 1, h: 5, radius: 2 } as never))).toEqual(["plots[0].areas[2].shape: shape"]);
    expect(problems((f) => (area(f).shape = { points: [[0, 0], [1, 1]] }))).toEqual(["plots[0].areas[2].shape.points: too_few"]);
    expect(problems((f) => (area(f).shape = { points: [[0, 0], [1, 1], [2] as never] }))).toEqual([
      "plots[0].areas[2].shape.points[2]: too_few",
    ]);
    expect(problems((f) => (f.plots![0].outline = [[0, 0], [16, 0], [16, 1e6]]))).toEqual(["plots[0].outline[2][1]: range"]);
    expect(problems((f) => (area(f).kind = "pond" as never))).toEqual(["plots[0].areas[2].kind: value"]);
    expect(checkJson({ x: 1, y: 2, w: 3, h: 4, fill: "red" }, { ...schema.$defs.shape, $defs: schema.$defs })).toEqual([
      { path: "fill", code: "unknown" },
    ]);
  });

  it("comes in with the plot and goes out again", () => {
    const replica = new Replica();
    applyImport(planImport(plan as HofFile, replica, "2027-01-01"), replica, false);
    const [plot] = replica.list("hof_plots");
    expect(outlineOf(plot)).toEqual([[0, 0], [16, 0], [16, 24], [0, 24]]);
    const areas = replica.list("hof_areas");
    expect(shapeOf(areas.find((a) => a.key === "beet-2")!)).toEqual({ x: 2.75, y: 1.5, w: 0.75, h: 5 });
    expect(areas.filter((a) => a.kind === "feature").map((a) => a.name).sort()).toEqual(["Apfelbaum", "Birnbaum", "Schuppen"]);
    expect(boundsOf(plot, areas)).toEqual({ x: 0, y: 0, w: 16, h: 24 });
    const exported = exportHofFile(replica, seasons(replica)[0], "2027-01-01");
    expect(exported.plots).toEqual((plan as HofFile).plots);
    expect(changesAnything(planImport(exported, replica, "2027-01-01"))).toBe(false);
    // a plan that loses its drawing loses it in the app too
    const bare = structuredClone(plan) as HofFile;
    delete bare.plots![0].outline;
    for (const area of bare.plots![0].areas!) delete area.shape;
    const next = planImport(bare, replica, "2027-01-01");
    expect(next.counts.areas.changed).toBe(13);
    applyImport(next, replica, false);
    expect(hasPlan(replica.list("hof_plots")[0], replica.list("hof_areas"))).toBe(false);
  });
});

describe("arranging a plan", () => {
  it("moves every kind of shape, and keeps its size", () => {
    expect(moved({ x: 1.5, y: 1.5, w: 0.75, h: 5 }, 1.25, -0.5)).toEqual({ x: 2.75, y: 1, w: 0.75, h: 5 });
    expect(moved({ cx: 12, cy: 3.5, radius: 1.8 }, -2, 0.25)).toEqual({ cx: 10, cy: 3.75, radius: 1.8 });
    expect(moved({ points: [[1, 1], [8, 1], [8, 7]] }, 0.5, 0.5)).toEqual({ points: [[1.5, 1.5], [8.5, 1.5], [8.5, 7.5]] });
    expect(moved({ x: 0.1, y: 0.2, w: 1, h: 1 }, 0.2, 0.1)).toEqual({ x: 0.3, y: 0.3, w: 1, h: 1 }); // no 0.30000000000000004
  });

  it("snaps to a quarter of a metre", () => {
    expect([0.1, 0.13, 0.37, 1.9, -0.4].map((m) => snap(m))).toEqual([0, 0.25, 0.25, 2, -0.5]);
    expect(snap(0.6, 0.5)).toBe(0.5);
  });
});
