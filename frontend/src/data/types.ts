/** Shapes of the sync protocol (shared by the HA WebSocket and the phone gateway). */

import type { IcsDrafts } from "./ics-import";

export type CollectionName =
  | "members"
  | "shopping_lists"
  | "shopping_items"
  | "tasks"
  | "completions"
  | "points"
  | "rewards"
  | "redemptions"
  | "events"
  | "external_calendars"
  | "external_events"
  | "weather"
  | "meals"
  | "notes"
  | "hof_seasons"
  | "hof_crops"
  | "hof_jobs"
  | "hof_log"
  | "hof_plots"
  | "hof_areas"
  | "hof_plantings"
  | "hof_groups"
  | "hof_moves";

export interface BaseRecord {
  id: string;
  seq: number;
  created_at: string;
  updated_at: string;
  deleted: boolean;
}

export interface Member extends BaseRecord {
  name: string;
  color: string | null;
  avatar: string | null;
  kind: "adult" | "child";
  birthday: string | null;
  ha_user_id: string | null;
  person_entity_id: string | null;
  has_pin: boolean | null;
}

export interface ShoppingList extends BaseRecord {
  name: string;
  icon: string | null;
  position: number | null;
}

export interface ShoppingItem extends BaseRecord {
  list_id: string;
  name: string;
  quantity: number | null;
  unit: string | null;
  note: string | null;
  category: string | null;
  checked: boolean | null;
  added_by: string | null;
  position: number | null;
}

export type Assignment = "fixed" | "rotating" | "open";

export interface Task extends BaseRecord {
  title: string;
  notes: string | null;
  icon: string | null;
  assignees: string[] | null;
  assignment: Assignment | null;
  due: string | null;
  repeat: string | null;
  points: number | null;
  needs_approval: boolean | null;
  position: number | null;
  /** the group of animals a chore is for, where the household has the Hof */
  hof_group: string | null;
  current_assignee: string | null;
  done: boolean | null;
  created_by: string | null;
}

export interface Completion extends BaseRecord {
  task_id: string;
  member_id: string;
  due: string | null;
  /** null until the server has seen it */
  status: "pending" | "approved" | "rejected" | null;
  points: number | null;
  decided_by: string | null;
}

export interface PointsEntry extends BaseRecord {
  member_id: string;
  delta: number;
  reason: "task" | "reward" | "adjustment" | "reversal";
  ref_id: string | null;
  note: string | null;
  by: string | null;
}

export interface Reward extends BaseRecord {
  title: string;
  icon: string | null;
  cost: number;
  active: boolean | null;
  position: number | null;
}

export interface Redemption extends BaseRecord {
  reward_id: string;
  member_id: string;
  status: "requested" | "approved" | "rejected" | "cancelled" | null;
  cost: number | null;
  decided_by: string | null;
}

export interface CalendarEvent extends BaseRecord {
  summary: string;
  description: string | null;
  location: string | null;
  /** "2026-12-14" (all-day, end exclusive) or wall time "2026-12-14T08:00:00" */
  start: string;
  end: string;
  /** IANA zone of start/end; the household's if null */
  tz: string | null;
  rrule: string | null;
  exdates: string[] | null;
  participants: string[] | null;
  category: string | null;
  color: string | null;
  /** minutes before the start */
  reminders: number[] | null;
  recurrence_of: string | null;
  recurrence_id: string | null;
  created_by: string | null;
}

export type CalendarSource = "entity" | "ics" | "school_holidays" | "public_holidays";

export interface ExternalCalendar extends BaseRecord {
  /** null: a Home Assistant entity (calendars from before 1.1) */
  source: CalendarSource | null;
  entity_id: string | null;
  /** holidays: a country or subdivision code (DE, DE-BW) */
  region: string | null;
  /** why the last refresh failed (the previous copy stays), or null */
  error: string | null;
  name: string | null;
  color: string | null;
  member_id: string | null;
}

export interface ExternalEvent extends BaseRecord {
  calendar_id: string;
  summary: string | null;
  description: string | null;
  location: string | null;
  /** a date (all-day, end exclusive) or an ISO datetime with offset */
  start: string;
  end: string;
}

export interface ForecastDay {
  date: string;
  condition: string | null;
  high: number | null;
  low: number | null;
  precipitation_probability: number | null;
}

/** The weather entity an admin picked, mirrored by the server. */
export interface Weather extends BaseRecord {
  entity_id: string;
  name: string | null;
  condition: string | null;
  temperature: number | null;
  unit: string | null;
  forecast: ForecastDay[] | null;
}

export type MealSlot = "breakfast" | "lunch" | "dinner" | "snack";

export interface Meal extends BaseRecord {
  date: string;
  /** empty means dinner */
  slot: MealSlot | null;
  title: string;
  /** one per line, e.g. "500 g pasta" */
  ingredients: string | null;
  notes: string | null;
  url: string | null;
  cook: string | null;
  created_by: string | null;
}

export interface Note extends BaseRecord {
  text: string;
  color: string | null;
  /** shown up to and including this day */
  until: string | null;
  position: number | null;
  created_by: string | null;
}

/** One year's plan of the Hof (domain/schema.py, docs/hof.md). */
export interface HofSeason extends BaseRecord {
  year: number;
  name: string;
  /** the id of the Hof file the season came from */
  plan: string | null;
  /** "MM-DD": jobs marked after_frost wait for it */
  last_frost: string | null;
  /** a late spring: what starts before July moves by so many days */
  shift_days: number | null;
  created_by: string | null;
}

export interface HofCrop extends BaseRecord {
  season_id: string;
  /** its name in the Hof file it was imported from */
  key: string | null;
  name: string;
  family: string | null;
  spacing: string | null;
  notes: string | null;
  yield_min: number | null;
  yield_max: number | null;
  yield_unit: string | null;
  /** left out this season */
  skipped: boolean | null;
  position: number | null;
}

export type HofJobKind = "indoors" | "outdoors" | "harvest" | "care";

export interface HofShoppingItem {
  name: string;
  quantity?: string | null;
}

export interface HofJob extends BaseRecord {
  season_id: string;
  /** null: a job around the beds, or about animals */
  crop_id: string | null;
  /** a job about a group of animals (shearing, a vaccination) */
  group_id: string | null;
  key: string | null;
  kind: HofJobKind;
  title: string | null;
  /** the window as "MM-DD", both days included; `to` before `from` runs into the next year */
  from: string;
  to: string;
  note: string | null;
  optional: boolean | null;
  after_frost: boolean | null;
  shopping: HofShoppingItem[] | null;
  position: number | null;
}

export type HofLogKind = "done" | "skipped" | "harvest" | "note" | "plan";

export interface HofLog extends BaseRecord {
  season_id: string;
  day: string;
  kind: HofLogKind;
  job_id: string | null;
  crop_id: string | null;
  /** what a group of animals gave (eggs, honey) instead of a crop */
  group_id: string | null;
  amount: number | null;
  unit: string | null;
  title: string | null;
  text: string | null;
  key: string | null;
  created_by: string | null;
}

/** A piece of land; it and its areas stay from season to season. */
export interface HofPlot extends BaseRecord {
  key: string | null;
  name: string;
  notes: string | null;
  position: number | null;
  /** its boundary on the site plan: [[x, y], ...] in metres, north up (data/hof-plan.ts) */
  outline: [number, number][] | null;
}

export type HofAreaKind = "bed" | "block" | "run" | "stall" | "feature" | "other";

export interface HofArea extends BaseRecord {
  plot_id: string;
  key: string | null;
  name: string;
  kind: HofAreaKind;
  /** the block a bed lies in */
  parent_id: string | null;
  label: string | null;
  length_m: number | null;
  width_m: number | null;
  /** where it lies on the site plan: a rectangle, a circle or an outline, in metres (data/hof-plan.ts) */
  shape: Record<string, unknown> | null;
  /** "MM-DD": animals may enter from this day on */
  animals_from: string | null;
  notes: string | null;
  position: number | null;
}

/** What is in a bed in one season. */
export interface HofPlanting extends BaseRecord {
  season_id: string;
  area_id: string;
  /** null: no crop of the plan (green manure); the label says what */
  crop_id: string | null;
  label: string | null;
  /** metres from the start of the bed; both null: the whole bed */
  from_m: number | null;
  to_m: number | null;
  /** in the ground, as "MM-DD"; `to` before `from` stays into the next year */
  from: string;
  to: string;
  harvest_from: string | null;
  amount: string | null;
  notes: string | null;
  /** the id of the Hof file it came from; null: made by hand */
  plan: string | null;
}

/** The animals kept and moved together; they stay from season to season. */
export interface HofGroup extends BaseRecord {
  key: string | null;
  name: string;
  picture: string | null;
  count: number | null;
  /** what is counted when it is not animals ("colonies") */
  unit: string | null;
  /** where the group may be put, in the order it moves on */
  areas: string[] | null;
  rotate_days: number | null;
  notes: string | null;
  position: number | null;
}

/** From `day` on a group is in these areas. */
export interface HofMove extends BaseRecord {
  group_id: string;
  day: string;
  areas: string[];
  created_by: string | null;
}

export interface RecordTypes {
  members: Member;
  shopping_lists: ShoppingList;
  shopping_items: ShoppingItem;
  tasks: Task;
  completions: Completion;
  points: PointsEntry;
  rewards: Reward;
  redemptions: Redemption;
  events: CalendarEvent;
  external_calendars: ExternalCalendar;
  external_events: ExternalEvent;
  weather: Weather;
  meals: Meal;
  notes: Note;
  hof_seasons: HofSeason;
  hof_crops: HofCrop;
  hof_jobs: HofJob;
  hof_log: HofLog;
  hof_plots: HofPlot;
  hof_areas: HofArea;
  hof_plantings: HofPlanting;
  hof_groups: HofGroup;
  hof_moves: HofMove;
}

export type AnyRecord = RecordTypes[CollectionName];

export type Fields = Record<string, unknown>;

export interface PutOp {
  id: string;
  type: "put";
  collection: CollectionName;
  record_id: string;
  fields: Fields;
}

export interface DeleteOp {
  id: string;
  type: "delete";
  collection: CollectionName;
  record_id: string;
}

export type Op = PutOp | DeleteOp;

export interface OpResult {
  id: string;
  status: "applied" | "duplicate" | "ignored" | "rejected";
  error?: string;
}

export interface Change {
  collection: CollectionName;
  record: AnyRecord;
}

export interface SyncResponse {
  results: OpResult[];
  changes: Change[];
  full: boolean;
  cursor: number;
  capabilities?: string[];
}

/** How a replica talks to its server. */
export interface Transport {
  sync(cursor: number | null, ops: Op[]): Promise<SyncResponse>;
  /** Calls back with the server cursor whenever something changed. Returns an unsubscribe. */
  subscribe(onNudge: (cursor: number) => void): Promise<() => void>;
  /** Calls back after the connection was re-established, if the transport knows. */
  onReconnect?(callback: () => void): () => void;
  /** Have Home Assistant read an .ics file to import (nothing is written). */
  readIcs?(text: string): Promise<IcsDrafts>;
}
