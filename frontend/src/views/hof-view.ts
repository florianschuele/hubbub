import { css, html, LitElement, nothing, svg, type TemplateResult } from "lit";
import { define } from "../components/define";

import { avatar } from "../components/avatar";
import { picture } from "../components/pictures";
import { avatarStyles, pictureStyles, sharedStyles } from "../components/styles";
import { defaultDoer, describeRepeat, mayCheckOff } from "../data/chores";
import {
  barsOf,
  cropsOf,
  dateOf,
  dayNumber,
  expected,
  formatAmount,
  formatDay,
  groupJobs,
  harvested,
  harvests,
  jobsOf,
  type JobView,
  carriedJobs,
  jobViews,
  logOf,
  monthDay,
  seasonOn,
  seasons,
  slotOf,
  windowOf,
  workload,
  yearPosition,
} from "../data/hof";
import {
  choresDue,
  choresOf,
  daysThere,
  gathered,
  restDays as restDaysOf,
  groupsOf,
  headcount,
  moveDue,
  occupants,
  stayNow,
  staysOf,
  type Target,
  targetsOf,
} from "../data/hof-animals";
import {
  bedGroups,
  bedsFor,
  inGround,
  lengthOf,
  placesOf,
  plantingsOf,
  plotsOf,
  remarksOf,
  type Segment,
  segmentsOf,
  themeOf,
} from "../data/hof-beds";
import {
  boundsOf,
  centerOf,
  type HofShape,
  isCircle,
  isRect,
  moved,
  outlineOf,
  pointsAttr,
  rectOf,
  rectOutline,
  roomOf,
  shapeOf,
  shortLabel,
  snap,
} from "../data/hof-plan";
import {
  applyImport,
  changesAnything,
  type Count,
  exportHofFile,
  type FileProblem,
  type ImportPlan,
  MAX_FILE_BYTES,
  planImport,
  readHofFile,
  rotateBeds,
} from "../data/hof-file";
import { localToday } from "../data/recurrence";
import type { Replica } from "../data/replica";
import type {
  HofArea,
  HofAreaKind,
  HofCrop,
  HofGroup,
  HofJob,
  HofJobKind,
  HofLog,
  HofPlot,
  HofSeason,
  ShoppingList,
  Task,
} from "../data/types";
import type { Key, Localize } from "../localize";

type Mode = "now" | "year" | "beds" | "animals" | "diary";
type Filter = "all" | "harvest" | "note" | "done" | "move";

type Sheet =
  | { type: "crop"; id: string | null; editing?: boolean }
  | { type: "job"; id: string | null; cropId: string | null; groupId?: string | null }
  | { type: "group"; id: string; editing?: boolean }
  | { type: "edit-group"; id: string | null }
  | { type: "new-crop" }
  | { type: "harvest"; cropId?: string; groupId?: string }
  | { type: "note"; cropId: string | null }
  | { type: "shop"; jobId: string }
  | { type: "season"; rotate?: boolean }
  | { type: "bed"; id: string }
  | { type: "planting"; areaId: string }
  | { type: "new-plot" }
  | { type: "plot"; id: string }
  | { type: "new-area"; plotId: string }
  | { type: "import"; plan?: ImportPlan; problems?: FileProblem[]; removeGone: boolean };

const KINDS: HofJobKind[] = ["indoors", "outdoors", "care", "harvest"];
/** How long a window that is gone is still asked about. */
const MISSED_DAYS = 35;
const RECENT_DAYS = 14;
const LIST_KEY = "hubbub.selectedList";
const AREA_KINDS: HofAreaKind[] = ["bed", "block", "run", "stall", "feature", "other"];
/** What lies above what on a site plan. */
const PLAN_ORDER: Record<HofAreaKind, number> = { feature: 0, other: 1, run: 2, stall: 3, block: 4, bed: 5 };
/** A color for each group of animals, in their order. */
const GROUP_COLORS = ["#9a7440", "#7d8a96", "#d9772a", "#8576b5", "#4a90c2", "#d1a91f", "#2f8f86", "#b5482f"];
/** Colors for what grows in a bed, one per family; [background, text]. */
const BED_COLORS: [string, string][] = [
  ["#2f7266", "#fff"],
  ["#c2651f", "#fff"],
  ["#6f5fa0", "#fff"],
  ["#4a8436", "#fff"],
  ["#8a6a3b", "#fff"],
  ["#b7d36a", "#26301f"],
  ["#e3c04a", "#26301f"],
  ["#d9772a", "#fff"],
  ["#3f6f9e", "#fff"],
  ["#9bb58a", "#26301f"],
];


/**
 * The Hof: what the garden asks for now, the year's plan, and the diary.
 *
 * What is due is worked out from the plan each time (data/hof.ts); the view
 * only stores what someone did: a tick, a harvest, a note. The plan is an
 * adult's: only they import, change and leave out.
 */
export class HubbubHofView extends LitElement {
  static override properties = {
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    me: { attribute: false },
    isAdult: { type: Boolean },
    today: { attribute: false },
    mode: { state: true },
    seasonId: { state: true },
    sheet: { state: true },
    plotId: { state: true },
    bedSlot: { state: true },
    arranging: { state: true },
    drag: { state: true },
    kinds: { state: true },
    filter: { state: true },
    message: { state: true },
  };

  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  declare me: string | null;
  declare isAdult: boolean;
  /** the day to show ("2027-05-20"); today unless a test says otherwise */
  declare today: string | undefined;
  declare mode: Mode;
  /** the season picked; empty: the one of today */
  declare seasonId: string | undefined;
  declare sheet: Sheet | undefined;
  /** the plot whose beds are shown; empty: the first */
  declare plotId: string | undefined;
  /** the half month the beds are shown for; empty: today */
  declare bedSlot: number | undefined;
  /** the site plan is being arranged: areas are dragged instead of opened */
  declare arranging: boolean;
  /** the area under the finger, and how far it was dragged (metres) */
  declare drag: { id: string; dx: number; dy: number } | undefined;

  /** where on the plan (metres) the drag began */
  private dragFrom?: { x: number; y: number };
  /** the kinds of window the year shows */
  declare kinds: ReadonlySet<HofJobKind>;
  declare filter: Filter;
  declare message: string | undefined;

  private messageTimer?: number;

  constructor() {
    super();
    this.me = null;
    this.isAdult = false;
    this.mode = (localStorage.getItem("hubbub.hof.mode") as Mode | null) ?? "now";
    if (!["now", "year", "beds", "animals", "diary"].includes(this.mode)) this.mode = "now";
    this.kinds = new Set(KINDS);
    this.filter = "all";
    this.arranging = false;
  }

  override disconnectedCallback() {
    super.disconnectedCallback();
    clearTimeout(this.messageTimer);
  }

  // ------------------------------------------------------------------ what is shown

  private get day(): string {
    return this.today ?? localToday();
  }

  private season(): HofSeason | undefined {
    const picked = this.seasonId ? this.replica.get("hof_seasons", this.seasonId) : undefined;
    return picked ?? seasonOn(this.replica, this.day);
  }

  /** A crop's own season: last year's, for what it left standing over the new year. */
  private seasonOf(crop: HofCrop | undefined, shown: HofSeason): HofSeason {
    return (crop && crop.season_id !== shown.id ? this.replica.get("hof_seasons", crop.season_id) : undefined) ?? shown;
  }

  private say(text: string) {
    this.message = text;
    clearTimeout(this.messageTimer);
    this.messageTimer = window.setTimeout(() => (this.message = undefined), 4000);
  }

  private setMode(mode: Mode) {
    this.mode = mode;
    localStorage.setItem("hubbub.hof.mode", mode);
  }

  private fmt(season: HofSeason, day: number): string {
    return formatDay(season.year, day, undefined);
  }

  private span(season: HofSeason, job: HofJob): string {
    const { start, end } = windowOf(season, job);
    return this.localize("hof.from_to", { from: this.fmt(season, start), to: this.fmt(season, end) });
  }

  private jobTitle(job: HofJob): string {
    return job.title ?? this.localize(`hof.kind.${job.kind}`);
  }

  private amounts(cropId: string): string {
    return harvested(this.replica, cropId)
      .map(({ amount, unit }) => `${formatAmount(amount, undefined)} ${unit}`.trim())
      .join(", ");
  }

  override render() {
    const t = this.localize;
    const season = this.season();
    if (!season) return html`${this.renderEmpty()} ${this.renderSheet(undefined)}`;
    return html`
      <div class="top">
        <button class="title" @click=${() => (this.sheet = { type: "season" })}>
          <h2>${season.name}</h2>
          <span class="muted" aria-hidden="true">▾</span>
        </button>
      </div>
      <div class="modes" role="tablist">
        ${this.modes().map(
          (mode) => html`<button role="tab" class="chip ${this.mode === mode ? "active" : ""}"
            aria-selected=${this.mode === mode} @click=${() => this.setMode(mode)}>
            ${t(`hof.mode.${mode}`)}</button>`,
        )}
      </div>
      ${this.message ? html`<p class="message" role="status">${this.message}</p>` : nothing}
      ${this.mode === "year"
        ? this.renderYear(season)
        : this.mode === "beds"
          ? this.renderBeds(season)
          : this.mode === "animals"
            ? this.renderAnimals(season)
            : this.mode === "diary"
          ? this.renderDiary(season)
          : this.renderNow(season)}
      ${this.mode === "diary"
        ? html`<button class="fab" aria-label=${t("hof.add_note")} title=${t("hof.add_note")}
            @click=${() => (this.sheet = { type: "note", cropId: null })}>+</button>`
        : nothing}
      ${this.renderSheet(season)}
    `;
  }

  private hasBeds(): boolean {
    return this.replica.list("hof_areas").some((area) => area.kind === "bed");
  }

  /** Beds and animals have a view once there are some, and for an adult to begin with. */
  private modes(): Mode[] {
    const modes: Mode[] = ["now", "year"];
    if (this.hasBeds() || this.isAdult) modes.push("beds");
    if (this.replica.list("hof_groups").length || this.isAdult) modes.push("animals");
    return [...modes, "diary"];
  }

  private shortDay(iso: string): string {
    return new Date(`${iso}T12:00:00Z`).toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" });
  }

  private areaNames(ids: string[]): string {
    return ids.map((id) => this.replica.get("hof_areas", id)?.name).filter(Boolean).join(", ");
  }

  private renderEmpty() {
    const t = this.localize;
    const year = this.day.slice(0, 4);
    return html`<section class="card empty-state">
      <h2>${t("hof.empty_title")}</h2>
      <p class="muted">${t(this.isAdult ? "hof.empty_adult" : "hof.empty_child")}</p>
      ${this.isAdult
        ? html`<div class="row">
            <button class="primary" @click=${() => this.pickFile()}>${t("hof.import")}</button>
            <button class="text" @click=${() => this.newSeason(Number(year))}>
              ${t("hof.start_empty", { year })}</button>
          </div>`
        : nothing}
      ${this.fileInput()}
    </section>`;
  }

  // ------------------------------------------------------------------ now

  private renderNow(season: HofSeason) {
    const t = this.localize;
    const now = dayNumber(season.year, this.day);
    const views = jobViews(this.replica, season, this.day);
    // with what last year's plan left open over the new year
    const all = [...carriedJobs(this.replica, season, this.day, MISSED_DAYS), ...views];
    const open = all.filter((v) => v.state === "now").sort((a, b) => a.window.end - b.window.end);
    const missed = all.filter((v) => v.state === "missed" && now - v.window.end <= MISSED_DAYS);
    const next = views.filter((v) => v.state === "next");
    const starts = [...new Set(next.map((v) => v.window.start))].slice(0, 2);
    const recent = all
      .filter((v) => v.entry && now - dayNumber(season.year, v.entry.day) <= RECENT_DAYS)
      .sort((a, b) => b.entry!.day.localeCompare(a.entry!.day));
    const ripe = harvests(this.replica, season, this.day);
    const date = new Date(`${this.day}T12:00:00Z`);
    const month = date.toLocaleDateString(undefined, { month: "long", timeZone: "UTC" });
    const bits = [date.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" })];
    if (open.length) bits.push(t(open.length === 1 ? "hof.one_due" : "hof.n_due", { n: String(open.length) }));
    if (ripe.length) bits.push(t(ripe.length === 1 ? "hof.one_ripe" : "hof.n_ripe", { n: String(ripe.length) }));
    // tender plants that would be due, were it not for the frost
    const frost = season.last_frost ? dayNumber(season.year, `${season.year}-${season.last_frost}`) : null;
    const toMove = groupsOf(this.replica).filter((group) => moveDue(this.replica, group, this.day));
    const chores = choresDue(this.replica, this.day);
    const waiting =
      frost !== null && now <= frost
        ? next.filter((v) => v.job.after_frost && windowOf({ ...season, last_frost: null }, v.job).start <= now)
        : [];

    return html`
      <div class="now-head">
        <h3>${t(date.getUTCDate() > 15 ? "hof.late" : "hof.early", { month })}</h3>
        <p>${bits.join(" · ")}</p>
      </div>
      ${this.renderRibbon(season, views, now)}
      ${waiting.length
        ? html`<p class="hint">${t(waiting.length === 1 ? "hof.frost_one" : "hof.frost_n", {
            n: String(waiting.length),
            day: this.fmt(season, frost!),
          })}</p>`
        : nothing}
      ${toMove.length || chores.length
        ? html`<section class="card">
            <h2>${t("hof.mode.animals")}</h2>
            <ul>${chores.length
              ? html`<li class="slim">
                  <div class="body tap" @click=${() => this.setMode("animals")}>
                    <span class="name">${t(chores.length === 1 ? "hof.one_chore" : "hof.n_chores", { n: String(chores.length) })}</span>
                    <span class="meta">${[...new Set(chores.map((c) => c.group.name))].join(", ")}</span>
                  </div>
                  <button class="chip" @click=${() => this.setMode("animals")}>${t("hof.look")}</button>
                </li>`
              : nothing}${toMove.map((group) => {
              const stay = stayNow(this.replica, group.id, this.day)!;
              return html`<li>
                <span class="picture">${group.picture ?? ""}</span>
                <div class="body tap" @click=${() => (this.sheet = { type: "group", id: group.id })}>
                  <span class="name">${t("hof.move_group", { group: group.name })}</span>
                  <span class="meta">${t("hof.there_for", { area: this.areaNames(stay.areas), n: String(daysThere(stay, this.day)) })}</span>
                </div>
                <button class="chip" @click=${() => (this.sheet = { type: "group", id: group.id })}>${t("hof.move")}</button>
              </li>`;
            })}</ul>
          </section>`
        : nothing}
      <section class="card">
        <h2>${t("hof.due")}</h2>
        ${open.length
          ? (["animals", "indoors", "outdoors", "care"] as const).map((kind) => {
              const rows = open.filter((v) => (v.group ? "animals" : v.job.kind) === kind);
              return rows.length
                ? html`<p class="group ${kind}">${t(kind === "animals" ? "hof.mode.animals" : `hof.kind.${kind}`)}</p>
                    <ul>${rows.map((v) => this.renderDue(v, now))}</ul>`
                : nothing;
            })
          : html`<p class="empty">${next.length
              ? t("hof.nothing_due_until", { day: this.fmt(season, next[0].window.start) })
              : t("hof.nothing_due")}</p>`}
      </section>
      ${missed.length
        ? html`<section class="card">
            <h2>${t("hof.missed")}</h2>
            <ul>${missed.map(
              (v) => html`<li>
                <span class="kind ${v.group ? "animals" : v.job.kind}"></span>
                ${this.renderBody(v, t("hof.was_until", { day: this.fmt(season, v.window.end) }))}
                <span class="actions">
                  <button class="text" @click=${() => this.mark(v.job, "done")}>${t("hof.done")}</button>
                  <button class="text" @click=${() => this.mark(v.job, "skipped")}>${t("hof.skip")}</button>
                </span>
              </li>`,
            )}</ul>
          </section>`
        : nothing}
      ${ripe.length
        ? html`<section class="card">
            <h2>${t("hof.ripe")}</h2>
            <ul>${ripe.map(({ crop, window }) => {
              const sum = this.amounts(crop.id);
              const meta = [t("hof.until", { day: this.fmt(season, window.end) })];
              if (sum) meta.push(t("hof.so_far", { amount: sum }));
              return html`<li>
                <span class="kind harvest"></span>
                <div class="body tap" @click=${() => (this.sheet = { type: "crop", id: crop.id })}>
                  <span class="name">${crop.name}</span><span class="meta">${meta.join(" · ")}</span>
                </div>
                <button class="chip" @click=${() => (this.sheet = { type: "harvest", cropId: crop.id })}>
                  ${t("hof.add_harvest")}</button>
              </li>`;
            })}</ul>
          </section>`
        : nothing}
      ${starts.length
        ? html`<section class="card">
            <h2>${t("hof.next")}</h2>
            ${starts.map(
              (start) => html`<p class="when">${t("hof.from_day", { day: this.fmt(season, start) })}</p>
                <ul>${next
                  .filter((v) => v.window.start === start)
                  .map((v) => html`<li class="slim"><span class="kind ${v.group ? "animals" : v.job.kind}"></span>${this.renderBody(v)}</li>`)}</ul>`,
            )}
          </section>`
        : nothing}
      ${recent.length
        ? html`<details class="recent">
            <summary>${t("hof.recent", { n: String(recent.length) })}</summary>
            <section class="card"><ul>${recent.map((v) => this.renderMarked(season, v))}</ul></section>
          </details>`
        : nothing}
    `;
  }

  /** The year's work in half months, with today in it; leads to the year. */
  private renderRibbon(season: HofSeason, views: JobView[], now: number) {
    const slots = workload(views, season.year);
    const most = Math.max(1, ...slots.map((s) => s.indoors + s.outdoors + s.care));
    const current = now < 0 || now > dayNumber(season.year, `${season.year}-12-31`) ? -1 : slotOf(season.year, now);
    const initials = Array.from({ length: 12 }, (_, m) =>
      new Date(Date.UTC(2001, m, 1)).toLocaleDateString(undefined, { month: "narrow", timeZone: "UTC" }),
    );
    return html`<button class="ribbon" aria-label=${this.localize("hof.ribbon")} @click=${() => this.setMode("year")}>
      <span class="bars">
        ${slots.map(
          (slot, index) => html`<span class="col ${index === current ? "cur" : index < current ? "past" : ""}">
            ${(["indoors", "outdoors", "care"] as const).map((kind) =>
              slot[kind] ? html`<i class=${kind} style="height:${((slot[kind] / most) * 44).toFixed(1)}px"></i>` : nothing,
            )}
          </span>`,
        )}
      </span>
      <span class="months">${initials.map(
        (name, m) => html`<span class=${current >> 1 === m && current >= 0 ? "cur" : ""}>${name}</span>`,
      )}</span>
    </button>`;
  }

  /** The beds a job in the open is for: "Beet 3". */
  private whereOf(view: JobView): string | undefined {
    if (!view.crop || view.job.kind !== "outdoors") return undefined;
    const season = this.replica.get("hof_seasons", view.job.season_id);
    const beds = season ? bedsFor(this.replica, season, view.job) : [];
    return beds.length && beds.length <= 2 ? beds.map((bed) => bed.name).join(", ") : undefined;
  }

  private renderBody(view: JobView, meta?: string) {
    const { job, crop, group } = view;
    const parts = [meta, group?.name, this.whereOf(view), job.note, job.optional ? this.localize("hof.optional") : undefined].filter(Boolean);
    const open = () => {
      if (crop) this.sheet = { type: "crop", id: crop.id };
      else if (group) this.sheet = { type: "group", id: group.id };
    };
    return html`<div class="body ${crop || group ? "tap" : ""}" @click=${open}>
      <span class="name">${this.jobTitle(job)}</span>
      ${parts.length ? html`<span class="meta">${parts.join(" · ")}</span>` : nothing}
    </div>`;
  }

  private renderDue(view: JobView, now: number) {
    const t = this.localize;
    const { job, window } = view;
    const left = window.end - now;
    const leftText =
      left <= 0
        ? t("hof.last_day")
        : left < 14
          ? t(left === 1 ? "hof.one_day_left" : "hof.days_left", { n: String(left) })
          : t("hof.weeks_left", { n: String(Math.round(left / 7)) });
    const gone = Math.max(0.06, Math.min(1, (now - window.start + 1) / (window.end - window.start + 1)));
    return html`<li>
      <button class="check" aria-label=${t("hof.tick", { job: this.jobTitle(job) })}
        @click=${() => this.mark(job, "done")}>✓</button>
      <span class="kind ${view.group ? "animals" : job.kind}"></span>
      <div class="stack">
        ${this.renderBody(view)}
        ${job.shopping?.length
          ? html`<button class="text inline" @click=${() => (this.sheet = { type: "shop", jobId: job.id })}>
              ${t("hof.to_list")}</button>`
          : nothing}
      </div>
      <div class="left ${view.group ? "animals" : job.kind} ${left <= 7 ? "soon" : ""}">
        <span class="track"><span class="fill" style="width:${(gone * 100).toFixed(0)}%"></span></span>
        <small>${leftText}</small>
      </div>
    </li>`;
  }

  /** A job that was ticked off or left out: tap the mark to take it back. */
  private renderMarked(season: HofSeason, view: JobView) {
    const t = this.localize;
    const entry = view.entry!;
    const by = entry.created_by ? this.replica.get("members", entry.created_by) : undefined;
    const mine = this.isAdult || entry.created_by === this.me;
    const when = this.fmt(season, dayNumber(season.year, entry.day));
    return html`<li class="slim">
      <button class="check done" ?disabled=${!mine} aria-label=${t("hof.untick", { job: this.jobTitle(view.job) })}
        @click=${() => this.replica.delete("hof_log", entry.id)}>${entry.kind === "done" ? "✓" : "–"}</button>
      ${this.renderBody(view, entry.kind === "skipped" ? `${t("hof.skipped")} · ${when}` : when)}
      ${by ? avatar(by) : nothing}
    </li>`;
  }

  // ------------------------------------------------------------------ year

  private renderTrack(season: HofSeason, jobs: HofJob[], kinds: ReadonlySet<HofJobKind>, animals = false) {
    const now = dayNumber(season.year, this.day);
    const frost = season.last_frost ? dayNumber(season.year, `${season.year}-${season.last_frost}`) + 1 : null;
    const inYear = now >= 0 && now <= dayNumber(season.year, `${season.year}-12-31`);
    return html`<span class="track">
      ${barsOf(season, jobs)
        .filter((bar) => kinds.has(bar.kind))
        .map(
          (bar) => html`<i class="bar ${bar.kind} ${animals ? "animals" : ""}"
            style="left:${(bar.left * 100).toFixed(2)}%;width:${(bar.width * 100).toFixed(2)}%"></i>`,
        )}
      ${frost !== null
        ? html`<b class="frost" style="left:${(yearPosition(season.year, frost) * 100).toFixed(2)}%"></b>`
        : nothing}
      ${inYear ? html`<b class="today" style="left:${(yearPosition(season.year, now + 0.5) * 100).toFixed(2)}%"></b>` : nothing}
    </span>`;
  }

  private renderMonths() {
    return html`<span class="months">${Array.from({ length: 12 }, (_, m) =>
      html`<span>${new Date(Date.UTC(2001, m, 1)).toLocaleDateString(undefined, { month: "narrow", timeZone: "UTC" })}</span>`,
    )}</span>`;
  }

  private renderYear(season: HofSeason) {
    const t = this.localize;
    const crops = cropsOf(this.replica, season.id);
    const around = jobsOf(this.replica, season.id, null);
    const toggle = (kind: HofJobKind) => {
      const kinds = new Set(this.kinds);
      if (!kinds.delete(kind)) kinds.add(kind);
      this.kinds = kinds;
    };
    return html`
      <div class="legend">
        ${KINDS.map(
          (kind) => html`<button class="chip ${kind} ${this.kinds.has(kind) ? "" : "off"}"
            aria-pressed=${this.kinds.has(kind)} @click=${() => toggle(kind)}>${t(`hof.kind.${kind}`)}</button>`,
        )}
      </div>
      <section class="card chart">
        <div class="crow head"><span></span>${this.renderMonths()}</div>
        ${crops.map(
          (crop) => html`<button class="crow ${crop.skipped ? "skipped" : ""}"
            @click=${() => (this.sheet = { type: "crop", id: crop.id })}>
            <span class="cname">${crop.name}
              ${crop.skipped ? html`<small>${t("hof.left_out")}</small>` : nothing}</span>
            ${this.renderTrack(season, jobsOf(this.replica, season.id, crop.id), this.kinds)}
          </button>`,
        )}
        ${around.length || this.isAdult
          ? html`<button class="crow" @click=${() => (this.sheet = { type: "crop", id: null })}>
              <span class="cname">${t("hof.around")}</span>
              ${this.renderTrack(season, around, this.kinds)}
            </button>`
          : nothing}
        ${groupsOf(this.replica)
          .map((group) => ({ group, jobs: groupJobs(this.replica, season.id, group.id) }))
          .filter(({ jobs }) => jobs.length)
          .map(
            ({ group, jobs }, index) => html`${index === 0 ? html`<p class="sect">${t("hof.mode.animals")}</p>` : nothing}
              <button class="crow" @click=${() => (this.sheet = { type: "group", id: group.id })}>
                <span class="cname">${group.picture ?? ""} ${group.name}</span>
                ${this.renderTrack(season, jobs, new Set(KINDS), true)}
              </button>`,
          )}
      </section>
      <p class="keyline">
        <span><i class="l-today"></i>${t("hof.today")}</span>
        ${season.last_frost
          ? html`<span><i class="l-frost"></i>${t("hof.last_frost_on", {
              day: this.fmt(season, dayNumber(season.year, `${season.year}-${season.last_frost}`)),
            })}</span>`
          : nothing}
      </p>
      ${this.isAdult
        ? html`<section class="card">
              <h2>${t("hof.late_spring")}</h2>
              <p class="muted small">${t("hof.late_spring_text")}</p>
              <div class="chips">
                ${[0, 7, 14].map(
                  (days) => html`<button class="chip ${(season.shift_days ?? 0) === days ? "active" : ""}"
                    @click=${() => this.replica.put("hof_seasons", season.id, { shift_days: days || null })}>
                    ${t(days === 0 ? "hof.shift_none" : days === 7 ? "hof.shift_one" : "hof.shift_two")}</button>`,
                )}
              </div>
            </section>
            <button class="text" @click=${() => (this.sheet = { type: "new-crop" })}>${t("hof.add_crop")}</button>`
        : nothing}
    `;
  }

  // ------------------------------------------------------------------ beds

  /** The day the beds are shown for: today, or the middle of the half month picked. */
  private bedDay(season: HofSeason): string {
    if (this.bedSlot === undefined) return this.day;
    const month = String((this.bedSlot >> 1) + 1).padStart(2, "0");
    return `${season.year}-${month}-${this.bedSlot & 1 ? "23" : "08"}`;
  }

  private renderBeds(season: HofSeason) {
    const t = this.localize;
    const plots = plotsOf(this.replica);
    if (!plots.length) {
      return html`<section class="card">
        <h2>${t("hof.no_beds")}</h2>
        <p class="muted small">${t(this.isAdult ? "hof.no_beds_adult" : "hof.empty_child")}</p>
        ${this.isAdult
          ? html`<button class="primary" @click=${() => (this.sheet = { type: "new-plot" })}>${t("hof.add_plot")}</button>`
          : nothing}
      </section>`;
    }
    const plot = plots.find((p) => p.id === this.plotId) ?? plots[0];
    const day = this.bedDay(season);
    const slot = this.bedSlot ?? slotOf(season.year, Math.max(0, dayNumber(season.year, day)));
    const month = new Date(Date.UTC(2001, slot >> 1, 1)).toLocaleDateString(undefined, { month: "long", timeZone: "UTC" });
    const groups = bedGroups(this.replica, plot.id);
    const colors = this.familyColors(season);
    const others = this.replica
      .list("hof_areas")
      .filter((a) => a.plot_id === plot.id && a.kind !== "bed")
      .sort((a, b) => (a.position ?? 0) - (b.position ?? 0) || a.name.localeCompare(b.name));
    const plan = this.renderPlan(season, plot, "beds", day, colors);
    return html`
      ${plots.length > 1
        ? html`<div class="modes" role="tablist">${plots.map(
            (p) => html`<button role="tab" class="chip ${p.id === plot.id ? "active" : ""}"
              aria-selected=${p.id === plot.id} @click=${() => (this.plotId = p.id)}>${p.name}</button>`,
          )}</div>`
        : nothing}
      <section class="card scrub">
        <label for="bed-slot"><span>${plot.name}</span>
          <b>${this.bedSlot === undefined ? t("hof.today") : t(slot & 1 ? "hof.late" : "hof.early", { month })}</b></label>
        <input id="bed-slot" type="range" min="0" max="23" step="1" .value=${String(slot)}
          @input=${(e: Event) => (this.bedSlot = Number((e.target as HTMLInputElement).value))} />
        ${this.renderMonths()}
        ${this.bedSlot === undefined
          ? nothing
          : html`<button class="text inline" @click=${() => (this.bedSlot = undefined)}>${t("hof.back_to_today")}</button>`}
      </section>
      ${plan === nothing
        ? nothing
        : html`<section class="card plan-card">
            ${plan}
            ${this.isAdult
              ? html`<div class="row plan-tools">
                  <button class="chip ${this.arranging ? "active" : ""}" aria-pressed=${this.arranging}
                    @click=${() => (this.arranging = !this.arranging)}>${t(this.arranging ? "hof.finish" : "hof.arrange")}</button>
                  ${this.arranging ? html`<span class="muted small">${t("hof.arrange_text")}</span>` : nothing}
                </div>`
              : nothing}
          </section>`}
      ${groups.length
        ? groups.map(
            ({ block, beds }) => html`<section class="card block">
              ${block
                ? html`<h3>${block.name}</h3>${block.notes ? html`<p class="muted small">${block.notes}</p>` : nothing}`
                : groups.length > 1
                  ? html`<h3>${t("hof.other_beds")}</h3>`
                  : nothing}
              ${beds.length
                ? beds.map((bed) => this.renderBed(season, bed, day, colors))
                : html`<p class="empty">${t("hof.no_beds_here")}</p>`}
            </section>`,
          )
        : html`<section class="card"><p class="empty">${t("hof.no_beds_here")}</p></section>`}
      ${others.length
        ? html`<section class="card">
            <h3 class="plain-title">${t("hof.other_areas")}</h3>
            <div class="chips">${others.map(
              (area) => html`<button class="chip" @click=${() => (this.sheet = { type: "bed", id: area.id })}>${area.name}</button>`,
            )}</div>
          </section>`
        : nothing}
      ${this.isAdult
        ? html`<div class="row">
            <button class="text" @click=${() => (this.sheet = { type: "new-area", plotId: plot.id })}>${t("hof.add_area")}</button>
            <button class="text" @click=${() => (this.sheet = { type: "plot", id: plot.id })}>${t("hof.edit_plot")}</button>
            <button class="text" @click=${() => (this.sheet = { type: "new-plot" })}>${t("hof.add_plot")}</button>
          </div>`
        : nothing}
    `;
  }

  /**
   * A plot's site plan, north up: its outline and every area that has a
   * place. Among the beds, a bed shows what is in it on `day`; among the
   * animals, an area shows who is in it. Nothing if nothing is drawn.
   */
  private renderPlan(
    season: HofSeason,
    plot: HofPlot,
    mode: "beds" | "animals",
    day: string,
    colors?: (name: string) => [string, string],
  ): TemplateResult | typeof nothing {
    const areas = this.replica.list("hof_areas").filter((a) => a.plot_id === plot.id);
    const box = boundsOf(plot, areas);
    if (!box) return nothing;
    const pad = Math.max(box.w, box.h) * 0.02 + 0.4;
    const outline = outlineOf(plot);
    const drawn = areas
      .map((area) => ({ area, shape: shapeOf(area) }))
      .filter((a): a is { area: HofArea; shape: HofShape } => !!a.shape)
      .sort((a, b) => PLAN_ORDER[a.area.kind] - PLAN_ORDER[b.area.kind]);
    const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value));
    const arranging = mode === "beds" && this.arranging && this.isAdult;
    // a finger on the plan, in the plan's metres
    const at = (event: PointerEvent) => {
      const plan = (event.currentTarget as SVGGraphicsElement).ownerSVGElement!;
      const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(plan.getScreenCTM()!.inverse());
      return { x: point.x, y: point.y };
    };
    const one = ({ area, shape: stored }: { area: HofArea; shape: HofShape }) => {
      // a block takes its beds along
      const dragged = this.drag && (this.drag.id === area.id || this.drag.id === area.parent_id) ? this.drag : undefined;
      const shape = dragged ? moved(stored, dragged.dx, dragged.dy) : stored;
      const down = (event: PointerEvent) => {
        (event.currentTarget as Element).setPointerCapture(event.pointerId);
        this.dragFrom = at(event);
        this.drag = { id: area.id, dx: 0, dy: 0 };
      };
      const move = (event: PointerEvent) => {
        if (this.drag?.id !== area.id || !this.dragFrom) return;
        const now = at(event);
        this.drag = { id: area.id, dx: snap(now.x - this.dragFrom.x), dy: snap(now.y - this.dragFrom.y) };
      };
      const up = () => {
        if (this.drag?.id !== area.id) return;
        const { dx, dy } = this.drag;
        this.drag = undefined;
        this.dragFrom = undefined;
        if (!dx && !dy) return;
        this.replica.put("hof_areas", area.id, { shape: moved(stored, dx, dy) });
        for (const inside of drawn) {
          if (inside.area.parent_id === area.id) {
            this.replica.put("hof_areas", inside.area.id, { shape: moved(inside.shape, dx, dy) });
          }
        }
      };
      let classes = `a ${area.kind}${arranging ? " movable" : ""}${dragged ? " dragged" : ""}`;
      let style = "";
      let label = area.kind === "bed" ? shortLabel(area.name) : area.kind === "block" ? "" : area.name;
      let ink = "";
      let open: () => void = () => (this.sheet = { type: "bed", id: area.id });
      if (mode === "beds" && area.kind === "bed") {
        const segments = segmentsOf(this.replica, season, area, day);
        const [planted] = segments.filter((s) => s.planting).sort((a, b) => b.to - b.from - (a.to - a.from));
        if (planted) {
          const [background, color] = colors!(planted.crop?.family ?? planted.crop?.name ?? planted.planting!.label ?? "");
          style = `fill:${background}`;
          ink = color;
        } else if (segments.some((s) => s.state === "covered")) classes += " covered";
      }
      if (mode === "animals" && area.kind !== "feature") {
        const here = occupants(this.replica, area.id, day);
        if (here.length) {
          classes += " taken";
          style = `--g:${this.groupColor(here[0])}`;
          label = here.map((group) => group.picture ?? "").join("") || label;
          open = () => (this.sheet = { type: "group", id: here[0].id });
        }
      }
      const [w, h] = roomOf(shape);
      const [cx, cy] = centerOf(shape);
      // a name is written as large as its area allows, and left to the list below if that is too small to read
      const widest = (w * 0.94) / (Math.max(1, [...label].length) * 0.68);
      const size =
        area.kind === "bed" ? clamp(Math.min(w, h) * 0.8, 0.35, 1.4) : Math.min(clamp(Math.min(w, h) * 0.28, 0.45, 1.3), widest);
      const fits =
        label &&
        !(isCircle(shape) && area.kind === "feature") &&
        size >= 0.4 &&
        [...label].length * size * 0.68 <= w * 0.95 &&
        size <= h;
      // arranging: a press takes hold of the area instead of opening it
      const click = arranging ? undefined : open;
      const [onDown, onMove, onUp] = arranging ? [down, move, up] : [undefined, undefined, undefined];
      const body = isRect(shape)
        ? svg`<rect class=${classes} style=${style} x=${shape.x} y=${shape.y} width=${shape.w} height=${shape.h}
            rx=${Math.min(shape.w, shape.h) * 0.12} @click=${click} @pointerdown=${onDown} @pointermove=${onMove}
            @pointerup=${onUp} @pointercancel=${onUp}><title>${area.name}</title></rect>`
        : isCircle(shape)
          ? svg`<circle class=${classes} style=${style} cx=${shape.cx} cy=${shape.cy} r=${shape.radius}
              @click=${click} @pointerdown=${onDown} @pointermove=${onMove} @pointerup=${onUp}
              @pointercancel=${onUp}><title>${area.name}</title></circle>`
          : svg`<polygon class=${classes} style=${style} points=${pointsAttr(shape.points)}
              @click=${click} @pointerdown=${onDown} @pointermove=${onMove} @pointerup=${onUp}
              @pointercancel=${onUp}><title>${area.name}</title></polygon>`;
      return svg`${body}${fits
        ? svg`<text x=${cx} y=${cy} font-size=${size} style=${ink ? `fill:${ink}` : ""}>${label}</text>`
        : nothing}`;
    };
    return html`<svg class="plan ${mode}" role="img" aria-label=${this.localize("hof.plan_of", { plot: plot.name })}
      viewBox="${box.x - pad} ${box.y - pad} ${box.w + 2 * pad} ${box.h + 2 * pad}">
      ${outline ? svg`<polygon class="outline" points=${pointsAttr(outline)} />` : nothing}
      ${drawn.map(one)}
    </svg>`;
  }

  private metres(value: number): string {
    return `${formatAmount(value, undefined)} m`;
  }

  /** A color for each family of the season, in the plan's order, so no two share one. */
  private familyColors(season: HofSeason): (name: string) => [string, string] {
    const families = [...new Set(cropsOf(this.replica, season.id).map((crop) => crop.family ?? crop.name))];
    return (name) => {
      const index = families.indexOf(name);
      return BED_COLORS[(index < 0 ? BED_COLORS.length - 1 : index) % BED_COLORS.length];
    };
  }

  private renderBed(season: HofSeason, bed: HofArea, day: string, bedColor: (name: string) => [string, string]) {
    const t = this.localize;
    const theme = themeOf(this.replica, season.id, bed) || bed.label || "";
    const remarks = remarksOf(this.replica, season.id, bed);
    const segments = segmentsOf(this.replica, season, bed, day);
    const segment = (s: Segment) => {
      const length = s.to - s.from;
      if (!s.planting) {
        return html`<span class="seg idle" style="flex-grow:${length}">${t(s.state === "covered" ? "hof.covered" : "hof.free")}
          <small>${this.metres(length)}</small></span>`;
      }
      const name = s.planting.label ?? s.crop?.name ?? "?";
      const [background, color] = bedColor(s.crop?.family ?? s.crop?.name ?? name);
      const style = `flex-grow:${length};background:${background};color:${color}`;
      const inner = html`${name}<small>${this.metres(length)}</small>`;
      return s.crop
        ? html`<button class="seg ${s.harvest ? "ripe" : ""}" style=${style} title=${name}
            @click=${() => (this.sheet = { type: "crop", id: s.crop!.id })}>${inner}</button>`
        : html`<span class="seg ${s.harvest ? "ripe" : ""}" style=${style} title=${name}>${inner}</span>`;
    };
    return html`<div class="bed">
      <button class="bed-title" @click=${() => (this.sheet = { type: "bed", id: bed.id })}>
        <b>${bed.name}</b><span>${theme}</span><span class="muted" aria-hidden="true">›</span>
      </button>
      <div class="strip">${segments.map(segment)}</div>
      ${remarks.length ? html`<small class="bed-note">${remarks.join(" ")}</small>` : nothing}
    </div>`;
  }

  // ------------------------------------------------------------------ animals

  private groupColor(group: HofGroup): string {
    const index = groupsOf(this.replica).findIndex((g) => g.id === group.id);
    return GROUP_COLORS[Math.max(0, index) % GROUP_COLORS.length];
  }

  /** "resting for 12 days", "not before 25 June", "taken: hens". */
  private targetState(target: Pick<Target, "area" | "closed" | "taken" | "rest">, season: HofSeason): string {
    const t = this.localize;
    if (target.closed) {
      return t("hof.closed_until", { day: this.fmt(season, dayNumber(season.year, `${season.year}-${target.area.animals_from}`)) });
    }
    if (target.taken.length) return t("hof.taken_by", { names: target.taken.map((g) => g.name).join(", ") });
    if (target.rest === undefined || target.rest === null) return t("hof.never_used");
    return target.rest < 1 ? t("hof.rests_today") : t(target.rest === 1 ? "hof.rests_one" : "hof.rests", { n: String(target.rest) });
  }

  private renderAnimals(season: HofSeason) {
    const t = this.localize;
    const groups = groupsOf(this.replica);
    if (!groups.length) {
      return html`<section class="card">
        <h2>${t("hof.no_animals")}</h2>
        <p class="muted small">${t(this.isAdult ? "hof.no_animals_adult" : "hof.empty_child")}</p>
        ${this.isAdult
          ? html`<button class="primary" @click=${() => (this.sheet = { type: "edit-group", id: null })}>${t("hof.add_group")}</button>`
          : nothing}
      </section>`;
    }
    const today = this.day;
    const theirs = new Set(groups.flatMap((group) => [...(group.areas ?? []), ...(stayNow(this.replica, group.id, today)?.areas ?? [])]));
    const plots = plotsOf(this.replica)
      .map((plot) => ({ plot, areas: this.replica.list("hof_areas").filter((a) => a.plot_id === plot.id && theirs.has(a.id)) }))
      .filter(({ areas }) => areas.length);
    const tile = (area: HofArea) => {
      const here = occupants(this.replica, area.id, today);
      if (!here.length) {
        const state = this.targetState(
          { area, closed: !!area.animals_from && today.slice(5) < area.animals_from, taken: [], rest: restDaysOf(this.replica, area.id, today) },
          season,
        );
        return html`<div class="tile idle"><b>${area.name}</b><small>${state}</small></div>`;
      }
      const [first] = here;
      const due = here.some((group) => moveDue(this.replica, group, today));
      const stay = stayNow(this.replica, first.id, today)!;
      return html`<button class="tile" style="--g:${this.groupColor(first)}"
        @click=${() => (this.sheet = { type: "group", id: first.id })}>
        <b>${area.name}</b>
        ${here.map((group) => html`<span>${group.picture ?? ""} ${headcount(group)}</span>`)}
        <small class=${due ? "due" : ""}>${due ? t("hof.move_due") : t("hof.since", { day: this.shortDay(stay.from) })}</small>
      </button>`;
    };
    const rows = plots.flatMap(({ plot, areas }) => [
      plots.length > 1 ? html`<p class="sect">${plot.name}</p>` : nothing,
      ...areas.map(
        (area) => html`<div class="crow"><span class="cname">${area.name}</span>${this.renderStays(season, area, groups)}</div>`,
      ),
    ]);
    return html`
      ${plots.map(
        ({ plot, areas }) => html`<section class="card block">
          <h3>${plot.name}</h3>
          ${this.renderPlan(season, plot, "animals", today)}
          <div class="tiles">${areas.map(tile)}</div>
        </section>`,
      )}
      ${this.replica.list("tasks").some((task) => task.hof_group && !task.done)
        ? html`<section class="card">
            <h2>${t("hof.chores_today")}</h2>
            ${choresDue(this.replica, today).length
              ? html`<ul>${choresDue(this.replica, today).map(({ task }) => this.renderChore(task))}</ul>`
              : html`<p class="empty">${t("today.all_done")}</p>`}
          </section>`
        : nothing}
      <section class="card">
        <h2>${t("hof.groups")}</h2>
        <ul>${groups.map((group) => {
          const stay = stayNow(this.replica, group.id, today);
          const due = moveDue(this.replica, group, today);
          const where = stay?.areas.length ? this.areaNames(stay.areas) : t("hof.nowhere");
          return html`<li class="slim" style="--g:${this.groupColor(group)}">
            <span class="badge">${group.picture ?? ""}</span>
            <div class="body tap" @click=${() => (this.sheet = { type: "group", id: group.id })}>
              <span class="name">${headcount(group)}</span>
              <span class="meta ${due ? "due" : ""}">${[where, due ? t("hof.move_due") : stay && group.rotate_days ? t("hof.since", { day: this.shortDay(stay.from) }) : undefined].filter(Boolean).join(" · ")}</span>
            </div>
            <span class="muted" aria-hidden="true">›</span>
          </li>`;
        })}</ul>
      </section>
      ${rows.length
        ? html`<section class="card chart">
            <h2 class="chart-title">${t("hof.where_they_were")}</h2>
            <div class="crow head"><span></span>${this.renderMonths()}</div>
            ${rows}
          </section>`
        : nothing}
      ${this.isAdult
        ? html`<button class="text" @click=${() => (this.sheet = { type: "edit-group", id: null })}>${t("hof.add_group")}</button>`
        : nothing}
    `;
  }

  /** A chore for the animals: an ordinary task, ticked off here as under Tasks. */
  private renderChore(task: Task) {
    const t = this.localize;
    const due = !!task.due && task.due <= this.day;
    const assignees = task.assignment === "rotating" && task.current_assignee ? [task.current_assignee] : (task.assignees ?? []);
    const meta = [
      task.due && task.due < this.day ? t("tasks.overdue") : undefined,
      task.due && !due ? t("hof.next_due", { day: this.shortDay(task.due) }) : undefined,
      describeRepeat(task.repeat, t),
    ].filter(Boolean);
    const tick = () => {
      if (!mayCheckOff(task, this.me, this.isAdult)) return;
      // as under Tasks; where that would ask who did it, it was whoever ticks
      const doer = this.isAdult ? (defaultDoer(task, this.me) ?? this.me) : this.me;
      if (doer) this.replica.create("completions", { task_id: task.id, member_id: doer, due: task.due });
    };
    return html`<li class=${due ? "" : "slim"}>
      ${due
        ? html`<button class="check" aria-label=${t("hof.tick", { job: task.title })}
            ?disabled=${!mayCheckOff(task, this.me, this.isAdult)} @click=${tick}>✓</button>`
        : nothing}
      ${picture(task.icon)}
      <div class="body"><span class="name">${task.title}</span>
        ${meta.length ? html`<span class="meta">${meta.join(" · ")}</span>` : nothing}</div>
      <span class="who">${assignees.map((id) => avatar(this.replica.get("members", id)))}</span>
      ${task.points ? html`<span class="points">★ ${task.points}</span>` : nothing}
    </li>`;
  }

  private gatheredText(season: HofSeason, groupId: string): string {
    return gathered(this.replica, season.id, groupId)
      .map(({ amount, unit }) => `${formatAmount(amount, undefined)} ${unit}`.trim())
      .join(", ");
  }

  /** An area across the season's year: which group was in it when, up to today. */
  private renderStays(season: HofSeason, area: HofArea, groups: HofGroup[]) {
    const now = dayNumber(season.year, this.day);
    const last = dayNumber(season.year, `${season.year}-12-31`);
    const bars: TemplateResult[] = [];
    for (const group of groups) {
      for (const stay of staysOf(this.replica, group.id, this.day)) {
        if (!stay.areas.includes(area.id)) continue;
        const from = Math.max(0, dayNumber(season.year, stay.from));
        const to = Math.min(last, now, stay.to ? dayNumber(season.year, stay.to) : now);
        if (to < from) continue;
        const left = yearPosition(season.year, from);
        bars.push(html`<i class="bar stay" title=${group.name}
          style="--g:${this.groupColor(group)};left:${(left * 100).toFixed(2)}%;width:${((yearPosition(season.year, to + 1) - left) * 100).toFixed(2)}%"></i>`);
      }
    }
    return html`<span class="track">${bars}
      ${now >= 0 && now <= last ? html`<b class="today" style="left:${(yearPosition(season.year, now + 0.5) * 100).toFixed(2)}%"></b>` : nothing}
    </span>`;
  }

  // ------------------------------------------------------------------ diary

  private renderDiary(season: HofSeason) {
    const t = this.localize;
    const log = logOf(this.replica, season.id);
    const crops = new Map(cropsOf(this.replica, season.id).map((c) => [c.id, c]));
    const jobs = new Map(this.replica.list("hof_jobs").map((j) => [j.id, j]));
    const planNotes = log.filter((e) => e.kind === "plan").sort((a, b) =>
      (a.key ?? "").localeCompare(b.key ?? "", undefined, { numeric: true }),
    );
    const brought = [...crops.values()].filter((crop) => harvested(this.replica, crop.id).length);
    const gave = groupsOf(this.replica).filter((group) => gathered(this.replica, season.id, group.id).length);

    // one entry per note, per day of harvesting, and per half month of ticks
    type Item = { day: string; type: Filter; body: TemplateResult };
    const items: Item[] = [];
    const removable = (entry: HofLog) => this.isAdult || entry.created_by === this.me;
    const remove = (entry: HofLog) =>
      removable(entry)
        ? html`<button class="icon small" aria-label=${t("hof.remove")} title=${t("hof.remove")}
            @click=${() => this.replica.delete("hof_log", entry.id)}>×</button>`
        : nothing;
    const who = (ids: (string | null)[]) =>
      [...new Set(ids)].map((id) => (id ? this.replica.get("members", id)?.name : undefined)).filter(Boolean).join(", ");

    for (const entry of log.filter((e) => e.kind === "note")) {
      const crop = entry.crop_id ? crops.get(entry.crop_id) : undefined;
      items.push({
        day: entry.day,
        type: "note",
        body: html`<div class="entry"><p>${entry.text}</p>
            <small>${[who([entry.created_by]), crop?.name].filter(Boolean).join(" · ")}</small></div>
          ${remove(entry)}`,
      });
    }
    const groupNames = new Map(groupsOf(this.replica).map((g) => [g.id, g.name]));
    const harvestDays = new Map<string, HofLog[]>();
    for (const entry of log.filter((e) => e.kind === "harvest")) {
      harvestDays.set(entry.day, [...(harvestDays.get(entry.day) ?? []), entry]);
    }
    for (const [day, entries] of harvestDays) {
      items.push({
        day,
        type: "harvest",
        body: html`<div class="entry">
          <p><span class="tag harvest">${t("hof.kind.harvest")}</span></p>
          <ul class="plain">${entries.map(
            (entry) => html`<li>${crops.get(entry.crop_id ?? "")?.name ?? groupNames.get(entry.group_id ?? "") ?? "?"}
              ${formatAmount(entry.amount ?? 0, undefined)} ${entry.unit ?? ""} ${remove(entry)}</li>`,
          )}</ul>
          <small>${who(entries.map((e) => e.created_by))}</small>
        </div>`,
      });
    }
    const tickSlots = new Map<number, HofLog[]>();
    for (const entry of log.filter((e) => e.kind === "done" || e.kind === "skipped")) {
      const slot = slotOf(season.year, dayNumber(season.year, entry.day));
      tickSlots.set(slot, [...(tickSlots.get(slot) ?? []), entry]);
    }
    for (const entries of tickSlots.values()) {
      const done = entries.filter((e) => e.kind === "done").length;
      const label =
        done === entries.length
          ? t(done === 1 ? "hof.one_done" : "hof.n_done", { n: String(done) })
          : t("hof.n_marked", { n: String(entries.length) });
      items.push({
        day: entries[0].day, // the newest of them
        type: "done",
        body: html`<details class="entry">
          <summary>${label}</summary>
          <ul class="plain">${[...entries].reverse().map((entry) => {
            const job = jobs.get(entry.job_id ?? "");
            return html`<li>${job ? this.jobTitle(job) : "?"}${entry.kind === "skipped" ? ` (${t("hof.skipped")})` : ""},
              ${this.fmt(season, dayNumber(season.year, entry.day))}${who([entry.created_by]) ? `, ${who([entry.created_by])}` : ""}</li>`;
          })}</ul>
        </details>`,
      });
    }
    const groups = groupsOf(this.replica);
    const moveSlots = new Map<number, { day: string; text: string }[]>();
    const first = `${season.year}-01-01`;
    const lastDay = `${season.year}-12-31`;
    for (const group of groups) {
      for (const stay of staysOf(this.replica, group.id, this.day)) {
        if (stay.from < first || stay.from > lastDay || !stay.areas.length) continue;
        const slot = slotOf(season.year, dayNumber(season.year, stay.from));
        const text = `${t("hof.move_entry", { group: group.name, area: this.areaNames(stay.areas) })}, ${this.shortDay(stay.from)}`;
        moveSlots.set(slot, [...(moveSlots.get(slot) ?? []), { day: stay.from, text }]);
      }
    }
    for (const moves of moveSlots.values()) {
      moves.sort((a, b) => b.day.localeCompare(a.day));
      items.push({
        day: moves[0].day,
        type: "move",
        body: html`<details class="entry">
          <summary><span class="tag animals">${t("hof.mode.animals")}</span>
            ${t(moves.length === 1 ? "hof.one_move" : "hof.n_moves", { n: String(moves.length) })}</summary>
          <ul class="plain">${[...moves].reverse().map((move) => html`<li>${move.text}</li>`)}</ul>
        </details>`,
      });
    }
    items.sort((a, b) => b.day.localeCompare(a.day));
    const shown = items.filter((item) => this.filter === "all" || item.type === this.filter);

    return html`
      <section class="card">
        <h2>${t(gave.length ? "hof.yield_of" : "hof.harvest_of", { year: String(season.year) })}</h2>
        ${gave.length
          ? html`<ul class="yield">${gave.map(
              (group) => html`<li><span>${group.picture ?? ""} ${group.name}</span>
                <span class="amount">${this.gatheredText(season, group.id)}</span></li>`,
            )}</ul>`
          : nothing}
        ${brought.length
          ? html`<ul class="yield">${brought.map((crop) => {
              const [first] = harvested(this.replica, crop.id);
              const plan = expected(crop);
              const planned = !plan
                ? ""
                : plan.max !== plan.min
                  ? t("hof.plan_range", { min: formatAmount(plan.min, undefined), max: formatAmount(plan.max, undefined) })
                  : t("hof.plan_about", { n: formatAmount(plan.min, undefined) });
              const goal = plan?.max ?? 0;
              const comparable = goal > 0 && first.unit === (plan?.unit || first.unit);
              return html`<li>
                <span>${crop.name} ${planned ? html`<small>${planned}</small>` : nothing}</span>
                <span class="amount">${this.amounts(crop.id)}</span>
                ${comparable
                  ? html`<span class="meter"><i style="width:${Math.max(2, Math.min(100, (first.amount / goal) * 100)).toFixed(0)}%"></i></span>`
                  : nothing}
              </li>`;
            })}</ul>`
          : gave.length
            ? nothing
            : html`<p class="empty">${t("hof.no_harvest")}</p>`}
      </section>
      ${planNotes.length
        ? html`<section class="card">
            <h2>${t("hof.about_plan")}</h2>
            ${planNotes.map(
              (note) => html`<details class="plan-note">
                <summary>${note.title ?? t("hof.note")}</summary><p>${note.text}</p>
              </details>`,
            )}
          </section>`
        : nothing}
      <div class="chips filters">
        ${((groups.length ? ["all", "harvest", "note", "done", "move"] : ["all", "harvest", "note", "done"]) as Filter[]).map(
          (filter) => html`<button class="chip ${this.filter === filter ? "active" : ""}"
            @click=${() => (this.filter = filter)}>${t(`hof.filter.${filter}`)}</button>`,
        )}
      </div>
      <section class="card">
        ${shown.length
          ? html`<ul class="feed">${shown.map((item) => {
              const date = new Date(`${item.day}T12:00:00Z`);
              return html`<li>
                <span class="day"><b>${date.toLocaleDateString(undefined, { day: "numeric", timeZone: "UTC" })}</b>
                  ${date.toLocaleDateString(undefined, { month: "short", timeZone: "UTC" })}</span>
                ${item.body}
              </li>`;
            })}</ul>`
          : html`<p class="empty">${t("hof.diary_empty")}</p>`}
      </section>
    `;
  }

  // ------------------------------------------------------------------ doing

  /** A tick is its job's season's: also for a job last year left open over the new year. */
  private mark(job: HofJob, kind: "done" | "skipped") {
    this.replica.create("hof_log", { season_id: job.season_id, day: this.day, kind, job_id: job.id });
  }

  private newSeason(year: number) {
    this.seasonId = this.replica.create("hof_seasons", {
      year,
      name: this.localize("hof.season_name", { year: String(year) }),
    });
    this.sheet = undefined;
  }

  /**
   * Next year with the same plan: the crops and their windows, nothing of
   * the diary. With `rotate`, every planting moves one bed on.
   */
  private copySeason(season: HofSeason, rotate: boolean) {
    const exported = exportHofFile(this.replica, season, this.day);
    const file = { ...(rotate ? rotateBeds(exported) : exported), season: season.year + 1 };
    file.name = season.name.includes(String(season.year))
      ? season.name.replace(String(season.year), String(season.year + 1))
      : `${season.name} ${season.year + 1}`;
    this.seasonId = applyImport(planImport(file, this.replica, this.day), this.replica, false);
    this.sheet = undefined;
  }

  private fileInput() {
    return html`<input class="hof-file" type="file" hidden accept=".json,application/json"
      @change=${(e: Event) => void this.readFile(e.target as HTMLInputElement)} />`;
  }

  private pickFile() {
    this.renderRoot.querySelector<HTMLInputElement>("input.hof-file")?.click();
  }

  private async readFile(input: HTMLInputElement) {
    const file = input.files?.[0];
    input.value = "";
    if (!file) return;
    if (file.size > MAX_FILE_BYTES) {
      this.sheet = { type: "import", problems: [{ path: "", code: "too_big", detail: String(MAX_FILE_BYTES / 1000) }], removeGone: false };
      return;
    }
    const result = readHofFile(await file.text());
    this.sheet = result.file
      ? { type: "import", plan: planImport(result.file, this.replica, this.day), removeGone: false }
      : { type: "import", problems: result.problems, removeGone: false };
  }

  private download(season: HofSeason) {
    const file = exportHofFile(this.replica, season, this.day);
    const url = URL.createObjectURL(new Blob([`${JSON.stringify(file, null, 2)}\n`], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `${file.id}-${file.season}.hof.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  private lists(): ShoppingList[] {
    return this.replica
      .list("shopping_lists")
      .sort((a, b) => (a.position ?? 0) - (b.position ?? 0) || a.created_at.localeCompare(b.created_at));
  }

  private field<T extends HTMLElement = HTMLInputElement>(name: string): T | null {
    return this.renderRoot.querySelector<T>(`.sheet [name="${name}"]`);
  }

  // ------------------------------------------------------------------ sheets

  private renderSheet(season: HofSeason | undefined) {
    const sheet = this.sheet;
    if (!sheet) return nothing;
    const t = this.localize;
    const close = () => (this.sheet = undefined);
    let title: string;
    let body: unknown;
    if (sheet.type === "import") {
      title = t("hof.import");
      body = this.importSheet(sheet);
    } else if (!season) {
      return nothing;
    } else if (sheet.type === "crop") {
      const crop = sheet.id ? this.replica.get("hof_crops", sheet.id) : undefined;
      if (sheet.id && !crop) return nothing;
      title = crop?.name ?? t("hof.around");
      body = this.cropSheet(this.seasonOf(crop, season), crop, sheet);
    } else if (sheet.type === "job") {
      title = t(sheet.id ? "hof.edit_step" : "hof.add_step");
      body = this.jobSheet(season, sheet);
    } else if (sheet.type === "group") {
      const group = this.replica.get("hof_groups", sheet.id);
      if (!group) return nothing;
      title = `${group.picture ?? ""} ${headcount(group)}`.trim();
      body = this.groupSheet(season, group, sheet);
    } else if (sheet.type === "edit-group") {
      const group = sheet.id ? this.replica.get("hof_groups", sheet.id) : undefined;
      if (sheet.id && !group) return nothing;
      title = t(group ? "hof.edit_group" : "hof.add_group");
      body = this.editGroupSheet(group);
    } else if (sheet.type === "new-crop") {
      title = t("hof.add_crop");
      body = this.newCropSheet(season);
    } else if (sheet.type === "harvest") {
      const crop = sheet.cropId ? this.replica.get("hof_crops", sheet.cropId) : undefined;
      const group = sheet.groupId ? this.replica.get("hof_groups", sheet.groupId) : undefined;
      if (!crop && !group) return nothing;
      title = crop ? t("hof.harvest_title", { crop: crop.name }) : t("hof.yield_title", { group: group!.name });
      body = this.harvestSheet(this.seasonOf(crop, season), crop, group);
    } else if (sheet.type === "note") {
      title = t("hof.add_note");
      body = this.noteSheet(season, sheet.cropId);
    } else if (sheet.type === "shop") {
      const job = this.replica.get("hof_jobs", sheet.jobId);
      if (!job) return nothing;
      title = this.jobTitle(job);
      body = this.shopSheet(job);
    } else if (sheet.type === "bed") {
      const bed = this.replica.get("hof_areas", sheet.id);
      if (!bed) return nothing;
      title = bed.name;
      body = this.bedSheet(season, bed);
    } else if (sheet.type === "planting") {
      const bed = this.replica.get("hof_areas", sheet.areaId);
      if (!bed) return nothing;
      title = t("hof.add_planting_in", { bed: bed.name });
      body = this.plantingSheet(season, bed);
    } else if (sheet.type === "new-plot") {
      title = t("hof.add_plot");
      body = this.newPlotSheet();
    } else if (sheet.type === "plot") {
      const plot = this.replica.get("hof_plots", sheet.id);
      if (!plot) return nothing;
      title = plot.name;
      body = this.plotSheet(plot);
    } else if (sheet.type === "new-area") {
      const plot = this.replica.get("hof_plots", sheet.plotId);
      if (!plot) return nothing;
      title = t("hof.add_area");
      body = this.newAreaSheet(plot);
    } else {
      title = t("hof.seasons");
      body = this.seasonSheet(season, sheet);
    }
    return html`<div class="sheet-backdrop" @click=${(e: Event) => e.target === e.currentTarget && close()}>
      <section class="sheet" role="dialog" aria-label=${title}>
        <span class="handle"></span>
        <header><h2>${title}</h2><button class="text" @click=${close}>${t("hof.close")}</button></header>
        ${body}
      </section>
    </div>`;
  }

  /** A step in a crop's or a group's sheet: what, when, and where it stands. */
  private renderStep(season: HofSeason, job: HofJob, view: JobView | undefined, editing: boolean, crop?: HofCrop) {
    const t = this.localize;
    const now = dayNumber(season.year, this.day);
    const { start } = windowOf(season, job);
    const shift = (days: number) => {
      const move = (md: string) => monthDay(dateOf(season.year, dayNumber(season.year, `${season.year}-${md}`) + days));
      this.replica.put("hof_jobs", job.id, { from: move(job.from), to: move(job.to) });
    };
    let state: unknown = nothing;
    if (editing) {
      state = html`<span class="move">
        <button aria-label=${t("hof.earlier")} title=${t("hof.earlier")} @click=${() => shift(-7)}>‹</button>
        <button aria-label=${t("hof.later")} title=${t("hof.later")} @click=${() => shift(7)}>›</button>
        <button aria-label=${t("hof.edit_step")} title=${t("hof.edit_step")}
          @click=${() => (this.sheet = { type: "job", id: job.id, cropId: job.crop_id ?? null, groupId: job.group_id ?? null })}>✎</button>
      </span>`;
    } else if (job.kind === "harvest" && crop) {
      state = html`<button class="chip" @click=${() => (this.sheet = { type: "harvest", cropId: crop.id })}>
        ${t("hof.add_harvest")}</button>`;
    } else if (view?.entry) {
      const by = view.entry.created_by ? this.replica.get("members", view.entry.created_by) : undefined;
      state = html`<span class="state ${view.entry.kind}">${view.entry.kind === "done" ? "✓" : t("hof.skipped")}
          ${this.fmt(season, dayNumber(season.year, view.entry.day))}</span>${by ? avatar(by) : nothing}`;
    } else if (view?.state === "now") {
      state = html`<button class="check" aria-label=${t("hof.tick", { job: this.jobTitle(job) })}
        @click=${() => this.mark(job, "done")}>✓</button>`;
    } else if (view?.state === "missed") {
      state = html`<span class="state missed">${t("hof.window_gone")}</span>
        <button class="text" @click=${() => this.mark(job, "done")}>${t("hof.done")}</button>`;
    } else if (view?.state === "next" && start > now) {
      state = html`<span class="state">${t("hof.from_day", { day: this.fmt(season, start) })}</span>`;
    }
    const meta = [this.span(season, job), job.note, job.optional ? t("hof.optional") : undefined];
    if (job.kind === "harvest" && crop && this.amounts(crop.id)) meta.push(t("hof.so_far", { amount: this.amounts(crop.id) }));
    return html`<li>
      <span class="kind ${job.group_id ? "animals" : job.kind}"></span>
      <div class="body"><span class="name">${this.jobTitle(job)}</span>
        <span class="meta">${meta.filter(Boolean).join(" · ")}</span></div>
      ${state}
    </li>`;
  }

  private cropSheet(season: HofSeason, crop: HofCrop | undefined, sheet: Extract<Sheet, { type: "crop" }>) {
    const t = this.localize;
    const cropId = crop?.id ?? null;
    const jobs = jobsOf(this.replica, season.id, cropId);
    const views = new Map(jobViews(this.replica, season, this.day).map((v) => [v.job.id, v]));
    const notes = crop ? logOf(this.replica, season.id).filter((e) => e.kind === "note" && e.crop_id === crop.id) : [];
    const plan = crop ? expected(crop) : undefined;
    const planned = plan
      ? `${
          plan.max !== plan.min
            ? `${formatAmount(plan.min, undefined)}–${formatAmount(plan.max, undefined)}`
            : formatAmount(plan.min, undefined)
        } ${plan.unit}`.trim()
      : "";
    const places = crop ? placesOf(this.replica, season.id, crop.id) : [];
    return html`
      ${crop?.skipped ? html`<p class="hint">${t("hof.left_out_text")}</p>` : nothing}
      ${places.length
        ? html`<div class="places">${places.map(({ area, planting }) => {
            const stretch =
              typeof planting.from_m === "number" && typeof planting.to_m === "number"
                ? this.metres(planting.to_m - planting.from_m)
                : undefined;
            return html`<button class="place" @click=${() => (this.sheet = { type: "bed", id: area.id })}>
              ${[area.name, planting.label !== crop!.name ? planting.label : undefined, stretch, planting.amount].filter(Boolean).join(" · ")}</button>`;
          })}</div>`
        : nothing}
      <div class="mini">${this.renderMonths()}${this.renderTrack(season, jobs, new Set(KINDS))}</div>
      <h3>${t("hof.steps")}</h3>
      ${jobs.length
        ? html`<ul>${jobs.map((job) => this.renderStep(season, job, views.get(job.id), !!sheet.editing, crop))}</ul>`
        : html`<p class="empty">${t("hof.no_steps")}</p>`}
      ${crop && (crop.spacing || crop.notes || crop.family || planned)
        ? html`<h3>${t("hof.good_to_know")}</h3>
            <dl>
              ${crop.family ? html`<dt>${t("hof.family")}</dt><dd>${crop.family}</dd>` : nothing}
              ${crop.spacing ? html`<dt>${t("hof.spacing")}</dt><dd>${crop.spacing}</dd>` : nothing}
              ${planned ? html`<dt>${t("hof.expected")}</dt><dd>${planned}</dd>` : nothing}
              ${crop.notes ? html`<dt>${t("hof.tip")}</dt><dd>${crop.notes}</dd>` : nothing}
            </dl>`
        : nothing}
      ${notes.length
        ? html`<h3>${t("hof.filter.note")}</h3>
            <ul>${notes.map(
              (note) => html`<li class="slim"><div class="body"><span class="name">${note.text}</span>
                <span class="meta">${this.fmt(season, dayNumber(season.year, note.day))}</span></div></li>`,
            )}</ul>`
        : nothing}
      <div class="foot">
        ${crop
          ? html`<button class="text" @click=${() => (this.sheet = { type: "note", cropId: crop.id })}>
              ${t("hof.add_note")}</button>`
          : nothing}
        ${this.isAdult
          ? html`<button class="text" @click=${() => (this.sheet = { ...sheet, editing: !sheet.editing })}>
                ${t(sheet.editing ? "hof.finish" : "hof.change_times")}</button>
              <button class="text" @click=${() => (this.sheet = { type: "job", id: null, cropId })}>
                ${t("hof.add_step")}</button>
              ${crop
                ? html`<button class="text"
                      @click=${() => this.replica.put("hof_crops", crop.id, { skipped: crop.skipped ? null : true })}>
                      ${t(crop.skipped ? "hof.take_back" : "hof.leave_out")}</button>
                    <button class="text danger" @click=${() => this.removeCrop(crop)}>${t("hof.delete_crop")}</button>`
                : nothing}`
          : nothing}
      </div>
    `;
  }

  private removeCrop(crop: HofCrop) {
    if (!confirm(this.localize("hof.confirm_delete_crop", { crop: crop.name }))) return;
    this.replica.delete("hof_crops", crop.id);
    this.sheet = undefined;
  }

  private jobSheet(season: HofSeason, sheet: Extract<Sheet, { type: "job" }>) {
    const t = this.localize;
    const job = sheet.id ? this.replica.get("hof_jobs", sheet.id) : undefined;
    const back = (): Sheet =>
      sheet.groupId ? { type: "group", id: sheet.groupId, editing: true } : { type: "crop", id: sheet.cropId, editing: true };
    const { year } = season;
    const from = job?.from ?? monthDay(this.day);
    const to = job?.to ?? monthDay(this.day);
    // a window into the next year ends on a date of that year
    const toYear = to < from ? year + 1 : year;
    const save = (event: Event) => {
      event.preventDefault();
      const title = this.field("title")!.value.trim();
      const kind = this.field<HTMLSelectElement>("kind")!.value as HofJobKind;
      const start = this.field("from")!.value;
      const end = this.field("to")!.value;
      if (!start || !end || (!title && kind !== "harvest")) return;
      const fields = {
        kind,
        title: title || null,
        from: monthDay(start),
        to: monthDay(end),
        note: this.field("note")!.value.trim() || null,
        optional: this.field("optional")!.checked || null,
        after_frost: this.field("after_frost")!.checked || null,
      };
      if (job) this.replica.put("hof_jobs", job.id, fields);
      else {
        this.replica.create("hof_jobs", {
          season_id: season.id,
          crop_id: sheet.cropId,
          group_id: sheet.groupId ?? null,
          ...fields,
        });
      }
      this.sheet = back();
    };
    // what comes round for animals has its time, and no other kind
    const kinds: HofJobKind[] = sheet.groupId ? ["care"] : sheet.cropId ? KINDS : ["care", "indoors", "outdoors"];
    return html`<form class="form" @submit=${save}>
      <label>${t("hof.what")}
        <select name="kind">${kinds.map(
          (kind) => html`<option value=${kind} ?selected=${(job?.kind ?? kinds[0]) === kind}>${t(`hof.kind.${kind}`)}</option>`,
        )}</select></label>
      <label>${t("hof.step_title")}<input name="title" maxlength="120" .value=${job?.title ?? ""} /></label>
      <div class="row">
        <label>${t("hof.from")}<input name="from" type="date" required min="${year}-01-01" max="${year}-12-31"
          .value=${`${year}-${from}`} /></label>
        <label>${t("hof.to")}<input name="to" type="date" required min="${year}-01-01" max="${year + 1}-12-31"
          .value=${`${toYear}-${to}`} /></label>
      </div>
      <label>${t("hof.note")}<input name="note" maxlength="200" .value=${job?.note ?? ""} /></label>
      <label class="tick"><input name="optional" type="checkbox" .checked=${!!job?.optional} />${t("hof.optional_long")}</label>
      <label class="tick"><input name="after_frost" type="checkbox" .checked=${!!job?.after_frost} />${t("hof.after_frost")}</label>
      <div class="row end">
        ${job
          ? html`<button type="button" class="text danger"
              @click=${() => {
                this.replica.delete("hof_jobs", job.id);
                this.sheet = back();
              }}>${t("hof.delete_step")}</button>`
          : nothing}
        <button type="button" class="text" @click=${() => (this.sheet = back())}>${t("hof.cancel")}</button>
        <button class="primary" type="submit">${t("hof.save")}</button>
      </div>
    </form>`;
  }

  private newCropSheet(season: HofSeason) {
    const t = this.localize;
    const save = (event: Event) => {
      event.preventDefault();
      const name = this.field("name")!.value.trim();
      if (!name) return;
      const position = Math.max(-1, ...cropsOf(this.replica, season.id).map((c) => c.position ?? 0)) + 1;
      const id = this.replica.create("hof_crops", {
        season_id: season.id,
        name,
        family: this.field("family")!.value.trim() || null,
        spacing: this.field("spacing")!.value.trim() || null,
        position,
      });
      this.sheet = { type: "crop", id, editing: true };
    };
    return html`<form class="form" @submit=${save}>
      <label>${t("hof.crop_name")}<input name="name" required maxlength="120" /></label>
      <label>${t("hof.family")}<input name="family" maxlength="60" /></label>
      <label>${t("hof.spacing")}<input name="spacing" maxlength="120" /></label>
      <div class="row end"><button class="primary" type="submit">${t("hof.save")}</button></div>
    </form>`;
  }

  /** Note what a crop, or a group of animals, gave. */
  private harvestSheet(season: HofSeason, crop: HofCrop | undefined, group: HofGroup | undefined) {
    const t = this.localize;
    const last = logOf(this.replica, season.id).find(
      (e) => e.kind === "harvest" && (crop ? e.crop_id === crop.id : e.group_id === group!.id),
    );
    // the unit of the last time; a crop's plan may name one, animals have none to guess
    const unit = last?.unit ?? (crop ? (crop.yield_unit ?? "kg") : "");
    const save = (event: Event) => {
      event.preventDefault();
      const amount = Number(this.field("amount")!.value.replace(",", "."));
      const day = this.field("day")!.value;
      if (!(amount > 0) || !day) return;
      this.replica.create("hof_log", {
        season_id: season.id,
        day,
        kind: "harvest",
        ...(crop ? { crop_id: crop.id } : { group_id: group!.id }),
        amount,
        unit: this.field("unit")!.value.trim() || null,
      });
      this.say(t("hof.harvest_noted"));
      this.sheet = group ? { type: "group", id: group.id } : undefined;
    };
    const sum = crop ? this.amounts(crop.id) : this.gatheredText(season, group!.id);
    return html`<form class="form" @submit=${save}>
      <div class="row">
        <label>${t("hof.amount")}<input name="amount" required inputmode="decimal" pattern="[0-9]+([.,][0-9]+)?" /></label>
        <label>${t("hof.unit")}<input name="unit" maxlength="20" .value=${unit} /></label>
      </div>
      <label>${t("hof.day")}<input name="day" type="date" required .value=${this.day} /></label>
      ${sum ? html`<p class="muted small">${t("hof.so_far", { amount: sum })}</p>` : nothing}
      <div class="row end"><button class="primary" type="submit">${t(crop ? "hof.note_harvest" : "hof.note_yield")}</button></div>
    </form>`;
  }

  private noteSheet(season: HofSeason, cropId: string | null) {
    const t = this.localize;
    const save = (event: Event) => {
      event.preventDefault();
      const text = this.field<HTMLTextAreaElement>("text")!.value.trim();
      if (!text) return;
      this.replica.create("hof_log", {
        season_id: season.id,
        day: this.day,
        kind: "note",
        text,
        crop_id: this.field<HTMLSelectElement>("crop")!.value || null,
      });
      this.sheet = cropId ? { type: "crop", id: cropId } : undefined;
    };
    return html`<form class="form" @submit=${save}>
      <label>${t("hof.what_happened")}<textarea name="text" required maxlength="1000" rows="4"></textarea></label>
      <label>${t("hof.crop")}
        <select name="crop">
          <option value="">${t("hof.no_crop")}</option>
          ${cropsOf(this.replica, season.id).map(
            (crop) => html`<option value=${crop.id} ?selected=${crop.id === cropId}>${crop.name}</option>`,
          )}
        </select></label>
      <div class="row end"><button class="primary" type="submit">${t("hof.save")}</button></div>
    </form>`;
  }

  private shopSheet(job: HofJob) {
    const t = this.localize;
    const lists = this.lists();
    const preferred = lists.find((l) => l.id === localStorage.getItem(LIST_KEY)) ?? lists[0];
    const add = (event: Event) => {
      event.preventDefault();
      const listId = this.field<HTMLSelectElement>("list")!.value;
      const list = lists.find((l) => l.id === listId);
      if (!list) return;
      const items = this.replica.list("shopping_items").filter((i) => i.list_id === listId);
      const present = new Set(items.filter((i) => !i.checked).map((i) => i.name.toLocaleLowerCase()));
      let position = Math.max(0, ...items.map((i) => i.position ?? 0));
      let added = 0;
      this.renderRoot.querySelectorAll<HTMLInputElement>(".sheet input[name=item]:checked").forEach((box) => {
        const item = job.shopping![Number(box.value)];
        if (present.has(item.name.toLocaleLowerCase())) return;
        present.add(item.name.toLocaleLowerCase());
        this.replica.create("shopping_items", {
          list_id: listId,
          name: item.name,
          note: item.quantity ?? null,
          position: ++position,
        });
        added++;
      });
      this.say(t("hof.on_list", { n: String(added), list: list.name }));
      this.sheet = undefined;
    };
    if (!lists.length) return html`<p class="empty">${t("hof.no_list")}</p>`;
    return html`<form class="form" @submit=${add}>
      <div class="shoplist">
        ${(job.shopping ?? []).map(
          (item, index) => html`<label class="tick"><input type="checkbox" name="item" value=${index} checked />
            <span>${item.name}</span>${item.quantity ? html`<small>${item.quantity}</small>` : nothing}</label>`,
        )}
      </div>
      <label>${t("hof.list")}
        <select name="list">${lists.map(
          (list) => html`<option value=${list.id} ?selected=${list.id === preferred?.id}>${list.name}</option>`,
        )}</select></label>
      <div class="row end"><button class="primary" type="submit">${t("hof.put_on_list")}</button></div>
    </form>`;
  }

  private groupSheet(season: HofSeason, group: HofGroup, sheet: Extract<Sheet, { type: "group" }>) {
    const t = this.localize;
    const today = this.day;
    const stay = stayNow(this.replica, group.id, today);
    const targets = targetsOf(this.replica, group, today);
    const jobs = groupJobs(this.replica, season.id, group.id);
    const views = new Map(jobViews(this.replica, season, today).map((v) => [v.job.id, v]));
    const plots = new Map(this.replica.list("hof_plots").map((p) => [p.id, p.name]));
    const severalPlots = plots.size > 1;
    const put = (areas: string[], name: string) => {
      this.replica.create("hof_moves", { group_id: group.id, day: today, areas });
      this.say(t("hof.moved", { group: group.name, area: name }));
      this.sheet = undefined;
    };
    const remove = () => {
      if (!confirm(t("hof.confirm_delete_group", { name: group.name }))) return;
      this.replica.delete("hof_groups", group.id);
      this.sheet = undefined;
    };
    const chips = [
      stay?.areas.length
        ? `${this.areaNames(stay.areas)} · ${t("hof.since", { day: this.shortDay(stay.from) })}`
        : undefined,
      group.rotate_days ? t("hof.rotate_every", { n: String(group.rotate_days) }) : undefined,
    ].filter(Boolean);
    return html`
      ${chips.length ? html`<div class="places">${chips.map((chip) => html`<span class="place">${chip}</span>`)}</div>` : nothing}
      ${group.notes ? html`<p class="muted small">${group.notes}</p>` : nothing}
      ${stay && moveDue(this.replica, group, today)
        ? html`<p class="hint">${t("hof.there_for", { area: this.areaNames(stay.areas), n: String(daysThere(stay, today)) })}.
            ${t("hof.move_due")}.</p>`
        : nothing}
      ${targets.length
        ? html`<h3>${t("hof.move_to")}</h3>
            <ul>${targets.map((target) => {
              const state = this.targetState(target, season);
              const blocked = target.closed || target.taken.length > 0;
              return html`<li class="slim">
                <div class="body"><span class="name">${target.area.name}</span>
                  <span class="meta">${[severalPlots ? plots.get(target.area.plot_id) : undefined, state].filter(Boolean).join(" · ")}</span></div>
                ${blocked
                  ? nothing
                  : html`${stay?.areas.length
                        ? html`<button class="text" @click=${() => put([...stay.areas, target.area.id], target.area.name)}>${t("hof.also_here")}</button>`
                        : nothing}
                      <button class="chip" @click=${() => put([target.area.id], target.area.name)}>${t("hof.here")}</button>`}
              </li>`;
            })}</ul>`
        : nothing}
      <h3>${t("hof.chores")}</h3>
      ${choresOf(this.replica, group.id).length
        ? html`<ul>${choresOf(this.replica, group.id).map((task) => this.renderChore(task))}</ul>`
        : html`<p class="muted small">${t("hof.chores_hint")}</p>`}
      <div class="row">
        <button class="chip" @click=${() => (this.sheet = { type: "harvest", groupId: group.id })}>${t("hof.add_yield")}</button>
        ${this.gatheredText(season, group.id)
          ? html`<span class="muted">${t("hof.gathered", { amount: this.gatheredText(season, group.id) })}</span>`
          : nothing}
      </div>
      ${jobs.length || sheet.editing
        ? html`<h3>${t("hof.in_the_year")}</h3>
            ${jobs.length
              ? html`<div class="mini">${this.renderMonths()}${this.renderTrack(season, jobs, new Set(KINDS), true)}</div>
                  <ul>${jobs.map((job) => this.renderStep(season, job, views.get(job.id), !!sheet.editing))}</ul>`
              : html`<p class="empty">${t("hof.no_steps")}</p>`}`
        : nothing}
      ${this.isAdult
        ? html`<div class="foot">
            <button class="text" @click=${() => (this.sheet = { ...sheet, editing: !sheet.editing })}>
              ${t(sheet.editing ? "hof.finish" : "hof.change_times")}</button>
            <button class="text" @click=${() => (this.sheet = { type: "job", id: null, cropId: null, groupId: group.id })}>
              ${t("hof.add_step")}</button>
            <button class="text" @click=${() => (this.sheet = { type: "edit-group", id: group.id })}>${t("hof.edit_group")}</button>
            <button class="text danger" @click=${remove}>${t("hof.delete_group")}</button>
          </div>`
        : nothing}
    `;
  }

  private editGroupSheet(group: HofGroup | undefined) {
    const t = this.localize;
    const plots = plotsOf(this.replica);
    const areas = this.replica.list("hof_areas").filter((a) => a.kind !== "bed" && a.kind !== "feature");
    const chosen = new Set(group?.areas ?? []);
    const save = (event: Event) => {
      event.preventDefault();
      const name = this.field("name")!.value.trim();
      if (!name) return;
      const whole = (field: string) => {
        const value = Math.round(Number(this.field(field)!.value));
        return value > 0 ? value : null;
      };
      const picked = [...this.renderRoot.querySelectorAll<HTMLInputElement>(".sheet input[name=area]:checked")].map((box) => box.value);
      // the order it moves on in: as it was, then what is new
      const order = [...(group?.areas ?? []).filter((id) => picked.includes(id)), ...picked.filter((id) => !chosen.has(id))];
      const fields = {
        name,
        picture: this.field("picture")!.value.trim() || null,
        count: whole("count"),
        unit: this.field("unit")!.value.trim() || null,
        rotate_days: order.length >= 2 ? whole("rotate_days") : null,
        areas: order.length ? order : null,
      };
      if (group) {
        this.replica.put("hof_groups", group.id, fields);
        this.sheet = { type: "group", id: group.id };
      } else {
        const position = Math.max(-1, ...groupsOf(this.replica).map((g) => g.position ?? 0)) + 1;
        this.sheet = { type: "group", id: this.replica.create("hof_groups", { ...fields, position }) };
      }
    };
    return html`<form class="form" @submit=${save}>
      <div class="row">
        <label>${t("hof.group_name")}<input name="name" required maxlength="120" .value=${group?.name ?? ""} /></label>
        <label class="narrow">${t("hof.picture")}<input name="picture" maxlength="16" .value=${group?.picture ?? ""} /></label>
      </div>
      <div class="row">
        <label>${t("hof.count")}<input name="count" inputmode="numeric" pattern="[0-9]*" .value=${group?.count ? String(group.count) : ""} /></label>
        <label>${t("hof.count_unit")}<input name="unit" maxlength="30" .value=${group?.unit ?? ""} /></label>
      </div>
      <h3>${t("hof.group_areas")}</h3>
      ${areas.length
        ? plots.map((plot) => {
            const here = areas.filter((a) => a.plot_id === plot.id);
            return here.length
              ? html`${plots.length > 1 ? html`<p class="when">${plot.name}</p>` : nothing}
                  ${here.map(
                    (area) => html`<label class="tick"><input type="checkbox" name="area" value=${area.id}
                      .checked=${chosen.has(area.id)} />${area.name}</label>`,
                  )}`
              : nothing;
          })
        : html`<p class="empty">${t("hof.no_areas_yet")}</p>`}
      <label>${t("hof.rotate_days")}<input name="rotate_days" inputmode="numeric" pattern="[0-9]*"
        .value=${group?.rotate_days ? String(group.rotate_days) : ""} /></label>
      <div class="row end">
        <button type="button" class="text"
          @click=${() => (this.sheet = group ? { type: "group", id: group.id } : undefined)}>${t("hof.cancel")}</button>
        <button class="primary" type="submit">${t("hof.save")}</button>
      </div>
    </form>`;
  }

  private bedSheet(season: HofSeason, bed: HofArea) {
    const t = this.localize;
    const plantings = plantingsOf(this.replica, season.id, bed.id).sort((a, b) => a.from.localeCompare(b.from));
    const size = [
      typeof bed.length_m === "number" ? this.metres(bed.length_m) : undefined,
      typeof bed.width_m === "number" ? this.metres(bed.width_m) : undefined,
    ].filter(Boolean).join(" × ");
    const remove = () => {
      if (!confirm(t("hof.confirm_delete_area", { name: bed.name }))) return;
      this.replica.delete("hof_areas", bed.id);
      this.sheet = undefined;
    };
    const shape = shapeOf(bed);
    const rect = shape && isRect(shape) ? shape : undefined;
    const amount = (name: string) => {
      const raw = this.field(name)!.value.trim().replace(",", ".");
      return raw === "" ? NaN : Number(raw);
    };
    const place = (event: Event) => {
      event.preventDefault();
      const [x, y, w, h] = ["x", "y", "w", "h"].map(amount);
      if (![x, y, w, h].every(Number.isFinite) || w <= 0 || h <= 0) return;
      this.replica.put("hof_areas", bed.id, { shape: { x, y, w, h } });
      this.say(t("hof.placed", { name: bed.name }));
    };
    const position = this.isAdult
      ? html`<h3>${t("hof.position")}</h3>
          ${shape && !rect
            ? html`<p class="muted small">${t("hof.shape_from_file")}</p>`
            : html`<form class="form" @submit=${place}>
                <div class="row">
                  <label>${t("hof.pos_x")}<input name="x" inputmode="decimal" required .value=${rect ? formatAmount(rect.x, undefined) : ""} /></label>
                  <label>${t("hof.pos_y")}<input name="y" inputmode="decimal" required .value=${rect ? formatAmount(rect.y, undefined) : ""} /></label>
                </div>
                <div class="row">
                  <label>${t("hof.pos_w")}<input name="w" inputmode="decimal" required
                    .value=${formatAmount(rect?.w ?? bed.width_m ?? 1, undefined)} /></label>
                  <label>${t("hof.pos_h")}<input name="h" inputmode="decimal" required
                    .value=${formatAmount(rect?.h ?? bed.length_m ?? 1, undefined)} /></label>
                </div>
                <div class="row end"><button class="chip" type="submit">${t("hof.save_position")}</button></div>
              </form>`}
          ${shape
            ? html`<button class="text inline" @click=${() => this.replica.put("hof_areas", bed.id, { shape: null })}>
                ${t("hof.remove_position")}</button>`
            : nothing}`
      : nothing;
    if (bed.kind !== "bed") {
      return html`
        <p class="muted small">${[t(`hof.area.${bed.kind}`), size, bed.notes].filter(Boolean).join(" · ")}</p>
        ${position}
        ${this.isAdult
          ? html`<div class="foot"><button class="text danger" @click=${remove}>${t("hof.delete_area")}</button></div>`
          : nothing}
      `;
    }
    return html`
      ${size || bed.notes ? html`<p class="muted small">${[size, bed.notes].filter(Boolean).join(" · ")}</p>` : nothing}
      <h3>${t("hof.in_the_bed", { year: String(season.year) })}</h3>
      ${plantings.length
        ? html`<ul>${plantings.map((planting) => {
            const crop = planting.crop_id ? this.replica.get("hof_crops", planting.crop_id) : undefined;
            const { start, end } = inGround(season, planting);
            const stretch =
              typeof planting.from_m === "number" && typeof planting.to_m === "number"
                ? `${formatAmount(planting.from_m, undefined)}–${this.metres(planting.to_m)}`
                : undefined;
            const meta = [stretch, t("hof.from_to", { from: this.fmt(season, start), to: this.fmt(season, end) }), planting.amount, planting.notes];
            return html`<li>
              <div class="body ${crop ? "tap" : ""}" @click=${() => crop && (this.sheet = { type: "crop", id: crop.id })}>
                <span class="name">${planting.label ?? crop?.name ?? "?"}</span>
                <span class="meta">${meta.filter(Boolean).join(" · ")}</span></div>
              ${this.isAdult
                ? html`<button class="icon small" aria-label=${t("hof.remove")} title=${t("hof.remove")}
                    @click=${() => this.replica.delete("hof_plantings", planting.id)}>×</button>`
                : nothing}
            </li>`;
          })}</ul>`
        : html`<p class="empty">${t("hof.bed_empty")}</p>`}
      ${this.isAdult
        ? html`<div class="foot">
            <button class="text" @click=${() => (this.sheet = { type: "planting", areaId: bed.id })}>${t("hof.add_planting")}</button>
            <button class="text danger" @click=${remove}>${t("hof.delete_area")}</button>
          </div>`
        : nothing}
      ${position}
    `;
  }

  private plotSheet(plot: HofPlot) {
    const t = this.localize;
    const outline = outlineOf(plot);
    const rect = rectOf(outline);
    const save = (event: Event) => {
      event.preventDefault();
      const name = this.field("name")!.value.trim();
      if (!name) return;
      const size = (field: string) => Number(this.field(field)?.value.trim().replace(",", ".") ?? "");
      const [width, length] = [size("width"), size("length")];
      const fields: Record<string, unknown> = { name };
      if (!outline || rect) fields.outline = width > 0 && length > 0 ? rectOutline(width, length) : null;
      this.replica.put("hof_plots", plot.id, fields);
      this.sheet = undefined;
    };
    const remove = () => {
      if (!confirm(t("hof.confirm_delete_plot", { name: plot.name }))) return;
      this.replica.delete("hof_plots", plot.id);
      this.plotId = undefined;
      this.sheet = undefined;
    };
    return html`<form class="form" @submit=${save}>
        <label>${t("hof.plot_name")}<input name="name" required maxlength="120" .value=${plot.name} /></label>
        ${outline && !rect
          ? html`<p class="muted small">${t("hof.outline_from_file")}</p>`
          : html`<p class="muted small">${t("hof.plot_outline_text")}</p>
              <div class="row">
                <label>${t("hof.pos_w")}<input name="width" inputmode="decimal" .value=${rect ? formatAmount(rect.width, undefined) : ""} /></label>
                <label>${t("hof.pos_h")}<input name="length" inputmode="decimal" .value=${rect ? formatAmount(rect.length, undefined) : ""} /></label>
              </div>`}
        <div class="row end"><button class="primary" type="submit">${t("hof.save")}</button></div>
      </form>
      <div class="foot">
        ${outline && !rect
          ? html`<button class="text" @click=${() => this.replica.put("hof_plots", plot.id, { outline: null })}>${t("hof.remove_outline")}</button>`
          : nothing}
        <button class="text danger" @click=${remove}>${t("hof.delete_plot")}</button>
      </div>`;
  }

  private plantingSheet(season: HofSeason, bed: HofArea) {
    const t = this.localize;
    const crops = cropsOf(this.replica, season.id);
    const length = lengthOf(bed, plantingsOf(this.replica, season.id, bed.id));
    const back = (): Sheet => ({ type: "bed", id: bed.id });
    const number = (name: string) => {
      const raw = this.field(name)!.value.trim().replace(",", ".");
      return raw === "" ? null : Number(raw);
    };
    const save = (event: Event) => {
      event.preventDefault();
      const cropId = this.field<HTMLSelectElement>("crop")!.value || null;
      const label = this.field("label")!.value.trim() || null;
      const [fromM, toM] = [number("from_m"), number("to_m")];
      const [from, to] = [this.field("from")!.value, this.field("to")!.value];
      if (!from || !to || (!cropId && !label)) return;
      if ((fromM === null) !== (toM === null) || (fromM !== null && toM !== null && !(fromM < toM && toM <= length))) {
        this.say(t("hof.planting_stretch", { length: this.metres(length) }));
        return;
      }
      this.replica.create("hof_plantings", {
        season_id: season.id,
        area_id: bed.id,
        crop_id: cropId,
        label,
        from_m: fromM,
        to_m: toM,
        from: monthDay(from),
        to: monthDay(to),
        amount: this.field("amount")!.value.trim() || null,
      });
      this.sheet = back();
    };
    const { year } = season;
    return html`<form class="form" @submit=${save}>
      <label>${t("hof.crop")}
        <select name="crop">
          <option value="">${t("hof.other_planting")}</option>
          ${crops.map((crop) => html`<option value=${crop.id}>${crop.name}</option>`)}
        </select></label>
      <label>${t("hof.planting_label")}<input name="label" maxlength="120" /></label>
      ${typeof bed.length_m === "number"
        ? html`<div class="row">
            <label>${t("hof.from_m")}<input name="from_m" inputmode="decimal" pattern="[0-9]+([.,][0-9]+)?" /></label>
            <label>${t("hof.to_m")}<input name="to_m" inputmode="decimal" pattern="[0-9]+([.,][0-9]+)?" /></label>
          </div>
          <p class="muted small">${t("hof.whole_bed", { length: this.metres(bed.length_m) })}</p>`
        : html`<input name="from_m" type="hidden" /><input name="to_m" type="hidden" />`}
      <div class="row">
        <label>${t("hof.from")}<input name="from" type="date" required min="${year}-01-01" max="${year}-12-31" /></label>
        <label>${t("hof.to")}<input name="to" type="date" required min="${year}-01-01" max="${year + 1}-12-31" /></label>
      </div>
      <label>${t("hof.amount_planted")}<input name="amount" maxlength="120" /></label>
      <div class="row end">
        <button type="button" class="text" @click=${() => (this.sheet = back())}>${t("hof.cancel")}</button>
        <button class="primary" type="submit">${t("hof.save")}</button>
      </div>
    </form>`;
  }

  private newPlotSheet() {
    const t = this.localize;
    const save = (event: Event) => {
      event.preventDefault();
      const name = this.field("name")!.value.trim();
      if (!name) return;
      const position = Math.max(-1, ...plotsOf(this.replica).map((p) => p.position ?? 0)) + 1;
      this.plotId = this.replica.create("hof_plots", { name, position });
      this.sheet = { type: "new-area", plotId: this.plotId };
    };
    return html`<form class="form" @submit=${save}>
      <label>${t("hof.plot_name")}<input name="name" required maxlength="120" /></label>
      <div class="row end"><button class="primary" type="submit">${t("hof.save")}</button></div>
    </form>`;
  }

  private newAreaSheet(plot: HofPlot) {
    const t = this.localize;
    const areas = this.replica.list("hof_areas").filter((a) => a.plot_id === plot.id);
    const blocks = areas.filter((a) => a.kind === "block");
    const number = (name: string) => {
      const value = Number(this.field(name)!.value.trim().replace(",", "."));
      return value > 0 ? value : null;
    };
    const save = (event: Event) => {
      event.preventDefault();
      const name = this.field("name")!.value.trim();
      const kind = this.field<HTMLSelectElement>("kind")!.value as HofAreaKind;
      if (!name) return;
      this.replica.create("hof_areas", {
        plot_id: plot.id,
        name,
        kind,
        parent_id: kind === "bed" ? this.field<HTMLSelectElement>("parent")?.value || null : null,
        length_m: number("length"),
        width_m: number("width"),
        position: Math.max(-1, ...areas.map((a) => a.position ?? 0)) + 1,
      });
      this.say(t("hof.area_added", { name }));
      this.field("name")!.value = "";
      this.field("name")!.focus();
    };
    return html`<form class="form" @submit=${save}>
      <p class="muted small">${plot.name}</p>
      <label>${t("hof.area_name")}<input name="name" required maxlength="120" /></label>
      <label>${t("hof.what")}
        <select name="kind">${AREA_KINDS.map(
          (kind) => html`<option value=${kind}>${t(`hof.area.${kind}`)}</option>`,
        )}</select></label>
      ${blocks.length
        ? html`<label>${t("hof.in_block")}
            <select name="parent"><option value="">${t("hof.no_block")}</option>
              ${blocks.map((block) => html`<option value=${block.id}>${block.name}</option>`)}</select></label>`
        : nothing}
      <div class="row">
        <label>${t("hof.length")}<input name="length" inputmode="decimal" pattern="[0-9]+([.,][0-9]+)?" /></label>
        <label>${t("hof.width")}<input name="width" inputmode="decimal" pattern="[0-9]+([.,][0-9]+)?" /></label>
      </div>
      <div class="row end">
        <button type="button" class="text" @click=${() => (this.sheet = undefined)}>${t("hof.finish")}</button>
        <button class="primary" type="submit">${t("hof.save")}</button>
      </div>
    </form>`;
  }

  private seasonSheet(season: HofSeason, sheet: Extract<Sheet, { type: "season" }>) {
    const t = this.localize;
    const all = seasons(this.replica);
    const planted = this.replica.list("hof_plantings").some((p) => p.season_id === season.id);
    const rotate = sheet.rotate ?? planted;
    const nextYear = season.year + 1;
    const save = (event: Event) => {
      event.preventDefault();
      const name = this.field("name")!.value.trim();
      const frost = this.field("frost")!.value;
      if (!name) return;
      this.replica.put("hof_seasons", season.id, { name, last_frost: frost ? monthDay(frost) : null });
      this.sheet = undefined;
    };
    const remove = () => {
      if (!confirm(t("hof.confirm_delete_season", { name: season.name }))) return;
      this.replica.delete("hof_seasons", season.id);
      this.seasonId = undefined;
      this.sheet = undefined;
    };
    return html`
      ${all.length > 1
        ? html`<div class="chips">${all.map(
            (s) => html`<button class="chip ${s.id === season.id ? "active" : ""}"
              @click=${() => {
                this.seasonId = s.id;
                this.sheet = undefined;
              }}>${s.name}</button>`,
          )}</div>`
        : nothing}
      ${this.isAdult
        ? html`<form class="form" @submit=${save}>
              <label>${t("hof.season_label")}<input name="name" required maxlength="120" .value=${season.name} /></label>
              <label>${t("hof.last_frost")}<input name="frost" type="date" min="${season.year}-01-01"
                max="${season.year}-12-31" .value=${season.last_frost ? `${season.year}-${season.last_frost}` : ""} /></label>
              <div class="row end"><button class="primary" type="submit">${t("hof.save")}</button></div>
            </form>
            <h3>${t("hof.file")}</h3>
            <p class="muted small">${t("hof.file_text")}</p>
            <div class="row">
              <button class="chip" @click=${() => this.pickFile()}>${t("hof.import")}</button>
              <button class="chip" @click=${() => this.download(season)}>${t("hof.export")}</button>
            </div>
            ${this.fileInput()}
            <h3>${t("hof.more_seasons")}</h3>
            ${planted
              ? html`<label class="tick"><input type="checkbox" .checked=${rotate}
                  @change=${(e: Event) => (this.sheet = { type: "season", rotate: (e.target as HTMLInputElement).checked })} />
                  ${t("hof.rotate")}</label>`
              : nothing}
            <div class="row">
              ${all.some((s) => s.year === nextYear && s.plan === season.plan)
                ? nothing
                : html`<button class="chip" @click=${() => this.copySeason(season, rotate)}>
                    ${t("hof.copy_to", { year: String(nextYear) })}</button>`}
              <button class="chip" @click=${() => this.newSeason(nextYear)}>
                ${t("hof.start_empty", { year: String(nextYear) })}</button>
            </div>
            <div class="foot">
              <button class="text danger" @click=${remove}>${t("hof.delete_season")}</button>
            </div>`
        : all.length > 1
          ? nothing
          : html`<p class="empty">${t("hof.one_season")}</p>`}
    `;
  }

  private importSheet(sheet: Extract<Sheet, { type: "import" }>) {
    const t = this.localize;
    if (sheet.problems) {
      return html`<p class="hint">${t("hof.file_bad")}</p>
        <ul class="problems">${sheet.problems.map(
          (problem) => html`<li>${problem.path ? html`<code>${problem.path}</code> ` : nothing}
            ${t(`hof.problem.${problem.code}` as Key, { detail: problem.detail ?? "" })}</li>`,
        )}</ul>`;
    }
    const plan = sheet.plan!;
    const row = (label: string, count: Count) => html`<tr>
      <th>${label}</th><td>${count.added}</td><td>${count.changed}</td><td>${count.same}</td><td>${count.gone}</td>
    </tr>`;
    const gone = plan.gone.length;
    const changes = changesAnything(plan) && (plan.puts.length > 0 || sheet.removeGone);
    const apply = () => {
      this.seasonId = applyImport(plan, this.replica, sheet.removeGone);
      this.say(t("hof.imported", { name: plan.file.name }));
      this.sheet = undefined;
    };
    return html`
      <p><b>${plan.file.name}</b> · ${plan.file.season}</p>
      <p class="muted small">${t(plan.known ? "hof.import_again" : "hof.import_new")}</p>
      <table class="counts">
        <thead><tr><th></th><th>${t("hof.count.added")}</th><th>${t("hof.count.changed")}</th>
          <th>${t("hof.count.same")}</th><th>${t("hof.count.gone")}</th></tr></thead>
        <tbody>
          ${row(t("hof.crops"), plan.counts.crops)} ${row(t("hof.steps"), plan.counts.jobs)}
          ${row(t("hof.filter.note"), plan.counts.notes)} ${row(t("hof.areas"), plan.counts.areas)}
          ${row(t("hof.plantings"), plan.counts.plantings)} ${row(t("hof.mode.animals"), plan.counts.animals)}
        </tbody>
      </table>
      ${gone
        ? html`<label class="tick"><input type="checkbox" .checked=${sheet.removeGone}
            @change=${(e: Event) => (this.sheet = { ...sheet, removeGone: (e.target as HTMLInputElement).checked })} />
            ${t("hof.remove_gone")}</label>`
        : nothing}
      <div class="row end">
        ${changes
          ? html`<button class="primary" @click=${apply}>${t("hof.take_over")}</button>`
          : html`<span class="muted">${t("hof.nothing_changes")}</span>`}
      </div>
    `;
  }

  static override styles = [
    sharedStyles,
    avatarStyles,
    pictureStyles,
    css`
      :host {
        display: block;
        --hof-indoors: #d9962b;
        --hof-outdoors: #5a9a45;
        --hof-harvest: #c9593d;
        --hof-care: var(--secondary-text-color, #727272);
        --hof-animals: #2f9c91;
      }
      .indoors {
        --k: var(--hof-indoors);
      }
      .outdoors {
        --k: var(--hof-outdoors);
      }
      .harvest {
        --k: var(--hof-harvest);
      }
      .care {
        --k: var(--hof-care);
      }
      .animals {
        --k: var(--hof-animals);
      }
      .top {
        display: flex;
        align-items: center;
        margin: 0 0 10px;
      }
      .top .title {
        display: flex;
        align-items: baseline;
        gap: 6px;
        min-height: 0;
        padding: 0;
        text-align: left;
      }
      .top h2 {
        font-size: 1.5rem;
        font-weight: 700;
      }
      .muted {
        color: var(--secondary-text-color, #727272);
      }
      .small {
        font-size: 0.9rem;
        margin: 4px 0 10px;
      }
      .modes {
        display: flex;
        max-width: 420px;
        padding: 3px;
        margin-bottom: 16px;
        border-radius: 12px;
        background: var(--ha-card-background, var(--card-background-color, #fff));
      }
      .modes .chip {
        flex: 1;
        border: none;
        border-radius: 9px;
        min-height: 36px;
      }
      .modes .chip:not(.active) {
        background: none;
        color: var(--secondary-text-color, #727272);
      }
      .message,
      .hint {
        margin: 0 0 16px;
        padding: 8px 12px;
        border-radius: 8px;
        font-size: 0.9rem;
        background: var(--secondary-background-color, #f5f5f5);
        color: var(--secondary-text-color, #727272);
      }
      .message {
        color: var(--primary-text-color, #212121);
      }
      .row {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        align-items: center;
      }
      .row.end {
        justify-content: flex-end;
      }
      .chips {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
      }
      .filters {
        margin-bottom: 12px;
      }
      .empty-state .row {
        margin-top: 12px;
      }
      ul {
        list-style: none;
        margin: 0;
        padding: 0;
      }
      li {
        display: flex;
        align-items: center;
        gap: 10px;
        min-height: 52px;
        padding: 5px 0;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }
      li:last-child {
        border-bottom: none;
      }
      li.slim {
        min-height: 38px;
      }
      .stack {
        flex: 1;
        min-width: 0;
        display: flex;
        flex-direction: column;
        align-items: flex-start;
      }
      .body {
        flex: 1;
        min-width: 0;
        display: flex;
        flex-direction: column;
      }
      .body.tap {
        cursor: pointer;
      }
      .name {
        line-height: 1.25;
        overflow-wrap: anywhere;
      }
      .meta {
        font-size: 0.85em;
        color: var(--secondary-text-color, #727272);
      }
      button.inline {
        min-height: 28px;
        padding: 0;
        font-size: 0.85em;
      }
      .kind {
        flex: none;
        align-self: stretch;
        width: 4px;
        margin: 5px 0;
        border-radius: 2px;
        background: var(--k);
      }
      .kind.care {
        opacity: 0.45;
      }
      button.check {
        flex: none;
        width: 36px;
        height: 36px;
        min-height: 36px;
        padding: 0;
        border-radius: 50%;
        border: 2px solid var(--primary-color, #03a9f4);
        color: var(--primary-color, #03a9f4);
        font-size: 18px;
      }
      button.check:hover:not([disabled]),
      button.check.done {
        background: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #fff);
      }
      button.check[disabled] {
        opacity: 0.5;
        cursor: default;
      }
      .actions {
        display: flex;
        flex: none;
      }
      .actions button {
        padding: 0 8px;
        font-size: 0.9em;
      }
      .group,
      .when {
        display: flex;
        align-items: center;
        gap: 6px;
        margin: 12px 0 0;
        font-size: 0.8rem;
        font-weight: 600;
        color: var(--secondary-text-color, #727272);
      }
      .group::before {
        content: "";
        width: 8px;
        height: 8px;
        border-radius: 50%;
        background: var(--k);
      }
      h2 + .group,
      h2 + .when {
        margin-top: 6px;
      }
      .now-head h3 {
        margin: 0;
        font-size: 1.15rem;
        font-weight: 500;
      }
      .now-head p {
        margin: 2px 0 12px;
        font-size: 0.9rem;
        color: var(--secondary-text-color, #727272);
      }
      .left {
        flex: none;
        width: 76px;
      }
      .left .track {
        display: block;
        position: relative;
        height: 6px;
        border-radius: 3px;
        overflow: hidden;
        background: var(--secondary-background-color, #f5f5f5);
      }
      .left .fill {
        position: absolute;
        inset: 0 auto 0 0;
        border-radius: 3px;
        background: var(--k);
      }
      .left small {
        display: block;
        margin-top: 3px;
        font-size: 0.7rem;
        text-align: right;
        white-space: nowrap;
        color: var(--secondary-text-color, #727272);
      }
      .left.soon small {
        color: var(--warning-color, #e59400);
        font-weight: 600;
      }
      details.recent {
        margin-bottom: 16px;
      }
      details.recent summary {
        padding: 6px 2px;
        cursor: pointer;
        color: var(--secondary-text-color, #727272);
      }
      details.recent .card {
        margin: 6px 0 0;
      }

      /* the year's work at a glance */
      .ribbon {
        display: block;
        width: 100%;
        min-height: 0;
        margin-bottom: 16px;
        padding: 12px 12px 8px;
        border-radius: var(--ha-card-border-radius, 12px);
        border: 1px solid var(--ha-card-border-color, var(--divider-color, #e0e0e0));
        background: var(--ha-card-background, var(--card-background-color, #fff));
      }
      .ribbon .bars {
        display: grid;
        grid-template-columns: repeat(24, 1fr);
        gap: 2px;
        height: 50px;
      }
      .ribbon .col {
        display: flex;
        flex-direction: column-reverse;
        gap: 1px;
        padding-bottom: 1px;
        border-radius: 3px;
      }
      .ribbon .col i {
        display: block;
        border-radius: 1.5px;
        background: var(--k);
      }
      .ribbon .col.past i {
        opacity: 0.32;
      }
      .ribbon .col.cur {
        background: color-mix(in srgb, var(--primary-color, #03a9f4) 16%, transparent);
        box-shadow: 0 0 0 1.5px var(--primary-color, #03a9f4);
      }
      .months {
        display: grid;
        grid-template-columns: repeat(12, 1fr);
        font-size: 0.7rem;
        text-align: center;
        color: var(--secondary-text-color, #727272);
      }
      .ribbon .months {
        margin-top: 5px;
      }
      .ribbon .months .cur {
        color: var(--primary-color, #03a9f4);
        font-weight: 700;
      }

      /* the year */
      .legend {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin-bottom: 12px;
      }
      .legend .chip {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        min-height: 32px;
        padding: 0 10px;
        font-size: 0.85rem;
      }
      .legend .chip::before {
        content: "";
        width: 16px;
        height: 6px;
        border-radius: 3px;
        background: var(--k);
      }
      .legend .chip.off {
        color: var(--secondary-text-color, #727272);
      }
      .legend .chip.off::before {
        background: var(--divider-color, #e0e0e0);
      }
      .chart {
        padding: 10px 12px 6px;
      }
      .crow {
        display: grid;
        grid-template-columns: 7rem 1fr;
        gap: 6px;
        align-items: center;
        width: 100%;
        min-height: 42px;
        padding: 0;
        border-radius: 0;
        text-align: left;
      }
      .crow + .crow {
        border-top: 1px solid var(--divider-color, #e0e0e0);
      }
      .crow.head {
        min-height: 0;
        padding-bottom: 4px;
      }
      .cname {
        font-size: 0.82rem;
        font-weight: 600;
        line-height: 1.15;
        /* "Stangenbohnen": break at a syllable, and only if it must */
        hyphens: auto;
        overflow-wrap: break-word;
      }
      .cname small {
        display: block;
        font-size: 0.72rem;
        font-weight: 400;
        color: var(--secondary-text-color, #727272);
      }
      .crow.skipped .cname {
        font-weight: 400;
        color: var(--secondary-text-color, #727272);
      }
      .crow.skipped .bar {
        opacity: 0.25;
      }
      .crow .track,
      .mini .track {
        display: block;
        position: relative;
        height: 34px;
        background: repeating-linear-gradient(
          to right,
          transparent 0,
          transparent calc(100% / 12 - 1px),
          var(--divider-color, #e0e0e0) calc(100% / 12 - 1px),
          var(--divider-color, #e0e0e0) calc(100% / 12)
        );
      }
      .bar {
        position: absolute;
        height: 6px;
        border-radius: 3px;
        background: var(--k);
      }
      .bar.indoors {
        top: 3px;
      }
      .bar.outdoors {
        top: 10px;
      }
      .bar.care {
        top: 17px;
        opacity: 0.55;
      }
      .bar.harvest {
        top: 24px;
      }
      .track .frost {
        position: absolute;
        top: 0;
        bottom: 0;
        border-left: 2px dashed var(--secondary-text-color, #727272);
        opacity: 0.5;
      }
      .track .today {
        position: absolute;
        top: -1px;
        bottom: -1px;
        width: 2px;
        margin-left: -1px;
        background: var(--primary-color, #03a9f4);
      }
      .keyline {
        display: flex;
        flex-wrap: wrap;
        gap: 4px 14px;
        margin: -8px 2px 16px;
        font-size: 0.8rem;
        color: var(--secondary-text-color, #727272);
      }
      .keyline span {
        display: inline-flex;
        align-items: center;
        gap: 6px;
      }
      .l-today {
        width: 2px;
        height: 12px;
        background: var(--primary-color, #03a9f4);
      }
      .l-frost {
        height: 12px;
        border-left: 2px dashed var(--secondary-text-color, #727272);
      }
      .mini {
        margin: 10px 0 0;
      }

      /* the beds */
      .scrub {
        padding: 12px 16px 8px;
      }
      .scrub label {
        display: flex;
        justify-content: space-between;
        align-items: baseline;
      }
      .scrub b {
        font-weight: 600;
      }
      .scrub input {
        display: block;
        width: 100%;
        margin: 6px 0 2px;
        padding: 0;
        border: none;
        background: none;
        accent-color: var(--primary-color, #03a9f4);
      }
      .block h3 {
        margin: 0 0 2px;
        font-size: 1rem;
        font-weight: 600;
      }
      .bed {
        margin: 12px 0 0;
      }
      .bed-title {
        display: flex;
        align-items: baseline;
        gap: 6px;
        width: 100%;
        min-height: 30px;
        padding: 0;
        font-size: 0.9rem;
        text-align: left;
      }
      .bed-title b {
        font-weight: 700;
      }
      .bed-title span:last-child {
        margin-left: auto;
      }
      .strip {
        display: flex;
        gap: 2px;
        height: 46px;
        border-radius: 6px;
        overflow: hidden;
      }
      .seg {
        flex: 0 1 0;
        min-width: 0;
        min-height: 0;
        padding: 0 2px;
        border-radius: 0;
        overflow: hidden;
        position: relative;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        text-align: center;
        font-size: 0.7rem;
        font-weight: 600;
        line-height: 1.15;
      }
      .seg small {
        font-weight: 400;
        opacity: 0.9;
      }
      .seg.ripe::after {
        content: "";
        position: absolute;
        left: 0;
        right: 0;
        bottom: 0;
        height: 4px;
        background: var(--hof-harvest);
        box-shadow: 0 -1px 0 rgb(255 255 255 / 55%);
      }
      .seg.idle {
        font-weight: 500;
        color: var(--secondary-text-color, #727272);
        background: repeating-linear-gradient(
          135deg,
          var(--secondary-background-color, #f5f5f5) 0 6px,
          var(--divider-color, #e0e0e0) 6px 7px
        );
      }
      .bed-note {
        display: block;
        margin-top: 4px;
        font-size: 0.8rem;
        line-height: 1.35;
        color: var(--secondary-text-color, #727272);
      }
      .places {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin: 8px 0 4px;
      }
      .place {
        min-height: 30px;
        padding: 0 10px;
        border-radius: 15px;
        font-size: 0.85rem;
        background: var(--secondary-background-color, #f5f5f5);
      }

      .who {
        display: flex;
        flex: none;
      }
      .who .avatar + .avatar {
        margin-left: -6px;
      }

      /* the site plan */
      .plan-card {
        padding: 10px;
      }
      .plan {
        display: block;
        width: 100%;
        max-height: 70vh;
        border-radius: 8px;
        background: color-mix(in srgb, var(--hof-outdoors) 9%, transparent);
      }
      .block .plan {
        margin-top: 8px;
      }
      .plan .outline {
        fill: var(--ha-card-background, var(--card-background-color, #fff));
        stroke: var(--secondary-text-color, #727272);
        stroke-width: 1.5px;
        vector-effect: non-scaling-stroke;
      }
      .plan .a {
        cursor: pointer;
        stroke-width: 1.2px;
        vector-effect: non-scaling-stroke;
        fill: var(--secondary-background-color, #f5f5f5);
        stroke: var(--secondary-text-color, #727272);
      }
      .plan .feature {
        fill: color-mix(in srgb, var(--secondary-text-color, #727272) 28%, transparent);
        stroke: color-mix(in srgb, var(--secondary-text-color, #727272) 60%, transparent);
      }
      .plan circle.feature {
        fill: color-mix(in srgb, var(--hof-outdoors) 24%, transparent);
        stroke: var(--hof-outdoors);
        stroke-width: 0.8px;
      }
      .plan .block {
        fill: none;
        stroke-dasharray: 4 3;
      }
      .plan .bed {
        fill: var(--ha-card-background, var(--card-background-color, #fff));
      }
      .plan .bed.covered {
        fill: var(--divider-color, #e0e0e0);
      }
      .plan.animals .bed {
        fill: var(--divider-color, #e0e0e0);
        stroke: none;
      }
      .plan .taken {
        fill: color-mix(in srgb, var(--g) 34%, transparent);
        stroke: var(--g);
        stroke-width: 1.8px;
      }
      .plan .movable {
        cursor: grab;
        touch-action: none;
      }
      /* a block is only its fence: while arranging, its inside takes hold too */
      .plan .block.movable {
        fill: transparent;
        pointer-events: all;
      }
      .plan .dragged {
        cursor: grabbing;
        stroke: var(--primary-color, #03a9f4);
        stroke-width: 2.5px;
      }
      .plan-tools {
        margin-top: 8px;
      }
      .plan-tools .small {
        margin: 0;
      }
      .plan text {
        pointer-events: none;
        text-anchor: middle;
        dominant-baseline: central;
        font-weight: 600;
        fill: var(--primary-text-color, #212121);
      }
      .plain-title {
        margin: 0 0 8px;
        font-size: 1rem;
        font-weight: 600;
      }

      /* the animals */
      .tiles {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(96px, 1fr));
        gap: 8px;
        margin-top: 8px;
      }
      .tile {
        display: flex;
        flex-direction: column;
        align-items: flex-start;
        justify-content: flex-start;
        gap: 2px;
        min-height: 84px;
        padding: 8px;
        border-radius: 10px;
        text-align: left;
        background: color-mix(in srgb, var(--g) 22%, transparent);
        box-shadow: inset 0 0 0 1.5px var(--g);
      }
      .tile.idle {
        background: none;
        box-shadow: none;
        border: 1.5px dashed var(--divider-color, #e0e0e0);
      }
      .tile b {
        font-size: 0.85rem;
        font-weight: 600;
      }
      .tile span {
        font-size: 0.85rem;
      }
      .tile small {
        font-size: 0.72rem;
        color: var(--secondary-text-color, #727272);
      }
      .due {
        color: var(--warning-color, #e59400) !important;
        font-weight: 600;
      }
      .badge {
        flex: none;
        width: 30px;
        height: 30px;
        border-radius: 8px;
        font-size: 1.1rem;
        line-height: 30px;
        text-align: center;
        background: color-mix(in srgb, var(--g) 28%, transparent);
        box-shadow: inset 0 0 0 1.5px var(--g);
      }
      .picture {
        flex: none;
        width: 1.3em;
        font-size: 1.3em;
        line-height: 1;
        text-align: center;
      }
      .bar.stay {
        top: 12px;
        height: 10px;
        background: var(--g);
      }
      .bar.animals {
        opacity: 1;
      }
      .chart-title {
        padding: 4px 2px 0;
      }
      .chart .sect {
        margin: 0;
        padding: 10px 0 4px;
        border-top: 1px solid var(--divider-color, #e0e0e0);
        font-size: 0.8rem;
        font-weight: 600;
        color: var(--secondary-text-color, #727272);
      }
      .form label.narrow {
        flex: 0 0 34%;
      }

      /* the diary */
      .yield li {
        display: grid;
        grid-template-columns: 1fr auto;
        gap: 2px 10px;
        min-height: 0;
        padding: 7px 0;
      }
      .yield small {
        color: var(--secondary-text-color, #727272);
      }
      .yield .amount {
        font-weight: 600;
        font-variant-numeric: tabular-nums;
      }
      .meter {
        grid-column: 1 / -1;
        height: 5px;
        border-radius: 3px;
        overflow: hidden;
        background: var(--secondary-background-color, #f5f5f5);
      }
      .meter i {
        display: block;
        height: 100%;
        border-radius: 3px;
        background: var(--hof-harvest);
      }
      .plan-note {
        padding: 8px 0;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }
      .plan-note:last-child {
        border-bottom: none;
      }
      .plan-note summary,
      .entry summary {
        cursor: pointer;
      }
      .plan-note p {
        margin: 6px 0 0;
        font-size: 0.93rem;
        color: var(--secondary-text-color, #727272);
      }
      .feed li {
        align-items: flex-start;
        gap: 12px;
        min-height: 0;
        padding: 10px 0;
      }
      .feed .day {
        flex: none;
        width: 44px;
        font-size: 0.85rem;
        line-height: 1.25;
        color: var(--secondary-text-color, #727272);
      }
      .feed .day b {
        display: block;
        font-size: 1.05rem;
        font-weight: 600;
        color: var(--primary-text-color, #212121);
      }
      .entry {
        flex: 1;
        min-width: 0;
      }
      .entry p {
        margin: 0;
        overflow-wrap: anywhere;
      }
      .entry small {
        color: var(--secondary-text-color, #727272);
      }
      ul.plain li {
        display: list-item;
        min-height: 0;
        padding: 1px 0;
        border: none;
      }
      details .plain {
        margin-top: 4px;
        padding-left: 1.1rem;
        list-style: disc;
        font-size: 0.9rem;
        color: var(--secondary-text-color, #727272);
      }
      .tag {
        display: inline-block;
        padding: 0 7px;
        border-radius: 9px;
        font-size: 0.75rem;
        font-weight: 600;
        line-height: 18px;
        color: #fff;
        background: var(--k);
      }
      button.icon.small {
        min-width: 28px;
        min-height: 28px;
        padding: 0;
        font-size: 1.1em;
        vertical-align: middle;
      }
      .fab {
        position: fixed;
        right: 16px;
        bottom: calc(var(--hubbub-bottom-bar, 0px) + 16px);
        z-index: 9;
        width: 56px;
        height: 56px;
        padding: 0;
        border-radius: 18px;
        font-size: 1.9rem;
        font-weight: 300;
        background: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #fff);
        box-shadow: 0 4px 14px rgb(0 0 0 / 45%);
      }

      /* sheets, as the calendar's */
      .sheet-backdrop {
        position: fixed;
        inset: 0;
        z-index: 20;
        display: flex;
        align-items: flex-end;
        justify-content: center;
        background: rgb(0 0 0 / 45%);
      }
      .sheet {
        box-sizing: border-box;
        width: min(640px, 100%);
        max-height: 88vh;
        overflow-y: auto;
        padding: 0 16px calc(24px + env(safe-area-inset-bottom));
        border-radius: 20px 20px 0 0;
        background: var(--ha-card-background, var(--card-background-color, #fff));
      }
      .sheet .handle {
        display: block;
        height: 22px;
      }
      .sheet .handle::before {
        content: "";
        display: block;
        width: 44px;
        height: 5px;
        margin: 0 auto;
        transform: translateY(9px);
        border-radius: 3px;
        background: var(--divider-color, #e0e0e0);
      }
      .sheet > header {
        flex-wrap: nowrap;
        align-items: baseline;
      }
      .sheet h3 {
        margin: 16px 0 6px;
        font-size: 0.85em;
        font-weight: 500;
        color: var(--secondary-text-color, #727272);
        text-transform: uppercase;
        letter-spacing: 0.04em;
      }
      .state {
        flex: none;
        font-size: 0.85rem;
        white-space: nowrap;
        color: var(--secondary-text-color, #727272);
      }
      .state.done {
        color: var(--success-color, #2e9d5b);
      }
      .state.missed {
        color: var(--warning-color, #e59400);
      }
      .move {
        flex: none;
        display: flex;
        gap: 4px;
      }
      .move button {
        width: 34px;
        min-height: 34px;
        padding: 0;
        border: 1px solid var(--divider-color, #e0e0e0);
        border-radius: 50%;
      }
      dl {
        display: grid;
        grid-template-columns: fit-content(40%) minmax(0, 1fr);
        gap: 6px 12px;
        margin: 0;
        font-size: 0.93rem;
      }
      dt {
        color: var(--secondary-text-color, #727272);
      }
      dd {
        margin: 0;
      }
      .foot {
        display: flex;
        flex-wrap: wrap;
        gap: 2px 14px;
        margin-top: 16px;
        padding-top: 8px;
        border-top: 1px solid var(--divider-color, #e0e0e0);
      }
      .foot button {
        padding: 0;
      }
      .form {
        display: flex;
        flex-direction: column;
        gap: 12px;
        margin-top: 10px;
      }
      .form label {
        display: flex;
        flex-direction: column;
        gap: 4px;
        flex: 1;
        min-width: 0;
        font-size: 0.9em;
        color: var(--secondary-text-color, #727272);
      }
      .form label > input,
      .form label > select,
      .form label > textarea {
        font: inherit;
        font-size: 1rem;
        color: var(--primary-text-color, #212121);
        min-width: 0;
      }
      textarea {
        padding: 8px 10px;
        border-radius: 8px;
        border: 1px solid var(--divider-color, #e0e0e0);
        background: var(--secondary-background-color, #f5f5f5);
        resize: vertical;
      }
      label.tick {
        flex-direction: row;
        align-items: center;
        gap: 10px;
        min-height: 36px;
        font-size: 1em;
        color: var(--primary-text-color, #212121);
      }
      label.tick input {
        flex: none;
        width: 20px;
        height: 20px;
        min-height: 0;
        padding: 0;
      }
      .shoplist label {
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }
      .shoplist span {
        flex: 1;
      }
      .shoplist small {
        color: var(--secondary-text-color, #727272);
      }
      table.counts {
        width: 100%;
        margin: 8px 0 12px;
        border-collapse: collapse;
        font-variant-numeric: tabular-nums;
      }
      .counts th,
      .counts td {
        padding: 6px 4px;
        text-align: right;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }
      .counts thead th {
        font-size: 0.8rem;
        font-weight: 500;
        color: var(--secondary-text-color, #727272);
      }
      .counts tbody th {
        text-align: left;
        font-weight: 400;
      }
      .problems li {
        display: block;
        min-height: 0;
        padding: 8px 0;
      }
      code {
        font-size: 0.85em;
        overflow-wrap: anywhere;
      }
    `,
  ];
}

define("hubbub-hof-view", HubbubHofView);
