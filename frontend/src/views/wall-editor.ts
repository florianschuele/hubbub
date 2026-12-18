import { css, html, LitElement, nothing } from "lit";
import { styleMap } from "lit/directives/style-map.js";

import { avatar } from "../components/avatar";
import { define } from "../components/define";
import { avatarStyles, sharedStyles } from "../components/styles";
import { addDays, dayStart, isAllDay, localDay } from "../data/agenda";
import type { CalendarEvent, Member, Task } from "../data/types";
import { eventFields, taskFields } from "../data/wall-edit";
import type { Localize } from "../localize";

const DAY_CHIPS = 7;

/**
 * The wall's sheet for adding or changing an event or a task (after an
 * adult's PIN): the title, the day (a task also "no date"), all day or a time,
 * and for whom. Fires `save` (detail: the fields), `delete` and `close`.
 */
export class HubbubWallEditor extends LitElement {
  static override properties = {
    kind: { type: String },
    event: { attribute: false },
    task: { attribute: false },
    day: { type: String },
    members: { attribute: false },
    localize: { attribute: false },
    chosenDay: { state: true },
    allDay: { state: true },
    who: { state: true },
    sure: { state: true },
  };

  declare kind: "event" | "task";
  declare event: CalendarEvent | undefined;
  declare task: Task | undefined;
  /** the day a new one is for */
  declare day: string;
  declare members: Member[];
  declare localize: Localize;
  /** null: a task without a date */
  declare chosenDay: string | null;
  declare allDay: boolean;
  declare who: string[];
  declare sure: boolean;

  constructor() {
    super();
    this.kind = "event";
    this.day = localDay(new Date());
    this.members = [];
    this.allDay = false;
    this.who = [];
    this.sure = false;
    this.chosenDay = this.day;
  }

  override willUpdate(changed: Map<string, unknown>) {
    if (changed.has("event") || changed.has("task") || changed.has("kind") || changed.has("day")) {
      if (this.kind === "event") {
        this.chosenDay = this.event ? this.event.start.slice(0, 10) : this.day;
        this.allDay = this.event ? isAllDay(this.event.start) : false;
        this.who = [...(this.event?.participants ?? [])];
      } else {
        this.chosenDay = this.task ? this.task.due : this.day;
        this.who = [...(this.task?.assignees ?? [])];
      }
      this.sure = false;
    }
  }

  private defaultTime(): string {
    if (this.event && !isAllDay(this.event.start)) return this.event.start.slice(11, 16);
    const now = new Date();
    if (this.chosenDay !== localDay(now)) return "09:00";
    return `${String(Math.min(23, now.getHours() + 1)).padStart(2, "0")}:00`;
  }

  override render() {
    const t = this.localize;
    const isEvent = this.kind === "event";
    const editing = isEvent ? this.event : this.task;
    const title = isEvent
      ? editing ? t("wall.edit_event") : t("wall.new_event")
      : editing ? t("wall.edit_task") : t("wall.new_task");
    const today = localDay(new Date());
    const chips = Array.from({ length: DAY_CHIPS }, (_, i) => addDays(today, i));
    return html`<div class="overlay" @click=${(e: Event) => e.target === e.currentTarget && this.close()}>
      <form class="sheet" role="dialog" aria-label=${title} @submit=${this.save}>
        <h2>${title}</h2>
        <input name="title" required maxlength="200" autocomplete="off"
          placeholder=${isEvent ? t("wall.what") : t("tasks.title")}
          .value=${(isEvent ? this.event?.summary : this.task?.title) ?? ""} />
        <fieldset>
          <legend>${isEvent ? t("wall.day") : t("tasks.due")}</legend>
          <div class="chips">
            ${!isEvent
              ? html`<button type="button" class="chip ${this.chosenDay === null ? "active" : ""}"
                  @click=${() => (this.chosenDay = null)}>${t("wall.no_date")}</button>`
              : nothing}
            ${chips.map(
              (day) => html`<button type="button" class="chip ${this.chosenDay === day ? "active" : ""}"
                @click=${() => (this.chosenDay = day)}>${this.dayName(day, today)}</button>`,
            )}
            <input type="date" name="day" aria-label=${t("wall.day")} .value=${this.chosenDay ?? ""}
              @change=${(e: Event) => (this.chosenDay = (e.target as HTMLInputElement).value || this.chosenDay)} />
          </div>
        </fieldset>
        ${isEvent
          ? html`<fieldset>
              <legend>${t("wall.time")}</legend>
              <div class="chips">
                <button type="button" class="chip ${this.allDay ? "active" : ""}"
                  @click=${() => (this.allDay = !this.allDay)}>${t("wall.all_day")}</button>
                ${this.allDay
                  ? nothing
                  : html`<input type="time" name="time" required .value=${this.defaultTime()} />`}
              </div>
            </fieldset>`
          : nothing}
        <fieldset>
          <legend>${t("wall.for_whom")}</legend>
          <div class="chips">
            ${this.members.map((m) => {
              const on = this.who.includes(m.id);
              return html`<button type="button" class="person ${on ? "active" : ""}" aria-pressed=${on ? "true" : "false"}
                style=${styleMap({ "--member": m.color ?? "#9e9e9e" })} @click=${() => this.toggle(m.id)}>
                ${avatar(m)} ${m.name}</button>`;
            })}
          </div>
        </fieldset>
        <div class="row">
          ${editing
            ? html`<button type="button" class="danger ${this.sure ? "sure" : ""}" @click=${this.askDelete}>
                ${this.sure ? t("wall.delete_sure") : t("wall.delete")}</button>`
            : nothing}
          <span class="spacer"></span>
          <button type="button" @click=${() => this.close()}>${t("common.cancel")}</button>
          <button type="submit" class="primary">${t("common.save")}</button>
        </div>
      </form>
    </div>`;
  }

  private dayName(day: string, today: string): string {
    if (day === today) return this.localize("tasks.today");
    if (day === addDays(today, 1)) return this.localize("today.tomorrow");
    return dayStart(day).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "numeric" });
  }

  private toggle(id: string) {
    this.who = this.who.includes(id) ? this.who.filter((w) => w !== id) : [...this.who, id];
  }

  private save(e: Event) {
    e.preventDefault();
    const data = new FormData(e.target as HTMLFormElement);
    const text = String(data.get("title") ?? "").trim();
    if (!text) return;
    const fields =
      this.kind === "event"
        ? eventFields(
            {
              summary: text,
              day: this.chosenDay ?? this.day,
              time: this.allDay ? null : String(data.get("time") ?? "") || this.defaultTime(),
              participants: this.who,
            },
            this.event,
          )
        : taskFields({ title: text, due: this.chosenDay, assignees: this.who });
    this.dispatchEvent(new CustomEvent("save", { detail: fields }));
  }

  private askDelete() {
    if (!this.sure) {
      this.sure = true;
      return;
    }
    this.dispatchEvent(new Event("delete"));
  }

  private close() {
    this.dispatchEvent(new Event("close"));
  }

  static override styles = [
    sharedStyles,
    avatarStyles,
    css`
      .overlay {
        position: fixed;
        inset: 0;
        background: rgba(0, 0, 0, 0.5);
        display: flex;
        align-items: center;
        justify-content: center;
        z-index: 12;
      }
      .sheet {
        background: var(--card-background-color, #fff);
        border-radius: 20px;
        padding: 20px 24px;
        width: min(860px, 94vw);
        max-height: 92vh;
        overflow-y: auto;
        display: flex;
        flex-direction: column;
        gap: 14px;
        font-size: 18px;
      }
      h2 {
        margin: 0;
      }
      input {
        font-size: 20px;
        min-height: 36px;
      }
      fieldset {
        border: none;
        margin: 0;
        padding: 0;
      }
      legend {
        color: var(--secondary-text-color, #727272);
        margin-bottom: 6px;
        font-size: 15px;
      }
      .chips {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        align-items: center;
      }
      .chip,
      .person {
        min-height: 48px;
        padding: 0 16px;
        border-radius: 24px;
        border: 1px solid var(--divider-color, #e0e0e0);
        font-size: 17px;
      }
      .chip.active {
        background: var(--primary-color, #03a9f4);
        border-color: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #fff);
      }
      .person {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        padding-left: 6px;
      }
      .person.active {
        background: var(--member);
        border-color: var(--member);
        color: #fff;
      }
      .row {
        display: flex;
        align-items: center;
        gap: 10px;
      }
      .row button {
        min-height: 54px;
        padding: 0 26px;
        font-size: 18px;
      }
      .spacer {
        flex: 1;
      }
      button.danger {
        color: var(--error-color, #db4437);
      }
      button.danger.sure {
        background: var(--error-color, #db4437);
        color: #fff;
      }
    `,
  ];
}

define("hubbub-wall-editor", HubbubWallEditor);
