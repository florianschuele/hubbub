import { css, html, LitElement, nothing } from "lit";

import { avatar } from "../components/avatar";
import { avatarStyles, sharedStyles } from "../components/styles";
import { balance, bucket, byDue, memberName, reserved, responsible } from "../data/chores";
import type { HaError, HaWall, WallSession } from "../data/ha-transport";
import { localToday } from "../data/recurrence";
import type { Replica } from "../data/replica";
import type { Member, Op, Task } from "../data/types";
import { ulid } from "../data/ulid";
import type { Localize } from "../localize";

const IDLE_MS = 60_000;

/**
 * The wall tablet: everyone's day at a glance. Tap your avatar (and type your
 * PIN, if you have one) to check off tasks and ask for rewards; parents with
 * a PIN can approve. Changes go straight to Home Assistant as the selected
 * member; the replica picks them up through the live nudge.
 */
export class HubbubWallView extends LitElement {
  static override properties = {
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    wall: { attribute: false },
    householdName: { attribute: false },
    session: { state: true },
    pinFor: { state: true },
    pin: { state: true },
    pinError: { state: true },
    toast: { state: true },
    now: { state: true },
  };

  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  declare wall: HaWall;
  declare householdName: string;
  declare session: WallSession | undefined;
  declare pinFor: Member | undefined;
  declare pin: string;
  declare pinError: string | undefined;
  declare toast: string | undefined;
  declare now: Date;

  private clock?: number;
  private idle?: number;
  private toastTimer?: number;
  private readonly onActivity = () => this.armIdle();

  constructor() {
    super();
    this.pin = "";
    this.now = new Date();
  }

  override connectedCallback() {
    super.connectedCallback();
    this.clock = window.setInterval(() => (this.now = new Date()), 15_000);
    this.addEventListener("pointerdown", this.onActivity);
  }

  override disconnectedCallback() {
    super.disconnectedCallback();
    clearInterval(this.clock);
    clearTimeout(this.idle);
    this.removeEventListener("pointerdown", this.onActivity);
    void this.lock();
  }

  private members(): Member[] {
    return this.replica.list("members").sort((a, b) => a.created_at.localeCompare(b.created_at));
  }

  private tasksFor(memberId: string): Task[] {
    const today = localToday();
    return this.replica
      .list("tasks")
      .filter((t) => ["overdue", "today", "someday"].includes(bucket(t, today)))
      .filter((t) => responsible(t, memberId))
      .sort(byDue);
  }

  override render() {
    const t = this.localize;
    return html`
      <header class="top">
        <div>
          <div class="time">${this.now.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}</div>
          <div class="date">${this.now.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}</div>
        </div>
        <div class="household">${this.householdName}</div>
        <button class="text exit" @click=${() => this.dispatchEvent(new Event("exit"))}>
          ${t("wall.exit")}</button>
      </header>
      ${this.session ? this.renderMember(this.session) : this.renderOverview()}
      ${this.pinFor ? this.renderPinPad(this.pinFor) : nothing}
      ${this.toast ? html`<div class="toast" role="status">${this.toast}</div>` : nothing}
    `;
  }

  private renderOverview() {
    const t = this.localize;
    return html`
      <p class="hint">${t("wall.tap_name")}</p>
      <div class="grid">
        ${this.members().map((m) => {
          const tasks = this.tasksFor(m.id);
          return html`<button class="member" @click=${() => this.select(m)}>
            ${avatar(m, "large")}
            <span class="name">${m.name}</span>
            <span class="points">★ ${balance(this.replica, m.id)}</span>
            <ul>
              ${tasks.slice(0, 4).map((task) => html`<li>${task.title}</li>`)}
              ${tasks.length > 4 ? html`<li>…</li>` : nothing}
            </ul>
          </button>`;
        })}
      </div>
    `;
  }

  private renderMember(session: WallSession) {
    const t = this.localize;
    const member = this.replica.get("members", session.member_id);
    const tasks = this.tasksFor(session.member_id);
    const available = balance(this.replica, session.member_id) - reserved(this.replica, session.member_id);
    const rewards = this.replica.list("rewards").filter((r) => r.active !== false).sort((a, b) => a.cost - b.cost);
    const myRequests = this.replica
      .list("redemptions")
      .filter((r) => r.member_id === session.member_id && r.status === "requested");
    return html`
      <div class="me">
        ${avatar(member, "large")}
        <span class="name">${member?.name}</span>
        <span class="points big">★ ${balance(this.replica, session.member_id)}</span>
        <span class="spacer"></span>
        <button class="primary big" @click=${() => this.lock()}>${t("wall.done")}</button>
      </div>
      ${session.is_adult ? this.renderApprovals() : nothing}
      <section class="card">
        <h2>${t("wall.your_tasks")}</h2>
        ${tasks.length === 0 ? html`<p class="empty">${t("wall.nothing")}</p>` : nothing}
        <ul class="tasks">
          ${tasks.map(
            (task) => html`<li>
              <button class="check" aria-label=${t("tasks.check")} @click=${() =>
                this.act(
                  [this.put("completions", ulid(), { task_id: task.id, member_id: session.member_id, due: task.due })],
                  t("wall.great"),
                )}>✓</button>
              <span class="title">${task.title}</span>
              ${task.points ? html`<span class="points">★ ${task.points}</span>` : nothing}
            </li>`,
          )}
        </ul>
      </section>
      ${rewards.length
        ? html`<section class="card">
            <h2>${t("rewards.catalog")}</h2>
            <div class="rewards">
              ${rewards.map((r) => {
                const asked = myRequests.some((q) => q.reward_id === r.id);
                return html`<button class="reward" ?disabled=${asked || available < r.cost}
                  @click=${() =>
                    this.act(
                      [this.put("redemptions", ulid(), { reward_id: r.id, member_id: session.member_id })],
                      session.is_adult ? t("wall.great") : t("wall.ask_sent"),
                    )}>
                  <span class="title">${r.title}</span>
                  <span class="points">★ ${r.cost}</span>
                  ${asked ? html`<span class="meta">${t("rewards.requested")}</span>` : nothing}
                </button>`;
              })}
            </div>
          </section>`
        : nothing}
    `;
  }

  private renderApprovals() {
    const t = this.localize;
    const completions = this.replica.list("completions").filter((c) => c.status === "pending");
    const requests = this.replica.list("redemptions").filter((r) => r.status === "requested");
    if (!completions.length && !requests.length) return nothing;
    const decide = (collection: "completions" | "redemptions", id: string, status: string) =>
      this.act([this.put(collection, id, { status })]);
    return html`<section class="card approvals">
      <h2>${t("approvals.title")}</h2>
      <ul class="tasks">
        ${completions.map(
          (c) => html`<li>
            <span class="title">${t("approvals.completion", {
              member: memberName(this.replica, c.member_id),
              task: this.replica.get("tasks", c.task_id)?.title ?? "?",
            })}</span>
            <button class="primary" @click=${() => decide("completions", c.id, "approved")}>
              ${t("approvals.approve")}</button>
            <button class="text danger" @click=${() => decide("completions", c.id, "rejected")}>
              ${t("approvals.reject")}</button>
          </li>`,
        )}
        ${requests.map(
          (r) => html`<li>
            <span class="title">${t("approvals.redemption", {
              member: memberName(this.replica, r.member_id),
              reward: this.replica.get("rewards", r.reward_id)?.title ?? "?",
            })}</span>
            <button class="primary" @click=${() => decide("redemptions", r.id, "approved")}>
              ${t("approvals.approve")}</button>
            <button class="text danger" @click=${() => decide("redemptions", r.id, "rejected")}>
              ${t("approvals.reject")}</button>
          </li>`,
        )}
      </ul>
    </section>`;
  }

  private renderPinPad(member: Member) {
    const t = this.localize;
    const press = (key: string) => {
      this.pinError = undefined;
      if (key === "⌫") this.pin = this.pin.slice(0, -1);
      else if (this.pin.length < 8) this.pin += key;
    };
    return html`<div class="overlay" @click=${(e: Event) => e.target === e.currentTarget && this.closePin()}>
      <div class="pinpad" role="dialog" aria-label=${t("wall.enter_pin", { name: member.name })}>
        ${avatar(member, "large")}
        <div>${t("wall.enter_pin", { name: member.name })}</div>
        <div class="dots" aria-live="polite">${"●".repeat(this.pin.length) || " "}</div>
        ${this.pinError ? html`<div class="pin-error" role="alert">${this.pinError}</div>` : nothing}
        <div class="keys">
          ${["1", "2", "3", "4", "5", "6", "7", "8", "9", "⌫", "0", "OK"].map(
            (key) => html`<button class=${key === "OK" ? "primary" : ""}
              @click=${() => (key === "OK" ? this.unlock(member, this.pin) : press(key))}>${key}</button>`,
          )}
        </div>
        <button class="text" @click=${() => this.closePin()}>${t("common.cancel")}</button>
      </div>
    </div>`;
  }

  // ------------------------------------------------------------- actions

  private put(collection: Op["collection"], recordId: string, fields: Record<string, unknown>): Op {
    return { id: ulid(), type: "put", collection, record_id: recordId, fields };
  }

  private select(member: Member) {
    if (member.has_pin) {
      this.pin = "";
      this.pinError = undefined;
      this.pinFor = member;
    } else {
      void this.unlock(member);
    }
  }

  private closePin() {
    this.pinFor = undefined;
    this.pin = "";
  }

  private async unlock(member: Member, pin?: string) {
    try {
      this.session = await this.wall.unlock(member.id, pin);
      this.closePin();
      this.armIdle();
    } catch (err) {
      const error = err as HaError;
      if (error.code === "pin_required") {
        this.pinFor = member;
      } else if (error.code === "locked") {
        const seconds = error.message.split(":")[1] ?? "60";
        this.pinError = this.localize("wall.locked", { n: seconds });
      } else {
        this.pinError = this.localize("wall.wrong_pin");
      }
      this.pin = "";
    }
  }

  private async lock() {
    clearTimeout(this.idle);
    const session = this.session;
    this.session = undefined;
    if (session) await this.wall.lock(session.token).catch(() => undefined);
  }

  private armIdle() {
    clearTimeout(this.idle);
    if (this.session) this.idle = window.setTimeout(() => void this.lock(), IDLE_MS);
  }

  private async act(ops: Op[], success?: string) {
    if (!this.session) return;
    try {
      const { results } = await this.wall.act(this.session.token, ops);
      const rejected = results.find((r) => r.status === "rejected");
      this.showToast(rejected ? this.localize("error.rejected", { error: rejected.error ?? "" }) : success);
    } catch {
      this.session = undefined; // expired: back to the overview
    }
  }

  private showToast(text: string | undefined) {
    if (!text) return;
    clearTimeout(this.toastTimer);
    this.toast = text;
    this.toastTimer = window.setTimeout(() => (this.toast = undefined), 2500);
  }

  static override styles = [
    sharedStyles,
    avatarStyles,
    css`
      :host {
        display: block;
        min-height: 100vh;
        padding: 16px 24px 32px;
        box-sizing: border-box;
        background: var(--primary-background-color, #fafafa);
        font-size: 18px;
      }
      .top {
        display: flex;
        align-items: center;
        gap: 24px;
        margin-bottom: 16px;
      }
      .time {
        font-size: 48px;
        font-weight: 300;
        line-height: 1;
      }
      .date {
        color: var(--secondary-text-color, #727272);
      }
      .household {
        flex: 1;
        font-size: 24px;
        text-align: center;
      }
      .exit {
        opacity: 0.6;
      }
      .hint {
        color: var(--secondary-text-color, #727272);
      }
      .grid {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
        gap: 16px;
      }
      button.member {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 8px;
        padding: 20px 12px;
        min-height: 240px;
        border-radius: 16px;
        background: var(--ha-card-background, var(--card-background-color, #fff));
        border: 1px solid var(--divider-color, #e0e0e0);
        font-size: inherit;
      }
      .name {
        font-size: 22px;
        font-weight: 500;
      }
      .member ul {
        list-style: none;
        padding: 0;
        margin: 4px 0 0;
        color: var(--secondary-text-color, #727272);
        font-size: 16px;
        text-align: center;
      }
      .me {
        display: flex;
        align-items: center;
        gap: 16px;
        margin-bottom: 16px;
      }
      .spacer {
        flex: 1;
      }
      .points.big {
        font-size: 22px;
        padding: 4px 14px;
        border-radius: 16px;
      }
      button.big {
        min-height: 56px;
        padding: 0 32px;
        font-size: 20px;
      }
      ul.tasks {
        list-style: none;
        padding: 0;
        margin: 8px 0 0;
      }
      ul.tasks li {
        display: flex;
        align-items: center;
        gap: 16px;
        min-height: 72px;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }
      ul.tasks li:last-child {
        border-bottom: none;
      }
      ul.tasks .title {
        flex: 1;
        font-size: 20px;
      }
      button.check {
        width: 56px;
        height: 56px;
        border-radius: 50%;
        border: 3px solid var(--primary-color, #03a9f4);
        color: var(--primary-color, #03a9f4);
        font-size: 28px;
        padding: 0;
        flex: none;
      }
      button.check:active {
        background: var(--primary-color, #03a9f4);
        color: #fff;
      }
      .rewards {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
        gap: 12px;
        margin-top: 8px;
      }
      button.reward {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 8px;
        padding: 16px;
        min-height: 110px;
        border-radius: 12px;
        border: 2px solid var(--divider-color, #e0e0e0);
        font-size: inherit;
      }
      button.reward[disabled] {
        opacity: 0.45;
        cursor: default;
      }
      .meta {
        font-size: 14px;
        color: var(--secondary-text-color, #727272);
      }
      .approvals {
        border: 2px solid var(--warning-color, #ffa600);
      }
      .overlay {
        position: fixed;
        inset: 0;
        background: rgba(0, 0, 0, 0.45);
        display: flex;
        align-items: center;
        justify-content: center;
        z-index: 10;
      }
      .pinpad {
        background: var(--card-background-color, #fff);
        border-radius: 20px;
        padding: 24px;
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 12px;
        min-width: 280px;
      }
      .dots {
        font-size: 28px;
        letter-spacing: 8px;
        min-height: 36px;
      }
      .pin-error {
        color: var(--error-color, #db4437);
      }
      .keys {
        display: grid;
        grid-template-columns: repeat(3, 72px);
        gap: 10px;
      }
      .keys button {
        height: 64px;
        font-size: 26px;
        border-radius: 14px;
        background: var(--secondary-background-color, #f0f0f0);
      }
      .keys button.primary {
        background: var(--primary-color, #03a9f4);
        color: #fff;
        font-size: 20px;
      }
      .toast {
        position: fixed;
        left: 50%;
        bottom: 32px;
        transform: translateX(-50%);
        background: var(--primary-text-color, #212121);
        color: var(--primary-background-color, #fff);
        padding: 14px 28px;
        border-radius: 28px;
        font-size: 20px;
        z-index: 20;
      }
    `,
  ];
}

customElements.define("hubbub-wall-view", HubbubWallView);
