import { css, html, LitElement, nothing } from "lit";

import { define } from "../components/define";
import { sharedStyles } from "../components/styles";
import type { HaAdmin, HolidayRegion } from "../data/ha-transport";
import type { Replica } from "../data/replica";
import type { CalendarSource, ExternalCalendar, Member } from "../data/types";
import type { Key, Localize } from "../localize";

/** A calendar entity offered to admins for mirroring. */
export interface HaCalendar {
  entity_id: string;
  name: string;
}

type HolidayKind = "school_holidays" | "public_holidays";

const PALETTE = ["#3f88c5", "#e94f37", "#44af69", "#f6ae2d", "#8e5ea2", "#2ec4b6", "#ff6f91"];
const ERRORS = [
  "unreachable",
  "not_found",
  "too_large",
  "not_a_calendar",
  "invalid_url",
  "https_required",
  "redirect_refused",
  "no_url",
];

export const sourceOf = (c: ExternalCalendar): CalendarSource => c.source ?? "entity";

/**
 * The calendars shown next to the household's own (HA panel, admins only):
 * calendars from Home Assistant, school and public holidays, subscribed .ics
 * addresses. Everyone can hide each of them on their own device.
 */
export class HubbubCalendarSources extends LitElement {
  static override properties = {
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    haCalendars: { attribute: false },
    admin: { attribute: false },
    countries: { state: true },
    regions: { state: true },
    kind: { state: true },
    country: { state: true },
    region: { state: true },
    regionsError: { state: true },
    replacing: { state: true },
    subscribing: { state: true },
    subscribeError: { state: true },
  };

  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  declare haCalendars: HaCalendar[];
  declare admin: HaAdmin | undefined;
  declare countries: HolidayRegion[];
  declare regions: HolidayRegion[];
  declare kind: HolidayKind;
  declare country: string;
  declare region: string;
  declare regionsError: boolean;
  /** the subscription whose address is being replaced */
  declare replacing: string | null;
  declare subscribing: boolean;
  declare subscribeError: string | null;

  constructor() {
    super();
    this.haCalendars = [];
    this.countries = [];
    this.regions = [];
    this.kind = "school_holidays";
    this.country = "";
    this.region = "";
    this.regionsError = false;
    this.replacing = null;
    this.subscribing = false;
    this.subscribeError = null;
  }

  private calendars(): ExternalCalendar[] {
    return this.replica
      .list("external_calendars")
      .sort((a, b) => a.created_at.localeCompare(b.created_at));
  }

  private members(): Member[] {
    return this.replica.list("members").sort((a, b) => a.created_at.localeCompare(b.created_at));
  }

  private nextColor(): string {
    return PALETTE[this.calendars().length % PALETTE.length];
  }

  // ------------------------------------------------------------ regions

  /** Countries once the section is opened, then the regions of the chosen country. */
  private async loadCountries() {
    if (!this.admin || this.countries.length) return;
    try {
      const result = await this.admin.holidayRegions();
      this.countries = result.regions;
      await this.chooseCountry(result.country ?? this.countries[0]?.code ?? "");
    } catch {
      this.regionsError = true;
    }
  }

  private async chooseCountry(country: string) {
    this.country = country;
    this.regions = [];
    this.region = "";
    if (!this.admin || !country) return;
    try {
      this.regions = (await this.admin.holidayRegions(country)).regions;
      this.region = this.regions[0]?.code ?? "";
      this.regionsError = false;
    } catch {
      this.regionsError = true;
    }
  }

  /** School holidays differ by region; a whole country only where it has none. */
  private regionChoices(): HolidayRegion[] {
    const name = this.countries.find((c) => c.code === this.country)?.name ?? this.country;
    const whole = { code: this.country, name: `${name} (${this.localize("calendar.whole_country")})` };
    if (this.kind === "school_holidays" && this.regions.length) return this.regions;
    return [whole, ...this.regions];
  }

  /** The same holidays twice would show every day twice. */
  private exists(kind: HolidayKind, region: string): boolean {
    return this.calendars().some((c) => c.source === kind && c.region === region);
  }

  private addHolidays() {
    const region = this.region || this.country;
    if (!region || this.exists(this.kind, region)) return;
    const place = this.regionChoices().find((r) => r.code === region)?.name ?? region;
    this.replica.create("external_calendars", {
      source: this.kind,
      region,
      name: `${this.localize(`calendar.${this.kind}`)} ${place.replace(/ \(.*\)$/, "")}`.slice(0, 60),
      color: this.nextColor(),
    });
  }

  // ------------------------------------------------------- subscriptions

  private async subscribe(form: HTMLFormElement) {
    if (!this.admin || this.subscribing) return;
    const data = new FormData(form);
    const url = String(data.get("url") ?? "").trim();
    const name = String(data.get("name") ?? "").trim();
    if (!url) return;
    this.subscribing = true;
    this.subscribeError = null;
    try {
      await this.admin.subscribeCalendar(
        this.replacing
          ? { url, calendar_id: this.replacing }
          : { url, color: this.nextColor(), ...(name ? { name } : {}) },
      );
      form.reset();
      this.replacing = null;
    } catch (err) {
      const code = err && typeof err === "object" && "message" in err ? String(err.message) : "";
      this.subscribeError = ERRORS.includes(code) ? code : "invalid";
    } finally {
      this.subscribing = false;
    }
  }

  // ------------------------------------------------------------ render

  override render() {
    const t = this.localize;
    return html`<details class="card calendars" @toggle=${(e: Event) => {
      if ((e.target as HTMLDetailsElement).open) void this.loadCountries();
    }}>
      <summary><h2>${t("calendar.sources")}</h2></summary>
      <p class="empty">${t("calendar.sources_hint")}</p>
      <h3>${t("calendar.calendars")}</h3>
      ${this.renderHaCalendars()}
      <h3>${t("calendar.subscriptions")}</h3>
      ${this.renderRows(["ics"])} ${this.renderSubscribe()}
      <h3>${t("calendar.holidays")}</h3>
      ${this.renderRows(["school_holidays", "public_holidays"])} ${this.renderAddHolidays()}
    </details>`;
  }

  private renderHaCalendars() {
    const t = this.localize;
    const selected = new Map(
      this.calendars()
        .filter((c) => sourceOf(c) === "entity")
        .map((c) => [c.entity_id, c]),
    );
    if (this.haCalendars.length === 0) return html`<p class="empty">${t("calendar.no_calendars")}</p>`;
    return html`<ul>
      ${this.haCalendars.map((cal) => {
        const record = selected.get(cal.entity_id);
        return html`<li class="calendar-row">
          <label>
            <input type="checkbox" .checked=${!!record} @change=${(e: Event) =>
              (e.target as HTMLInputElement).checked
                ? this.replica.create("external_calendars", {
                    entity_id: cal.entity_id,
                    name: cal.name,
                    color: this.nextColor(),
                  })
                : record && this.replica.delete("external_calendars", record.id)} />
            ${cal.name}
          </label>
          ${record ? this.renderSettings(record) : nothing}
        </li>`;
      })}
    </ul>`;
  }

  private renderRows(sources: CalendarSource[]) {
    const rows = this.calendars().filter((c) => sources.includes(sourceOf(c)));
    if (!rows.length) return nothing;
    const t = this.localize;
    return html`<ul>
      ${rows.map(
        (c) => html`<li class="calendar-row">
          <span class="name">${c.name || c.region || "–"}
            ${c.error
              ? html`<small class="error">${t(
                  (ERRORS.includes(c.error) ? `calendar.error.${c.error}` : "calendar.error.invalid") as Key,
                )}</small>`
              : nothing}
          </span>
          ${this.renderSettings(c)}
          ${sourceOf(c) === "ics" && this.admin
            ? html`<button @click=${() => {
                this.replacing = c.id;
                this.subscribeError = null;
                void this.updateComplete.then(() =>
                  this.renderRoot.querySelector<HTMLInputElement>("form.subscribe input")?.focus(),
                );
              }}>${t("calendar.new_address")}</button>`
            : nothing}
          <button class="danger" @click=${() => this.replica.delete("external_calendars", c.id)}>
            ${t("calendar.remove_calendar")}</button>
        </li>`,
      )}
    </ul>`;
  }

  /** Color and owner of a selected calendar. */
  private renderSettings(record: ExternalCalendar) {
    const t = this.localize;
    return html`<input type="color" aria-label=${t("calendar.color")} .value=${record.color ?? "#3f88c5"}
        @change=${(e: Event) =>
          this.replica.put("external_calendars", record.id, {
            color: (e.target as HTMLInputElement).value,
          })} />
      <select aria-label=${t("calendar.belongs_to")} @change=${(e: Event) =>
        this.replica.put("external_calendars", record.id, {
          member_id: (e.target as HTMLSelectElement).value || null,
        })}>
        <option value="">${t("calendar.belongs_to")}: ${t("calendar.nobody")}</option>
        ${this.members().map(
          (m) => html`<option value=${m.id} ?selected=${record.member_id === m.id}>
            ${t("calendar.belongs_to")}: ${m.name}</option>`,
        )}
      </select>`;
  }

  private renderSubscribe() {
    const t = this.localize;
    if (!this.admin) return nothing;
    const replacing = this.replacing ? this.replica.get("external_calendars", this.replacing) : null;
    return html`<form class="add subscribe" @submit=${(e: Event) => {
        e.preventDefault();
        void this.subscribe(e.target as HTMLFormElement);
      }}>
        <input name="url" type="url" required autocomplete="off" spellcheck="false"
          placeholder="https://… .ics" aria-label=${t("calendar.address")} />
        ${replacing
          ? html`<button class="primary" ?disabled=${this.subscribing}>
                ${t("calendar.replace_address", { name: replacing.name ?? "" })}</button>
              <button type="button" @click=${() => (this.replacing = null)}>${t("common.cancel")}</button>`
          : html`<input name="name" maxlength="60" autocomplete="off"
                placeholder=${t("calendar.subscription_name")} aria-label=${t("calendar.subscription_name")} />
              <button class="primary" ?disabled=${this.subscribing}>${t("calendar.add_calendar")}</button>`}
      </form>
      ${this.subscribeError
        ? html`<p class="error" role="alert">${t(`calendar.error.${this.subscribeError}` as Key)}</p>`
        : nothing}
      <p class="empty small">${t("calendar.subscriptions_hint")}</p>`;
  }

  private renderAddHolidays() {
    const t = this.localize;
    if (!this.admin) return nothing;
    if (this.regionsError && !this.countries.length) {
      return html`<p class="empty">${t("calendar.regions_unavailable")}</p>`;
    }
    return html`<form class="add" @submit=${(e: Event) => {
        e.preventDefault();
        this.addHolidays();
      }}>
        <select aria-label=${t("calendar.holidays")} @change=${(e: Event) =>
          (this.kind = (e.target as HTMLSelectElement).value as HolidayKind)}>
          ${(["school_holidays", "public_holidays"] as HolidayKind[]).map(
            (k) => html`<option value=${k} ?selected=${this.kind === k}>${t(`calendar.${k}`)}</option>`,
          )}
        </select>
        <select aria-label=${t("calendar.country")} @change=${(e: Event) =>
          void this.chooseCountry((e.target as HTMLSelectElement).value)}>
          ${this.countries.map(
            (c) => html`<option value=${c.code} ?selected=${this.country === c.code}>${c.name}</option>`,
          )}
        </select>
        <select aria-label=${t("calendar.region")} @change=${(e: Event) =>
          (this.region = (e.target as HTMLSelectElement).value)}>
          ${this.regionChoices().map(
            (r) => html`<option value=${r.code} ?selected=${(this.region || this.country) === r.code}>
              ${r.name}</option>`,
          )}
        </select>
        <button class="primary" ?disabled=${!this.country ||
          this.exists(this.kind, this.region || this.country)}>${t("calendar.add_calendar")}</button>
      </form>
      <p class="empty small">${t("calendar.holidays_source")}
        <a href="https://www.openholidaysapi.org" target="_blank" rel="noreferrer">openholidaysapi.org</a></p>`;
  }

  static override styles = [
    sharedStyles,
    css`
      .calendars summary {
        cursor: pointer;
        list-style: none;
      }
      .calendars summary h2 {
        display: inline;
      }
      h3 {
        margin: 16px 0 4px;
        font-size: 1em;
      }
      ul {
        list-style: none;
        margin: 0;
        padding: 0;
      }
      .calendar-row {
        display: flex;
        align-items: center;
        gap: 12px;
        flex-wrap: wrap;
        padding: 6px 0;
      }
      .calendar-row label,
      .calendar-row .name {
        flex: 1;
        display: flex;
        align-items: center;
        gap: 8px;
        flex-wrap: wrap;
      }
      .error {
        color: var(--error-color, #db4437);
      }
      .subscribe input[name="url"] {
        flex: 2 1 280px;
      }
      .subscribe input[name="name"] {
        flex: 1 1 140px;
      }
      .add {
        display: flex;
        gap: 8px;
        flex-wrap: wrap;
        margin-top: 8px;
      }
      .small {
        font-size: 0.85em;
      }
      input[type="color"] {
        width: 40px;
        padding: 2px;
      }
    `,
  ];
}

define("hubbub-calendar-sources", HubbubCalendarSources);
