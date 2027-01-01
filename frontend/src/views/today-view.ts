import { css, html, LitElement, nothing, type TemplateResult } from "lit";
import { define } from "../components/define";
import { styleMap } from "lit/directives/style-map.js";

import { avatar } from "../components/avatar";
import { picture } from "../components/pictures";
import { avatarStyles, pictureStyles, sharedStyles } from "../components/styles";
import { dayStart, type Occurrence } from "../data/agenda";
import { candidates, defaultDoer, pendingCompletions } from "../data/chores";
import { mealsOn, slotOf } from "../data/meals";
import type { HaAdmin } from "../data/ha-transport";
import type { Replica } from "../data/replica";
import { partOfDay, todaySummary, weatherIcon, weatherOf } from "../data/today";
import { hiddenCalendars } from "../data/hidden-calendars";
import type { Task, Weather } from "../data/types";
import { carriedJobs, harvests, jobViews, seasonOn } from "../data/hof";
import { groupsOf, moveDue } from "../data/hof-animals";
import type { Key, Localize } from "../localize";
import "./pinboard";

/** A weather entity in Home Assistant an admin can pick (panel only). */
export interface HaWeatherEntity {
  entity_id: string;
  name: string;
}

export const time = (date: Date) =>
  date.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });

/** The title of an occurrence; birthdays get a cake and the age. */
export function occurrenceTitle(o: Occurrence, t: Localize): string {
  if (o.kind !== "birthday") return o.title;
  return o.age && o.age > 0
    ? `🎂 ${t("calendar.birthday_age", { name: o.title, age: String(o.age) })}`
    : `🎂 ${t("calendar.birthday", { name: o.title })}`;
}

export function occurrenceColor(o: Occurrence, replica: Replica): string {
  if (o.color) return o.color;
  const first = o.members[0] ? replica.get("members", o.members[0]) : undefined;
  return first?.color ?? "var(--primary-color, #03a9f4)";
}

/** Current weather and the next days, for the Today view and the wall. */
export function weatherBlock(weather: Weather | undefined, t: Localize, days = 4): TemplateResult | typeof nothing {
  if (!weather) return nothing;
  const unit = weather.unit ?? "";
  const degrees = (v: number | null) => (v === null ? "–" : `${Math.round(v)}°`);
  const label = (condition: string | null) =>
    condition ? t(`weather.${condition}` as Key) : "";
  const [first, ...rest] = weather.forecast ?? [];
  return html`<div class="weather">
    <div class="now">
      <span class="icon" aria-hidden="true">${weatherIcon(weather.condition)}</span>
      <span class="temp">${weather.temperature === null ? "–" : `${Math.round(weather.temperature)}${unit}`}</span>
      <span class="what">
        <span>${label(weather.condition)}</span>
        ${first
          ? html`<span class="range">${degrees(first.high)} / ${degrees(first.low)}${first.precipitation_probability
              ? ` · ${t("weather.rain", { n: String(Math.round(first.precipitation_probability)) })}`
              : ""}</span>`
          : nothing}
      </span>
    </div>
    ${rest.length
      ? html`<div class="days">
          ${rest.slice(0, days).map(
            (d) => html`<div class="day" title=${label(d.condition)}>
              <span class="weekday">${dayStart(d.date).toLocaleDateString(undefined, { weekday: "short" })}</span>
              <span class="icon" aria-hidden="true">${weatherIcon(d.condition)}</span>
              <span class="range">${degrees(d.high)} ${degrees(d.low)}</span>
            </div>`,
          )}
        </div>`
      : nothing}
  </div>`;
}

export const weatherStyles = css`
  .weather .now {
    display: flex;
    align-items: center;
    gap: 12px;
  }
  .weather .now .icon {
    font-size: 2.6em;
    line-height: 1;
  }
  .weather .temp {
    font-size: 2em;
    font-weight: 300;
  }
  .weather .what {
    display: flex;
    flex-direction: column;
  }
  .weather .range {
    color: var(--secondary-text-color, #727272);
    font-size: 0.9em;
  }
  .weather .days {
    display: flex;
    gap: 8px;
    margin-top: 12px;
  }
  .weather .day {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 2px;
    font-size: 0.9em;
  }
  .weather .day .icon {
    font-size: 1.5em;
  }
`;

/** "Today": events, due tasks, weather and birthdays at a glance. */
export class HubbubTodayView extends LitElement {
  static override properties = {
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    me: { attribute: false },
    isAdmin: { type: Boolean },
    admin: { attribute: false },
    weatherEntities: { attribute: false },
    compact: { type: Boolean, reflect: true },
    choosing: { state: true },
    now: { state: true },
  };

  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  declare me: string | null;
  declare isAdmin: boolean;
  declare admin: HaAdmin | undefined;
  declare weatherEntities: HaWeatherEntity[];
  /** in a dashboard card: no greeting, one column */
  declare compact: boolean;
  declare choosing: string | undefined;
  declare now: Date;

  private timer?: number;

  constructor() {
    super();
    this.me = null;
    this.isAdmin = false;
    this.weatherEntities = [];
    this.compact = false;
    this.now = new Date();
  }

  override connectedCallback() {
    super.connectedCallback();
    this.now = new Date();
    this.timer = window.setInterval(() => (this.now = new Date()), 60_000);
  }

  override disconnectedCallback() {
    super.disconnectedCallback();
    clearInterval(this.timer);
  }

  override render() {
    const t = this.localize;
    const summary = todaySummary(this.replica, this.now, this.me, hiddenCalendars());
    const me = this.me ? this.replica.get("members", this.me) : undefined;
    const greeting = t(`today.greeting.${partOfDay(this.now)}` as Key);
    const waiting = pendingCompletions(this.replica).length +
      this.replica.list("redemptions").filter((r) => r.status === "requested").length;
    return html`
      ${this.compact ? nothing : html`<header class="hello">
        <h1>${me ? `${greeting}, ${me.name}` : greeting}</h1>
        <p>${this.now.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}</p>
      </header>`}
      <div class="grid">
        ${weatherOf(this.replica)
          ? html`<section class="card">${weatherBlock(weatherOf(this.replica), t)}</section>`
          : nothing}
        <section class="card schedule">
          <h2>${t("today.schedule")}</h2>
          ${summary.past.length
            ? html`<details class="earlier">
                <summary>${t("today.earlier", { n: String(summary.past.length) })}</summary>
                <ul>${summary.past.map((o) => this.renderEvent(o, summary.day))}</ul>
              </details>`
            : nothing}
          ${summary.today.length
            ? html`<ul>${summary.today.map((o) => this.renderEvent(o, summary.day))}</ul>`
            : html`<p class="empty">${t("today.nothing_left")}</p>`}
          ${summary.tomorrow.length
            ? html`<h3>${t("today.tomorrow")}</h3>
                <ul class="tomorrow">${summary.tomorrow.map((o) => this.renderEvent(o, summary.day))}</ul>`
            : nothing}
        </section>
        <section class="card tasks">
          <h2>${t("today.tasks")}</h2>
          ${summary.tasks.length
            ? html`<ul>${summary.tasks.map((task) => this.renderTask(task, summary.day))}</ul>`
            : html`<p class="empty">${t("today.all_done")}</p>`}
          ${waiting && (this.isAdmin || this.isAdult())
            ? html`<p class="waiting">${t("today.approvals", { n: String(waiting) })}</p>`
            : nothing}
        </section>
        ${this.renderMeals(summary.day)}
        ${this.renderHof(summary.day)}
        ${this.compact || !this.replica.supports("pinboard")
          ? nothing
          : html`<section class="card notes">
              <hubbub-pinboard .replica=${this.replica} .localize=${this.localize}
                .revision=${this.revision}></hubbub-pinboard>
            </section>`}
        ${summary.birthdays.length
          ? html`<section class="card">
              <h2>${t("today.birthdays")}</h2>
              <ul>${summary.birthdays.map((o) => html`<li>
                ${avatar(o.member)}
                <span class="title">${occurrenceTitle(o, t)}</span>
                <span class="when">${o.startDay === summary.day
                  ? t("tasks.today")
                  : dayStart(o.startDay).toLocaleDateString(undefined, { weekday: "long" })}</span>
              </li>`)}</ul>
            </section>`
          : nothing}
      </div>
      ${this.isAdmin && this.admin && !this.compact ? this.renderWeatherPicker() : nothing}
    `;
  }

  /** What the Hof asks for today, where a household has it: the garden's jobs, harvests, animals to move. */
  private renderHof(day: string) {
    if (this.compact || !this.replica.offers("hof")) return nothing;
    const season = seasonOn(this.replica, day);
    if (!season) return nothing;
    const t = this.localize;
    const open = [...carriedJobs(this.replica, season, day), ...jobViews(this.replica, season, day)]
      .filter((view) => view.state === "now")
      .sort((a, b) => a.window.end - b.window.end);
    const ripe = harvests(this.replica, season, day);
    const toMove = groupsOf(this.replica).filter((group) => moveDue(this.replica, group, day));
    if (!open.length && !ripe.length && !toMove.length) return nothing;
    const shown = open.slice(0, 4);
    return html`<section class="card hof">
      <h2>${t("tab.hof")}</h2>
      ${shown.length
        ? html`<ul>${shown.map(
            (view) => html`<li><span class="title">${view.job.title ?? t(`hof.kind.${view.job.kind}`)}</span></li>`,
          )}</ul>`
        : nothing}
      ${open.length > shown.length
        ? html`<p class="meta">${t("today.hof_more", { n: String(open.length - shown.length) })}</p>`
        : nothing}
      ${ripe.length ? html`<p class="meta">${t("today.hof_ripe", { crops: ripe.map((r) => r.crop.name).join(", ") })}</p>` : nothing}
      ${toMove.length ? html`<p class="meta">${t("today.hof_move", { groups: toMove.map((g) => g.name).join(", ") })}</p>` : nothing}
      <button class="text open" @click=${() =>
        this.dispatchEvent(new CustomEvent("hubbub-open", { detail: "hof", bubbles: true, composed: true }))}>
        ${t("today.hof_open")}</button>
    </section>`;
  }

  private renderMeals(day: string) {
    const t = this.localize;
    const meals = mealsOn(this.replica, day);
    if (!meals.length) return nothing;
    return html`<section class="card meals">
      <h2>${t("today.meals")}</h2>
      <ul>${meals.map(
        (meal) => html`<li>
          <span class="when">${t(`meals.slot.${slotOf(meal)}` as Key)}</span>
          <span class="title">${meal.title}</span>
          <span class="who">${meal.cook ? avatar(this.replica.get("members", meal.cook)) : nothing}</span>
        </li>`,
      )}</ul>
    </section>`;
  }

  private isAdult(): boolean {
    const me = this.me ? this.replica.get("members", this.me) : undefined;
    return me?.kind === "adult";
  }

  private renderEvent(o: Occurrence, day: string) {
    const t = this.localize;
    const ongoing = !o.allDay && o.start <= this.now && o.end > this.now;
    let when: string;
    if (o.allDay) when = t("calendar.all_day");
    else if (o.startDay < day) when = `→ ${time(o.end)}`;
    else when = time(o.start);
    return html`<li class=${ongoing ? "ongoing" : ""}>
      <span class="bar" style=${styleMap({ background: occurrenceColor(o, this.replica) })}></span>
      <span class="when">${when}</span>
      <span class="title">${occurrenceTitle(o, t)}
        ${ongoing ? html`<span class="badge">${t("today.now")}</span>` : nothing}
        ${o.location ? html`<span class="meta">${o.location}</span>` : nothing}
      </span>
      <span class="who">${o.members.map((id) => avatar(this.replica.get("members", id)))}</span>
    </li>`;
  }

  private renderTask(task: Task, day: string) {
    const t = this.localize;
    const overdue = !!task.due && task.due < day;
    const choosing = this.choosing === task.id;
    const assignees = (task.assignment === "rotating" && task.current_assignee
      ? [task.current_assignee]
      : task.assignees ?? []);
    return html`<li>
      <button class="check" aria-label=${t("tasks.check")} @click=${() => this.check(task)}>✓</button>
      ${picture(task.icon)}
      <span class="title">${task.title}
        ${overdue ? html`<span class="meta overdue">${t("tasks.overdue")}</span>` : nothing}
      </span>
      ${task.points ? html`<span class="points">★ ${task.points}</span>` : nothing}
      <span class="who">${assignees.map((id) => avatar(this.replica.get("members", id)))}</span>
    </li>
    ${choosing
      ? html`<li class="choose">
          ${candidates(task, this.replica.list("members")).map(
            (m) => html`<button class="chip" @click=${() => this.complete(task, m.id)}>
              ${avatar(m)} ${m.name}</button>`,
          )}
        </li>`
      : nothing}`;
  }

  private check(task: Task) {
    const doer = defaultDoer(task, this.me);
    if (doer) this.complete(task, doer);
    else this.choosing = this.choosing === task.id ? undefined : task.id;
  }

  private complete(task: Task, memberId: string) {
    this.choosing = undefined;
    this.replica.create("completions", { task_id: task.id, member_id: memberId, due: task.due });
  }

  private renderWeatherPicker() {
    const t = this.localize;
    const current = weatherOf(this.replica)?.entity_id ?? "";
    return html`<label class="picker">${t("weather.pick")}
      <select @change=${(e: Event) => {
        const value = (e.target as HTMLSelectElement).value;
        void this.admin?.selectWeather(value || null);
      }}>
        <option value="">${t("weather.none")}</option>
        ${this.weatherEntities.map(
          (w) => html`<option value=${w.entity_id} ?selected=${w.entity_id === current}>${w.name}</option>`,
        )}
      </select>
    </label>`;
  }

  static override styles = [
    sharedStyles,
    avatarStyles,
    weatherStyles,
    pictureStyles,
    css`
      .hello h1 {
        margin: 0;
        font-size: 1.6em;
        font-weight: 400;
      }
      .hello p {
        margin: 2px 0 16px;
        color: var(--secondary-text-color, #727272);
      }
      .grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
        gap: 16px;
        align-items: start;
      }
      .grid .card {
        margin: 0;
      }
      .notes {
        grid-column: 1 / -1;
      }
      .meals .when {
        width: auto;
        min-width: 5.5em;
      }
      :host([compact]) .grid {
        grid-template-columns: 1fr;
        gap: 8px;
      }
      :host([compact]) .grid .card {
        border: none;
        box-shadow: none;
        padding: 0;
        background: none;
      }
      h3 {
        margin: 16px 0 0;
        font-size: 0.95em;
        font-weight: 500;
        color: var(--secondary-text-color, #727272);
      }
      ul {
        list-style: none;
        margin: 8px 0 0;
        padding: 0;
      }
      li {
        display: flex;
        align-items: center;
        gap: 10px;
        min-height: 44px;
      }
      li.ongoing .title {
        font-weight: 500;
      }
      li.choose {
        flex-wrap: wrap;
        gap: 6px;
        padding-left: 52px;
      }
      .tomorrow li,
      .earlier li {
        opacity: 0.75;
      }
      .earlier summary {
        cursor: pointer;
        color: var(--secondary-text-color, #727272);
        font-size: 0.9em;
      }
      .bar {
        width: 4px;
        align-self: stretch;
        border-radius: 2px;
        margin: 6px 0;
      }
      .when {
        width: 5.5em;
        flex: none;
        font-size: 0.9em;
        color: var(--secondary-text-color, #727272);
        font-variant-numeric: tabular-nums;
      }
      .title {
        flex: 1;
        display: flex;
        flex-direction: column;
        min-width: 0;
      }
      .meta {
        font-size: 0.85em;
        color: var(--secondary-text-color, #727272);
      }
      .overdue {
        color: var(--error-color, #db4437);
      }
      .badge {
        align-self: flex-start;
        font-size: 0.75em;
        padding: 1px 8px;
        border-radius: 10px;
        background: var(--primary-color, #03a9f4);
        color: #fff;
      }
      .who {
        display: flex;
      }
      .who .avatar + .avatar {
        margin-left: -6px;
      }
      button.check {
        width: 40px;
        height: 40px;
        border-radius: 50%;
        border: 2px solid var(--primary-color, #03a9f4);
        color: var(--primary-color, #03a9f4);
        padding: 0;
        flex: none;
        font-size: 18px;
      }
      .chip {
        display: inline-flex;
        align-items: center;
        gap: 6px;
      }
      .waiting {
        margin: 12px 0 0;
        color: var(--warning-color, #ffa600);
      }
      .picker {
        display: flex;
        align-items: center;
        gap: 8px;
        margin-top: 24px;
        color: var(--secondary-text-color, #727272);
      }
    `,
  ];
}

define("hubbub-today-view", HubbubTodayView);
