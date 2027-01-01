import { describe, expect, it } from "vitest";

import plan from "../../tests/fixtures/hof/gartenplan-2027.hof.json";
import { groupJobs, jobsOf, jobViews, seasons } from "../src/data/hof";
import {
  choresDue,
  choresOf,
  daysThere,
  gathered,
  groupsOf,
  headcount,
  moveDue,
  occupants,
  openToAnimals,
  restDays,
  stayNow,
  staysOf,
  targetsOf,
} from "../src/data/hof-animals";
import { applyImport, changesAnything, exportHofFile, type HofFile, planImport, readHofFile } from "../src/data/hof-file";
import { Replica } from "../src/data/replica";

/** The garden, with two runs and a paddock on a second plot, and goats, hens and a dog. */
function farm() {
  const file = structuredClone(plan) as HofFile;
  file.plots![0].areas!.push(
    { key: "auslauf-nord", name: "Auslauf Nord", kind: "run" },
    { key: "auslauf-ost", name: "Auslauf Ost", kind: "run" },
  );
  file.plots!.push({
    key: "hangweide",
    name: "Hangweide",
    areas: [
      { key: "koppel-1", name: "Koppel 1", kind: "run" },
      { key: "koppel-2", name: "Koppel 2", kind: "run" },
    ],
  });
  file.animals = [
    ...file.animals!.filter((a) => a.key === "laufenten"),
    { key: "huehner", name: "Hühner", picture: "🐔", count: 10, areas: ["auslauf-nord", "auslauf-ost"], at: ["auslauf-nord"], rotate_days: 42,
      steps: [{ key: "stall-kalken", kind: "care", title: "Hühnerstall kalken", from: "05-16", to: "06-15" }] },
    { key: "ziegen", name: "Ziegen", picture: "🐐", count: 3, areas: ["koppel-1", "koppel-2"], at: ["koppel-1"], rotate_days: 21,
      steps: [{ key: "klauen", kind: "care", title: "Klauen schneiden", from: "03-01", to: "03-31" }] },
    { key: "bienen", name: "Bienen", picture: "🐝", count: 2, unit: "Völker",
      steps: [{ key: "honig", kind: "care", title: "Honig ernten", from: "06-16", to: "07-15" }] },
    { key: "hund", name: "Hund", picture: "🐕", count: 1 },
  ];
  expect(readHofFile(JSON.stringify(file)).problems).toEqual([]);
  const replica = new Replica();
  const seasonId = applyImport(planImport(file, replica, "2027-01-01"), replica, false);
  const group = (key: string) => groupsOf(replica).find((g) => g.key === key)!;
  const area = (key: string) => replica.list("hof_areas").find((a) => a.key === key)!;
  const move = (key: string, day: string, ...areas: string[]) =>
    replica.create("hof_moves", { group_id: group(key).id, day, areas: areas.map((a) => area(a).id) });
  const names = (ids: string[] | undefined) => (ids ?? []).map((id) => replica.get("hof_areas", id)!.name);
  return { file, replica, seasonId, group, area, move, names };
}

describe("where the animals are", () => {
  it("is where they were put last", () => {
    const { replica, group, move, names } = farm();
    const hens = group("huehner").id;
    expect(names(stayNow(replica, hens, "2027-01-10")?.areas)).toEqual(["Auslauf Nord"]);
    move("huehner", "2027-02-12", "auslauf-ost");
    move("huehner", "2027-03-26", "auslauf-nord");
    expect(names(stayNow(replica, hens, "2027-02-11")?.areas)).toEqual(["Auslauf Nord"]);
    expect(names(stayNow(replica, hens, "2027-02-12")?.areas)).toEqual(["Auslauf Ost"]);
    expect(names(stayNow(replica, hens, "2027-06-01")?.areas)).toEqual(["Auslauf Nord"]);
    expect(staysOf(replica, hens, "2027-06-01").map((s) => [s.from, s.to])).toEqual([
      ["2027-01-01", "2027-02-11"],
      ["2027-02-12", "2027-03-25"],
      ["2027-03-26", null],
    ]);
    expect(stayNow(replica, group("hund").id, "2027-06-01")).toBeUndefined(); // no run, no stay
  });

  it("can be several places at once", () => {
    const { replica, group, area, move, names } = farm();
    move("laufenten", "2027-06-25", "wiese", "block-b");
    expect(names(stayNow(replica, group("laufenten").id, "2027-07-01")?.areas)).toEqual(["Wiese", "Block B"]);
    expect(occupants(replica, area("block-b").id, "2027-07-01").map((g) => g.name)).toEqual(["Laufenten"]);
    expect(occupants(replica, area("block-b").id, "2027-06-24")).toEqual([]);
  });

  it("knows how long a run has rested", () => {
    const { replica, area, move } = farm();
    const north = area("auslauf-nord").id;
    const east = area("auslauf-ost").id;
    expect(restDays(replica, north, "2027-02-01")).toBeNull(); // the hens are in it
    expect(restDays(replica, east, "2027-02-01")).toBeUndefined(); // nobody ever was
    move("huehner", "2027-02-12", "auslauf-ost");
    expect(restDays(replica, north, "2027-02-12")).toBe(0); // free since today
    expect(restDays(replica, north, "2027-02-13")).toBe(1);
    expect(restDays(replica, north, "2027-03-26")).toBe(42);
    expect(restDays(replica, east, "2027-03-26")).toBeNull();
  });

  it("says when it is time to move on", () => {
    const { replica, group } = farm();
    const hens = group("huehner");
    expect(moveDue(replica, hens, "2027-02-11")).toBe(false); // 41 days
    expect(moveDue(replica, hens, "2027-02-12")).toBe(true);
    expect(daysThere(stayNow(replica, hens.id, "2027-02-12")!, "2027-02-12")).toBe(42);
    expect(moveDue(replica, group("laufenten"), "2027-12-01")).toBe(false); // they do not rotate
    expect(moveDue(replica, group("hund"), "2027-12-01")).toBe(false);
  });

  it("offers where a group could go, with what stands in the way", () => {
    const { replica, group, area, move } = farm();
    const targets = (key: string, day: string) =>
      targetsOf(replica, group(key), day).map((t) => [t.area.name, t.closed, t.taken.map((g) => g.name).join(), t.rest]);
    expect(targets("huehner", "2027-02-12")).toEqual([["Auslauf Ost", false, "", undefined]]);
    // the ducks may not go among the beds before the plants are strong
    expect(targets("laufenten", "2027-05-20")).toEqual([
      ["Block B", true, "", undefined],
      ["Block A", true, "", undefined],
    ]);
    expect(targets("laufenten", "2027-06-25").map((t) => t[1])).toEqual([false, true]);
    expect(openToAnimals(area("block-a"), "2027-11-01")).toBe(true);
    // a paddock that is taken
    replica.put("hof_groups", group("hund").id, { areas: [area("koppel-1").id, area("koppel-2").id] });
    move("hund", "2027-03-01", "koppel-2");
    expect(targets("ziegen", "2027-03-10")).toEqual([["Koppel 2", false, "Hund", null]]);
    expect(targets("hund", "2027-03-10")).toEqual([["Koppel 1", false, "Ziegen", null]]);
  });

  it("counts heads in words", () => {
    const { group } = farm();
    expect(["huehner", "bienen", "hund"].map((key) => headcount(group(key)))).toEqual(["10 Hühner", "2 Völker", "Hund"]);
    expect(headcount(group("laufenten"))).toBe("Laufenten"); // the plan does not say how many
  });
});

describe("what comes round for the animals", () => {
  it("is due like any job, and about the group", () => {
    const { replica, seasonId, group } = farm();
    const season = seasons(replica)[0];
    const open = jobViews(replica, season, "2027-05-20").filter((v) => v.state === "now" && v.group);
    expect(open.map((v) => [v.group!.name, v.job.title, v.crop])).toEqual([["Hühner", "Hühnerstall kalken", undefined]]);
    expect(groupJobs(replica, seasonId, group("bienen").id).map((j) => j.title)).toEqual(["Honig ernten"]);
    // the jobs around the beds are still only those
    expect(jobsOf(replica, seasonId, null)).toHaveLength(14);
    // a group that goes takes its jobs
    replica.delete("hof_groups", group("huehner").id);
    expect(jobViews(replica, season, "2027-05-20").filter((v) => v.group).map((v) => v.group!.name).sort()).toEqual(["Bienen", "Ziegen"]);
  });
});

describe("animals in a Hof file", () => {
  it("come back out as they went in, where they are today", () => {
    const { file, replica, move } = farm();
    const season = seasons(replica)[0];
    expect(exportHofFile(replica, season, "2027-01-05").animals).toEqual(file.animals);
    move("huehner", "2027-02-12", "auslauf-ost");
    const exported = exportHofFile(replica, season, "2027-03-01");
    expect(exported.animals!.find((a) => a.key === "huehner")!.at).toEqual(["auslauf-ost"]);
    expect(readHofFile(JSON.stringify(exported)).problems).toEqual([]);
  });

  it("leave a group where it is when the file comes again", () => {
    const { file, replica, group, move, names } = farm();
    move("huehner", "2027-02-12", "auslauf-ost");
    const again = planImport(file, replica, "2027-03-01"); // the file still says: north
    expect(changesAnything(again)).toBe(false);
    expect(again.counts.animals).toEqual({ added: 0, changed: 0, same: 5, gone: 0 });
    applyImport(again, replica, true);
    expect(names(stayNow(replica, group("huehner").id, "2027-03-01")?.areas)).toEqual(["Auslauf Ost"]);
  });

  it("change a group, and say which are no longer in the file", () => {
    const { file, replica, seasonId, group } = farm();
    const changed = structuredClone(file);
    changed.animals = changed.animals!.filter((a) => a.key !== "hund");
    changed.animals.find((a) => a.key === "ziegen")!.count = 4;
    changed.animals.find((a) => a.key === "bienen")!.steps!.push({ key: "varroa", kind: "care", title: "Varroa behandeln", from: "07-16", to: "08-15" });
    const next = planImport(changed, replica, "2027-03-01");
    expect(next.counts.animals).toEqual({ added: 0, changed: 1, same: 3, gone: 1 });
    expect(next.counts.jobs.added).toBe(1);
    applyImport(next, replica, true);
    expect(groupsOf(replica).map((g) => g.key)).toEqual(["laufenten", "huehner", "ziegen", "bienen"]);
    expect(group("ziegen").count).toBe(4);
    expect(groupJobs(replica, seasonId, group("bienen").id)).toHaveLength(2);
    // a file about the garden alone says nothing about the animals
    const gardenOnly = structuredClone(file);
    delete gardenOnly.animals;
    const garden = planImport(gardenOnly, replica, "2027-03-01");
    expect([garden.counts.animals.gone, garden.gone.filter((g) => g.collection === "hof_groups")]).toEqual([0, []]);
    expect(garden.gone.some((g) => g.collection === "hof_jobs" && replica.get("hof_jobs", g.id)?.group_id)).toBe(false);
  });
});

describe("the animals' chores and what they give", () => {
  it("lists the chores that say which group they are for", () => {
    const { replica, group } = farm();
    const hens = group("huehner").id;
    const feed = replica.create("tasks", { title: "Hühner füttern", due: "2027-05-20", repeat: "FREQ=DAILY", hof_group: hens });
    const muck = replica.create("tasks", { title: "Hühnerstall ausmisten", due: "2027-05-22", repeat: "FREQ=WEEKLY;BYDAY=SA", hof_group: hens });
    replica.create("tasks", { title: "Ziegen tränken", due: "2027-05-19", hof_group: group("ziegen").id });
    replica.create("tasks", { title: "Müll rausbringen", due: "2027-05-20" }); // no animals' chore
    expect(choresOf(replica, hens).map((t) => t.id)).toEqual([feed, muck]);
    // today and what is overdue, group by group in their order
    expect(choresDue(replica, "2027-05-20").map((c) => [c.group.name, c.task.title])).toEqual([
      ["Hühner", "Hühner füttern"],
      ["Ziegen", "Ziegen tränken"],
    ]);
    expect(choresDue(replica, "2027-05-22").map((c) => c.task.title)).toContain("Hühnerstall ausmisten");
    // a one-off chore that is done is no longer a chore; a group that is gone has none
    replica.put("tasks", feed, { done: true });
    expect(choresOf(replica, hens).map((t) => t.id)).toEqual([muck]);
    replica.delete("hof_groups", hens);
    expect(choresDue(replica, "2027-05-22").map((c) => c.group.name)).toEqual(["Ziegen"]);
  });

  it("adds up what a group gave in a season, a sum per unit", () => {
    const { replica, seasonId, group } = farm();
    const hens = group("huehner").id;
    const note = (season: string, amount: number, unit: string | null, day = "2027-05-20") =>
      replica.create("hof_log", { season_id: season, day, kind: "harvest", group_id: hens, amount, unit });
    expect(gathered(replica, seasonId, hens)).toEqual([]);
    note(seasonId, 7, "Eier");
    note(seasonId, 6, "Eier", "2027-05-21");
    note(seasonId, 0.5, "kg");
    note(seasonId, 2, null);
    const next = replica.create("hof_seasons", { year: 2028, name: "2028" });
    note(next, 5, "Eier", "2028-01-02");
    expect(gathered(replica, seasonId, hens)).toEqual([
      { unit: "Eier", amount: 13 },
      { unit: "kg", amount: 0.5 },
      { unit: "", amount: 2 },
    ]);
    expect(gathered(replica, next, hens)).toEqual([{ unit: "Eier", amount: 5 }]);
    expect(gathered(replica, seasonId, group("ziegen").id)).toEqual([]);
  });
});
