import { css, html, LitElement, nothing } from "lit";

import { avatar } from "../components/avatar";
import { define } from "../components/define";
import { avatarStyles, sharedStyles } from "../components/styles";
import { dayStart } from "../data/agenda";
import { alreadyImported, type IcsDraft, type IcsDrafts, importDrafts } from "../data/ics-import";
import type { Replica } from "../data/replica";
import type { Member } from "../data/types";
import type { Localize } from "../localize";

/**
 * The events of an .ics file before they are imported: pick which, and for
 * whom. Fires `done` with `detail` = the number written (0: cancelled) and the
 * first day written, so the calendar can show it.
 */
export class HubbubIcsImport extends LitElement {
  static override properties = {
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    drafts: { attribute: false },
    chosen: { state: true },
    participants: { state: true },
  };

  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  declare drafts: IcsDrafts;
  declare chosen: Set<string>;
  declare participants: string[];

  constructor() {
    super();
    this.chosen = new Set();
    this.participants = [];
  }

  override willUpdate(changed: Map<string, unknown>) {
    if (changed.has("drafts") && this.drafts) {
      // what is new; what was imported before stays as it is unless picked
      this.chosen = new Set(
        this.drafts.events.filter((d) => !alreadyImported(this.replica, d)).map((d) => d.id),
      );
    }
  }

  private members(): Member[] {
    return this.replica.list("members").sort((a, b) => a.created_at.localeCompare(b.created_at));
  }

  private sorted(): IcsDraft[] {
    return [...this.drafts.events].sort((a, b) => a.start.localeCompare(b.start));
  }

  private toggle(id: string, on: boolean) {
    const chosen = new Set(this.chosen);
    if (on) chosen.add(id);
    else chosen.delete(id);
    this.chosen = chosen;
  }

  private toggleMember(id: string) {
    this.participants = this.participants.includes(id)
      ? this.participants.filter((p) => p !== id)
      : [...this.participants, id];
  }

  private finish(count: number) {
    const first = this.sorted().find((d) => this.chosen.has(d.id));
    this.dispatchEvent(
      new CustomEvent("done", { detail: { count, day: count ? first?.start.slice(0, 10) : undefined } }),
    );
  }

  private import() {
    const count = importDrafts(this.replica, this.drafts.events, this.chosen, this.participants);
    this.finish(count);
  }

  private when(d: IcsDraft): string {
    const date = dayStart(d.start.slice(0, 10)).toLocaleDateString(undefined, {
      weekday: "short",
      day: "numeric",
      month: "short",
      year: "numeric",
    });
    return d.start.length > 10 ? `${date}, ${d.start.slice(11, 16)}` : date;
  }

  override render() {
    const t = this.localize;
    const events = this.sorted();
    const all = events.length > 0 && events.every((d) => this.chosen.has(d.id));
    return html`<section class="card import" aria-labelledby="import-title">
      <h2 id="import-title">${t("calendar.import_title", { n: String(events.length) })}</h2>
      ${events.length === 0 ? html`<p class="empty">${t("calendar.import_none")}</p>` : nothing}
      ${this.drafts.skipped
        ? html`<p class="empty">${t("calendar.import_skipped", { n: String(this.drafts.skipped) })}</p>`
        : nothing}
      ${events.length
        ? html`<div class="chips" role="group" aria-label=${t("calendar.who")}>
              <span class="label">${t("calendar.who")}:</span>
              <button class="chip ${this.participants.length === 0 ? "active" : ""}"
                aria-pressed=${this.participants.length === 0}
                @click=${() => (this.participants = [])}>${t("calendar.nobody")}</button>
              ${this.members().map(
                (m) => html`<button class="chip ${this.participants.includes(m.id) ? "active" : ""}"
                  aria-pressed=${this.participants.includes(m.id)}
                  @click=${() => this.toggleMember(m.id)}>${avatar(m)} ${m.name}</button>`,
              )}
            </div>
            <label class="row all">
              <input type="checkbox" .checked=${all} @change=${(e: Event) =>
                (this.chosen = (e.target as HTMLInputElement).checked
                  ? new Set(events.map((d) => d.id))
                  : new Set())} />
              ${t("calendar.import_all")}
            </label>
            <ul>
              ${events.map((d) => this.renderRow(d))}
            </ul>`
        : nothing}
      <div class="actions">
        <button class="primary" ?disabled=${this.chosen.size === 0} @click=${() => this.import()}>
          ${t("calendar.import_n", { n: String(this.chosen.size) })}</button>
        <button class="text" @click=${() => this.finish(0)}>${t("common.cancel")}</button>
      </div>
    </section>`;
  }

  private renderRow(d: IcsDraft) {
    const t = this.localize;
    const notes = [
      d.rrule ? t("calendar.import_repeats") : "",
      d.rule_dropped ? t("calendar.import_rule_dropped") : "",
      d.recurrence_of ? t("calendar.import_changed") : "",
      alreadyImported(this.replica, d) ? t("calendar.import_known") : "",
    ].filter(Boolean);
    return html`<li>
      <label class="row">
        <input type="checkbox" .checked=${this.chosen.has(d.id)}
          @change=${(e: Event) => this.toggle(d.id, (e.target as HTMLInputElement).checked)} />
        <span class="when">${this.when(d)}</span>
        <span class="what">${d.summary}
          ${d.location ? html`<small>${d.location}</small>` : nothing}
          ${notes.length ? html`<small class="notes">${notes.join(" · ")}</small>` : nothing}
        </span>
      </label>
    </li>`;
  }

  static override styles = [
    sharedStyles,
    avatarStyles,
    css`
      .import {
        margin-bottom: 16px;
      }
      ul {
        list-style: none;
        margin: 8px 0;
        padding: 0;
        max-height: 50vh;
        overflow-y: auto;
      }
      .row {
        display: flex;
        align-items: flex-start;
        gap: 10px;
        padding: 6px 0;
        cursor: pointer;
      }
      .row.all {
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }
      .when {
        flex: 0 0 13.5em;
        color: var(--secondary-text-color, #727272);
        font-variant-numeric: tabular-nums;
      }
      .what {
        flex: 1;
        display: flex;
        flex-direction: column;
      }
      .what small {
        color: var(--secondary-text-color, #727272);
      }
      .notes {
        font-style: italic;
      }
      .label {
        align-self: center;
        margin-right: 4px;
      }
      .actions {
        display: flex;
        gap: 8px;
        margin-top: 8px;
      }
      @media (max-width: 600px) {
        .row {
          flex-wrap: wrap;
        }
        .when {
          flex-basis: 100%;
        }
      }
    `,
  ];
}

define("hubbub-ics-import", HubbubIcsImport);
