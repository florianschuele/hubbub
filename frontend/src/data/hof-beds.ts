/**
 * The Hof's beds: what is in the ground, where and when.
 *
 * Plots and their areas stay from season to season; a planting puts a crop
 * into a bed for one season, along a stretch of it ("from 3.5 m to 5 m")
 * and for a time. What a bed looks like on a day is worked out from the
 * plantings, like everything else in the Hof.
 */

import { dayNumber, type Window, windowOf } from "./hof";
import type { Replica } from "./replica";
import type { HofArea, HofCrop, HofJob, HofPlanting, HofPlot, HofSeason } from "./types";

const byPosition = <T extends { position: number | null; created_at: string; id: string }>(a: T, b: T) =>
  (a.position ?? 0) - (b.position ?? 0) || a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id);

export function plotsOf(replica: Replica): HofPlot[] {
  return replica.list("hof_plots").sort(byPosition);
}

export function areasOf(replica: Replica, plotId: string): HofArea[] {
  return replica
    .list("hof_areas")
    .filter((a) => a.plot_id === plotId)
    .sort(byPosition);
}

export interface BedGroup {
  /** undefined: beds that lie in no block */
  block: HofArea | undefined;
  beds: HofArea[];
}

/** A plot's beds, block by block, in the plan's order. */
export function bedGroups(replica: Replica, plotId: string): BedGroup[] {
  const areas = areasOf(replica, plotId);
  const beds = areas.filter((a) => a.kind === "bed");
  const groups: BedGroup[] = areas
    .filter((a) => a.kind === "block")
    .map((block) => ({ block, beds: beds.filter((b) => b.parent_id === block.id) }));
  const known = new Set(groups.map((g) => g.block!.id));
  const loose = beds.filter((b) => !b.parent_id || !known.has(b.parent_id));
  if (loose.length) groups.push({ block: undefined, beds: loose });
  return groups.filter((g) => g.beds.length || g.block);
}

/** A bed's plantings of a season, by where they start along it. */
export function plantingsOf(replica: Replica, seasonId: string, areaId: string): HofPlanting[] {
  return replica
    .list("hof_plantings")
    .filter((p) => p.season_id === seasonId && p.area_id === areaId)
    .sort((a, b) => (a.from_m ?? 0) - (b.from_m ?? 0) || a.from.localeCompare(b.from) || a.id.localeCompare(b.id));
}

/** How long a bed is, for drawing: its length, else as far as its plantings reach. */
export function lengthOf(bed: HofArea, plantings: HofPlanting[]): number {
  if (typeof bed.length_m === "number") return bed.length_m;
  return Math.max(1, ...plantings.map((p) => p.to_m ?? 0));
}

type SeasonTimes = Pick<HofSeason, "year" | "last_frost" | "shift_days">;

/** When a planting is in the ground (a late spring moves it like a job). */
export const inGround = (season: SeasonTimes, planting: Pick<HofPlanting, "from" | "to">): Window =>
  windowOf(season, { from: planting.from, to: planting.to, after_frost: null });

export type Ground = "planted" | "covered" | "free";

export interface Segment {
  /** metres from the start of the bed */
  from: number;
  to: number;
  state: Ground;
  planting: HofPlanting | undefined;
  crop: HofCrop | undefined;
  /** its harvest has begun */
  harvest: boolean;
}

/**
 * A bed on a day of the season, as stretches along it: what is planted,
 * what waits under its cover for a planting still to come, what is free.
 */
export function segmentsOf(replica: Replica, season: HofSeason, bed: HofArea, today: string): Segment[] {
  const now = dayNumber(season.year, today);
  const crops = new Map(replica.list("hof_crops").map((c) => [c.id, c]));
  const plantings = plantingsOf(replica, season.id, bed.id).filter((p) => !p.crop_id || !crops.get(p.crop_id)?.skipped);
  const length = lengthOf(bed, plantings);
  const placed = plantings.map((planting) => ({
    planting,
    from: planting.from_m ?? 0,
    to: planting.to_m ?? length,
    window: inGround(season, planting),
  }));
  const cuts = [...new Set([0, length, ...placed.flatMap((p) => [p.from, p.to])])]
    .filter((cut) => cut >= 0 && cut <= length)
    .sort((a, b) => a - b);
  const segments: Segment[] = [];
  for (let i = 0; i < cuts.length - 1; i++) {
    const [from, to] = [cuts[i], cuts[i + 1]];
    const here = placed.filter((p) => p.from <= from && p.to >= to);
    const current = here.find((p) => p.window.start <= now && now <= p.window.end);
    const state: Ground = current ? "planted" : here.some((p) => p.window.start > now) ? "covered" : "free";
    const last = segments[segments.length - 1];
    if (last && last.state === state && last.planting?.id === current?.planting.id) {
      last.to = to;
      continue;
    }
    const crop = current?.planting.crop_id ? crops.get(current.planting.crop_id) : undefined;
    segments.push({
      from,
      to,
      state,
      planting: current?.planting,
      crop,
      harvest: current ? harvestBegun(replica, season, current.planting, current.window, now) : false,
    });
  }
  return segments;
}

function harvestBegun(replica: Replica, season: HofSeason, planting: HofPlanting, window: Window, now: number): boolean {
  if (planting.harvest_from) {
    return now >= windowOf(season, { from: planting.harvest_from, to: planting.to, after_frost: null }).start;
  }
  if (!planting.crop_id) return false;
  const harvest = replica
    .list("hof_jobs")
    .filter((j) => j.crop_id === planting.crop_id && j.kind === "harvest")
    .map((j) => windowOf(season, j).start)
    .sort((a, b) => a - b)[0];
  return harvest !== undefined && now >= Math.max(harvest, window.start);
}

/** What a bed is for in a season: the families of what grows in it (at most two). */
export function themeOf(replica: Replica, seasonId: string, bed: HofArea): string {
  const crops = new Map(replica.list("hof_crops").map((c) => [c.id, c]));
  const families: string[] = [];
  for (const planting of plantingsOf(replica, seasonId, bed.id).sort((a, b) => a.from.localeCompare(b.from))) {
    const family = planting.crop_id ? (crops.get(planting.crop_id)?.family ?? crops.get(planting.crop_id)?.name) : null;
    if (family && !families.includes(family)) families.push(family);
  }
  return families.slice(0, 2).join(" · ");
}

/** Where a crop grows in a season: "Beet 3", with the metres where it has some. */
export function placesOf(replica: Replica, seasonId: string, cropId: string): { area: HofArea; planting: HofPlanting }[] {
  const areas = new Map(replica.list("hof_areas").map((a) => [a.id, a]));
  return replica
    .list("hof_plantings")
    .filter((p) => p.season_id === seasonId && p.crop_id === cropId && areas.has(p.area_id))
    .map((planting) => ({ area: areas.get(planting.area_id)!, planting }))
    .sort((a, b) => byPosition(a.area, b.area) || a.planting.from.localeCompare(b.planting.from));
}

/**
 * The beds a job is for. A job of a crop that grows in several beds
 * ("plant the winter leeks") means the planting that starts with it; if
 * none does, the beds the crop is in while the job is open.
 */
export function bedsFor(replica: Replica, season: HofSeason, job: HofJob): HofArea[] {
  if (!job.crop_id) return [];
  const places = placesOf(replica, season.id, job.crop_id);
  const window = windowOf(season, job);
  const grows = places.map((place) => ({ ...place, ground: inGround(season, place.planting) }));
  const starting = grows.filter((g) => g.ground.start >= window.start && g.ground.start <= window.end + 14);
  const open = grows.filter((g) => g.ground.start <= window.end && g.ground.end >= window.start);
  const beds = (starting.length ? starting : open).map((g) => g.area);
  return beds.filter((bed, index) => beds.findIndex((b) => b.id === bed.id) === index);
}

/** What was noted about a bed's plantings of a season ("all under one net"). */
export function remarksOf(replica: Replica, seasonId: string, bed: HofArea): string[] {
  return [...new Set(plantingsOf(replica, seasonId, bed.id).map((p) => p.notes?.trim()).filter((n): n is string => !!n))];
}

/**
 * Crop rotation: the bed each bed's plantings move to next year. Within a
 * block (or among the beds outside any block) everything moves one bed on,
 * and the last comes round to the first.
 */
export function rotation(replica: Replica): Map<string, string> {
  const next = new Map<string, string>();
  for (const plot of plotsOf(replica)) {
    for (const { beds } of bedGroups(replica, plot.id)) {
      beds.forEach((bed, index) => next.set(bed.id, beds[(index + 1) % beds.length].id));
    }
  }
  return next;
}
