import { css, html, LitElement, nothing } from "lit";
import { styleMap } from "lit/directives/style-map.js";

import { avatar } from "../components/avatar";
import { avatarStyles, sharedStyles } from "../components/styles";
import {
  addDays,
  birthdayOccurrences,
  byStart,
  dayStart,
  deviceTimeZone,
  expandEvents,
  externalOccurrences,
  floating,
  formatFloating,
  localDay,
  type Occurrence,
  wallOf,
} from "../data/agenda";
import type { Replica } from "../data/replica";
import type { Member } from "../data/types";
import type { Key, Localize } from "../localize";

export type CalendarMode = "agenda" | "day" | "week" | "month";

/** A calendar entity offered to admins for mirroring. */
export interface HaCalendar {
  entity_id: string;
  name: string;
}

const REPEATS = [
  ["", "calendar.repeat.none"],
  ["FREQ=DAILY", "calendar.repeat.daily"],
  ["FREQ=WEEKLY", "calendar.repeat.weekly"],
  ["FREQ=WEEKLY;INTERVAL=2", "calendar.repeat.biweekly"],
  ["FREQ=MONTHLY", "calendar.repeat.monthly"],
  ["FREQ=YEARLY", "calendar.repeat.yearly"],
] as const;
const REMINDERS = [0, 10, 30, 60, 1440];
const AGENDA_DAYS = 30;
const PALETTE = ["#3f88c5", "#e94f37", "#44af69", "#f6ae2d", "#8e5ea2", "#2ec4b6", "#ff6f91"];

/** Split a stored rule into the base rule and an optional UNTIL date. */
export function splitRule(rule: string | null): { base: string; until: string } {
  if (!rule) return { base: "", until: "" };
  const parts = rule.split(";");
  const until = parts.find((p) => p.startsWith("UNTIL="))?.slice(6) ?? "";
  const base = parts.filter((p) => !p.startsWith("UNTIL=")).join(";");
  return {
    base,
    until: until ? `${until.slice(0, 4)}-${until.slice(4, 6)}-${until.slice(6, 8)}` : "",
  };
}

/** Build a rule from the editor (UNTIL inclusive of the chosen day). */
export function joinRule(base: string, until: string, allDay: boolean): string | null {
  if (!base) return null;
  if (!until) return base;
  const day = until.replace(/-/g, "");
  return `${base};UNTIL=${allDay ? day : `${day}T235959`}`;
}

/** Monday of the week of a day. */
export function weekStart(day: string): string {
  const weekday = (floating(day).getUTCDay() + 6) % 7;
  return addDays(day, -weekday);
}

function lastDay(o: Occurrence): string {
  if (o.allDay) return addDays(o.endDay, -1) < o.startDay ? o.startDay : addDays(o.endDay, -1);
  const end = new Date(Math.max(o.start.getTime(), o.end.getTime() - 1));
  return localDay(end);
}

const covers = (o: Occurrence, day: string) => o.startDay <= day && day <= lastDay(o);

interface Editing {
  occurrence?: Occurrence;
  day: string;
}

/** The family calendar: own events, mirrored HA calendars and birthdays. */
export class HubbubCalendarView extends LitElement {
  static override properties = {
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    me: { attribute: false },
    isAdmin: { type: Boolean },
    haCalendars: { attribute: false },
    mode: { state: true },
    anchor: { state: true },
    filter: { state: true },
    editing: { state: true },
    agendaDays: { state: true },
    formAllDay: { state: true },
    formError: { state: true },
  };

  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  declare me: string | null;
  declare isAdmin: boolean;
  declare haCalendars: HaCalendar[];
  declare mode: CalendarMode;
  declare anchor: string;
  declare filter: string;
  declare editing: Editing | undefined;
  declare agendaDays: number;
  declare formAllDay: boolean;
  declare formError: string | undefined;

  constructor() {
    super();
    this.me = null;
    this.isAdmin = false;
    this.haCalendars = [];
    this.mode = (localStorage.getItem("hubbub.calendar.mode") as CalendarMode | null) ?? "agenda";
    this.anchor = localDay(new Date());
    this.filter = "all";
    this.agendaDays = AGENDA_DAYS;
    this.formAllDay = false;
  }

  private members(): Member[] {
    return this.replica.list("members").sort((a, b) => a.created_at.localeCompare(b.created_at));
  }

  /** Everything that overlaps [from, to), filtered by member. */
  private occurrences(from: Date, to: Date): Occurrence[] {
    const calendars = new Map(this.replica.list("external_calendars").map((c) => [c.id, c]));
    const all = [
      ...expandEvents(this.replica.list("events"), from, to),
      ...externalOccurrences(this.replica.list("external_events"), calendars, from, to),
      ...birthdayOccurrences(this.replica.list("members"), from, to),
    ];
    const filtered =
      this.filter === "all"
        ? all
        : all.filter((o) => o.members.length === 0 || o.members.includes(this.filter));
    return filtered.sort(byStart);
  }

  private color(o: Occurrence): string {
    if (o.color) return o.color;
    const first = o.members[0] ? this.replica.get("members", o.members[0]) : undefined;
    return first?.color ?? "var(--primary-color, #03a9f4)";
  }

  // ------------------------------------------------------------ render

  override render() {
    const t = this.localize;
    return html`
      <div class="toolbar">
        <div class="modes" role="tablist">
          ${(["agenda", "day", "week", "month"] as CalendarMode[]).map(
            (m) => html`<button role="tab" class="chip ${this.mode === m ? "active" : ""}"
              aria-selected=${this.mode === m} @click=${() => this.setMode(m)}>
              ${t(`calendar.${m}`)}</button>`,
          )}
        </div>
        <div class="nav">
          <button class="icon" aria-label=${t("calendar.previous")} @click=${() => this.move(-1)}>‹</button>
          <button class="text" @click=${() => (this.anchor = localDay(new Date()))}>
            ${t("calendar.today")}</button>
          <button class="icon" aria-label=${t("calendar.next")} @click=${() => this.move(1)}>›</button>
          <span class="period">${this.period()}</span>
        </div>
        <button class="primary" @click=${() => this.edit({ day: this.anchor })}>
          + ${t("calendar.add")}</button>
      </div>
      <div class="chips">
        <button class="chip ${this.filter === "all" ? "active" : ""}"
          @click=${() => (this.filter = "all")}>${t("tasks.all")}</button>
        ${this.members().map(
          (m) => html`<button class="chip ${this.filter === m.id ? "active" : ""}"
            @click=${() => (this.filter = m.id)}>${avatar(m)} ${m.name}</button>`,
        )}
      </div>
      ${this.editing ? this.renderEditor(this.editing) : nothing}
      ${this.mode === "agenda" ? this.renderAgenda() : nothing}
      ${this.mode === "day" ? this.renderDay() : nothing}
      ${this.mode === "week" ? this.renderWeek() : nothing}
      ${this.mode === "month" ? this.renderMonth() : nothing}
      ${this.isAdmin ? this.renderCalendars() : nothing}
    `;
  }

  private period(): string {
    const date = dayStart(this.anchor);
    if (this.mode === "month") {
      return date.toLocaleDateString(undefined, { month: "long", year: "numeric" });
    }
    if (this.mode === "week") {
      const first = dayStart(weekStart(this.anchor));
      const last = dayStart(addDays(weekStart(this.anchor), 6));
      const fmt: Intl.DateTimeFormatOptions = { day: "numeric", month: "short" };
      return `${first.toLocaleDateString(undefined, fmt)} – ${last.toLocaleDateString(undefined, fmt)}`;
    }
    return date.toLocaleDateString(undefined, {
      weekday: this.mode === "day" ? "long" : undefined,
      day: "numeric",
      month: "long",
      year: "numeric",
    });
  }

  private renderDay() {
    const items = this.occurrences(dayStart(this.anchor), dayStart(addDays(this.anchor, 1)));
    return html`<section class="card day ${this.anchor === localDay(new Date()) ? "today" : ""}">
      <h2>${this.dayLabel(this.anchor)}</h2>
      ${items.length === 0
        ? html`<p class="empty">${this.localize("calendar.empty")}</p>`
        : html`<ul>${items.map((o) => this.renderItem(o, this.anchor))}</ul>`}
    </section>`;
  }

  private renderAgenda() {
    const t = this.localize;
    const from = dayStart(this.anchor);
    const to = dayStart(addDays(this.anchor, this.agendaDays));
    const all = this.occurrences(from, to);
    const days: string[] = [];
    for (let i = 0; i < this.agendaDays; i++) days.push(addDays(this.anchor, i));
    const today = localDay(new Date());
    const sections = days
      .map((day) => [day, all.filter((o) => covers(o, day))] as const)
      .filter(([, items]) => items.length);
    return html`
      ${sections.length === 0 ? html`<p class="empty">${t("calendar.empty")}</p>` : nothing}
      ${sections.map(
        ([day, items]) => html`<section class="card day ${day === today ? "today" : ""}">
          <h2>${this.dayLabel(day)}</h2>
          <ul>${items.map((o) => this.renderItem(o, day))}</ul>
        </section>`,
      )}
      <button class="text more" @click=${() => (this.agendaDays += AGENDA_DAYS)}>
        ${t("calendar.load_more")}</button>
    `;
  }

  private renderWeek() {
    const first = weekStart(this.anchor);
    const days = Array.from({ length: 7 }, (_, i) => addDays(first, i));
    const all = this.occurrences(dayStart(first), dayStart(addDays(first, 7)));
    const today = localDay(new Date());
    return html`<div class="week">
      ${days.map((day) => {
        const items = all.filter((o) => covers(o, day));
        return html`<div class="column ${day === today ? "today" : ""}">
          <button class="head" @click=${() => this.openDay(day)}>
            <span class="weekday">${dayStart(day).toLocaleDateString(undefined, { weekday: "short" })}</span>
            <span class="date">${dayStart(day).getDate()}</span>
          </button>
          ${items.map((o) => this.renderChip(o, true))}
          <button class="add" aria-label=${this.localize("calendar.add")}
            @click=${() => this.edit({ day })}>+</button>
        </div>`;
      })}
    </div>`;
  }

  private renderMonth() {
    const firstOfMonth = `${this.anchor.slice(0, 8)}01`;
    const gridStart = weekStart(firstOfMonth);
    const days = Array.from({ length: 42 }, (_, i) => addDays(gridStart, i));
    const all = this.occurrences(dayStart(gridStart), dayStart(addDays(gridStart, 42)));
    const today = localDay(new Date());
    const month = this.anchor.slice(0, 7);
    return html`<div class="month">
      ${days.slice(0, 7).map(
        (d) => html`<div class="weekday">${dayStart(d).toLocaleDateString(undefined, { weekday: "short" })}</div>`,
      )}
      ${days.map((day) => {
        const items = all.filter((o) => covers(o, day));
        return html`<button class="cell ${day.slice(0, 7) !== month ? "other" : ""}
            ${day === today ? "today" : ""}" @click=${() => this.openDay(day)}>
          <span class="date">${dayStart(day).getDate()}</span>
          ${items.slice(0, 3).map((o) => this.renderChip(o, false))}
          ${items.length > 3
            ? html`<span class="overflow">${this.localize("calendar.more", { n: String(items.length - 3) })}</span>`
            : nothing}
        </button>`;
      })}
    </div>`;
  }

  private renderChip(o: Occurrence, withTime: boolean) {
    const time = !o.allDay && withTime ? `${this.time(o.start)} ` : "";
    return html`<span class="event-chip ${o.allDay ? "all-day" : ""}"
      style=${styleMap({ "--event-color": this.color(o) })}
      @click=${(e: Event) => {
        e.stopPropagation();
        this.open(o);
      }}>${time}${this.label(o)}</span>`;
  }

  private renderItem(o: Occurrence, day: string) {
    const t = this.localize;
    let when: string;
    if (o.allDay) when = t("calendar.all_day");
    else if (o.startDay === day && localDay(o.end) === day) when = `${this.time(o.start)} – ${this.time(o.end)}`;
    else if (o.startDay === day) when = `${this.time(o.start)} →`;
    else if (lastDay(o) === day) when = `→ ${this.time(o.end)}`;
    else when = t("calendar.all_day");
    const meta = [
      o.event?.category,
      o.location,
      o.calendar ? t("calendar.external", { name: o.calendar.name || o.calendar.entity_id }) : null,
      o.event?.rrule || o.event?.recurrence_of ? `↻ ${t("calendar.repeats")}` : null,
    ].filter(Boolean);
    return html`<li @click=${() => this.open(o)} class=${o.kind}>
      <span class="bar" style=${styleMap({ background: this.color(o) })}></span>
      <span class="when">${when}</span>
      <span class="body">
        <span class="title">${this.label(o)}</span>
        ${meta.length ? html`<span class="meta">${meta.join(" · ")}</span>` : nothing}
      </span>
      <span class="who">${o.members.map((id) => avatar(this.replica.get("members", id)))}</span>
    </li>`;
  }

  private label(o: Occurrence): string {
    if (o.kind !== "birthday") return o.title;
    return o.age && o.age > 0
      ? `🎂 ${this.localize("calendar.birthday_age", { name: o.title, age: String(o.age) })}`
      : `🎂 ${this.localize("calendar.birthday", { name: o.title })}`;
  }

  private time(date: Date): string {
    return date.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  }

  private dayLabel(day: string): string {
    const t = this.localize;
    const today = localDay(new Date());
    const text = dayStart(day).toLocaleDateString(undefined, {
      weekday: "long",
      day: "numeric",
      month: "long",
    });
    if (day === today) return `${t("tasks.today")} · ${text}`;
    if (day === addDays(today, 1)) return `${t("tasks.tomorrow")} · ${text}`;
    return text;
  }

  // ------------------------------------------------------------- admin

  private renderCalendars() {
    const t = this.localize;
    const selected = new Map(this.replica.list("external_calendars").map((c) => [c.entity_id, c]));
    return html`<details class="card calendars">
      <summary><h2>${t("calendar.calendars")}</h2></summary>
      <p class="empty">${t("calendar.calendars_hint")}</p>
      ${this.haCalendars.length === 0 ? html`<p class="empty">${t("calendar.no_calendars")}</p>` : nothing}
      <ul>
        ${this.haCalendars.map((cal, i) => {
          const record = selected.get(cal.entity_id);
          return html`<li class="calendar-row">
            <label>
              <input type="checkbox" .checked=${!!record} @change=${(e: Event) =>
                (e.target as HTMLInputElement).checked
                  ? this.replica.create("external_calendars", {
                      entity_id: cal.entity_id,
                      name: cal.name,
                      color: PALETTE[i % PALETTE.length],
                    })
                  : record && this.replica.delete("external_calendars", record.id)} />
              ${cal.name}
            </label>
            ${record
              ? html`<input type="color" .value=${record.color ?? "#3f88c5"} @change=${(e: Event) =>
                    this.replica.put("external_calendars", record.id, {
                      color: (e.target as HTMLInputElement).value,
                    })} />
                  <select @change=${(e: Event) =>
                    this.replica.put("external_calendars", record.id, {
                      member_id: (e.target as HTMLSelectElement).value || null,
                    })}>
                    <option value="">${t("calendar.belongs_to")}: ${t("calendar.nobody")}</option>
                    ${this.members().map(
                      (m) => html`<option value=${m.id} ?selected=${record.member_id === m.id}>
                        ${t("calendar.belongs_to")}: ${m.name}</option>`,
                    )}
                  </select>`
              : nothing}
          </li>`;
        })}
      </ul>
    </details>`;
  }

  // ------------------------------------------------------------ editor

  private open(o: Occurrence) {
    this.edit({ occurrence: o, day: o.startDay });
  }

  private edit(editing: Editing) {
    this.editing = editing;
    this.formError = undefined;
    this.formAllDay = editing.occurrence ? editing.occurrence.allDay : false;
    this.updateComplete.then(() =>
      this.renderRoot.querySelector(".editor")?.scrollIntoView({ block: "nearest" }),
    );
  }

  private renderEditor(editing: Editing) {
    const t = this.localize;
    const o = editing.occurrence;
    if (o && o.kind !== "event") return this.renderReadOnly(o);
    const event = o?.event;
    const tz = event?.tz || deviceTimeZone();
    // wall times of this occurrence in the event's zone
    const startWall = o ? (o.allDay ? floating(o.startDay) : wallOf(o.start, tz)) : floating(`${editing.day}T09:00:00`);
    const endWall = o
      ? o.allDay
        ? floating(addDays(o.endDay, -1))
        : wallOf(o.end, tz)
      : floating(`${editing.day}T10:00:00`);
    const series = event?.recurrence_of ? this.replica.get("events", event.recurrence_of) : undefined;
    const rule = splitRule(event?.rrule ?? null);
    const isSeriesOccurrence = !!event?.rrule && !!o?.recurrenceId;
    const custom = rule.base && !REPEATS.some(([value]) => value === rule.base);
    const participants = new Set(event?.participants ?? (this.filter !== "all" ? [this.filter] : []));
    const date = (d: Date) => d.toISOString().slice(0, 10);
    const time = (d: Date) => d.toISOString().slice(11, 16);
    return html`<form class="card editor" @submit=${(e: Event) => e.preventDefault()}>
      <h2>${event ? t("calendar.edit") : t("calendar.add")}</h2>
      <input name="summary" required maxlength="200" placeholder=${t("calendar.title")}
        .value=${event?.summary ?? ""} />
      <label class="toggle">
        <input type="checkbox" name="all_day" .checked=${this.formAllDay}
          @change=${(e: Event) => (this.formAllDay = (e.target as HTMLInputElement).checked)} />
        ${t("calendar.all_day")}
      </label>
      <div class="row">
        <label>${t("calendar.starts")}
          <span class="pair">
            <input type="date" name="start_date" required .value=${date(startWall)} />
            ${this.formAllDay ? nothing : html`<input type="time" name="start_time" required .value=${time(startWall)} />`}
          </span>
        </label>
        <label>${t("calendar.ends")}
          <span class="pair">
            <input type="date" name="end_date" required .value=${date(endWall)} />
            ${this.formAllDay ? nothing : html`<input type="time" name="end_time" required .value=${time(endWall)} />`}
          </span>
        </label>
      </div>
      ${series
        ? nothing
        : html`<div class="row">
            <label>${t("calendar.repeat")}
              <select name="repeat">
                ${REPEATS.map(
                  ([value, key]) => html`<option value=${value} ?selected=${rule.base === value}>${t(key as Key)}</option>`,
                )}
                ${custom
                  ? html`<option value=${rule.base} selected>${t("calendar.repeat.custom", { rule: rule.base })}</option>`
                  : nothing}
              </select>
            </label>
            <label>${t("calendar.until")}
              <input type="date" name="until" .value=${rule.until} />
            </label>
          </div>`}
      <fieldset>
        <legend>${t("calendar.who")}</legend>
        ${this.members().map(
          (m) => html`<label class="toggle">
            <input type="checkbox" name="participant" value=${m.id} ?checked=${participants.has(m.id)} />
            ${avatar(m)} ${m.name}
          </label>`,
        )}
      </fieldset>
      <div class="row">
        <input name="location" maxlength="200" placeholder=${t("calendar.location")}
          .value=${event?.location ?? ""} />
        <input name="category" maxlength="40" list="categories" placeholder=${t("calendar.category")}
          .value=${event?.category ?? ""} />
        <datalist id="categories">
          ${this.categories().map((c) => html`<option value=${c}></option>`)}
        </datalist>
      </div>
      <textarea name="description" maxlength="4000" placeholder=${t("calendar.notes")}
        .value=${event?.description ?? ""}></textarea>
      <label>${t("calendar.reminder")}
        <select name="reminder">
          ${REMINDERS.map(
            (m) => html`<option value=${m} ?selected=${(event?.reminders?.[0] ?? 0) === m}>
              ${t(`calendar.reminder.${m === 0 ? "none" : m}` as Key)}</option>`,
          )}
        </select>
      </label>
      ${this.formError ? html`<p class="form-error" role="alert">${this.formError}</p>` : nothing}
      <div class="actions">
        ${event
          ? isSeriesOccurrence
            ? html`<button type="button" class="text danger" @click=${() => this.removeOccurrence(o!, "one")}>
                  ${t("calendar.delete_one")}</button>
                <button type="button" class="text danger" @click=${() => this.removeOccurrence(o!, "all")}>
                  ${t("calendar.delete_all")}</button>`
            : html`<button type="button" class="text danger" @click=${() => this.removeOccurrence(o!, "all")}>
                ${t("calendar.delete")}</button>`
          : nothing}
        <span class="spacer"></span>
        <button type="button" class="text" @click=${() => (this.editing = undefined)}>${t("common.cancel")}</button>
        ${isSeriesOccurrence
          ? html`<button type="button" class="primary" @click=${(e: Event) => this.save(e, "one")}>
                ${t("calendar.save_one")}</button>
              <button type="button" class="primary" @click=${(e: Event) => this.save(e, "all")}>
                ${t("calendar.save_all")}</button>`
          : html`<button type="button" class="primary" @click=${(e: Event) => this.save(e, "all")}>
              ${t("common.save")}</button>`}
      </div>
    </form>`;
  }

  private categories(): string[] {
    const used = this.replica.list("events").map((e) => e.category);
    return [...new Set(used.filter((c): c is string => !!c))].sort();
  }

  private renderReadOnly(o: Occurrence) {
    const t = this.localize;
    const when = o.allDay
      ? `${dayStart(o.startDay).toLocaleDateString()}${lastDay(o) !== o.startDay ? ` – ${dayStart(lastDay(o)).toLocaleDateString()}` : ""}`
      : `${o.start.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })} – ${this.time(o.end)}`;
    return html`<section class="card editor">
      <h2>${this.label(o)}</h2>
      <p>${when}</p>
      ${o.location ? html`<p>${o.location}</p>` : nothing}
      ${o.external?.description ? html`<p class="notes">${o.external.description}</p>` : nothing}
      ${o.kind === "external" ? html`<p class="empty">${t("calendar.read_only")}</p>` : nothing}
      <div class="actions">
        <span class="spacer"></span>
        <button class="text" @click=${() => (this.editing = undefined)}>${t("calendar.close")}</button>
      </div>
    </section>`;
  }

  private save(e: Event, scope: "one" | "all") {
    const form = (e.target as HTMLElement).closest("form")!;
    if (!form.reportValidity()) return;
    const data = new FormData(form);
    const allDay = this.formAllDay;
    const o = this.editing?.occurrence;
    const event = o?.event;
    const tz = event?.tz || deviceTimeZone();
    const startDate = String(data.get("start_date"));
    const endDate = String(data.get("end_date"));
    const start = allDay ? startDate : `${startDate}T${data.get("start_time")}:00`;
    const end = allDay ? addDays(endDate, 1) : `${endDate}T${data.get("end_time")}:00`;
    if (floating(end) <= floating(start) && !(allDay && end > start)) {
      this.formError = this.localize("calendar.end_before_start");
      return;
    }
    const reminder = Number(data.get("reminder") ?? 0);
    const fields: Record<string, unknown> = {
      summary: String(data.get("summary")).trim(),
      start,
      end,
      tz: allDay ? null : tz,
      participants: data.getAll("participant").map(String),
      location: String(data.get("location") ?? "").trim() || null,
      category: String(data.get("category") ?? "").trim() || null,
      description: String(data.get("description") ?? "") || null,
      reminders: reminder ? [reminder] : [],
    };
    if (data.has("repeat")) {
      fields.rrule = joinRule(String(data.get("repeat")), String(data.get("until") ?? ""), allDay);
    }

    if (!event) {
      this.replica.create("events", fields);
    } else if (event.recurrence_of || !event.rrule || !o?.recurrenceId) {
      if (event.recurrence_of) delete fields.rrule;
      this.replica.put("events", event.id, fields);
    } else if (scope === "one") {
      delete fields.rrule;
      this.replica.create("events", {
        ...fields,
        recurrence_of: event.id,
        recurrence_id: o.recurrenceId,
      });
    } else {
      // all events: keep the series' first day, take the new times and length
      const duration = floating(end).getTime() - floating(start).getTime();
      const firstDay = event.start.slice(0, 10);
      const seriesStart = allDay ? firstDay : `${firstDay}T${start.slice(11)}`;
      fields.start = seriesStart;
      fields.end = formatFloating(new Date(floating(seriesStart).getTime() + duration), allDay);
      this.replica.put("events", event.id, fields);
    }
    this.editing = undefined;
  }

  private removeOccurrence(o: Occurrence, scope: "one" | "all") {
    const event = o.event!;
    if (!confirm(this.localize("calendar.confirm_delete", { name: event.summary }))) return;
    if (scope === "one" && event.rrule && o.recurrenceId) {
      this.replica.put("events", event.id, {
        exdates: [...(event.exdates ?? []), o.recurrenceId],
      });
    } else if (event.recurrence_of && event.recurrence_id) {
      // a moved occurrence: remove it and keep it from coming back
      const series = this.replica.get("events", event.recurrence_of);
      if (series) {
        this.replica.put("events", series.id, {
          exdates: [...(series.exdates ?? []), event.recurrence_id],
        });
      }
      this.replica.delete("events", event.id);
    } else {
      this.replica.delete("events", event.id);
    }
    this.editing = undefined;
  }

  // -------------------------------------------------------- navigation

  private setMode(mode: CalendarMode) {
    this.mode = mode;
    localStorage.setItem("hubbub.calendar.mode", mode);
  }

  private move(direction: number) {
    if (this.mode === "month") {
      const date = floating(`${this.anchor.slice(0, 8)}01`);
      date.setUTCMonth(date.getUTCMonth() + direction);
      this.anchor = date.toISOString().slice(0, 10);
    } else {
      const step = { agenda: AGENDA_DAYS, day: 1, week: 7, month: 0 }[this.mode];
      this.anchor = addDays(this.anchor, direction * step);
    }
  }

  private openDay(day: string) {
    this.anchor = day;
    this.setMode("day");
  }

  static override styles = [
    sharedStyles,
    avatarStyles,
    css`
      .toolbar {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 8px 16px;
        margin-bottom: 12px;
      }
      .modes,
      .nav {
        display: flex;
        align-items: center;
        gap: 4px;
      }
      .nav {
        flex: 1;
      }
      .period {
        margin-left: 8px;
        font-weight: 500;
      }
      .chips {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin-bottom: 16px;
      }
      .chip {
        display: inline-flex;
        align-items: center;
        gap: 6px;
      }
      .chip .avatar {
        width: 22px;
        height: 22px;
        font-size: 10px;
      }
      .day.today {
        border-color: var(--primary-color, #03a9f4);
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
        min-height: 48px;
        cursor: pointer;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }
      li:last-child {
        border-bottom: none;
      }
      .bar {
        width: 4px;
        align-self: stretch;
        border-radius: 2px;
        margin: 6px 0;
      }
      .when {
        width: 7.5em;
        flex: none;
        font-size: 0.9em;
        color: var(--secondary-text-color, #727272);
        font-variant-numeric: tabular-nums;
      }
      .body {
        flex: 1;
        display: flex;
        flex-direction: column;
        min-width: 0;
      }
      .meta {
        font-size: 0.85em;
        color: var(--secondary-text-color, #727272);
      }
      .who {
        display: flex;
      }
      .who .avatar + .avatar {
        margin-left: -6px;
      }
      .more {
        display: block;
        margin: 0 auto 16px;
      }
      .week {
        display: grid;
        grid-template-columns: repeat(7, minmax(0, 1fr));
        gap: 6px;
        margin-bottom: 16px;
      }
      .column {
        display: flex;
        flex-direction: column;
        gap: 4px;
        min-height: 220px;
        padding: 6px;
        border-radius: 10px;
        background: var(--ha-card-background, var(--card-background-color, #fff));
        border: 1px solid var(--divider-color, #e0e0e0);
      }
      .column.today {
        border-color: var(--primary-color, #03a9f4);
      }
      .head {
        display: flex;
        flex-direction: column;
        align-items: center;
        padding: 2px;
        min-height: 0;
      }
      .head .weekday {
        font-size: 0.8em;
        color: var(--secondary-text-color, #727272);
      }
      .head .date {
        font-size: 1.2em;
      }
      .column .add {
        margin-top: auto;
        opacity: 0.4;
        min-height: 28px;
      }
      .event-chip {
        display: block;
        font-size: 0.8em;
        line-height: 1.3;
        padding: 2px 6px;
        border-radius: 6px;
        border-left: 3px solid var(--event-color);
        background: color-mix(in srgb, var(--event-color) 14%, transparent);
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        cursor: pointer;
        text-align: left;
      }
      .event-chip.all-day {
        background: var(--event-color);
        color: #fff;
      }
      .month {
        display: grid;
        grid-template-columns: repeat(7, minmax(0, 1fr));
        gap: 4px;
        margin-bottom: 16px;
      }
      .month .weekday {
        text-align: center;
        font-size: 0.8em;
        color: var(--secondary-text-color, #727272);
      }
      .cell {
        display: flex;
        flex-direction: column;
        align-items: stretch;
        gap: 2px;
        min-height: 92px;
        padding: 4px;
        border-radius: 8px;
        background: var(--ha-card-background, var(--card-background-color, #fff));
        border: 1px solid var(--divider-color, #e0e0e0);
        overflow: hidden;
      }
      .cell.other {
        opacity: 0.45;
      }
      .cell.today {
        border-color: var(--primary-color, #03a9f4);
        border-width: 2px;
      }
      .cell .date {
        font-size: 0.85em;
        text-align: right;
      }
      .overflow {
        font-size: 0.75em;
        color: var(--secondary-text-color, #727272);
      }
      .editor {
        display: flex;
        flex-direction: column;
        gap: 12px;
      }
      .editor label {
        display: flex;
        flex-direction: column;
        gap: 4px;
        font-size: 0.9em;
        color: var(--secondary-text-color, #727272);
      }
      .editor label.toggle {
        flex-direction: row;
        align-items: center;
        gap: 6px;
        font-size: 1em;
        color: inherit;
      }
      .row {
        display: flex;
        gap: 12px;
        flex-wrap: wrap;
      }
      .pair {
        display: flex;
        gap: 6px;
      }
      fieldset {
        border: none;
        padding: 0;
        margin: 0;
        display: flex;
        flex-wrap: wrap;
        gap: 6px 14px;
      }
      legend {
        font-size: 0.9em;
        color: var(--secondary-text-color, #727272);
        margin-bottom: 4px;
      }
      textarea {
        font: inherit;
        color: inherit;
        background: var(--secondary-background-color, #f5f5f5);
        border: 1px solid var(--divider-color, #e0e0e0);
        border-radius: 8px;
        padding: 8px 10px;
        min-height: 3em;
      }
      .actions {
        flex-wrap: wrap;
      }
      .spacer {
        flex: 1;
      }
      .form-error {
        color: var(--error-color, #db4437);
        margin: 0;
      }
      .notes {
        white-space: pre-wrap;
      }
      .calendars summary {
        cursor: pointer;
        list-style: none;
      }
      .calendars summary h2 {
        display: inline;
      }
      .calendar-row {
        cursor: default;
        gap: 12px;
        flex-wrap: wrap;
      }
      .calendar-row label {
        flex: 1;
        display: flex;
        align-items: center;
        gap: 8px;
      }
      input[type="color"] {
        width: 40px;
        padding: 2px;
      }
      @media (max-width: 600px) {
        .week {
          grid-template-columns: 1fr;
        }
        .column {
          min-height: 0;
        }
        .cell {
          min-height: 64px;
        }
        .cell .event-chip {
          font-size: 0.65em;
          padding: 1px 3px;
        }
        .when {
          width: 5.5em;
        }
      }
    `,
  ];
}

customElements.define("hubbub-calendar-view", HubbubCalendarView);
