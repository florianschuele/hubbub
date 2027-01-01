/**
 * The Hof: what is due in the garden, worked out from the plan.
 *
 * A season's crops have jobs, each with a window ("sow indoors from 02-16
 * to 03-31"). Nothing about what is due is stored: every view asks here,
 * with today's date. A crop that is left out, a window that is moved or a
 * late spring changes the answer at once, and nothing has to be cleaned up.
 * Only what happened is stored, in the log: jobs ticked off or left out,
 * harvests, notes.
 *
 * Days are counted within a season: 0 is 1 January of its year. A window
 * that runs into the next year simply ends after day 364.
 *
 * A year's plan does not end its work on 31 December. While this year's
 * season is shown, what last year's left open over the new year (leeks to
 * harvest until March) is still asked for: see `carriedJobs` and `harvests`.
 * The server reckons the same way (domain/hof.py).
 */

import type { Replica } from "./replica";
import type { HofCrop, HofGroup, HofJob, HofJobKind, HofLog, HofSeason } from "./types";

const DAY_MS = 86_400_000;

/** The day of a date ("2027-02-16") within the season of `year`. */
export function dayNumber(year: number, iso: string): number {
  const at = Date.UTC(Number(iso.slice(0, 4)), Number(iso.slice(5, 7)) - 1, Number(iso.slice(8, 10)));
  return Math.round((at - Date.UTC(year, 0, 1)) / DAY_MS);
}

/** The date of a day of the season. */
export function dateOf(year: number, day: number): string {
  return new Date(Date.UTC(year, 0, 1) + day * DAY_MS).toISOString().slice(0, 10);
}

/** "MM-DD" of a date. */
export const monthDay = (iso: string): string => iso.slice(5, 10);

export interface Window {
  start: number;
  /** the last day, included */
  end: number;
}

type SeasonTimes = Pick<HofSeason, "year" | "last_frost" | "shift_days">;
type JobTimes = Pick<HofJob, "from" | "to" | "after_frost">;

/**
 * When a job can be done this season.
 *
 * A late spring (`shift_days`) moves what starts before July. A job marked
 * `after_frost` does not start before the day after `last_frost`.
 */
export function windowOf(season: SeasonTimes, job: JobTimes): Window {
  const { year } = season;
  let start = dayNumber(year, `${year}-${job.from}`);
  let end = dayNumber(year, `${year}-${job.to}`);
  if (end < start) end = dayNumber(year, `${year + 1}-${job.to}`);
  if (Number(job.from.slice(0, 2)) < 7) {
    start += season.shift_days ?? 0;
    end += season.shift_days ?? 0;
  }
  if (job.after_frost && season.last_frost) {
    const frost = dayNumber(year, `${year}-${season.last_frost}`) + 1;
    if (frost > start) start = Math.min(frost, end);
  }
  return { start, end };
}

/** The seasons, the newest year first. */
export function seasons(replica: Replica): HofSeason[] {
  return replica
    .list("hof_seasons")
    .sort((a, b) => b.year - a.year || a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id));
}

/** The season to show on a day: this year's, else the last one before, else the next. */
export function seasonOn(replica: Replica, today: string): HofSeason | undefined {
  const year = Number(today.slice(0, 4));
  const all = seasons(replica);
  return all.find((s) => s.year === year) ?? all.find((s) => s.year < year) ?? all[all.length - 1];
}

/**
 * Last year's season, while `season` is this year's: its windows that ran
 * over the new year are still open.
 */
export function seasonBefore(replica: Replica, season: HofSeason, today: string): HofSeason | undefined {
  if (season.year !== Number(today.slice(0, 4))) return undefined;
  return seasons(replica).find((s) => s.year === season.year - 1);
}

/** A window of the season before, counted in the days of `year`: it starts before day 0. */
function carriedWindow(before: HofSeason, year: number, window: Window): Window {
  const shift = dayNumber(before.year, `${year}-01-01`);
  return { start: window.start - shift, end: window.end - shift };
}

const byPosition = <T extends { position: number | null; created_at: string; id: string }>(a: T, b: T) =>
  (a.position ?? 0) - (b.position ?? 0) || a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id);

/** A season's crops, in the plan's order. */
export function cropsOf(replica: Replica, seasonId: string): HofCrop[] {
  return replica
    .list("hof_crops")
    .filter((c) => c.season_id === seasonId)
    .sort(byPosition);
}

/**
 * A crop's jobs, by their window; without a crop the jobs around the beds,
 * which are about no crop and no animals either.
 */
export function jobsOf(replica: Replica, seasonId: string, cropId: string | null): HofJob[] {
  return replica
    .list("hof_jobs")
    .filter((j) => j.season_id === seasonId && (j.crop_id ?? null) === cropId && !j.group_id)
    .sort((a, b) => a.from.localeCompare(b.from) || byPosition(a, b));
}

/** What comes round this season for a group of animals, by its window. */
export function groupJobs(replica: Replica, seasonId: string, groupId: string): HofJob[] {
  return replica
    .list("hof_jobs")
    .filter((j) => j.season_id === seasonId && j.group_id === groupId)
    .sort((a, b) => a.from.localeCompare(b.from) || byPosition(a, b));
}

export type JobState = "done" | "skipped" | "now" | "next" | "missed";

export interface JobView {
  job: HofJob;
  /** undefined: a job around the beds, or about animals */
  crop: HofCrop | undefined;
  /** the animals the job is about, if it is */
  group: HofGroup | undefined;
  window: Window;
  state: JobState;
  /** the tick or the "left out", if there is one */
  entry: HofLog | undefined;
}

/**
 * Every job to tick off this season with where it stands today: done or
 * left out (the log says so), open now, still to come, or its window gone.
 * Harvest windows are not among them (see `harvests`), nor the jobs of a
 * crop that is left out.
 */
export function jobViews(replica: Replica, season: HofSeason, today: string): JobView[] {
  const now = dayNumber(season.year, today);
  const crops = new Map(replica.list("hof_crops").map((c) => [c.id, c]));
  const groups = new Map(replica.list("hof_groups").map((g) => [g.id, g]));
  const marks = new Map<string, HofLog>();
  for (const entry of replica.list("hof_log")) {
    if (entry.season_id !== season.id || !entry.job_id) continue;
    if (entry.kind !== "done" && entry.kind !== "skipped") continue;
    const known = marks.get(entry.job_id);
    // two phones ticked the same job: the tick counts, and of two the first
    if (!known || (known.kind !== "done" && entry.kind === "done") || (known.kind === entry.kind && entry.day < known.day)) {
      marks.set(entry.job_id, entry);
    }
  }
  const views: JobView[] = [];
  for (const job of replica.list("hof_jobs")) {
    if (job.season_id !== season.id || job.kind === "harvest") continue;
    const crop = job.crop_id ? crops.get(job.crop_id) : undefined;
    if (job.crop_id && (!crop || crop.skipped)) continue;
    const group = job.group_id ? groups.get(job.group_id) : undefined;
    if (job.group_id && !group) continue;
    const window = windowOf(season, job);
    const entry = marks.get(job.id);
    const state: JobState = entry
      ? (entry.kind as "done" | "skipped")
      : now < window.start
        ? "next"
        : now <= window.end
          ? "now"
          : "missed";
    views.push({ job, crop, group, window, state, entry });
  }
  // by window, and within one window in the plan's order: its crops first, then the jobs around
  const place = (view: JobView) => view.crop?.position ?? Number.MAX_SAFE_INTEGER;
  return views.sort(
    (a, b) =>
      a.window.start - b.window.start ||
      a.window.end - b.window.end ||
      place(a) - place(b) ||
      byPosition(a.job, b.job),
  );
}

/**
 * What the season before still asks for: its jobs whose windows ran over
 * the new year and are not over today, with where they stand (open, done,
 * left out). With `slack`, also those that ended so many days ago, which
 * at the turn of the year are December's. The windows are counted in the
 * days of `season`, like its own, so one that began last December starts
 * before day 0. Their ticks belong to the season before, like the jobs.
 */
export function carriedJobs(replica: Replica, season: HofSeason, today: string, slack = 0): JobView[] {
  const before = seasonBefore(replica, season, today);
  if (!before) return [];
  const now = dayNumber(season.year, today);
  return jobViews(replica, before, today)
    .map((view) => ({ ...view, window: carriedWindow(before, season.year, view.window) }))
    .filter((view) => view.window.end >= now - slack);
}

export interface HarvestView {
  job: HofJob;
  crop: HofCrop;
  window: Window;
}

/**
 * The crops whose harvest window is open today: first what the season
 * before left standing over the new year, then this season's. All windows
 * are counted in the days of `season`.
 */
export function harvests(replica: Replica, season: HofSeason, today: string): HarvestView[] {
  const now = dayNumber(season.year, today);
  const before = seasonBefore(replica, season, today);
  const open: HarvestView[] = [];
  for (const of of before ? [before, season] : [season]) {
    const crops = new Map(cropsOf(replica, of.id).map((c) => [c.id, c]));
    const order = [...crops.keys()];
    const ripe: HarvestView[] = [];
    for (const job of replica.list("hof_jobs")) {
      if (job.season_id !== of.id || job.kind !== "harvest" || !job.crop_id) continue;
      const crop = crops.get(job.crop_id);
      if (!crop || crop.skipped) continue;
      const own = windowOf(of, job);
      const window = of === season ? own : carriedWindow(of, season.year, own);
      if (window.start <= now && now <= window.end) ripe.push({ job, crop, window });
    }
    open.push(...ripe.sort((a, b) => order.indexOf(a.crop.id) - order.indexOf(b.crop.id)));
  }
  return open;
}

export interface Amount {
  amount: number;
  unit: string;
}

/** What was harvested of a crop so far, a sum per unit. */
export function harvested(replica: Replica, cropId: string): Amount[] {
  const sums = new Map<string, number>();
  for (const entry of replica.list("hof_log")) {
    // a record made on this device has no fields it was not given, until the server answers
    if (entry.kind !== "harvest" || entry.crop_id !== cropId || typeof entry.amount !== "number") continue;
    const unit = entry.unit ?? "";
    sums.set(unit, (sums.get(unit) ?? 0) + entry.amount);
  }
  return [...sums].map(([unit, amount]) => ({ unit, amount: Math.round(amount * 100) / 100 }));
}

/** A season's log, the newest day first. */
export function logOf(replica: Replica, seasonId: string): HofLog[] {
  return replica
    .list("hof_log")
    .filter((e) => e.season_id === seasonId)
    .sort((a, b) => b.day.localeCompare(a.day) || b.created_at.localeCompare(a.created_at) || b.id.localeCompare(a.id));
}

// ------------------------------------------------------------------ the year as a picture

/** The year in half months: 0 is the first half of January, 23 the second of December. */
export const SLOTS = 24;

/** The half month a day of the season falls in (clamped to the season's year). */
export function slotOf(year: number, day: number): number {
  const last = dayNumber(year, `${year}-12-31`);
  const iso = dateOf(year, Math.max(0, Math.min(last, day)));
  return (Number(iso.slice(5, 7)) - 1) * 2 + (Number(iso.slice(8, 10)) > 15 ? 1 : 0);
}

/** Where a day lies in the year, from 0 (1 January) to 1 (the end of 31 December). */
export function yearPosition(year: number, day: number): number {
  const days = dayNumber(year, `${year + 1}-01-01`);
  return Math.max(0, Math.min(1, day / days));
}

export type Workload = Record<Exclude<HofJobKind, "harvest">, number>;

/** How many jobs are open in each half month: the year's work at a glance. */
export function workload(views: JobView[], year: number): Workload[] {
  const slots: Workload[] = Array.from({ length: SLOTS }, () => ({ indoors: 0, outdoors: 0, care: 0 }));
  for (const { job, window } of views) {
    if (job.kind === "harvest") continue;
    for (let slot = slotOf(year, window.start); slot <= slotOf(year, window.end); slot++) slots[slot][job.kind]++;
  }
  return slots;
}

export interface Bar {
  kind: HofJobKind;
  /** fractions of the year */
  left: number;
  width: number;
}

/** A crop's windows as bars across the year; windows of one kind that touch become one bar. */
export function barsOf(season: SeasonTimes, jobs: HofJob[]): Bar[] {
  const bars: Bar[] = [];
  for (const kind of ["indoors", "outdoors", "care", "harvest"] as HofJobKind[]) {
    const windows = jobs
      .filter((job) => job.kind === kind)
      .map((job) => windowOf(season, job))
      .sort((a, b) => a.start - b.start);
    const merged: Window[] = [];
    for (const window of windows) {
      const last = merged[merged.length - 1];
      if (last && window.start <= last.end + 1) last.end = Math.max(last.end, window.end);
      else merged.push({ ...window });
    }
    for (const window of merged) {
      const left = yearPosition(season.year, window.start);
      bars.push({ kind, left, width: yearPosition(season.year, window.end + 1) - left });
    }
  }
  return bars;
}

// ------------------------------------------------------------------ words

/** "16 Feb" for a day of the season. */
export function formatDay(year: number, day: number, locale: string | undefined): string {
  return new Intl.DateTimeFormat(locale, { day: "numeric", month: "short", timeZone: "UTC" }).format(
    new Date(Date.UTC(year, 0, 1) + day * DAY_MS),
  );
}

/**
 * What the plan expects of a crop, or undefined if it says nothing. (Not
 * just `yield_min !== null`: a crop made on this device has no fields it
 * was not given, until the server answers.)
 */
export function expected(crop: HofCrop): { min: number; max: number; unit: string } | undefined {
  if (typeof crop.yield_min !== "number") return undefined;
  const max = typeof crop.yield_max === "number" ? crop.yield_max : crop.yield_min;
  return { min: crop.yield_min, max, unit: crop.yield_unit ?? "" };
}

/** A number as people write it: "3,2" in German. */
export function formatAmount(amount: number, locale: string | undefined): string {
  return new Intl.NumberFormat(locale, { maximumFractionDigits: 2 }).format(amount);
}

/** What a Hof file calls a thing: lower-case letters, digits and hyphens. */
export function slug(text: string): string {
  const replaced = text
    .toLowerCase()
    .replace(/ä/g, "ae")
    .replace(/ö/g, "oe")
    .replace(/ü/g, "ue")
    .replace(/ß/g, "ss")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60)
    .replace(/-+$/, "");
  return replaced || "x";
}
