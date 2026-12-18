import { css, html, LitElement, nothing } from "lit";
import { define } from "../components/define";
import { styleMap } from "lit/directives/style-map.js";

import { sharedStyles } from "../components/styles";
import { nextNotePosition, notesOn } from "../data/meals";
import { localToday } from "../data/recurrence";
import type { Replica } from "../data/replica";
import type { Note } from "../data/types";
import type { Localize } from "../localize";

/** Paper colors a note can have; the first is the default. */
export const NOTE_COLORS = ["#fff3b0", "#ffd6e0", "#cdeac0", "#c9e4ff", "#e5d4ff"];

/** Notes on the fridge: anyone can pin one, change it (a tap on it) or take it down. */
export class HubbubPinboard extends LitElement {
  static override properties = {
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    /** the wall shows notes big and without the date field */
    large: { type: Boolean, reflect: true },
    adding: { state: true },
    editing: { state: true },
  };

  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  declare large: boolean;
  declare adding: boolean;
  declare editing: Note | undefined;

  constructor() {
    super();
    this.large = false;
    this.adding = false;
  }

  override render() {
    const t = this.localize;
    const notes = notesOn(this.replica, localToday());
    return html`
      <header>
        <h2>${t("notes.title")}</h2>
        <button class="icon" aria-label=${t("notes.add")} aria-expanded=${this.adding || !!this.editing}
          @click=${() => this.toggle()}>${this.adding || this.editing ? "×" : "+"}</button>
      </header>
      ${this.adding || this.editing ? this.renderForm(this.editing) : nothing}
      ${notes.length
        ? html`<ul>${notes.map((note) => this.renderNote(note))}</ul>`
        : this.adding
          ? nothing
          : html`<p class="empty">${t("notes.empty")}</p>`}
    `;
  }

  private renderNote(note: Note) {
    const t = this.localize;
    const color = note.color ?? NOTE_COLORS[0];
    return html`<li style=${styleMap({ background: color })}>
      <p role="button" tabindex="0" aria-label=${t("notes.edit")} @click=${() => this.edit(note)}>${note.text}</p>
      ${note.until
        ? html`<span class="until">${t("notes.until", {
            day: new Date(`${note.until}T12:00:00`).toLocaleDateString(undefined, {
              weekday: "short",
              day: "numeric",
              month: "short",
            }),
          })}</span>`
        : nothing}
      <button class="icon remove" aria-label=${t("notes.remove")}
        @click=${() => this.replica.delete("notes", note.id)}>×</button>
    </li>`;
  }

  private renderForm(note?: Note) {
    const t = this.localize;
    const current = note?.color ?? NOTE_COLORS[0];
    return html`<form @submit=${this.save}>
      <textarea name="text" required maxlength="500" rows="3" placeholder=${t("notes.placeholder")}
        .value=${note?.text ?? ""}></textarea>
      <div class="row">
        <div class="colors" role="radiogroup" aria-label=${t("notes.color")}>
          ${NOTE_COLORS.map(
            (c) => html`<label style=${styleMap({ background: c })}>
              <input type="radio" name="color" value=${c} ?checked=${c === current} />
            </label>`,
          )}
        </div>
        ${this.large
          ? nothing
          : html`<label class="until-field">${t("notes.until_field")}
              <input type="date" name="until" min=${localToday()} .value=${note?.until ?? ""} />
            </label>`}
        <button type="submit" class="primary">${note ? t("common.save") : t("notes.pin")}</button>
      </div>
    </form>`;
  }

  private toggle() {
    if (this.editing) {
      this.editing = undefined;
      return;
    }
    this.adding = !this.adding;
    if (this.adding) this.focusText();
  }

  private edit(note: Note) {
    this.adding = false;
    this.editing = note;
    this.focusText();
  }

  private focusText() {
    this.updateComplete.then(() => this.renderRoot.querySelector("textarea")?.focus());
  }

  private save(e: Event) {
    e.preventDefault();
    const data = new FormData(e.target as HTMLFormElement);
    const text = String(data.get("text") ?? "").trim();
    if (!text) return;
    const color = String(data.get("color") ?? "");
    const fields = {
      text,
      color: color && color !== NOTE_COLORS[0] ? color : null,
      // the wall has no date field: a note keeps its date there
      ...(this.large ? {} : { until: String(data.get("until") ?? "") || null }),
    };
    if (this.editing) {
      this.replica.put("notes", this.editing.id, fields);
    } else {
      this.replica.create("notes", { until: null, ...fields, position: nextNotePosition(this.replica) });
    }
    this.adding = false;
    this.editing = undefined;
  }

  static override styles = [
    sharedStyles,
    css`
      :host {
        display: block;
      }
      header {
        display: flex;
        align-items: center;
        justify-content: space-between;
      }
      header h2 {
        margin: 0;
      }
      ul {
        list-style: none;
        margin: 8px 0 0;
        padding: 0;
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
        gap: 8px;
      }
      li {
        position: relative;
        color: #2b2b2b;
        border-radius: 4px;
        padding: 10px 32px 10px 12px;
        box-shadow: 0 1px 2px rgb(0 0 0 / 15%);
        min-height: 56px;
      }
      li p {
        cursor: pointer;
        margin: 0;
        white-space: pre-wrap;
        overflow-wrap: anywhere;
      }
      .until {
        display: block;
        margin-top: 6px;
        font-size: 0.8em;
        opacity: 0.7;
      }
      .remove {
        position: absolute;
        top: 2px;
        right: 2px;
        color: #2b2b2b;
        background: transparent;
      }
      :host([large]) li {
        font-size: 1.15em;
      }
      form {
        display: flex;
        flex-direction: column;
        gap: 8px;
        margin-top: 8px;
      }
      .row {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 8px;
      }
      .colors {
        display: flex;
        gap: 6px;
        flex: 1;
      }
      .colors label {
        width: 32px;
        height: 32px;
        border-radius: 50%;
        border: 2px solid transparent;
        cursor: pointer;
        display: grid;
        place-items: center;
      }
      .colors label:has(input:checked) {
        border-color: var(--primary-text-color);
      }
      .colors input {
        opacity: 0;
        width: 100%;
        height: 100%;
        margin: 0;
        cursor: pointer;
      }
      .until-field {
        display: flex;
        align-items: center;
        gap: 6px;
        font-size: 0.9em;
      }
    `,
  ];
}

define("hubbub-pinboard", HubbubPinboard);
