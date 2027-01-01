import { css, html, LitElement, nothing } from "lit";
import { define } from "../components/define";

import { avatar } from "../components/avatar";
import { picture, pictureGrid } from "../components/pictures";
import { avatarStyles, pictureStyles, sharedStyles } from "../components/styles";
import {
  bucket,
  byDue,
  candidates,
  defaultDoer,
  describeRepeat,
  mayCheckOff,
  memberName,
  type Bucket,
} from "../data/chores";
import { pictureChoices, TASK_PICTURES } from "../data/pictures";
import { addDays, localToday, parseRule, WEEKDAYS } from "../data/recurrence";
import type { Replica } from "../data/replica";
import type { Assignment, Member, Task } from "../data/types";
import type { Key, Localize } from "../localize";

const SECTIONS: Bucket[] = ["overdue", "today", "upcoming", "someday"];

/** Human date: today, tomorrow, or a short date. */
export function formatDue(due: string, today: string, t: Localize): string {
  if (due === today) return t("tasks.today");
  if (due === addDays(today, 1)) return t("tasks.tomorrow");
  if (due === addDays(today, -1)) return t("tasks.yesterday");
  return new Date(`${due}T12:00:00`).toLocaleDateString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
  });
}

/** Build a repeat rule from the editor's fields ("" = no repeat). */
export function buildRepeat(
  freq: string,
  interval: number,
  weekdays: string[],
  due: string | null,
): string {
  if (!freq) return "";
  const parts = [`FREQ=${freq}`];
  if (interval > 1) parts.push(`INTERVAL=${interval}`);
  if (freq === "WEEKLY" && weekdays.length) parts.push(`BYDAY=${weekdays.join(",")}`);
  if (freq === "MONTHLY") {
    const date = new Date(`${due ?? localToday()}T12:00:00Z`);
    const day = date.getUTCDate();
    const last = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 0)).getUTCDate();
    parts.push(`BYMONTHDAY=${day >= 29 && day === last ? -1 : day}`);
  }
  return parts.join(";");
}

/** Tasks and chores: what is due, who does it, check off, approve, edit. */
export class HubbubTasksView extends LitElement {
  static override properties = {
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    me: { attribute: false },
    isAdult: { type: Boolean },
    filter: { state: true },
    editing: { state: true },
    choosing: { state: true },
    editorFreq: { state: true },
    editorIcon: { state: true },
  };

  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  declare me: string | null;
  declare isAdult: boolean;
  declare filter: string;
  declare editing: string | undefined; // task id, or "new"
  declare choosing: string | undefined; // task id waiting for "who did it?"
  declare editorFreq: string;
  declare editorIcon: string | null; // the picture chosen in the editor; null = automatic

  constructor() {
    super();
    this.me = null;
    this.isAdult = false;
    this.filter = "all";
    this.editorFreq = "";
    this.editorIcon = null;
  }

  private members(): Member[] {
    return this.replica.list("members").sort((a, b) => a.created_at.localeCompare(b.created_at));
  }

  private visible(task: Task): boolean {
    if (this.filter === "all") return true;
    const assignees = task.assignees ?? [];
    if (task.assignment === "rotating" && assignees.length) {
      return task.current_assignee === this.filter;
    }
    return !assignees.length || assignees.includes(this.filter);
  }

  override render() {
    const t = this.localize;
    const today = localToday();
    const tasks = this.replica.list("tasks").filter((task) => this.visible(task)).sort(byDue);
    const members = this.members();
    const open = tasks.filter((task) => bucket(task, today) !== "done");
    return html`
      ${this.isAdult ? this.renderApprovals() : nothing}
      <div class="chips" role="tablist">
        <button role="tab" class="chip ${this.filter === "all" ? "active" : ""}"
          aria-selected=${this.filter === "all"} @click=${() => (this.filter = "all")}>
          ${t("tasks.all")}
        </button>
        ${members.map(
          (m) => html`<button role="tab" class="chip ${this.filter === m.id ? "active" : ""}"
            aria-selected=${this.filter === m.id} @click=${() => (this.filter = m.id)}>
            ${avatar(m)} ${m.name}
          </button>`,
        )}
        <span class="spacer"></span>
        <button class="primary" @click=${() => this.edit("new")}>+ ${t("tasks.add")}</button>
      </div>
      ${this.editing ? this.renderEditor() : nothing}
      ${this.replica.list("tasks").length === 0
        ? html`<p class="empty">${t("tasks.empty")}</p>`
        : nothing}
      ${SECTIONS.map((section) => {
        const items = open.filter((task) => bucket(task, today) === section);
        if (!items.length) return nothing;
        return html`<section class="card">
          <h2 class=${section}>${t(`tasks.${section}` as Key)}</h2>
          <ul>${items.map((task) => this.renderTask(task, today))}</ul>
        </section>`;
      })}
      ${tasks.length > 0 && !open.some((task) => task.due && task.due <= today)
        ? html`<p class="empty">${t("tasks.all_done")}</p>`
        : nothing}
      ${this.renderRecent()}
    `;
  }

  private renderTask(task: Task, today: string) {
    const t = this.localize;
    const assignees = (task.assignees ?? []).map((id) => this.replica.get("members", id));
    const meta: unknown[] = [];
    if (task.assignment === "rotating" && task.current_assignee) {
      meta.push(t("tasks.turn", { name: memberName(this.replica, task.current_assignee) }));
    }
    if (task.due) meta.push(formatDue(task.due, today, t));
    if (task.repeat) meta.push(`↻ ${describeRepeat(task.repeat, t)}`);
    return html`
      <li>
        <button class="check" aria-label=${t("tasks.check")} title=${t("tasks.check")}
          ?disabled=${!mayCheckOff(task, this.me, this.isAdult)}
          @click=${() => this.check(task)}>✓</button>
        ${picture(task.icon)}
        <div class="body" @click=${() => this.mayEdit(task) && this.edit(task.id)}>
          <span class="title">${task.title}</span>
          <span class="meta">${meta.join(" · ")}</span>
        </div>
        <span class="who">${assignees.map((m) => avatar(m))}</span>
        ${task.points ? html`<span class="points">★ ${task.points}</span>` : nothing}
      </li>
      ${this.choosing === task.id
        ? html`<li class="chooser">
            <span>${t("tasks.who_did_it")}</span>
            ${candidates(task, this.members()).map(
              (m) => html`<button class="chip" @click=${() => this.complete(task, m.id)}>
                ${avatar(m)} ${m.name}
              </button>`,
            )}
            <button class="icon" @click=${() => (this.choosing = undefined)}>×</button>
          </li>`
        : nothing}
    `;
  }

  private renderApprovals() {
    const t = this.localize;
    const completions = this.replica.list("completions").filter((c) => c.status === "pending");
    const requests = this.replica.list("redemptions").filter((r) => r.status === "requested");
    if (!completions.length && !requests.length) return nothing;
    return html`<section class="card approvals">
      <h2>${t("approvals.title")}</h2>
      <ul>
        ${completions.map(
          (c) => html`<li>
            ${avatar(this.replica.get("members", c.member_id))}
            <span class="body">${t("approvals.completion", {
              member: memberName(this.replica, c.member_id),
              task: this.replica.get("tasks", c.task_id)?.title ?? "?",
            })}</span>
            ${c.points ? html`<span class="points">★ ${c.points}</span>` : nothing}
            <button class="text" @click=${() =>
              this.replica.put("completions", c.id, { status: "approved" })}>
              ${t("approvals.approve")}</button>
            <button class="text danger" @click=${() =>
              this.replica.put("completions", c.id, { status: "rejected" })}>
              ${t("approvals.reject")}</button>
          </li>`,
        )}
        ${requests.map(
          (r) => html`<li>
            ${avatar(this.replica.get("members", r.member_id))}
            <span class="body">${t("approvals.redemption", {
              member: memberName(this.replica, r.member_id),
              reward: this.replica.get("rewards", r.reward_id)?.title ?? "?",
            })}</span>
            <span class="points">★ ${r.cost ?? "?"}</span>
            <button class="text" @click=${() =>
              this.replica.put("redemptions", r.id, { status: "approved" })}>
              ${t("approvals.approve")}</button>
            <button class="text danger" @click=${() =>
              this.replica.put("redemptions", r.id, { status: "rejected" })}>
              ${t("approvals.reject")}</button>
          </li>`,
        )}
      </ul>
    </section>`;
  }

  private renderRecent() {
    const t = this.localize;
    const recent = this.replica
      .list("completions")
      .filter((c) => this.filter === "all" || c.member_id === this.filter)
      .sort((a, b) => b.created_at.localeCompare(a.created_at))
      .slice(0, 10);
    if (!recent.length) return nothing;
    return html`<details class="card">
      <summary><h2>${t("tasks.done_recently")}</h2></summary>
      <ul>
        ${recent.map(
          (c) => html`<li class="done">
            ${avatar(this.replica.get("members", c.member_id))}
            <span class="body">
              <span class="title">${this.replica.get("tasks", c.task_id)?.title ?? "?"}</span>
              <span class="meta">
                ${new Date(c.created_at).toLocaleString(undefined, {
                  weekday: "short",
                  hour: "2-digit",
                  minute: "2-digit",
                })}
                ${c.status === "pending" || c.status === "rejected"
                  ? html` · ${t(`tasks.status.${c.status}`)}`
                  : nothing}
              </span>
            </span>
            ${c.points ? html`<span class="points">★ ${c.points}</span>` : nothing}
            ${this.isAdult && c.status === "approved"
              ? html`<button class="text" @click=${() =>
                  this.replica.put("completions", c.id, { status: "rejected" })}>
                  ${t("tasks.undo")}</button>`
              : nothing}
          </li>`,
        )}
      </ul>
    </details>`;
  }

  // ------------------------------------------------------------- editor

  /** Adults change any task; others only their own, without points (as the server checks). */
  private mayEdit(task: Task): boolean {
    return this.isAdult || (task.created_by === this.me && !task.points && !task.needs_approval);
  }

  private edit(id: string) {
    this.editing = id;
    const task = id === "new" ? undefined : this.replica.get("tasks", id);
    this.editorFreq = (task?.repeat && parseRule(task.repeat)?.freq) || "";
    this.editorIcon = task?.icon || null;
  }

  private renderEditor() {
    const t = this.localize;
    const task = this.editing === "new" ? undefined : this.replica.get("tasks", this.editing!);
    const rule = task?.repeat ? parseRule(task.repeat) : null;
    const members = this.members();
    const assigned = new Set(task?.assignees ?? (this.filter !== "all" ? [this.filter] : []));
    return html`<form class="card editor" @submit=${(e: Event) => this.save(e, task)}>
      <h2>${task ? t("tasks.edit") : t("tasks.add")}</h2>
      <input name="title" required maxlength="120" placeholder=${t("tasks.title")}
        .value=${task?.title ?? ""} autofocus />
      <fieldset>
        <legend>${t("tasks.assignees")}</legend>
        ${members.map(
          (m) => html`<label class="toggle">
            <input type="checkbox" name="assignee" value=${m.id} ?checked=${assigned.has(m.id)} />
            ${avatar(m)} ${m.name}
          </label>`,
        )}
      </fieldset>
      <label>${t("tasks.assignment")}
        <select name="assignment">
          ${(["fixed", "rotating", "open"] as Assignment[]).map(
            (a) => html`<option value=${a} ?selected=${(task?.assignment ?? "fixed") === a}>
              ${t(`tasks.assignment.${a}`)}</option>`,
          )}
        </select>
      </label>
      ${this.replica.offers("hof") && this.replica.list("hof_groups").length
        ? html`<label>${t("tasks.hof_group")}
            <select name="hof_group">
              <option value="">${t("tasks.no_group")}</option>
              ${this.replica
                .list("hof_groups")
                .sort((a, b) => (a.position ?? 0) - (b.position ?? 0) || a.name.localeCompare(b.name))
                .map(
                  (group) => html`<option value=${group.id} ?selected=${task?.hof_group === group.id}>
                    ${group.picture ?? ""} ${group.name}</option>`,
                )}
            </select>
          </label>`
        : nothing}
      <div class="row">
        <label>${t("tasks.due")}
          <input type="date" name="due" .value=${task?.due ?? ""} />
        </label>
        ${this.isAdult
          ? html`<label>${t("tasks.points")}
              <input type="number" name="points" min="0" max="10000"
                .value=${String(task?.points ?? 0)} />
            </label>`
          : nothing}
      </div>
      <div class="row">
        <label>${t("tasks.repeat")}
          <select name="freq" @change=${(e: Event) =>
            (this.editorFreq = (e.target as HTMLSelectElement).value)}>
            <option value="" ?selected=${!rule}>${t("repeat.none")}</option>
            ${(["DAILY", "WEEKLY", "MONTHLY"] as const).map(
              (f) => html`<option value=${f} ?selected=${rule?.freq === f}>
                ${t(`repeat.${f.toLowerCase()}_1` as Key)}
              </option>`,
            )}
          </select>
        </label>
        ${this.editorFreq
          ? html`<label>${t("repeat.every")}
              <input type="number" name="interval" min="1" max="366"
                .value=${String(rule?.interval ?? 1)} />
            </label>`
          : nothing}
      </div>
      ${this.editorFreq === "WEEKLY"
        ? html`<fieldset><legend>${t("repeat.on")}</legend>
            ${WEEKDAYS.map(
              (d, i) => html`<label class="toggle">
                <input type="checkbox" name="byday" value=${d}
                  ?checked=${rule?.weekdays.includes(i) ?? false} />
                ${t(`weekday.${d}` as Key)}
              </label>`,
            )}
          </fieldset>`
        : nothing}
      ${this.isAdult
        ? html`<label class="toggle">
            <input type="checkbox" name="needs_approval" ?checked=${!!task?.needs_approval} />
            ${t("tasks.needs_approval")}
          </label>`
        : nothing}
      <fieldset class="pictures">
        <legend>${t("pictures.picture")}</legend>
        ${pictureGrid({
          pictures: pictureChoices(TASK_PICTURES, task?.icon),
          current: this.editorIcon,
          none: t("pictures.automatic"),
          noneTitle: t("pictures.automatic_hint"),
          label: t("pictures.picture"),
          pick: (icon) => (this.editorIcon = icon),
        })}
      </fieldset>
      <textarea name="notes" maxlength="1000" placeholder=${t("tasks.notes")}
        .value=${task?.notes ?? ""}></textarea>
      <div class="actions">
        ${task
          ? html`<button type="button" class="text danger" @click=${() => this.removeTask(task)}>
              ${t("tasks.delete")}</button>`
          : nothing}
        <span class="spacer"></span>
        <button type="button" class="text" @click=${() => (this.editing = undefined)}>
          ${t("common.cancel")}</button>
        <button type="submit" class="primary">${t("common.save")}</button>
      </div>
    </form>`;
  }

  private save(e: Event, task: Task | undefined) {
    e.preventDefault();
    const data = new FormData(e.target as HTMLFormElement);
    const freq = String(data.get("freq") ?? "");
    let due = String(data.get("due") ?? "") || null;
    if (freq && !due) due = localToday();
    const fields = {
      title: String(data.get("title") ?? "").trim(),
      assignees: data.getAll("assignee").map(String),
      assignment: String(data.get("assignment") ?? "fixed"),
      due,
      repeat:
        buildRepeat(freq, Number(data.get("interval") ?? 1), data.getAll("byday").map(String), due) ||
        null,
      notes: String(data.get("notes") ?? "") || null,
      icon: this.editorIcon,
      // only asked where the household has animals in the Hof
      ...(data.has("hof_group") ? { hof_group: String(data.get("hof_group")) || null } : {}),
      // points and approval are for adults to set
      ...(this.isAdult
        ? {
            points: Math.max(0, Math.floor(Number(data.get("points") ?? 0))) || 0,
            needs_approval: data.get("needs_approval") === "on",
          }
        : {}),
    };
    if (!fields.title) return;
    if (task) this.replica.put("tasks", task.id, fields);
    else this.replica.create("tasks", fields);
    this.editing = undefined;
  }

  private removeTask(task: Task) {
    if (confirm(this.localize("tasks.confirm_delete", { name: task.title }))) {
      this.replica.delete("tasks", task.id);
      this.editing = undefined;
    }
  }

  // ------------------------------------------------------------ check off

  private check(task: Task) {
    if (!mayCheckOff(task, this.me, this.isAdult)) return;
    // a child (login or device) ticks off only for themselves, never "who did it?"
    const doer = this.isAdult ? defaultDoer(task, this.me) : this.me;
    if (doer) this.complete(task, doer);
    else this.choosing = task.id;
  }

  private complete(task: Task, memberId: string) {
    this.choosing = undefined;
    this.replica.create("completions", { task_id: task.id, member_id: memberId, due: task.due });
  }

  static override styles = [
    sharedStyles,
    avatarStyles,
    pictureStyles,
    css`
      .chips {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        align-items: center;
        margin-bottom: 16px;
      }
      .chip {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding-left: 4px;
      }
      .chip .avatar {
        width: 24px;
        height: 24px;
        font-size: 10px;
      }
      .spacer {
        flex: 1;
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
        min-height: 52px;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }
      li:last-child {
        border-bottom: none;
      }
      .body {
        flex: 1;
        display: flex;
        flex-direction: column;
        cursor: pointer;
        min-width: 0;
      }
      .title {
        overflow-wrap: anywhere;
      }
      .meta {
        color: var(--secondary-text-color, #727272);
        font-size: 0.85em;
      }
      .who {
        display: flex;
      }
      .who .avatar + .avatar {
        margin-left: -6px;
      }
      button.check {
        width: 36px;
        height: 36px;
        min-height: 36px;
        padding: 0;
        border-radius: 50%;
        border: 2px solid var(--primary-color, #03a9f4);
        color: var(--primary-color, #03a9f4);
        font-size: 18px;
        flex: none;
      }
      button.check:hover:not([disabled]) {
        background: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #fff);
      }
      button.check[disabled] {
        opacity: 0.3;
        cursor: default;
      }
      h2.overdue {
        color: var(--error-color, #db4437);
      }
      li.chooser {
        flex-wrap: wrap;
        gap: 6px;
        padding: 8px 0;
        background: var(--secondary-background-color, #f5f5f5);
        border-radius: 8px;
        padding: 8px;
      }
      li.done .title {
        color: var(--secondary-text-color, #727272);
      }
      details summary {
        cursor: pointer;
        list-style: none;
      }
      details summary h2 {
        display: inline;
      }
      .approvals {
        border-color: var(--warning-color, #ffa600);
        border-width: 2px;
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
        color: inherit;
        font-size: 1em;
        gap: 6px;
      }
      .editor .row {
        display: flex;
        gap: 12px;
        flex-wrap: wrap;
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
      fieldset.pictures {
        display: block;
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
    `,
  ];
}

define("hubbub-tasks-view", HubbubTasksView);
