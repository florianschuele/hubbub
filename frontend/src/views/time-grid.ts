import { css, html, LitElement, nothing } from "lit";
import { styleMap } from "lit/directives/style-map.js";

import { avatar } from "../components/avatar";
import { define } from "../components/define";
import { Hold } from "../components/hold";
import { avatarStyles, sharedStyles } from "../components/styles";
import { addDays, dayStart, localDay, type Occurrence } from "../data/agenda";
import {
  allDayOn,
  dayColumns,
  DAY_MINUTES,
  firstMinute,
  MIN_MINUTES,
  type Placed,
  weekColumns,
} from "../data/time-grid";
import { slotOf } from "../data/meals";
import type { Meal, Member } from "../data/types";
import type { Localize } from "../localize";

/** Pixels per hour. */
const HOUR = 52;
const WEEK_DAYS = 7;
const ALL_DAY_PER_DAY = 2;

const px = (minutes: number) => (minutes * HOUR) / 60;

/**
 * The calendar on a time grid, in everyone's color. Day: a column per member,
 * each event a block in that member's color from its start to its end. Week: a
 * column per day, each event in the first participant's color with a thin bar
 * for each other one. The day's meals show above the hours in Day. Fires
 * `open-day` (a day's name or an event in the week tapped), `hold` (an event
 * held, to change it) and `hold-meal` (a meal held).
 */
export class HubbubTimeGrid extends LitElement {
  static override properties = {
    mode: { type: String },
    day: { type: String },
    occurrences: { attribute: false },
    meals: { attribute: false },
    members: { attribute: false },
    colorOf: { attribute: false },
    localize: { attribute: false },
    now: { attribute: false },
  };

  declare mode: "day" | "week";
  /** the day shown, or the first day of the week */
  declare day: string;
  declare occurrences: Occurrence[];
  /** the day's meals, for Day */
  declare meals: Meal[];
  declare members: Member[];
  declare colorOf: (o: Occurrence) => string;
  declare localize: Localize;
  declare now: Date;

  private hold = new Hold();
  private scrolledFor = "";

  constructor() {
    super();
    this.mode = "day";
    this.day = localDay(new Date());
    this.occurrences = [];
    this.meals = [];
    this.members = [];
    this.colorOf = () => "var(--primary-color, #03a9f4)";
    this.now = new Date();
  }

  private get days(): string[] {
    return this.mode === "day" ? [this.day] : Array.from({ length: WEEK_DAYS }, (_, i) => addDays(this.day, i));
  }

  /** Minutes after midnight now, if today is shown. */
  private nowOn(day: string): number | null {
    if (day !== localDay(this.now)) return null;
    return Math.round((this.now.getTime() - dayStart(day).getTime()) / 60_000);
  }

  override render() {
    return this.mode === "day" ? this.renderDay() : this.renderWeek();
  }

  private renderDay() {
    const t = this.localize;
    const columns = dayColumns(this.occurrences, this.members, this.day);
    const above = allDayOn(this.occurrences, this.day);
    const now = this.nowOn(this.day);
    const template = `56px repeat(${columns.length}, minmax(0, 1fr))`;
    return html`
      <div class="head" style=${styleMap({ "grid-template-columns": template })}>
        <span></span>
        ${columns.map(
          (c) => html`<div class="who" style=${styleMap({ "--member": c.member?.color ?? "#9e9e9e" })}>
            ${c.member ? avatar(c.member) : nothing}
            <span>${c.member?.name ?? t("wall.for_everyone")}</span>
          </div>`,
        )}
      </div>
      ${above.length || this.meals.length
        ? html`<div class="above day">
            ${above.map((o) => this.renderChip(o))}
            ${this.meals.map((meal) => this.renderMeal(meal))}
          </div>`
        : nothing}
      <div class="scroller">
        <div class="body" style=${styleMap({ "grid-template-columns": template, height: `${px(DAY_MINUTES)}px` })}>
          ${this.renderHours()}
          ${columns.map(
            (c) => html`<div class="column">
              ${c.blocks.map((b) => this.renderBlock(b, c.member?.color ?? this.colorOf(b.item), []))}
            </div>`,
          )}
          ${now !== null ? html`<div class="now" style=${styleMap({ top: `${px(now)}px` })}></div>` : nothing}
        </div>
      </div>
    `;
  }

  private renderWeek() {
    const days = this.days;
    const columns = weekColumns(this.occurrences, days);
    const today = localDay(this.now);
    const template = `56px repeat(${days.length}, minmax(0, 1fr))`;
    const above = days.map((day) => allDayOn(this.occurrences, day));
    return html`
      <div class="head" style=${styleMap({ "grid-template-columns": template })}>
        <span></span>
        ${days.map(
          (day) => html`<button class="day-name ${day === today ? "today" : ""}"
            @click=${() => this.fire("open-day", day)}>${this.dayName(day)}</button>`,
        )}
      </div>
      ${above.some((items) => items.length)
        ? html`<div class="above week" style=${styleMap({ "grid-template-columns": template })}>
            <span></span>
            ${above.map(
              (items, i) => html`<div class="cell">
                ${items.slice(0, ALL_DAY_PER_DAY).map((o) => this.renderChip(o, days[i]))}
                ${items.length > ALL_DAY_PER_DAY
                  ? html`<button class="more" @click=${() => this.fire("open-day", days[i])}>
                      +${items.length - ALL_DAY_PER_DAY}</button>`
                  : nothing}
              </div>`,
            )}
          </div>`
        : nothing}
      <div class="scroller">
        <div class="body" style=${styleMap({ "grid-template-columns": template, height: `${px(DAY_MINUTES)}px` })}>
          ${this.renderHours()}
          ${columns.map((blocks, i) => {
            const now = this.nowOn(days[i]);
            return html`<div class="column ${days[i] === today ? "today" : ""}">
              ${blocks.map((b) => this.renderBlock(b, this.colorOf(b.item), this.othersOf(b.item), days[i]))}
              ${now !== null ? html`<div class="now" style=${styleMap({ top: `${px(now)}px`, left: "0" })}></div>` : nothing}
            </div>`;
          })}
        </div>
      </div>
    `;
  }

  private renderHours() {
    return html`<div class="hours">
      ${Array.from({ length: 24 }, (_, h) =>
        h === 0
          ? nothing
          : html`<span style=${styleMap({ top: `${px(h * 60)}px` })}>
              ${new Date(2000, 0, 1, h).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}</span>`,
      )}
    </div>`;
  }

  private renderBlock(b: Placed<Occurrence>, color: string, bars: string[], day?: string) {
    const o = b.item;
    const height = px(Math.max(b.to - b.from, MIN_MINUTES)) - 2;
    const style: Record<string, string> = {
      top: `${px(b.from)}px`,
      height: `${height}px`,
      left: `calc(${(b.lane / b.lanes) * 100}% + 2px)`,
      width: `calc(${100 / b.lanes}% - 4px)`,
      background: color,
    };
    const startsHere = o.start.getTime() >= dayStart(day ?? this.day).getTime();
    // room on the right for the bars of the others taking part
    if (bars.length) style.paddingRight = `${bars.length * 8 + 6}px`;
    return html`<button class="block ${height < 34 ? "short" : ""}" style=${styleMap(style)}
      title=${o.title}
      @pointerdown=${(e: PointerEvent) => this.hold.down(e, () => this.fire("hold", o))}
      @pointermove=${this.hold.move} @pointerup=${this.hold.cancel} @pointercancel=${this.hold.cancel}
      @pointerleave=${this.hold.cancel} @contextmenu=${this.hold.noMenu}
      @click=${() => this.hold.consumed() || (day && this.fire("open-day", day))}>
      ${this.mode === "day" && startsHere ? html`<span class="time">${this.time(o.start)}</span>` : nothing}
      <span class="title">${o.title}</span>
      ${bars.length
        ? html`<span class="bars">${bars.map((c) => html`<i style=${styleMap({ background: c })}></i>`)}</span>`
        : nothing}
    </button>`;
  }

  private renderChip(o: Occurrence, day?: string) {
    const color = this.colorOf(o);
    const birthday = o.kind === "birthday";
    return html`<button class="chip-event ${birthday ? "birthday" : ""}"
      style=${styleMap(birthday ? { "border-color": color } : { background: color })}
      @pointerdown=${(e: PointerEvent) => this.hold.down(e, () => this.fire("hold", o))}
      @pointermove=${this.hold.move} @pointerup=${this.hold.cancel} @pointercancel=${this.hold.cancel}
      @pointerleave=${this.hold.cancel} @contextmenu=${this.hold.noMenu}
      @click=${() => this.hold.consumed() || (day && this.fire("open-day", day))}>
      ${birthday ? "🎂 " : ""}${o.title}</button>`;
  }

  /** A meal above the hours: which meal, what, and who cooks. Hold it to change it. */
  private renderMeal(meal: Meal) {
    const t = this.localize;
    const cook = meal.cook ? this.members.find((m) => m.id === meal.cook) : undefined;
    return html`<button class="chip-meal" style=${styleMap({ "border-color": cook?.color ?? "var(--divider-color, #9e9e9e)" })}
      title=${cook ? t("meals.cook_is", { name: cook.name }) : meal.title}
      @pointerdown=${(e: PointerEvent) => this.hold.down(e, () => this.fire("hold-meal", meal))}
      @pointermove=${this.hold.move} @pointerup=${this.hold.cancel} @pointercancel=${this.hold.cancel}
      @pointerleave=${this.hold.cancel} @contextmenu=${this.hold.noMenu} @click=${() => this.hold.consumed()}>
      <span aria-hidden="true">🍽</span>
      <span class="slot">${t(`meals.slot.${slotOf(meal)}`)}</span>
      <span class="title">${meal.title}</span>
      ${cook ? avatar(cook) : nothing}
    </button>`;
  }

  /** The colors of the other people taking part, for thin bars (up to three). */
  private othersOf(o: Occurrence): string[] {
    return o.members
      .slice(1, 4)
      .map((id) => this.members.find((m) => m.id === id)?.color ?? "#9e9e9e");
  }

  private dayName(day: string): string {
    const t = this.localize;
    const today = localDay(this.now);
    if (day === today) return t("tasks.today");
    if (day === addDays(today, 1)) return t("today.tomorrow");
    return dayStart(day).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "numeric" });
  }

  private time(date: Date): string {
    return date.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  }

  private fire(name: "open-day" | "hold" | "hold-meal", detail: string | Occurrence | Meal) {
    this.dispatchEvent(new CustomEvent(name, { detail }));
  }

  override updated() {
    // scroll to where the day starts when the day or the view changes, not on every update
    const key = `${this.mode}|${this.day}`;
    if (key === this.scrolledFor) return;
    this.scrolledFor = key;
    const scroller = this.renderRoot.querySelector<HTMLElement>(".scroller");
    if (!scroller) return;
    const blocks =
      this.mode === "day"
        ? dayColumns(this.occurrences, this.members, this.day).flatMap((c) => c.blocks)
        : weekColumns(this.occurrences, this.days).flat();
    const today = this.days.includes(localDay(this.now)) ? this.nowOn(localDay(this.now)) : null;
    scroller.scrollTop = Math.max(0, px(firstMinute(blocks, today)) - 12); // the hour label shows whole
  }

  static override styles = [
    sharedStyles,
    avatarStyles,
    css`
      :host {
        display: flex;
        flex-direction: column;
        min-height: 0;
      }
      .head {
        display: grid;
        gap: 4px;
        padding-bottom: 6px;
      }
      .who {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 8px;
        padding: 6px;
        border-radius: 22px;
        background: var(--member);
        color: #fff;
        font-weight: 500;
        min-width: 0;
      }
      .who span:last-child {
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .who .avatar {
        border: 2px solid rgba(255, 255, 255, 0.7);
      }
      .day-name {
        font-weight: 500;
        min-height: 44px;
        color: var(--primary-text-color, #212121);
      }
      .day-name.today {
        color: var(--primary-color, #03a9f4);
      }
      .above {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        padding: 0 0 6px 60px;
      }
      .above.week {
        display: grid;
        gap: 4px;
        padding-left: 0;
      }
      .above .cell {
        display: flex;
        flex-direction: column;
        gap: 4px;
        min-width: 0;
      }
      .chip-event {
        min-height: 34px;
        padding: 0 12px;
        border-radius: 17px;
        color: #fff;
        font-weight: 500;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        text-align: left;
        border: 2px solid transparent;
      }
      .chip-meal {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        min-height: 34px;
        max-width: 100%;
        padding: 0 4px 0 12px;
        border-radius: 17px;
        border: 2px solid;
        font-weight: 500;
        white-space: nowrap;
        user-select: none;
        -webkit-user-select: none;
      }
      .chip-meal .slot {
        color: var(--secondary-text-color, #727272);
        font-weight: 400;
      }
      .chip-meal .title {
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .chip-meal .avatar {
        width: 26px;
        height: 26px;
        font-size: 13px;
      }
      .chip-event.birthday {
        background: transparent;
        color: var(--primary-text-color, #212121);
      }
      .more {
        min-height: 28px;
        color: var(--secondary-text-color, #727272);
      }
      .scroller {
        flex: 1;
        min-height: 0;
        overflow-y: auto;
        overscroll-behavior: contain;
        border-top: 1px solid var(--divider-color, #e0e0e0);
      }
      .body {
        display: grid;
        gap: 4px;
        position: relative;
      }
      .hours {
        position: relative;
      }
      .hours span {
        position: absolute;
        right: 6px;
        transform: translateY(-50%);
        font-size: 13px;
        color: var(--secondary-text-color, #727272);
        font-variant-numeric: tabular-nums;
        white-space: nowrap;
      }
      .column {
        position: relative;
        background-image: linear-gradient(to bottom, var(--divider-color, #e0e0e0) 1px, transparent 1px);
        background-size: 100% ${HOUR}px;
        border-radius: 4px;
      }
      .column.today {
        background-color: rgba(3, 169, 244, 0.06);
      }
      .block {
        position: absolute;
        display: flex;
        flex-direction: column;
        align-items: flex-start;
        gap: 0;
        padding: 4px 8px;
        border-radius: 8px;
        color: #fff;
        text-shadow: 0 1px 1px rgba(0, 0, 0, 0.35);
        overflow: hidden;
        text-align: left;
        line-height: 1.25;
        min-height: 0;
        box-shadow: 0 1px 2px rgba(0, 0, 0, 0.25);
      }
      .block.short {
        flex-direction: row;
        gap: 6px;
        padding-top: 2px;
        padding-bottom: 0;
      }
      .block .time {
        font-size: 13px;
        opacity: 0.9;
      }
      .block .title {
        font-weight: 500;
        overflow: hidden;
        word-break: break-word;
      }
      .bars {
        position: absolute;
        top: 4px;
        right: 4px;
        bottom: 4px;
        display: flex;
        gap: 3px;
      }
      .bars i {
        width: 5px;
        border-radius: 3px;
        box-shadow: 0 0 0 1px rgba(0, 0, 0, 0.2);
      }
      .now {
        position: absolute;
        left: 60px;
        right: 0;
        height: 3px;
        margin-top: -1px;
        background: #e53935;
        border-radius: 2px;
        pointer-events: none;
        z-index: 2;
      }
      .column .now {
        right: 0;
      }
    `,
  ];
}

define("hubbub-time-grid", HubbubTimeGrid);
