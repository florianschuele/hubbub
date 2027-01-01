import { describe, expect, it } from "vitest";

import cases from "../../tests/fixtures/hof/due.json";
import plan from "../../tests/fixtures/hof/gartenplan-2027.hof.json";
import {
  barsOf,
  carriedJobs,
  cropsOf,
  dateOf,
  dayNumber,
  expected,
  formatAmount,
  formatDay,
  harvested,
  harvests,
  jobsOf,
  jobViews,
  seasonBefore,
  seasonOn,
  slotOf,
  slug,
  windowOf,
  workload,
  yearPosition,
} from "../src/data/hof";
import { applyImport, type HofFile, planImport } from "../src/data/hof-file";
import { Replica } from "../src/data/replica";

function garden() {
  const replica = new Replica();
  const seasonId = applyImport(planImport(plan as HofFile, replica), replica, false);
  const season = () => replica.get("hof_seasons", seasonId)!;
  const crop = (key: string) => cropsOf(replica, seasonId).find((c) => c.key === key)!;
  const open = (today: string) =>
    jobViews(replica, season(), today)
      .filter((v) => v.state === "now")
      .map((v) => v.job.title);
  return { replica, seasonId, season, crop, open };
}

describe("days of a season", () => {
  it("counts from 1 January, also past the year's end", () => {
    expect(dayNumber(2027, "2027-01-01")).toBe(0);
    expect(dayNumber(2027, "2027-12-31")).toBe(364);
    expect(dayNumber(2027, "2028-03-31")).toBe(365 + 90); // 2028 is a leap year
    expect(dayNumber(2027, "2026-12-31")).toBe(-1);
    expect(dateOf(2027, 46)).toBe("2027-02-16");
    expect(dayNumber(2028, "2028-03-01")).toBe(60);
  });

  it("knows a window, into the next year too", () => {
    const season = { year: 2027, last_frost: null, shift_days: null };
    expect(windowOf(season, { from: "02-16", to: "03-31", after_frost: null })).toEqual({ start: 46, end: 89 });
    const leeks = windowOf(season, { from: "09-01", to: "03-31", after_frost: null });
    expect([dateOf(2027, leeks.start), dateOf(2027, leeks.end)]).toEqual(["2027-09-01", "2028-03-31"]);
    // 29 February in a year that has none: the day after the 28th
    expect(dateOf(2027, windowOf(season, { from: "02-29", to: "03-10", after_frost: null }).start)).toBe("2027-03-01");
  });

  it("moves what starts before July when spring is late", () => {
    const late = { year: 2027, last_frost: null, shift_days: 14 };
    expect(windowOf(late, { from: "02-16", to: "03-31", after_frost: null })).toEqual({ start: 60, end: 103 });
    expect(windowOf(late, { from: "06-16", to: "07-15", after_frost: null }).start).toBe(dayNumber(2027, "2027-06-30"));
    expect(windowOf(late, { from: "07-01", to: "07-31", after_frost: null }).start).toBe(dayNumber(2027, "2027-07-01"));
  });

  it("lets nothing tender out before the last frost", () => {
    const season = { year: 2027, last_frost: "05-15", shift_days: null };
    const tender = windowOf(season, { from: "05-10", to: "05-31", after_frost: true });
    expect(dateOf(2027, tender.start)).toBe("2027-05-16");
    expect(windowOf(season, { from: "05-10", to: "05-31", after_frost: null }).start).toBe(dayNumber(2027, "2027-05-10"));
    expect(windowOf(season, { from: "05-16", to: "05-31", after_frost: true }).start).toBe(dayNumber(2027, "2027-05-16"));
    // a window that is over by then stays a window
    expect(windowOf(season, { from: "04-01", to: "04-30", after_frost: true })).toEqual({ start: 119, end: 119 });
  });
});

describe("what is due", () => {
  it("is worked out from the plan for the day", () => {
    const { open } = garden();
    expect(open("2027-01-01")).toEqual([
      "Beete abstecken",
      "Saatgut und Pflanzgut bestellen",
      "Wiese abdecken",
      "Material besorgen",
      "Wühlmausfallen stellen",
    ]);
    expect(open("2027-02-20")).toContain("Herbstlauch vorziehen");
    expect(open("2027-02-20")).toContain("Dicke Bohnen säen");
    expect(open("2027-02-20")).not.toContain("Beete abstecken"); // its window is gone
    expect(open("2027-08-01")).toEqual(["Salat Satz 6 säen", "Salat Satz 5 pflanzen", "Gründüngung einsäen"]);
  });

  it("knows what is to come and what was missed", () => {
    const { replica, season } = garden();
    const views = jobViews(replica, season(), "2027-05-20");
    const of = (state: string) => views.filter((v) => v.state === state).map((v) => v.job.title);
    expect(of("next")[0]).toBe("Lagerkohl pflanzen");
    expect(of("missed")).toContain("Zuckerschoten Satz 2 säen");
    expect(of("now")).toContain("Kürbis pflanzen");
    expect(views.some((v) => v.job.kind === "harvest")).toBe(false);
    expect(views).toHaveLength(72 - 16); // every job but the sixteen harvest windows
  });

  it("follows a tick, a job left out and a crop left out", () => {
    const { replica, seasonId, season, crop, open } = garden();
    const day = "2027-02-20";
    const sow = jobsOf(replica, seasonId, crop("lauch").id)[0];
    const tick = replica.create("hof_log", { season_id: seasonId, day, kind: "done", job_id: sow.id });
    expect(open(day)).not.toContain("Herbstlauch vorziehen");
    const view = jobViews(replica, season(), day).find((v) => v.job.id === sow.id)!;
    expect([view.state, view.entry?.id, view.crop?.name]).toEqual(["done", tick, "Lauch"]);
    replica.delete("hof_log", tick);
    expect(open(day)).toContain("Herbstlauch vorziehen");

    const beans = jobsOf(replica, seasonId, crop("dicke-bohnen").id)[0];
    replica.create("hof_log", { season_id: seasonId, day, kind: "skipped", job_id: beans.id });
    expect(jobViews(replica, season(), "2027-06-01").find((v) => v.job.id === beans.id)!.state).toBe("skipped");
    // ticked on a second phone as well: done counts
    replica.create("hof_log", { season_id: seasonId, day: "2027-02-22", kind: "done", job_id: beans.id });
    expect(jobViews(replica, season(), "2027-06-01").find((v) => v.job.id === beans.id)!.state).toBe("done");

    replica.put("hof_crops", crop("salat").id, { skipped: true });
    expect(jobViews(replica, season(), "2027-08-01").map((v) => v.job.title)).not.toContain("Salat Satz 6 säen");
    expect(open("2027-08-01")).toEqual(["Gründüngung einsäen"]);
  });

  it("moves with a late spring", () => {
    const { replica, seasonId, open } = garden();
    expect(open("2027-02-20")).toContain("Dicke Bohnen säen");
    replica.put("hof_seasons", seasonId, { shift_days: 14 });
    expect(open("2027-02-20")).not.toContain("Dicke Bohnen säen");
    expect(open("2027-03-03")).toContain("Dicke Bohnen säen");
  });

  it("keeps tender plants in until the last frost is over", () => {
    const { replica, seasonId, open } = garden();
    replica.put("hof_seasons", seasonId, { last_frost: "05-25" });
    expect(open("2027-05-20")).not.toContain("Kürbis pflanzen");
    expect(open("2027-05-26")).toContain("Kürbis pflanzen");
  });
});

describe("harvests", () => {
  it("lists the crops whose window is open", () => {
    const { replica, season, crop } = garden();
    const names = (day: string) => harvests(replica, season(), day).map((h) => h.crop.name);
    expect(names("2027-01-01")).toEqual([]);
    expect(names("2027-05-20")).toEqual(["Salat"]);
    expect(names("2027-07-05")).toEqual([
      "Dicke Bohnen", "Knoblauch", "Salat", "Frühkohl", "Zuckerschoten", "Karotten", "Kartoffeln", "Gurken",
    ]);
    // into the next year: leeks and sprouts are still there in February
    expect(names("2028-02-10")).toEqual(["Lauch", "Rosenkohl"]);
    replica.put("hof_crops", crop("lauch").id, { skipped: true });
    expect(names("2028-02-10")).toEqual(["Rosenkohl"]);
  });

  it("adds up what was brought in, a sum per unit", () => {
    const { replica, seasonId, crop } = garden();
    const potato = crop("kartoffeln").id;
    const add = (amount: number, unit: string) =>
      replica.create("hof_log", { season_id: seasonId, day: "2027-07-08", kind: "harvest", crop_id: potato, amount, unit });
    expect(harvested(replica, potato)).toEqual([]);
    add(3.2, "kg");
    add(11, "kg");
    add(0.1, "kg");
    add(2, "Eimer");
    expect(harvested(replica, potato)).toEqual([{ unit: "kg", amount: 14.3 }, { unit: "Eimer", amount: 2 }]);
  });
});

describe("the year as a picture", () => {
  it("puts a day in its half month", () => {
    expect([slotOf(2027, 0), slotOf(2027, 14), slotOf(2027, 15), slotOf(2027, 364)]).toEqual([0, 0, 1, 23]);
    expect(slotOf(2027, dayNumber(2027, "2027-05-16"))).toBe(9);
    expect([slotOf(2027, -5), slotOf(2027, 400)]).toEqual([0, 23]); // before and after the year
    expect([yearPosition(2027, 0), yearPosition(2027, 365), yearPosition(2027, 500)]).toEqual([0, 1, 1]);
  });

  it("counts the open jobs of each half month", () => {
    const { replica, season } = garden();
    const slots = workload(jobViews(replica, season(), "2027-01-01"), 2027);
    expect(slots).toHaveLength(24);
    expect(slots[0]).toEqual({ indoors: 0, outdoors: 0, care: 5 });
    const busiest = slots.map((s) => s.indoors + s.outdoors + s.care);
    expect(busiest.indexOf(Math.max(...busiest))).toBe(7); // the second half of April
  });

  it("draws the windows of one kind that touch as one bar", () => {
    const { replica, seasonId, season, crop } = garden();
    const bars = barsOf(season(), jobsOf(replica, seasonId, crop("salat").id));
    expect(bars.map((b) => b.kind)).toEqual(["indoors", "outdoors", "harvest"]); // twelve sets, three bars
    const leek = barsOf(season(), jobsOf(replica, seasonId, crop("lauch").id));
    expect(leek.map((b) => b.kind)).toEqual(["indoors", "outdoors", "outdoors", "harvest"]);
    const harvest = leek[3];
    expect(harvest.left + harvest.width).toBeCloseTo(1); // cut at the end of the year
  });
});

describe("words", () => {
  it("makes keys from names", () => {
    expect(slug("Frühe Karotten säen")).toBe("fruehe-karotten-saeen");
    expect(slug("  Süßkartoffel (2) ")).toBe("suesskartoffel-2");
    expect(slug("Crème brûlée")).toBe("creme-brulee");
    expect(slug("!!!")).toBe("x");
    expect(slug("a".repeat(80))).toHaveLength(60);
  });

  it("writes days and amounts as the language does", () => {
    expect(formatDay(2027, 46, "de")).toBe("16. Feb.");
    expect(formatDay(2027, 46, "en-GB")).toBe("16 Feb");
    expect(formatAmount(3.25, "de")).toBe("3,25");
    expect(formatAmount(12, "en")).toBe("12");
  });

  it("picks the season to show", () => {
    const { replica, seasonId } = garden();
    expect(seasonOn(replica, "2027-06-01")?.id).toBe(seasonId);
    expect(seasonOn(replica, "2028-01-10")?.id).toBe(seasonId); // no plan for 2028 yet: last year's
    expect(seasonOn(replica, "2026-11-01")?.id).toBe(seasonId); // planning ahead
    const next = replica.create("hof_seasons", { year: 2028, name: "2028" });
    expect(seasonOn(replica, "2028-01-10")?.id).toBe(next);
    expect(seasonOn(new Replica(), "2027-06-01")).toBeUndefined();
  });
});

describe("what last year's plan left open over the new year", () => {
  function twoYears() {
    const { replica, seasonId, season, crop } = garden();
    const cover = replica.create("hof_jobs", {
      season_id: seasonId, kind: "care", title: "Winterschutz prüfen", from: "12-01", to: "01-31",
    });
    const late = replica.create("hof_jobs", {
      season_id: seasonId, kind: "care", title: "Laub rechen", from: "12-01", to: "12-28",
    });
    const next = replica.create("hof_seasons", { year: 2028, name: "2028" });
    return { replica, seasonId, season, crop, cover, late, next: () => replica.get("hof_seasons", next)! };
  }

  it("is last year's season only while this year's is shown", () => {
    const { replica, seasonId, season, next } = twoYears();
    expect(seasonBefore(replica, next(), "2028-01-10")?.id).toBe(seasonId);
    expect(seasonBefore(replica, season(), "2028-01-10")).toBeUndefined(); // picked by hand: it is the one shown
    expect(seasonBefore(replica, next(), "2027-12-20")).toBeUndefined(); // planning ahead
    expect(carriedJobs(replica, season(), "2027-06-01")).toEqual([]);
  });

  it("keeps its jobs open, in the new season's days", () => {
    const { replica, seasonId, cover, next } = twoYears();
    const carried = carriedJobs(replica, next(), "2028-01-10");
    expect(carried.map((v) => [v.job.title, v.state])).toEqual([["Winterschutz prüfen", "now"]]);
    // 1 December 2027 is 31 days before 1 January 2028, and 31 January is day 30
    expect(carried[0].window).toEqual({ start: -31, end: 30 });
    expect(formatDay(2028, carried[0].window.start, "en-GB")).toBe("1 Dec");
    expect(carriedJobs(replica, next(), "2028-01-31")).toHaveLength(1);
    expect(carriedJobs(replica, next(), "2028-02-01")).toEqual([]);
    // a tick in the new year is the old season's, like its job, and counts
    replica.create("hof_log", { season_id: seasonId, day: "2028-01-10", kind: "done", job_id: cover });
    expect(carriedJobs(replica, next(), "2028-01-12").map((v) => v.state)).toEqual(["done"]);
  });

  it("still shows for a few days what December missed", () => {
    const { replica, next } = twoYears();
    const titles = (slack: number) => carriedJobs(replica, next(), "2028-01-03", slack).map((v) => `${v.job.title}: ${v.state}`);
    expect(titles(0)).toEqual(["Winterschutz prüfen: now"]);
    // "Laub rechen" ended six days ago, the plan's own "Rückblick schreiben" on 31 December
    expect(titles(10)).toEqual(["Rückblick schreiben: missed", "Laub rechen: missed", "Winterschutz prüfen: now"]);
    expect(titles(5)).toEqual(["Rückblick schreiben: missed", "Winterschutz prüfen: now"]);
    expect(titles(2)).toEqual(["Winterschutz prüfen: now"]);
  });

  it("keeps last year's harvests first, until their windows close", () => {
    const { replica, next } = twoYears();
    const salad = replica.create("hof_crops", { season_id: next().id, name: "Feldsalat", position: 0 });
    replica.create("hof_jobs", { season_id: next().id, crop_id: salad, kind: "harvest", from: "01-01", to: "02-28" });
    const ripe = harvests(replica, next(), "2028-01-10");
    expect(ripe.map((h) => h.crop.name)).toEqual(["Lauch", "Rosenkohl", "Feldsalat"]);
    expect(ripe[0].window.end).toBe(dayNumber(2028, "2028-03-31"));
    expect(harvests(replica, next(), "2028-03-15").map((h) => h.crop.name)).toEqual(["Lauch"]);
    expect(harvests(replica, next(), "2028-04-01")).toEqual([]);
  });
});

describe("a record made on this device, before the server answered", () => {
  it("has no fields it was not given, and still reads as having none", () => {
    const replica = new Replica();
    const season = replica.create("hof_seasons", { year: 2027, name: "Balkon" });
    const crop = replica.create("hof_crops", { season_id: season, name: "Tomaten" });
    const job = replica.create("hof_jobs", { season_id: season, crop_id: crop, kind: "outdoors", title: "Pflanzen", from: "05-16", to: "05-31" });
    expect(expected(replica.get("hof_crops", crop)!)).toBeUndefined();
    expect(jobViews(replica, replica.get("hof_seasons", season)!, "2027-05-20").map((v) => [v.job.id, v.state])).toEqual([[job, "now"]]);
    replica.create("hof_log", { season_id: season, day: "2027-08-01", kind: "harvest", crop_id: crop, amount: 2 });
    expect(harvested(replica, crop)).toEqual([{ unit: "", amount: 2 }]);
    replica.put("hof_crops", crop, { yield_min: 5, yield_unit: "kg" });
    expect(expected(replica.get("hof_crops", crop)!)).toEqual({ min: 5, max: 5, unit: "kg" });
    replica.put("hof_crops", crop, { yield_max: 8 });
    expect(expected(replica.get("hof_crops", crop)!)).toEqual({ min: 5, max: 8, unit: "kg" });
  });
});

describe("the cases the server shares (tests/fixtures/hof/due.json)", () => {
  it.each(cases.cases)("$name", (c) => {
    const { replica, seasonId, crop } = garden();
    // more jobs around the beds, in the plan's year
    for (const step of c.added ?? []) replica.create("hof_jobs", { season_id: seasonId, kind: "care", ...step });
    if (c.next_year) {
      // the plan once more, as the season after
      const again = { ...(plan as HofFile), id: "gartenplan-2028", season: plan.season + 1, name: "Gartenplan 2028" };
      applyImport(planImport(again, replica), replica, false);
    }
    if (c.season) replica.put("hof_seasons", seasonId, c.season);
    for (const key of c.skipped ?? []) replica.put("hof_crops", crop(key).id, { skipped: true });
    const job = ([cropKey, key]: (string | null)[]) =>
      replica.list("hof_jobs").find((j) => (j.crop_id ?? null) === (cropKey ? crop(cropKey).id : null) && j.key === key)!.id;
    for (const ref of c.done ?? []) replica.create("hof_log", { season_id: seasonId, day: c.today, kind: "done", job_id: job(ref) });
    for (const ref of c.left_out ?? []) replica.create("hof_log", { season_id: seasonId, day: c.today, kind: "skipped", job_id: job(ref) });
    const season = seasonOn(replica, c.today)!;
    expect(season.name).toBe(c.next_year ? "Gartenplan 2028" : "Gartenplan 2027");
    const open = [...carriedJobs(replica, season, c.today), ...jobViews(replica, season, c.today)]
      .filter((v) => v.state === "now")
      .map((v) => v.job.title);
    expect(open.sort()).toEqual(c.jobs);
    expect(harvests(replica, season, c.today).map((h) => h.crop.name)).toEqual(c.harvest);
  });
});
