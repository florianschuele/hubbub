/**
 * The Hof file: a season's plan as a file (docs/hof-file.md).
 *
 * Reading checks the file in full before anything is stored: its shape
 * against hof-file.schema.json, then what a schema cannot say (keys are
 * unique, references lead somewhere, plantings fit their bed). Importing
 * compares the file with what is there and makes ordinary operations of
 * the difference, so the server applies its own rules to every record.
 * Importing a file again changes what the first import created: a thing
 * is known by its `key`, a plan by the file's `id` and `season`.
 *
 * Everything in a file is stored: the crops with their steps, the jobs,
 * the notes, the plots with their areas, what grows where, and the groups
 * of animals with what comes round for them each year.
 */

import { cropsOf, expected, groupJobs, logOf, seasons, slug } from "./hof";
import { groupsOf, stayNow } from "./hof-animals";
import { areasOf, plotsOf } from "./hof-beds";
import { type HofShape, outlineOf, type Point, shapeOf } from "./hof-plan";
import { localToday } from "./recurrence";
import schema from "./hof-file.schema.json";
import { checkJson, type Problem, type ProblemCode } from "./json-check";
import type { Replica } from "./replica";
import type { Fields, HofAreaKind, HofCrop, HofJob, HofJobKind, HofSeason, HofShoppingItem } from "./types";
import { ulid } from "./ulid";

export interface FileStep {
  key: string;
  kind: HofJobKind;
  title?: string;
  from: string;
  to: string;
  note?: string;
  optional?: boolean;
  after_frost?: boolean;
}

export interface FileCrop {
  key: string;
  name: string;
  family?: string;
  spacing?: string;
  notes?: string;
  yield?: { min: number; max?: number; unit: string };
  steps?: FileStep[];
}

export interface FileJob {
  key: string;
  title: string;
  from: string;
  to: string;
  note?: string;
  shopping?: HofShoppingItem[];
}

export interface FileArea {
  key: string;
  name: string;
  kind: HofAreaKind;
  shape?: HofShape;
  parent?: string;
  label?: string;
  length_m?: number;
  width_m?: number;
  animals_from?: string;
  notes?: string;
}

export interface FilePlanting {
  crop?: string;
  label?: string;
  area: string;
  from_m?: number;
  to_m?: number;
  from: string;
  to: string;
  harvest_from?: string;
  amount?: string;
  notes?: string;
}

export interface FileAnimals {
  key: string;
  name: string;
  picture?: string;
  count?: number;
  unit?: string;
  areas?: string[];
  at?: string[];
  rotate_days?: number;
  notes?: string;
  steps?: FileStep[];
}

export interface HofFile {
  $schema?: string;
  format: "hubbub-hof";
  version: 1;
  id: string;
  name: string;
  season: number;
  language?: string;
  last_frost?: string;
  notes?: { title?: string; text: string }[];
  plots?: { key: string; name: string; notes?: string; outline?: Point[]; areas?: FileArea[] }[];
  crops?: FileCrop[];
  plantings?: FilePlanting[];
  jobs?: FileJob[];
  animals?: FileAnimals[];
}

export type FileProblemCode =
  | ProblemCode
  | "not_json"
  | "too_big"
  | "duplicate_key"
  | "unknown_ref"
  | "not_a_day"
  | "not_a_bed"
  | "beyond_bed"
  | "overlap"
  | "pair"
  | "shape"
  | "yield";
export type FileProblem = Problem<FileProblemCode>;

/** What a phone may send in one go, as for .ics files. */
export const MAX_FILE_BYTES = 240_000;

const DAYS_IN_MONTH = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];

/** Day of a common year, or null for a day that is none ("02-30"). */
function dayOfYear(day: string): number | null {
  const month = Number(day.slice(0, 2));
  const dom = Number(day.slice(3));
  if (dom > DAYS_IN_MONTH[month - 1]) return null;
  return DAYS_IN_MONTH.slice(0, month - 1).reduce((sum, days) => sum + days, 0) + dom - 1;
}

/** The days of a window; one that ends before it starts runs into the next year. */
function daysOf(from: number, to: number): [number, number][] {
  return to >= from ? [[from, to]] : [[from, 365], [366, 366 + to]];
}

const overlap = (a: [number, number][], b: [number, number][]) =>
  a.some(([a0, a1]) => b.some(([b0, b1]) => a0 <= b1 && b0 <= a1));

/** What hangs together across the file; the shape is the schema's business. */
function crossCheck(file: HofFile): FileProblem[] {
  const problems: FileProblem[] = [];
  const add = (path: string, code: FileProblemCode, detail?: string) =>
    problems.push(detail === undefined ? { path, code } : { path, code, detail });

  const unique = (items: { key: string }[] | undefined, path: string) => {
    const seen = new Set<string>();
    (items ?? []).forEach((item, index) => {
      if (seen.has(item.key)) add(`${path}[${index}].key`, "duplicate_key", item.key);
      seen.add(item.key);
    });
    return seen;
  };
  const window = (item: { from: string; to: string }, path: string): [number, number][] | null => {
    const from = dayOfYear(item.from);
    const to = dayOfYear(item.to);
    if (from === null) add(`${path}.from`, "not_a_day", item.from);
    if (to === null) add(`${path}.to`, "not_a_day", item.to);
    return from === null || to === null ? null : daysOf(from, to);
  };
  const day = (value: string | undefined, path: string) => {
    if (value !== undefined && dayOfYear(value) === null) add(path, "not_a_day", value);
  };
  const steps = (items: FileStep[] | undefined, path: string) => {
    unique(items, path);
    (items ?? []).forEach((step, index) => window(step, `${path}[${index}]`));
  };

  day(file.last_frost, "last_frost");

  unique(file.plots, "plots");
  const areas = new Map<string, FileArea & { plot: string }>();
  (file.plots ?? []).forEach((plot, p) =>
    (plot.areas ?? []).forEach((area, a) => {
      const path = `plots[${p}].areas[${a}]`;
      // area keys are shared by all plots: an animal group names them without its plot
      if (areas.has(area.key)) add(`${path}.key`, "duplicate_key", area.key);
      areas.set(area.key, { ...area, plot: plot.key });
      day(area.animals_from, `${path}.animals_from`);
      // a rectangle, a circle or an outline, and not two of them at once
      const forms = area.shape ? ["w", "radius", "points"].filter((name) => name in area.shape!).length : 1;
      if (forms !== 1) add(`${path}.shape`, "shape");
    }),
  );
  (file.plots ?? []).forEach((plot, p) =>
    (plot.areas ?? []).forEach((area, a) => {
      if (area.parent === undefined) return;
      const parent = areas.get(area.parent);
      // one level, as the server keeps it: in a block, and a block in nothing
      if (!parent || parent.plot !== plot.key || parent.kind !== "block" || area.kind === "block") {
        add(`plots[${p}].areas[${a}].parent`, "unknown_ref", area.parent);
      }
    }),
  );

  const crops = unique(file.crops, "crops");
  (file.crops ?? []).forEach((crop, index) => {
    steps(crop.steps, `crops[${index}].steps`);
    if (crop.yield?.max !== undefined && crop.yield.max < crop.yield.min) add(`crops[${index}].yield.max`, "yield");
  });

  const placed = new Map<string, { from: number; to: number; days: [number, number][] }[]>();
  (file.plantings ?? []).forEach((planting, index) => {
    const path = `plantings[${index}]`;
    if (planting.crop !== undefined && !crops.has(planting.crop)) add(`${path}.crop`, "unknown_ref", planting.crop);
    const days = window(planting, path);
    const area = areas.get(planting.area);
    if (!area) return add(`${path}.area`, "unknown_ref", planting.area);
    if (area.kind !== "bed") return add(`${path}.area`, "not_a_bed", planting.area);
    if ((planting.from_m === undefined) !== (planting.to_m === undefined)) return add(path, "pair");
    const from = planting.from_m ?? 0;
    const to = planting.to_m ?? area.length_m ?? Infinity;
    if (from >= to) return add(`${path}.to_m`, "beyond_bed");
    if (planting.to_m !== undefined && (area.length_m === undefined || to > area.length_m)) {
      return add(`${path}.to_m`, "beyond_bed", area.length_m === undefined ? undefined : String(area.length_m));
    }
    if (!days) return;
    if (planting.harvest_from !== undefined) {
      const harvest = dayOfYear(planting.harvest_from);
      if (harvest === null) add(`${path}.harvest_from`, "not_a_day", planting.harvest_from);
      else if (!overlap(days, [[harvest, harvest]]) && !overlap(days, [[harvest + 366, harvest + 366]])) {
        add(`${path}.harvest_from`, "range");
      }
    }
    const others = placed.get(planting.area) ?? [];
    if (others.some((other) => from < other.to && other.from < to && overlap(days, other.days))) {
      add(path, "overlap", planting.area);
    }
    placed.set(planting.area, [...others, { from, to, days }]);
  });

  unique(file.jobs, "jobs");
  (file.jobs ?? []).forEach((job, index) => window(job, `jobs[${index}]`));

  unique(file.animals, "animals");
  (file.animals ?? []).forEach((group, index) => {
    const path = `animals[${index}]`;
    for (const field of ["areas", "at"] as const) {
      (group[field] ?? []).forEach((key, i) => {
        if (!areas.has(key)) add(`${path}.${field}[${i}]`, "unknown_ref", key);
      });
    }
    (group.at ?? []).forEach((key, i) => {
      if (group.areas && !group.areas.includes(key)) add(`${path}.at[${i}]`, "unknown_ref", key);
    });
    if (group.rotate_days !== undefined && (group.areas ?? []).length < 2) add(`${path}.rotate_days`, "range");
    steps(group.steps, `${path}.steps`);
  });
  return problems;
}

export type ReadResult = { file: HofFile; problems: [] } | { file: undefined; problems: FileProblem[] };

/** Read a file's text: the plan, or what is wrong with it and where. */
export function readHofFile(text: string): ReadResult {
  if (new TextEncoder().encode(text).length > MAX_FILE_BYTES) {
    return { file: undefined, problems: [{ path: "", code: "too_big", detail: String(MAX_FILE_BYTES / 1000) }] };
  }
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    return { file: undefined, problems: [{ path: "", code: "not_json" }] };
  }
  const shape: FileProblem[] = checkJson(data, schema as Record<string, unknown>);
  if (shape.length) return { file: undefined, problems: shape };
  const file = data as HofFile;
  const problems = crossCheck(file);
  return problems.length ? { file: undefined, problems } : { file, problems: [] };
}

// ------------------------------------------------------------------ importing

type HofCollection =
  | "hof_seasons"
  | "hof_crops"
  | "hof_jobs"
  | "hof_log"
  | "hof_plots"
  | "hof_areas"
  | "hof_plantings"
  | "hof_groups"
  | "hof_moves";
/** The order the server accepts: what is pointed at before what points. */
const IMPORT_ORDER: HofCollection[] = [
  "hof_seasons",
  "hof_crops",
  "hof_plots",
  "hof_areas",
  "hof_plantings",
  "hof_groups",
  "hof_jobs",
  "hof_log",
  "hof_moves",
];

export interface Count {
  added: number;
  changed: number;
  same: number;
  /** imported before, no longer in the file */
  gone: number;
}

export interface ImportPlan {
  file: HofFile;
  /** the season the file was imported into before, if any */
  known: HofSeason | undefined;
  seasonId: string;
  /** what to write, in an order the server accepts (a crop before its jobs) */
  puts: { collection: HofCollection; id: string; fields: Fields }[];
  /** what an earlier import of this plan created and the file no longer has */
  gone: { collection: HofCollection; id: string }[];
  counts: { crops: Count; jobs: Count; notes: Count; areas: Count; plantings: Count; animals: Count };
}

const same = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

/**
 * What importing the file would do to what is there; nothing is written.
 * `today` is the day a group new to the household is put where the file
 * says it is.
 */
export function planImport(file: HofFile, replica: Replica, today: string = localToday()): ImportPlan {
  const known = seasons(replica).find((s) => s.plan === file.id && s.year === file.season);
  const seasonId = known?.id ?? ulid();
  const puts: ImportPlan["puts"] = [];
  const gone: ImportPlan["gone"] = [];
  const count = (): Count => ({ added: 0, changed: 0, same: 0, gone: 0 });
  const counts = { crops: count(), jobs: count(), notes: count(), areas: count(), plantings: count(), animals: count() };

  /** Write what differs; returns the record's id. */
  const put = (
    collection: HofCollection,
    existing: { id: string } | undefined,
    fields: Fields,
    tally?: Count,
    newId: string = ulid(),
  ): string => {
    const id = existing?.id ?? newId;
    const current = existing as unknown as Fields | undefined;
    const differs = Object.fromEntries(
      Object.entries(fields).filter(([name, value]) => !current || !same(current[name], value)),
    );
    if (!existing) {
      // a new record: only what it has (the server fills the rest with nothing)
      puts.push({ collection, id, fields: Object.fromEntries(Object.entries(fields).filter(([, v]) => v !== null)) });
      if (tally) tally.added++;
    } else if (Object.keys(differs).length) {
      puts.push({ collection, id, fields: differs });
      // a thing that only moved up because another left the file did not change
      if (tally) tally[Object.keys(differs).some((name) => name !== "position") ? "changed" : "same"]++;
    } else if (tally) tally.same++;
    return id;
  };

  put(
    "hof_seasons",
    known,
    { year: file.season, name: file.name, plan: file.id, last_frost: file.last_frost ?? null },
    undefined,
    seasonId,
  );

  const crops = known ? cropsOf(replica, known.id) : [];
  const seenCrops = new Set<string>();
  const cropIds = new Map<string, string>();
  const seenJobs = new Set<string>();
  const allJobs = known ? replica.list("hof_jobs").filter((j) => j.season_id === known.id) : [];

  (file.crops ?? []).forEach((crop, position) => {
    const existing = crops.find((c) => c.key === crop.key);
    const cropId = put(
      "hof_crops",
      existing,
      {
        season_id: seasonId,
        key: crop.key,
        name: crop.name,
        family: crop.family ?? null,
        spacing: crop.spacing ?? null,
        notes: crop.notes ?? null,
        yield_min: crop.yield?.min ?? null,
        yield_max: crop.yield?.max ?? null,
        yield_unit: crop.yield?.unit ?? null,
        position,
      },
      counts.crops,
    );
    seenCrops.add(cropId);
    cropIds.set(crop.key, cropId);
    const jobs = existing ? allJobs.filter((j) => j.crop_id === existing.id) : [];
    (crop.steps ?? []).forEach((step, index) => {
      const jobId = put(
        "hof_jobs",
        jobs.find((j) => j.key === step.key),
        {
          season_id: seasonId,
          crop_id: cropId,
          key: step.key,
          kind: step.kind,
          title: step.title ?? null,
          from: step.from,
          to: step.to,
          note: step.note ?? null,
          optional: step.optional ?? null,
          after_frost: step.after_frost ?? null,
          shopping: null,
          position: index,
        },
        counts.jobs,
      );
      seenJobs.add(jobId);
    });
  });

  const around = allJobs.filter((j) => !j.crop_id && !j.group_id);
  (file.jobs ?? []).forEach((job, position) => {
    const jobId = put(
      "hof_jobs",
      around.find((j) => j.key === job.key),
      {
        season_id: seasonId,
        crop_id: null,
        key: job.key,
        kind: "care",
        title: job.title,
        from: job.from,
        to: job.to,
        note: job.note ?? null,
        optional: null,
        after_frost: null,
        shopping: job.shopping?.length ? job.shopping : null,
        position,
      },
      counts.jobs,
    );
    seenJobs.add(jobId);
  });

  const notes = known ? logOf(replica, known.id).filter((e) => e.kind === "plan") : [];
  const seenNotes = new Set<string>();
  (file.notes ?? []).forEach((note, index) => {
    const key = `plan-${index + 1}`;
    seenNotes.add(
      put(
        "hof_log",
        notes.find((n) => n.key === key),
        {
          season_id: seasonId,
          day: `${file.season}-01-01`,
          kind: "plan",
          key,
          title: note.title ?? null,
          text: note.text,
        },
        counts.notes,
      ),
    );
  });

  // Plots and their areas are the household's, not a season's: they are
  // found by their key whatever season a file is for. An area is looked for
  // on its plot (the server keeps it there).
  const plots = plotsOf(replica);
  const areaIds = new Map<string, string>();
  const seenAreas = new Set<string>();
  const filePlots = new Set<string>();
  (file.plots ?? []).forEach((plot, position) => {
    const existing = plots.find((p) => p.key === plot.key);
    const plotId = put("hof_plots", existing, {
      key: plot.key,
      name: plot.name,
      notes: plot.notes ?? null,
      outline: plot.outline ?? null,
      position,
    });
    filePlots.add(plotId);
    const known = existing ? areasOf(replica, existing.id) : [];
    const areas = (plot.areas ?? []).map((area, index) => ({ area, index }));
    // a block before the beds in it; what was a block and is none any more, after they have left it
    const was = (key: string) => known.find((a) => a.key === key)?.kind;
    const turn = ({ area }: { area: FileArea }) =>
      area.kind === "block" ? 0 : was(area.key) === "block" ? 2 : 1;
    for (const { area, index } of [...areas].sort((a, b) => turn(a) - turn(b))) {
      const areaId = put(
        "hof_areas",
        known.find((a) => a.key === area.key),
        {
          plot_id: plotId,
          key: area.key,
          name: area.name,
          kind: area.kind,
          parent_id: area.parent ? (areaIds.get(area.parent) ?? null) : null,
          label: area.label ?? null,
          length_m: area.length_m ?? null,
          width_m: area.width_m ?? null,
          shape: area.shape ?? null,
          animals_from: area.animals_from ?? null,
          notes: area.notes ?? null,
          position: index,
        },
        counts.areas,
      );
      areaIds.set(area.key, areaId);
      seenAreas.add(areaId);
    }
    for (const area of known) {
      if (area.key && !seenAreas.has(area.id)) {
        counts.areas.gone++;
        // a bed of a block that goes is deleted with it
        if (!area.parent_id || seenAreas.has(area.parent_id)) gone.push({ collection: "hof_areas", id: area.id });
      }
    }
  });

  // A planting has no key: it is known by its bed, where it starts along it and when.
  const planted = known ? replica.list("hof_plantings").filter((p) => p.season_id === known.id) : [];
  const seenPlantings = new Set<string>();
  for (const planting of file.plantings ?? []) {
    const areaId = areaIds.get(planting.area)!;
    seenPlantings.add(
      put(
        "hof_plantings",
        planted.find(
          (p) =>
            p.area_id === areaId &&
            (p.from_m ?? null) === (planting.from_m ?? null) &&
            p.from === planting.from &&
            !seenPlantings.has(p.id),
        ),
        {
          season_id: seasonId,
          area_id: areaId,
          crop_id: planting.crop ? (cropIds.get(planting.crop) ?? null) : null,
          label: planting.label ?? null,
          from_m: planting.from_m ?? null,
          to_m: planting.to_m ?? null,
          from: planting.from,
          to: planting.to,
          harvest_from: planting.harvest_from ?? null,
          amount: planting.amount ?? null,
          notes: planting.notes ?? null,
          plan: file.id,
        },
        counts.plantings,
      ),
    );
  }
  for (const planting of planted) {
    // only what an import of this plan put there; a planting made by hand stays
    if (planting.plan === file.id && !seenPlantings.has(planting.id)) {
      counts.plantings.gone++;
      gone.push({ collection: "hof_plantings", id: planting.id });
    }
  }

  // Groups of animals are the household's too. What comes round for a group
  // each year is a job of this season about it. A group that is nowhere yet
  // is put where the file says it is; one that is somewhere stays there.
  const groups = groupsOf(replica);
  const seenGroups = new Set<string>();
  (file.animals ?? []).forEach((animals, position) => {
    const existing = groups.find((g) => g.key === animals.key);
    const areas = (keys: string[] | undefined) => (keys ?? []).map((key) => areaIds.get(key)!).filter(Boolean);
    const groupId = put(
      "hof_groups",
      existing,
      {
        key: animals.key,
        name: animals.name,
        picture: animals.picture ?? null,
        count: animals.count ?? null,
        unit: animals.unit ?? null,
        areas: animals.areas?.length ? areas(animals.areas) : null,
        rotate_days: animals.rotate_days ?? null,
        notes: animals.notes ?? null,
        position,
      },
      counts.animals,
    );
    seenGroups.add(groupId);
    const jobs = existing ? allJobs.filter((j) => j.group_id === existing.id) : [];
    (animals.steps ?? []).forEach((step, index) => {
      seenJobs.add(
        put(
          "hof_jobs",
          jobs.find((j) => j.key === step.key),
          {
            season_id: seasonId,
            crop_id: null,
            group_id: groupId,
            key: step.key,
            kind: step.kind,
            title: step.title ?? null,
            from: step.from,
            to: step.to,
            note: step.note ?? null,
            optional: step.optional ?? null,
            after_frost: step.after_frost ?? null,
            shopping: null,
            position: index,
          },
          counts.jobs,
        ),
      );
    });
    if (animals.at?.length && !(existing && stayNow(replica, existing.id, today))) {
      puts.push({ collection: "hof_moves", id: ulid(), fields: { group_id: groupId, day: today, areas: areas(animals.at) } });
    }
  });
  if (file.animals) {
    for (const group of groups) {
      if (group.key && !seenGroups.has(group.id)) {
        gone.push({ collection: "hof_groups", id: group.id });
        counts.animals.gone++;
      }
    }
  }

  // Only what came from a file (it has a key) can be missing from one:
  // what was added by hand in the app is the household's own.
  for (const crop of crops) {
    if (crop.key && !seenCrops.has(crop.id)) {
      gone.push({ collection: "hof_crops", id: crop.id });
      counts.crops.gone++;
    }
  }
  for (const job of allJobs) {
    if (!job.key || seenJobs.has(job.id)) continue;
    // a file that says nothing about animals says nothing about their jobs
    if (job.group_id && !file.animals) continue;
    counts.jobs.gone++;
    // a job of a crop or a group that goes is deleted with it
    const holder = job.crop_id ? seenCrops.has(job.crop_id) : job.group_id ? seenGroups.has(job.group_id) : true;
    if (holder) gone.push({ collection: "hof_jobs", id: job.id });
  }
  for (const note of notes) {
    if (note.key && !seenNotes.has(note.id)) {
      gone.push({ collection: "hof_log", id: note.id });
      counts.notes.gone++;
    }
  }

  return {
    file,
    known,
    seasonId,
    puts,
    gone,
    counts,
  };
}

/**
 * Crop rotation in a file: within each block (or among the beds of a plot
 * that lie in none) every planting moves one bed on, and the last bed's
 * come round to the first.
 */
export function rotateBeds(file: HofFile): HofFile {
  const next = new Map<string, string>();
  for (const plot of file.plots ?? []) {
    const groups = new Map<string, string[]>();
    for (const area of plot.areas ?? []) {
      if (area.kind !== "bed") continue;
      const group = area.parent ?? "";
      groups.set(group, [...(groups.get(group) ?? []), area.key]);
    }
    for (const beds of groups.values()) beds.forEach((bed, index) => next.set(bed, beds[(index + 1) % beds.length]));
  }
  return {
    ...file,
    plantings: file.plantings?.map((planting) => ({ ...planting, area: next.get(planting.area) ?? planting.area })),
  };
}

/** Whether importing would change anything. */
export const changesAnything = (plan: ImportPlan) => plan.puts.length > 0 || plan.gone.length > 0;

/** Do what `planImport` said; returns the season's id. */
export function applyImport(plan: ImportPlan, replica: Replica, removeGone: boolean): string {
  for (const collection of IMPORT_ORDER) {
    replica.putMany(
      collection,
      plan.puts.filter((p) => p.collection === collection).map((p) => [p.id, p.fields]),
    );
  }
  if (removeGone) for (const { collection, id } of plan.gone) replica.delete(collection, id);
  return plan.seasonId;
}

// ------------------------------------------------------------------ exporting

/** Keys for things that have none yet, unique among their neighbors. */
function keyer() {
  const used = new Set<string>();
  return (key: string | null, name: string): string => {
    let candidate = key ?? slug(name);
    for (let n = 2; used.has(candidate); n++) candidate = `${(key ?? slug(name)).slice(0, 58)}-${n}`;
    used.add(candidate);
    return candidate;
  };
}

/** A crop's jobs (or, without a crop, those around the beds) in the plan's own order. */
function planJobs(replica: Replica, seasonId: string, cropId: string | null): HofJob[] {
  return replica
    .list("hof_jobs")
    .filter((j) => j.season_id === seasonId && (j.crop_id ?? null) === cropId && !j.group_id)
    .sort((a, b) => (a.position ?? 0) - (b.position ?? 0) || a.from.localeCompare(b.from) || a.id.localeCompare(b.id));
}

function plannedYield(crop: HofCrop): FileCrop["yield"] {
  const plan = expected(crop);
  if (!plan || !plan.unit) return undefined;
  return plan.max === plan.min ? { min: plan.min, unit: plan.unit } : plan;
}

/** Drop what is empty, so the file has no `"note": null`. */
const compact = <T extends object>(value: T): T =>
  Object.fromEntries(Object.entries(value).filter(([, v]) => v !== null && v !== undefined && v !== false)) as T;

/**
 * A season as a file: what `planImport` reads back to the same records.
 * `today` decides where each group of animals "is".
 */
export function exportHofFile(replica: Replica, season: HofSeason, today: string = localToday()): HofFile {
  const cropKey = keyer();
  const cropKeys = new Map<string, string>();
  const crops: FileCrop[] = cropsOf(replica, season.id).map((crop) => {
    const stepKey = keyer();
    const steps: FileStep[] = planJobs(replica, season.id, crop.id).map((job) =>
      compact({
        key: stepKey(job.key, job.title ?? job.kind),
        kind: job.kind,
        title: job.title ?? (job.kind === "harvest" ? undefined : job.kind),
        from: job.from,
        to: job.to,
        note: job.note ?? undefined,
        optional: job.optional ?? undefined,
        after_frost: job.after_frost ?? undefined,
      }),
    );
    const key = cropKey(crop.key, crop.name);
    cropKeys.set(crop.id, key);
    return compact({
      key,
      name: crop.name,
      family: crop.family ?? undefined,
      spacing: crop.spacing ?? undefined,
      notes: crop.notes ?? undefined,
      yield: plannedYield(crop),
      steps: steps.length ? steps : undefined,
    });
  });
  const jobKey = keyer();
  const jobs: FileJob[] = planJobs(replica, season.id, null).map((job) =>
    compact({
      key: jobKey(job.key, job.title ?? "job"),
      title: job.title ?? job.kind,
      from: job.from,
      to: job.to,
      note: job.note ?? undefined,
      shopping: job.shopping?.length
        ? job.shopping.map((item) => compact({ name: item.name, quantity: item.quantity ?? undefined }))
        : undefined,
    }),
  );
  const notes = logOf(replica, season.id)
    .filter((entry) => entry.kind === "plan" && entry.text)
    .sort((a, b) => (a.key ?? "").localeCompare(b.key ?? "", undefined, { numeric: true }))
    .map((entry) => compact({ title: entry.title ?? undefined, text: entry.text as string }));
  // the plots with all their areas (they are the household's), and this season's plantings
  const plotKey = keyer();
  const areaKey = keyer();
  const areaKeys = new Map<string, string>();
  const plots = plotsOf(replica).map((plot) => {
    const areas = areasOf(replica, plot.id);
    for (const area of areas) areaKeys.set(area.id, areaKey(area.key, area.name));
    return compact({
      key: plotKey(plot.key, plot.name),
      name: plot.name,
      notes: plot.notes ?? undefined,
      outline: outlineOf(plot),
      areas: areas.length
        ? areas.map((area): FileArea =>
            compact({
              key: areaKeys.get(area.id)!,
              name: area.name,
              kind: area.kind,
              parent: area.parent_id ? areaKeys.get(area.parent_id) : undefined,
              label: area.label ?? undefined,
              length_m: area.length_m ?? undefined,
              width_m: area.width_m ?? undefined,
              shape: shapeOf(area),
              notes: area.notes ?? undefined,
              animals_from: area.animals_from ?? undefined,
            }),
          )
        : undefined,
    });
  });
  const plantings: FilePlanting[] = replica
    .list("hof_plantings")
    .filter((p) => p.season_id === season.id && areaKeys.has(p.area_id))
    .sort(
      (a, b) =>
        [...areaKeys.keys()].indexOf(a.area_id) - [...areaKeys.keys()].indexOf(b.area_id) ||
        a.from.localeCompare(b.from) ||
        (a.from_m ?? 0) - (b.from_m ?? 0),
    )
    .map((p) =>
      compact({
        crop: p.crop_id ? cropKeys.get(p.crop_id) : undefined,
        label: p.label ?? (p.crop_id ? undefined : "?"),
        area: areaKeys.get(p.area_id)!,
        from_m: p.from_m ?? undefined,
        to_m: p.to_m ?? undefined,
        from: p.from,
        to: p.to,
        harvest_from: p.harvest_from ?? undefined,
        amount: p.amount ?? undefined,
        notes: p.notes ?? undefined,
      }),
    );
  const groupKey = keyer();
  const keysOf = (ids: string[] | null | undefined) => (ids ?? []).map((id) => areaKeys.get(id)).filter((key): key is string => !!key);
  const animals: FileAnimals[] = groupsOf(replica).map((group) => {
    const stepKey = keyer();
    const steps: FileStep[] = groupJobs(replica, season.id, group.id)
      .sort((a, b) => (a.position ?? 0) - (b.position ?? 0) || a.from.localeCompare(b.from))
      .map((job) =>
        compact({
          key: stepKey(job.key, job.title ?? job.kind),
          kind: job.kind,
          title: job.title ?? (job.kind === "harvest" ? undefined : job.kind),
          from: job.from,
          to: job.to,
          note: job.note ?? undefined,
          optional: job.optional ?? undefined,
          after_frost: job.after_frost ?? undefined,
        }),
      );
    const areas = keysOf(group.areas);
    const at = keysOf(stayNow(replica, group.id, today)?.areas).filter((key) => !areas.length || areas.includes(key));
    return compact({
      key: groupKey(group.key, group.name),
      name: group.name,
      picture: group.picture ?? undefined,
      count: group.count ?? undefined,
      unit: group.unit ?? undefined,
      areas: areas.length ? areas : undefined,
      at: at.length ? at : undefined,
      rotate_days: areas.length >= 2 ? (group.rotate_days ?? undefined) : undefined,
      notes: group.notes ?? undefined,
      steps: steps.length ? steps : undefined,
    });
  });
  return compact({
    format: "hubbub-hof" as const,
    version: 1 as const,
    id: season.plan ?? slug(season.name),
    name: season.name,
    season: season.year,
    last_frost: season.last_frost ?? undefined,
    notes: notes.length ? notes : undefined,
    plots: plots.length ? plots : undefined,
    crops: crops.length ? crops : undefined,
    plantings: plantings.length ? plantings : undefined,
    jobs: jobs.length ? jobs : undefined,
    animals: animals.length ? animals : undefined,
  });
}
