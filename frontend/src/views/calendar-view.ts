import { css, html, LitElement, nothing, svg } from "lit";
import { define } from "../components/define";
import { styleMap } from "lit/directives/style-map.js";

import { avatar } from "../components/avatar";
import { avatarStyles, sharedStyles } from "../components/styles";
import { Swipe } from "../components/swipe";
import {
  addDays,
  covers,
  lastDay,
  dayStart,
  deviceTimeZone,
  floating,
  formatFloating,
  localDay,
  type Occurrence,
  wallOf,
} from "../data/agenda";
import type { HaAdmin } from "../data/ha-transport";
import { hiddenCalendars, setCalendarHidden } from "../data/hidden-calendars";
import type { Replica } from "../data/replica";
import { weekBars, weekLayout } from "../data/time-grid";
import { concerns, occurrencesBetween } from "../data/today";
import type { IcsDrafts } from "../data/ics-import";
import type { HaCalendar } from "./calendar-sources";
import "./calendar-sources";
import "./ics-import";

const IMPORT_ERRORS: Record<string, Key> = {
  not_a_calendar: "calendar.error.not_a_calendar",
  too_large: "calendar.import_too_large",
  too_many_requests: "calendar.import_busy",
};
import type { Member } from "../data/types";
import type { Key, Localize } from "../localize";

export type CalendarMode = "agenda" | "day" | "week" | "month";

export type { HaCalendar } from "./calendar-sources";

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
    admin: { attribute: false },
    readIcs: { attribute: false },
    maxImportBytes: { type: Number },
    importing: { state: true },
    importNote: { state: true },
    hiddenLayers: { state: true },
    mode: { state: true },
    anchor: { state: true },
    filter: { state: true },
    editing: { state: true },
    compact: { type: Boolean, reflect: true },
    filterOpen: { state: true },
    menuOpen: { state: true },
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
  declare admin: HaAdmin | undefined;
  /** reads an .ics file in Home Assistant; without it there is no import */
  declare readIcs: ((text: string) => Promise<IcsDrafts>) | undefined;
  /** the largest file the transport takes (the phone gateway: 256 KB a request) */
  declare maxImportBytes: number;
  declare importing: IcsDrafts | undefined;
  declare importNote: { text: string; error: boolean } | null;
  /** external calendars hidden on this device */
  declare hiddenLayers: Set<string>;
  declare mode: CalendarMode;
  declare anchor: string;
  declare filter: string;
  declare editing: Editing | undefined;
  /**
   * A phone, upright or held sideways (then it is wide, but not high): filters
   * and import move behind buttons. Also an attribute, for the styles.
   */
  declare compact: boolean;
  declare filterOpen: boolean;
  declare menuOpen: boolean;
  private readonly phone = matchMedia("(max-width: 600px), (max-height: 500px)");
  private readonly onSize = () => (this.compact = this.phone.matches);
  private readonly swipe = new Swipe();
  declare agendaDays: number;
  declare formAllDay: boolean;
  declare formError: string | undefined;

  constructor() {
    super();
    this.me = null;
    this.isAdmin = false;
    this.haCalendars = [];
    this.hiddenLayers = hiddenCalendars();
    this.maxImportBytes = 1_000_000;
    this.importNote = null;
    this.mode = (localStorage.getItem("hubbub.calendar.mode") as CalendarMode | null) ?? "agenda";
    this.anchor = localDay(new Date());
    this.filter = "all";
    this.agendaDays = AGENDA_DAYS;
    this.formAllDay = false;
    this.compact = this.phone.matches;
    this.filterOpen = false;
    this.menuOpen = false;
  }

  override connectedCallback() {
    super.connectedCallback();
    this.phone.addEventListener("change", this.onSize);
  }

  override disconnectedCallback() {
    super.disconnectedCallback();
    this.phone.removeEventListener("change", this.onSize);
  }

  private members(): Member[] {
    return this.replica.list("members").sort((a, b) => a.created_at.localeCompare(b.created_at));
  }

  /** Everything that overlaps [from, to), filtered by member. */
  private occurrences(from: Date, to: Date): Occurrence[] {
    const all = occurrencesBetween(this.replica, from, to, this.hiddenLayers);
    return this.filter === "all" ? all : all.filter((o) => concerns(o, this.filter));
  }

  private color(o: Occurrence): string {
    if (o.color) return o.color;
    const first = o.members[0] ? this.replica.get("members", o.members[0]) : undefined;
    return first?.color ?? "var(--primary-color, #03a9f4)";
  }

  // ------------------------------------------------------------ render

  override render() {
    const t = this.localize;
    const canImport = !!this.readIcs && this.replica.supports("ics_import");
    const pickFile = () => this.renderRoot.querySelector<HTMLInputElement>("input.ics-file")?.click();
    const modes = html`<div class="modes" role="tablist">
      ${(["agenda", "day", "week", "month"] as CalendarMode[]).map(
        (m) => html`<button role="tab" class="chip ${this.mode === m ? "active" : ""}"
          aria-selected=${this.mode === m} @click=${() => this.setMode(m)}>
          ${t(`calendar.${m}`)}</button>`,
      )}
    </div>`;
    const previous = html`<button class="icon" aria-label=${t("calendar.previous")}
      @click=${() => this.move(-1)}>‹</button>`;
    const next = html`<button class="icon" aria-label=${t("calendar.next")}
      @click=${() => this.move(1)}>›</button>`;
    const today = html`<button class="text to-today" @click=${() => (this.anchor = localDay(new Date()))}>
      ${t("calendar.today")}</button>`;
    const filters = this.activeFilters();
    return html`
      ${this.compact
        ? html`<div class="topbar">
              <h2 class="period in-${this.mode}">
                <span class="long">${this.period()}</span><span class="short">${this.period(true)}</span>
              </h2>
              ${previous}${next}
              <button class="icon tool" aria-label=${t("calendar.filter")}
                @click=${() => (this.filterOpen = true)}>
                <svg viewBox="0 0 24 24" aria-hidden="true">${svg`<path d="M4 6h16M7 12h10M10 18h4"/>`}</svg>
                ${filters ? html`<span class="badge">${filters}</span>` : nothing}
              </button>
              ${canImport
                ? html`<button class="icon tool" aria-label=${t("app.more")} aria-expanded=${this.menuOpen}
                    @click=${() => (this.menuOpen = !this.menuOpen)}>
                    <svg viewBox="0 0 24 24" aria-hidden="true">${svg`<circle cx="12" cy="5" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="12" cy="19" r="1"/>`}</svg>
                  </button>`
                : nothing}
              ${this.menuOpen
                ? html`<div class="menu-backdrop" @click=${() => (this.menuOpen = false)}></div>
                    <div class="menu" role="menu">
                      <button role="menuitem" @click=${() => {
                        this.menuOpen = false;
                        pickFile();
                      }}>${t("calendar.import")}</button>
                    </div>`
                : nothing}
              <span class="break"></span>
              ${modes}<span class="spacer"></span>${today}
              ${this.editing
                ? nothing
                : html`<button class="fab" aria-label=${t("calendar.add")}
                    @click=${() => this.edit({ day: this.anchor })}>+</button>`}
            </div>
            ${this.filterOpen
              ? html`<div class="sheet-backdrop" @click=${() => (this.filterOpen = false)}>
                  <section class="sheet" role="dialog" aria-label=${t("calendar.filter")}
                    @click=${(e: Event) => e.stopPropagation()}>
                    <button class="handle" aria-label=${t("calendar.close")}
                      @click=${() => (this.filterOpen = false)}></button>
                    <h3>${t("tab.members")}</h3>
                    ${this.renderMemberChips()}
                    ${this.replica.list("external_calendars").length
                      ? html`<h3>${t("calendar.layers")}</h3>`
                      : nothing}
                    ${this.renderLayers()}
                  </section>
                </div>`
              : nothing}`
        : html`<div class="toolbar">
              ${modes}
              <div class="nav">
                ${previous}${today}${next}
                <span class="period">${this.period()}</span>
              </div>
              <div class="add">
                ${canImport
                  ? html`<button class="text" @click=${pickFile}>${t("calendar.import")}</button>`
                  : nothing}
                <button class="primary" @click=${() => this.edit({ day: this.anchor })}>
                  + ${t("calendar.add")}</button>
              </div>
            </div>
            ${this.renderMemberChips()} ${this.renderLayers()}`}
      ${canImport
        ? html`<input class="ics-file" type="file" hidden accept=".ics,.ical,.ifb,.icalendar,text/calendar"
            @change=${(e: Event) => void this.pickFile(e.target as HTMLInputElement)} />`
        : nothing}
      ${this.importNote
        ? html`<p class="import-note ${this.importNote.error ? "error" : ""}"
            role=${this.importNote.error ? "alert" : "status"}>${this.importNote.text}</p>`
        : nothing}
      ${this.importing
        ? html`<hubbub-ics-import .replica=${this.replica} .localize=${this.localize}
            .revision=${this.revision} .drafts=${this.importing}
            @done=${(e: CustomEvent<{ count: number; day?: string }>) => this.imported(e.detail)}>
          </hubbub-ics-import>`
        : nothing}
      ${this.editing ? this.renderEditor(this.editing) : nothing}
      ${this.mode === "agenda" ? this.renderAgenda() : nothing}
      ${this.mode === "agenda"
        ? nothing
        : html`<div class="swipe" @touchstart=${this.swipe.start} @touchend=${this.swiped}
            @touchcancel=${this.swipe.cancel}>
            ${this.mode === "day" ? this.renderDay() : nothing}
            ${this.mode === "week" ? this.renderWeek() : nothing}
            ${this.mode === "month" ? this.renderMonth() : nothing}
          </div>`}
      ${this.isAdmin
        ? html`<hubbub-calendar-sources .replica=${this.replica} .localize=${this.localize}
            .revision=${this.revision} .haCalendars=${this.haCalendars}
            .admin=${this.admin}></hubbub-calendar-sources>`
        : nothing}
    `;
  }

  private renderMemberChips() {
    return html`<div class="chips">
      <button class="chip ${this.filter === "all" ? "active" : ""}"
        @click=${() => (this.filter = "all")}>${this.localize("tasks.all")}</button>
      ${this.members().map(
        (m) => html`<button class="chip ${this.filter === m.id ? "active" : ""}"
          @click=${() => (this.filter = m.id)}>${avatar(m)} ${m.name}</button>`,
      )}
    </div>`;
  }

  /** How many filters hide something (shown on the filter button). */
  private activeFilters(): number {
    const hidden = this.replica.list("external_calendars").filter((c) => this.hiddenLayers.has(c.id));
    return hidden.length + (this.filter === "all" ? 0 : 1);
  }

  /** What is shown, as the heading; `short` for where there is little room. */
  private period(short = false): string {
    const date = dayStart(this.anchor);
    const month = short ? "short" : "long";
    if (this.mode === "month") {
      return date.toLocaleDateString(undefined, { month, year: "numeric" });
    }
    if (this.mode === "week") {
      const first = dayStart(weekStart(this.anchor));
      const last = dayStart(addDays(weekStart(this.anchor), 6));
      const fmt: Intl.DateTimeFormatOptions = { day: "numeric", month: short ? "numeric" : "short" };
      return `${first.toLocaleDateString(undefined, fmt)} – ${last.toLocaleDateString(undefined, fmt)}`;
    }
    if (this.mode === "day" && short) {
      // the day's card below has it in full
      return date.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
    }
    return date.toLocaleDateString(undefined, {
      weekday: this.mode === "day" ? "long" : undefined,
      day: "numeric",
      month,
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
    const { bars, days: within } = weekLayout(all, first);
    const lanes = Math.max(0, ...bars.map((b) => b.lane + 1));
    const column = (i: number, row: string) => styleMap({ "grid-column": String(i + 1), "grid-row": row });
    // rows: the days, one per lane of bars, and what is within each day
    return html`<div class="week"
      style=${styleMap({ "grid-template-rows": ["auto", ...Array<string>(lanes).fill("auto"), "1fr"].join(" ") })}>
      ${days.map(
        (day, i) => html`<div class="column ${day === today ? "today" : ""}" style=${column(i, "1 / -1")}></div>
          <button class="head ${day === today ? "today" : ""}" style=${column(i, "1")}
            @click=${() => this.openDay(day)}>
            <span class="weekday">${dayStart(day).toLocaleDateString(undefined, { weekday: "short" })}</span>
            <span class="date">${dayStart(day).getDate()}</span>
          </button>`,
      )}
      ${bars.map(
        (b) => html`<div class="slot" style=${styleMap({
          "grid-column": `${b.first + 1} / ${b.last + 2}`,
          "grid-row": String(b.lane + 2),
        })}>${this.renderChip(b.occurrence, true)}</div>`,
      )}
      ${days.map(
        (day, i) => html`<div class="stack" style=${column(i, String(lanes + 2))}>
          ${within[i].map((o) => this.renderChip(o, true))}
          <button class="add" aria-label=${this.localize("calendar.add")}
            @click=${() => this.edit({ day })}>+</button>
        </div>`,
      )}
    </div>`;
  }

  private renderMonth() {
    const month = this.anchor.slice(0, 7);
    const gridStart = weekStart(`${month}-01`);
    const weeks = Array.from({ length: 6 }, (_, i) => addDays(gridStart, i * 7)).filter(
      (monday) => monday.slice(0, 7) <= month,
    );
    const all = this.occurrences(dayStart(gridStart), dayStart(addDays(gridStart, weeks.length * 7)));
    const today = localDay(new Date());
    const grid = html`<div class="month">
      <div class="weekdays">
        ${Array.from({ length: 7 }, (_, i) => addDays(gridStart, i)).map(
          (d) => html`<div class="weekday">${dayStart(d).toLocaleDateString(undefined, { weekday: "short" })}</div>`,
        )}
      </div>
      ${weeks.map((monday) => {
        const days = Array.from({ length: 7 }, (_, i) => addDays(monday, i));
        const other = (day: string) => day.slice(0, 7) !== month;
        const bars = weekBars(all, monday);
        const lanes = Math.max(0, ...bars.map((b) => b.lane + 1));
        // rows: the dates, one per lane, and the rest of the minimum height
        return html`<div class="month-week"
          style=${styleMap({ "grid-template-rows": `auto repeat(${lanes}, auto) 1fr` })}>
          ${days.map(
            (day, i) => html`<button class="cell ${other(day) ? "other" : ""} ${day === today ? "today" : ""}
              ${day === this.anchor ? "selected" : ""}" aria-pressed=${day === this.anchor}
              style=${styleMap({ "grid-column": String(i + 1) })} @click=${() => this.selectDay(day)}>
              <span class="date">${dayStart(day).getDate()}</span>
            </button>`,
          )}
          ${bars.map(
            (b) => html`<div class="slot ${days.slice(b.first, b.last + 1).every(other) ? "other" : ""}"
              style=${styleMap({
                "grid-column": `${b.first + 1} / ${b.last + 2}`,
                "grid-row": String(b.lane + 2),
              })}>${this.renderChip(b.occurrence, false)}</div>`,
          )}
        </div>`;
      })}
    </div>`;
    return html`<div class="month-layout">${this.renderDayList(this.anchor)}${grid}</div>`;
  }

  /** All events of the chosen day: above the month, next to it on a phone held sideways. */
  private renderDayList(day: string) {
    const t = this.localize;
    const whole = (o: Occurrence) => o.allDay || (o.startDay < day && day < lastDay(o));
    const items = this.occurrences(dayStart(day), dayStart(addDays(day, 1)));
    items.sort((a, b) => Number(whole(b)) - Number(whole(a)));
    const shortDay = (d: string) =>
      dayStart(d).toLocaleDateString(undefined, { day: "numeric", month: "short" });
    return html`<section class="day-list">
      <h3>${this.dayLabel(day)}</h3>
      ${items.length === 0 ? html`<p class="empty">${t("calendar.empty")}</p>` : nothing}
      ${items.map((o) => {
        const last = lastDay(o);
        let when: string;
        let then = "";
        if (whole(o)) when = t("calendar.all_day");
        else if (o.startDay === day) {
          when = this.time(o.start);
          if (last === day) then = this.time(o.end);
        } else when = `→ ${this.time(o.end)}`;
        if (last > day) then = `→ ${shortDay(last)}`;
        const names = o.members
          .map((id) => this.replica.get("members", id)?.name)
          .filter(Boolean)
          .join(", ");
        return html`<button class="sheet-event" @click=${() => this.open(o)}>
          <span class="sheet-when"><span>${when}</span><span class="then">${then}</span></span>
          <span class="block" style=${styleMap({ background: this.color(o) })}>
            <span class="title">${this.label(o)}</span>
            ${names || o.location
              ? html`<span class="sub">${[names, o.location].filter(Boolean).join(" · ")}</span>`
              : nothing}
          </span>
        </button>`;
      })}
    </section>`;
  }

  private renderChip(o: Occurrence, withTime: boolean) {
    const time = !o.allDay && withTime ? html`<span class="time">${this.time(o.start)}</span> ` : nothing;
    return html`<span class="event-chip ${o.allDay ? "all-day" : ""}"
      style=${styleMap({ "--event-color": this.color(o) })}
      @click=${(e: Event) => {
        e.stopPropagation();
        this.open(o);
      }}>${time}<span class="label">${this.label(o)}</span></span>`;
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
      o.calendar ? t("calendar.external", { name: o.calendar.name || o.calendar.entity_id || "" }) : null,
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

  // ------------------------------------------------------------ import

  private async pickFile(input: HTMLInputElement) {
    const file = input.files?.[0];
    input.value = ""; // the same file can be picked again
    if (!file || !this.readIcs) return;
    this.importNote = null;
    if (file.size > this.maxImportBytes) {
      const size = `${Math.round(this.maxImportBytes / 1000)} kB`;
      this.importNote = { text: this.localize("calendar.import_too_large", { size }), error: true };
      return;
    }
    try {
      this.importing = await this.readIcs(await file.text());
    } catch (err) {
      const code = err && typeof err === "object" && "message" in err ? String(err.message) : "";
      const key = IMPORT_ERRORS[code] ?? "calendar.import_failed";
      const size = `${Math.round(this.maxImportBytes / 1000)} kB`;
      this.importNote = { text: this.localize(key, { size }), error: true };
    }
  }

  private imported({ count, day }: { count: number; day?: string }) {
    this.importing = undefined;
    if (!count) return;
    if (day) this.anchor = day;
    this.importNote = { text: this.localize("calendar.imported", { n: String(count) }), error: false };
  }

  // ------------------------------------------------------------ layers

  /** Switch each external calendar on or off on this device. */
  private renderLayers() {
    const calendars = this.replica
      .list("external_calendars")
      .sort((a, b) => a.created_at.localeCompare(b.created_at));
    if (!calendars.length) return nothing;
    return html`<div class="chips layers" role="group" aria-label=${this.localize("calendar.layers")}>
      ${calendars.map((c) => {
        const shown = !this.hiddenLayers.has(c.id);
        return html`<button class="chip ${shown ? "active" : ""}" aria-pressed=${shown}
          @click=${() => (this.hiddenLayers = setCalendarHidden(c.id, shown))}>
          <span class="dot" style=${styleMap({ background: c.color ?? "var(--primary-color)" })}></span>
          ${c.name || c.entity_id || c.region}</button>`;
      })}
    </div>`;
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

  private swiped = (e: TouchEvent) => {
    const direction = this.swipe.end(e);
    if (direction) this.move(direction);
  };

  private openDay(day: string) {
    this.anchor = day;
    this.setMode("day");
  }

  /** A tap on a day of the month: its events are listed above; bring them in sight, from the first. */
  private selectDay(day: string) {
    this.anchor = day;
    void this.updateComplete.then(() => {
      const list = this.renderRoot.querySelector(".day-list");
      if (!list) return;
      list.scrollTop = 0;
      list.scrollIntoView({
        block: "nearest",
        behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      });
    });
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
      /* the days side by side: what takes whole days as bars across them, the rest below */
      .week {
        display: grid;
        grid-template-columns: repeat(7, minmax(0, 1fr));
        gap: 4px 6px;
        min-height: 220px;
        margin-bottom: 16px;
      }
      .column {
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
        padding: 8px 2px 2px;
        min-height: 0;
      }
      .head .weekday {
        font-size: 0.8em;
        color: var(--secondary-text-color, #727272);
      }
      .head .date {
        font-size: 1.2em;
      }
      .week .slot {
        padding: 0 6px;
      }
      .stack {
        display: flex;
        flex-direction: column;
        gap: 4px;
        min-width: 0;
        padding: 0 6px 6px;
      }
      /*
       * room for the whole title: next to the time if it fits there, else on
       * its own lines, a long word broken between syllables where the browser can
       */
      .stack .event-chip {
        white-space: normal;
      }
      .stack .label {
        display: inline-block;
        max-width: 100%;
        vertical-align: top;
        overflow-wrap: anywhere;
        hyphens: auto;
        hyphenate-limit-chars: 8 3 3;
      }
      .stack .add {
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
        margin-bottom: 16px;
      }
      .weekdays,
      .month-week {
        display: grid;
        grid-template-columns: repeat(7, minmax(0, 1fr));
      }
      .month .weekday {
        text-align: center;
        font-size: 0.8em;
        color: var(--secondary-text-color, #727272);
      }
      .month-week {
        min-height: 128px;
        row-gap: 2px;
      }
      .cell {
        grid-row: 1 / -1;
        display: flex;
        justify-content: center;
        align-items: flex-start;
        padding: 4px;
        border-radius: 0;
        background: var(--ha-card-background, var(--card-background-color, #fff));
        border: 1px solid var(--divider-color, #e0e0e0);
        margin: 0 -1px -1px 0;
      }
      .cell.today {
        border-color: var(--primary-color, #03a9f4);
        border-width: 2px;
        padding: 3px;
        z-index: 1;
      }
      .cell .date {
        line-height: 22px;
      }
      .cell.today .date {
        color: var(--primary-color, #03a9f4);
        font-weight: 700;
      }
      .cell.selected .date {
        min-width: 32px;
        border-radius: 11px;
        background: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #fff);
      }
      .cell.other .date,
      .slot.other {
        opacity: 0.45;
      }
      /* the first lane starts below the date */
      .month-week::before {
        content: "";
        grid-area: 1 / 1;
        height: 28px;
      }
      .slot {
        z-index: 2;
        min-width: 0;
        padding: 0 2px 0 3px;
      }
      /* swiping also works below a short day */
      .swipe {
        min-height: 50vh;
        touch-action: pan-y pinch-zoom;
      }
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
        max-height: 75vh;
        overflow-y: auto;
        padding: 0 16px calc(24px + env(safe-area-inset-bottom));
        border-radius: 20px 20px 0 0;
        background: var(--ha-card-background, var(--card-background-color, #fff));
      }
      .sheet .handle {
        display: block;
        width: 100%;
        min-height: 28px;
        background: none;
      }
      .sheet .handle::before {
        content: "";
        display: block;
        width: 44px;
        height: 5px;
        margin: 0 auto;
        border-radius: 3px;
        background: var(--divider-color, #e0e0e0);
      }
      .sheet h3,
      .day-list h3 {
        margin: 8px 0;
        font-size: 0.85em;
        font-weight: 500;
        color: var(--secondary-text-color, #727272);
        text-transform: uppercase;
        letter-spacing: 0.04em;
      }
      .sheet .chips {
        margin-bottom: 12px;
      }
      .day-list {
        display: flex;
        flex-direction: column;
        gap: 6px;
        margin-bottom: 16px;
        /* a tap on a day scrolls here: below what the app pins to the top */
        scroll-margin-top: calc(var(--hubbub-top-bar, 0px) + 8px);
      }
      .day-list h3 {
        margin: 0 0 2px;
        font-size: 1em;
        text-transform: none;
        letter-spacing: 0;
        color: inherit;
      }
      /* as high as one event, so the month stays put between a free day and one with an event */
      .day-list .empty {
        display: flex;
        align-items: center;
        min-height: 3.5em;
        margin: 0;
        padding: 0;
      }
      /* a wide screen: the day's events next to each other, so the month rarely moves */
      :host(:not([compact])) .day-list {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
        gap: 6px 16px;
      }
      :host(:not([compact])) .day-list h3,
      :host(:not([compact])) .day-list .empty {
        grid-column: 1 / -1;
      }
      /* a phone: the month (week, day) as the heading, below it the views and Today */
      .topbar {
        position: relative;
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        margin: -4px -8px 12px 0;
      }
      .topbar .period {
        flex: 1 1 0;
        min-width: 0;
        margin: 0;
        font-size: 1.45rem;
        font-weight: 600;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .topbar .period .short {
        display: none;
      }
      .topbar .icon {
        position: relative;
        flex: none;
        width: 44px;
        min-height: 44px;
        padding: 0;
      }
      .topbar .break {
        flex-basis: 100%;
        height: 8px;
      }
      .topbar .modes {
        flex: none;
        gap: 0;
        padding: 3px;
        border-radius: 12px;
        background: var(--ha-card-background, var(--card-background-color, #fff));
      }
      .topbar .modes .chip {
        border: none;
        border-radius: 9px;
        min-height: 32px;
        padding: 0 9px;
      }
      .topbar .modes .chip:not(.active) {
        background: none;
        color: var(--secondary-text-color, #727272);
      }
      .topbar .to-today {
        flex: none;
        margin-right: 8px;
        border: 1px solid var(--divider-color, #e0e0e0);
        border-radius: 18px;
      }
      .tool svg {
        display: block;
        width: 24px;
        height: 24px;
        margin: 0 auto;
        fill: none;
        stroke: currentColor;
        stroke-width: 1.8;
        stroke-linecap: round;
      }
      .badge {
        position: absolute;
        top: 4px;
        right: 2px;
        min-width: 16px;
        line-height: 16px;
        border-radius: 8px;
        font-size: 11px;
        font-weight: 700;
        background: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #fff);
      }
      .menu-backdrop {
        position: fixed;
        inset: 0;
        z-index: 19;
      }
      .menu {
        position: absolute;
        top: 44px;
        right: 4px;
        z-index: 20;
        min-width: 180px;
        padding: 6px 0;
        border-radius: 12px;
        background: var(--ha-card-background, var(--card-background-color, #fff));
        border: 1px solid var(--divider-color, #e0e0e0);
        box-shadow: 0 6px 20px rgb(0 0 0 / 40%);
      }
      .menu button {
        display: block;
        width: 100%;
        min-height: 44px;
        text-align: left;
        color: inherit;
        border-radius: 0;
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
      .sheet-event {
        display: flex;
        align-items: stretch;
        gap: 10px;
        padding: 0;
        background: none;
        text-align: left;
        font: inherit;
        color: inherit;
      }
      .sheet-when {
        flex: none;
        width: 5.5em;
        display: flex;
        flex-direction: column;
        justify-content: center;
        font-weight: 600;
        font-variant-numeric: tabular-nums;
      }
      .sheet-when .then {
        font-weight: 400;
        font-size: 0.85em;
        color: var(--secondary-text-color, #727272);
      }
      /* every event as high as one with a second line: a list of one does not change its height */
      .block {
        flex: 1;
        min-width: 0;
        min-height: 3.5em;
        box-sizing: border-box;
        display: flex;
        flex-direction: column;
        justify-content: center;
        padding: 8px 12px;
        border-radius: 6px;
        color: #fff;
      }
      .block .title {
        font-weight: 600;
        line-height: 1.3;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .block .sub {
        font-size: 0.85em;
        line-height: 1.3;
        opacity: 0.9;
      }
      .editor {
        display: flex;
        flex-direction: column;
        gap: 12px;
        /* scrolled to when it opens: clear of what the app pins to the top and the bottom */
        scroll-margin: calc(var(--hubbub-top-bar, 0px) + 8px) 0 calc(var(--hubbub-bottom-bar, 0px) + 8px);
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
      .toolbar .add {
        display: flex;
        gap: 8px;
        align-items: center;
      }
      .import-note {
        margin: 0 0 12px;
        padding: 8px 12px;
        border-radius: 8px;
        background: var(--secondary-background-color, #f2f2f2);
      }
      .import-note.error {
        color: var(--error-color, #db4437);
      }
      .layers .dot {
        display: inline-block;
        width: 10px;
        height: 10px;
        border-radius: 50%;
        margin-right: 4px;
      }
      .layers .chip:not(.active) .dot {
        opacity: 0.35;
      }
      /* ---- a phone, upright or held sideways ---- */
      /* the whole width of the phone, and no letters lost to an ellipsis */
      :host([compact]) .month,
      :host([compact]) .week {
        margin: 0 -14px 8px;
      }
      /* rows of days with a line between them; a tap on a day lists it above */
      :host([compact]) .month-week {
        min-height: 50px;
      }
      :host([compact]) .cell,
      :host([compact]) .cell.today {
        border-width: 1px 0 0;
        border-color: var(--divider-color, #e0e0e0);
        padding: 4px;
        background: none;
      }
      :host([compact]) .cell .date {
        min-width: 28px;
        line-height: 28px;
        border-radius: 14px;
      }
      :host([compact]) .month-week::before {
        height: 34px;
      }
      :host([compact]) .month .slot {
        pointer-events: none;
      }
      :host([compact]) .slot {
        padding: 0 1px 0 2px;
      }
      :host([compact]) .slot .event-chip {
        font-size: 0.75em;
        line-height: 1.4;
        padding: 1px 2px;
        border-left-width: 2px;
        border-radius: 3px;
        text-overflow: clip;
      }
      /* the week like a row of the month: no boxes, today by its date and a tint */
      :host([compact]) .week {
        gap: 2px 0;
        min-height: 45vh;
      }
      :host([compact]) .column {
        border: none;
        border-radius: 0;
        background: none;
      }
      :host([compact]) .column.today {
        background: color-mix(in srgb, var(--primary-color, #03a9f4) 9%, transparent);
      }
      :host([compact]) .head {
        padding: 0 0 4px;
        margin-bottom: 2px;
        border-radius: 0;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }
      :host([compact]) .head .date {
        min-width: 28px;
        line-height: 28px;
        border-radius: 14px;
        font-size: 1em;
        text-align: center;
      }
      :host([compact]) .head.today .date {
        background: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #fff);
        font-weight: 700;
      }
      :host([compact]) .stack {
        gap: 3px;
        padding: 2px 1px 8px 2px;
      }
      :host([compact]) .stack .event-chip {
        font-size: 0.75em;
        line-height: 1.35;
        padding: 2px 2px 2px 3px;
        border-left-width: 2px;
        border-radius: 4px;
      }
      /* a new event starts from the "+" above the tabs */
      :host([compact]) .stack .add {
        display: none;
      }
      @media (max-width: 600px) {
        /* a day is narrow: the time on a line of its own, the title on up to four */
        .stack .time {
          display: block;
          opacity: 0.8;
          font-variant-numeric: tabular-nums;
        }
        .stack .label {
          display: -webkit-box;
          -webkit-box-orient: vertical;
          -webkit-line-clamp: 4;
          line-clamp: 4;
          overflow: hidden;
        }
        .when {
          width: 5.5em;
        }
      }
      /* ---- a phone held sideways: wide, but not high ---- */
      @media (min-width: 601px) {
        /* one row at the top, and the "+" in it instead of floating over the days */
        :host([compact]) .topbar {
          flex-wrap: nowrap;
          margin-bottom: 8px;
        }
        :host([compact]) .topbar .break,
        :host([compact]) .topbar .spacer {
          display: none;
        }
        :host([compact]) .topbar .period {
          font-size: 1.25rem;
        }
        /* a day with its weekday and year is too long for the row */
        :host([compact]) .topbar .period.in-day .long {
          display: none;
        }
        :host([compact]) .topbar .period.in-day .short {
          display: inline;
        }
        :host([compact]) .topbar .modes {
          order: 1;
          margin: 0 8px;
        }
        :host([compact]) .topbar .to-today {
          order: 2;
          margin-right: 4px;
        }
        :host([compact]) .topbar .tool {
          order: 3;
        }
        :host([compact]) .fab {
          position: static;
          order: 4;
          flex: none;
          width: 40px;
          height: 40px;
          min-height: 40px;
          margin: 0 8px 0 4px;
          border-radius: 12px;
          font-size: 1.6rem;
          box-shadow: none;
        }
        /* below its button, which the "+" has moved to the left */
        :host([compact]) .menu {
          right: 56px;
        }
        /* the chosen day next to the month, and in sight while the month scrolls */
        :host([compact]) .month-layout {
          display: grid;
          grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
          column-gap: 16px;
          align-items: start;
        }
        :host([compact]) .month {
          grid-area: 1 / 1;
          margin-right: 0;
        }
        :host([compact]) .day-list {
          grid-area: 1 / 2;
          position: sticky;
          top: calc(var(--hubbub-top-bar, 0px) + 8px);
          max-height: calc(100dvh - var(--hubbub-top-bar, 0px) - var(--hubbub-bottom-bar, 0px) - 16px);
          overflow-y: auto;
          margin-bottom: 0;
        }
        /* scroll, rather than squeeze the events */
        :host([compact]) .day-list > * {
          flex: none;
        }
      }
      /* a small phone held sideways: short headings, and everything in the row closer together */
      @media (min-width: 601px) and (max-width: 759px) {
        :host([compact]) .topbar .period .long {
          display: none;
        }
        :host([compact]) .topbar .period .short {
          display: inline;
        }
        :host([compact]) .topbar .period {
          font-size: 1.1rem;
        }
        :host([compact]) .topbar .icon {
          width: 36px;
        }
        :host([compact]) .topbar .modes {
          margin: 0 4px;
        }
        :host([compact]) .topbar .modes .chip {
          padding: 0 7px;
        }
        :host([compact]) .topbar .to-today {
          padding: 0 10px;
        }
        :host([compact]) .menu {
          right: 48px;
        }
      }
    `,
  ];
}

define("hubbub-calendar-view", HubbubCalendarView);
