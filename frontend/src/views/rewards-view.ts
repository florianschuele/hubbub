import { css, html, LitElement, nothing } from "lit";
import { define } from "../components/define";

import { avatar } from "../components/avatar";
import { picture, pictureGrid, shown } from "../components/pictures";
import { avatarStyles, pictureStyles, sharedStyles } from "../components/styles";
import { balance, memberName, reserved } from "../data/chores";
import type { HaAdmin } from "../data/ha-transport";
import { pictureChoices, REWARD_PICTURES } from "../data/pictures";
import type { Replica } from "../data/replica";
import type { Member, Reward } from "../data/types";
import type { Localize } from "../localize";

/** Points balances, the rewards catalog, requests and the points history. */
export class HubbubRewardsView extends LitElement {
  static override properties = {
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    me: { attribute: false },
    isAdult: { type: Boolean },
    isAdmin: { type: Boolean },
    admin: { attribute: false },
    redeeming: { state: true },
    picking: { state: true },
    newIcon: { state: true },
    message: { state: true },
  };

  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  declare me: string | null;
  declare isAdult: boolean;
  declare isAdmin: boolean;
  declare admin: HaAdmin | undefined;
  declare redeeming: string | undefined;
  declare picking: string | undefined; // reward id, or "new", whose picture is being chosen
  declare newIcon: string | null; // the picture for the reward being added
  declare message: string | undefined;

  constructor() {
    super();
    this.me = null;
    this.isAdult = false;
    this.isAdmin = false;
    this.newIcon = null;
  }

  private members(): Member[] {
    return this.replica.list("members").sort((a, b) => a.created_at.localeCompare(b.created_at));
  }

  private rewards(): Reward[] {
    return this.replica
      .list("rewards")
      .filter((r) => this.isAdmin || r.active !== false)
      .sort((a, b) => (a.position ?? 0) - (b.position ?? 0) || a.cost - b.cost);
  }

  override render() {
    const t = this.localize;
    return html`
      <section class="card">
        <h2>${t("rewards.balances")}</h2>
        <div class="balances">
          ${this.members().map((m) => {
            const held = reserved(this.replica, m.id);
            return html`<div class="balance">
              ${avatar(m, "large")}
              <span class="name">${m.name}</span>
              <span class="points">★ ${balance(this.replica, m.id)}</span>
              ${held ? html`<span class="meta">${t("rewards.reserved", { n: String(held) })}</span>` : nothing}
            </div>`;
          })}
        </div>
      </section>
      ${this.renderRequests()}
      <section class="card">
        <header>
          <h2>${t("rewards.catalog")}</h2>
        </header>
        ${this.message ? html`<p class="message" role="status">${this.message}</p>` : nothing}
        ${this.rewards().length === 0 ? html`<p class="empty">${t("rewards.empty")}</p>` : nothing}
        <ul>${this.rewards().map((r) => this.renderReward(r))}</ul>
        ${this.isAdmin
          ? html`<form class="add" @submit=${this.addReward}>
              ${this.pictureSlot("new", this.newIcon)}
              <input name="title" required maxlength="120" placeholder=${t("rewards.title")} />
              <input name="cost" type="number" min="1" max="1000000" required
                placeholder=${t("rewards.cost")} class="cost" />
              <button class="primary" type="submit">+</button>
              ${this.picking === "new"
                ? this.renderPictures(this.newIcon, (icon) => (this.newIcon = icon))
                : nothing}
            </form>`
          : nothing}
      </section>
      ${this.isAdmin && this.admin ? this.renderAdjust() : nothing}
      ${this.renderHistory()}
    `;
  }

  private renderReward(reward: Reward) {
    const t = this.localize;
    return html`<li class=${reward.active === false ? "inactive" : ""}>
      ${this.isAdmin ? this.pictureSlot(reward.id, reward.icon) : picture(reward.icon)}
      <span class="body">
        <span class="title">${reward.title}</span>
        ${reward.active === false ? html`<span class="meta">${t("rewards.inactive")}</span>` : nothing}
      </span>
      <span class="points">★ ${reward.cost}</span>
      ${reward.active !== false ? this.renderRedeem(reward) : nothing}
      ${this.isAdmin
        ? html`<button class="text" @click=${() =>
              this.replica.put("rewards", reward.id, { active: reward.active === false })}>
              ${reward.active === false ? t("rewards.show") : t("rewards.hide")}</button>
            <button class="icon" aria-label=${t("rewards.delete")} @click=${() =>
              this.replica.delete("rewards", reward.id)}>×</button>`
        : nothing}
    </li>
    ${this.picking === reward.id
      ? html`<li class="chooser">
          ${this.renderPictures(reward.icon, (icon) => {
            if (icon !== (reward.icon || null)) this.replica.put("rewards", reward.id, { icon });
          })}
        </li>`
      : nothing}
    ${this.redeeming === reward.id
      ? html`<li class="chooser">
          ${this.members().map((m) => {
            const available = balance(this.replica, m.id) - reserved(this.replica, m.id);
            return html`<button class="chip" ?disabled=${available < reward.cost}
              @click=${() => this.redeem(reward, m.id)}>
              ${avatar(m)} ${m.name} (${available})
            </button>`;
          })}
          <button class="icon" @click=${() => (this.redeeming = undefined)}>×</button>
        </li>`
      : nothing}`;
  }

  /** The picture of a reward (or the one being added); tap to choose another (admins). */
  private pictureSlot(id: string, icon: string | null) {
    const t = this.localize;
    return html`<button type="button" class="picture-slot ${icon ? "" : "empty"}"
      aria-label=${t("pictures.choose")} title=${t("pictures.choose")}
      aria-expanded=${this.picking === id ? "true" : "false"}
      @click=${() => (this.picking = this.picking === id ? undefined : id)}>${icon ? shown(icon) : "+"}</button>`;
  }

  private renderPictures(current: string | null, pick: (icon: string | null) => void) {
    const t = this.localize;
    return pictureGrid({
      pictures: pictureChoices(REWARD_PICTURES, current),
      current,
      none: t("pictures.none"),
      label: t("pictures.picture"),
      pick: (icon) => {
        this.picking = undefined;
        pick(icon);
      },
    });
  }

  private renderRedeem(reward: Reward) {
    const t = this.localize;
    if (this.isAdult) {
      return html`<button class="text" @click=${() => (this.redeeming = reward.id)}>
        ${t("rewards.redeem_for")}</button>`;
    }
    if (!this.me) return nothing;
    const available = balance(this.replica, this.me) - reserved(this.replica, this.me);
    return html`<button class="text" ?disabled=${available < reward.cost}
      title=${available < reward.cost ? t("rewards.not_enough") : ""}
      @click=${() => this.redeem(reward, this.me!)}>${t("rewards.ask")}</button>`;
  }

  private renderRequests() {
    const t = this.localize;
    const requests = this.replica
      .list("redemptions")
      .filter((r) => r.status === "requested" && (this.isAdult || r.member_id === this.me));
    if (!requests.length) return nothing;
    return html`<section class="card requests">
      <h2>${t("approvals.title")}</h2>
      <ul>
        ${requests.map(
          (r) => html`<li>
            ${avatar(this.replica.get("members", r.member_id))}
            <span class="body">${t("approvals.redemption", {
              member: memberName(this.replica, r.member_id),
              reward: this.replica.get("rewards", r.reward_id)?.title ?? "?",
            })}</span>
            <span class="points">★ ${r.cost ?? "?"}</span>
            ${this.isAdult
              ? html`<button class="text" @click=${() =>
                    this.replica.put("redemptions", r.id, { status: "approved" })}>
                    ${t("approvals.approve")}</button>
                  <button class="text danger" @click=${() =>
                    this.replica.put("redemptions", r.id, { status: "rejected" })}>
                    ${t("approvals.reject")}</button>`
              : html`<button class="text" @click=${() =>
                  this.replica.put("redemptions", r.id, { status: "cancelled" })}>
                  ${t("rewards.cancel")}</button>`}
          </li>`,
        )}
      </ul>
    </section>`;
  }

  private renderAdjust() {
    const t = this.localize;
    return html`<section class="card">
      <h2>${t("rewards.adjust")}</h2>
      <form class="add" @submit=${this.adjust}>
        <select name="member" required>
          ${this.members().map((m) => html`<option value=${m.id}>${m.name}</option>`)}
        </select>
        <input name="delta" type="number" required min="-100000" max="100000" class="cost"
          placeholder=${t("rewards.delta")} />
        <input name="note" maxlength="200" placeholder=${t("rewards.note")} />
        <button class="primary" type="submit">${t("common.save")}</button>
      </form>
    </section>`;
  }

  private renderHistory() {
    const t = this.localize;
    const entries = this.replica
      .list("points")
      .filter((p) => this.isAdult || p.member_id === this.me)
      .sort((a, b) => b.created_at.localeCompare(a.created_at))
      .slice(0, 30);
    if (!entries.length) return nothing;
    return html`<details class="card">
      <summary><h2>${t("rewards.history")}</h2></summary>
      <ul>
        ${entries.map((p) => {
          const what =
            p.reason === "task" || p.reason === "reversal"
              ? this.replica.get("tasks", this.replica.get("completions", p.ref_id ?? "")?.task_id ?? "")
                  ?.title
              : p.reason === "reward"
                ? this.replica.get("rewards", this.replica.get("redemptions", p.ref_id ?? "")?.reward_id ?? "")
                    ?.title
                : p.note;
          return html`<li>
            ${avatar(this.replica.get("members", p.member_id))}
            <span class="body">
              <span class="title">${t(`ledger.${p.reason}`)}${what ? `: ${what}` : ""}</span>
              <span class="meta">${new Date(p.created_at).toLocaleString()}</span>
            </span>
            <span class="delta ${p.delta < 0 ? "minus" : ""}">${p.delta > 0 ? "+" : ""}${p.delta}</span>
          </li>`;
        })}
      </ul>
    </details>`;
  }

  private redeem(reward: Reward, memberId: string) {
    this.redeeming = undefined;
    this.replica.create("redemptions", { reward_id: reward.id, member_id: memberId });
    if (!this.isAdult) this.message = this.localize("rewards.requested");
  }

  private addReward(e: Event) {
    e.preventDefault();
    const form = e.target as HTMLFormElement;
    const data = new FormData(form);
    const title = String(data.get("title") ?? "").trim();
    const cost = Math.floor(Number(data.get("cost")));
    if (!title || !(cost > 0)) return;
    const position = Math.max(0, ...this.rewards().map((r) => r.position ?? 0)) + 1;
    this.replica.create("rewards", { title, cost, icon: this.newIcon, active: true, position });
    form.reset();
    this.newIcon = null;
    if (this.picking === "new") this.picking = undefined;
  }

  private async adjust(e: Event) {
    e.preventDefault();
    const form = e.target as HTMLFormElement;
    const data = new FormData(form);
    const delta = Math.trunc(Number(data.get("delta")));
    if (!delta) return;
    await this.admin!.adjustPoints(
      String(data.get("member")),
      delta,
      String(data.get("note") ?? "") || undefined,
    );
    form.reset();
  }

  static override styles = [
    sharedStyles,
    avatarStyles,
    pictureStyles,
    css`
      .balances {
        display: flex;
        flex-wrap: wrap;
        gap: 16px;
        margin-top: 12px;
      }
      .balance {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 4px;
        min-width: 80px;
      }
      .balance .points {
        font-size: 1em;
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
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
        flex-wrap: wrap;
      }
      li:last-child {
        border-bottom: none;
      }
      li.inactive .title {
        color: var(--secondary-text-color, #727272);
      }
      li.chooser {
        gap: 6px;
        padding: 8px;
        border-radius: 8px;
        background: var(--secondary-background-color, #f5f5f5);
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
      button[disabled] {
        opacity: 0.4;
        cursor: default;
      }
      .body {
        flex: 1;
        display: flex;
        flex-direction: column;
        /* on a narrow phone the buttons move to a line of their own */
        min-width: 7em;
      }
      .meta {
        color: var(--secondary-text-color, #727272);
        font-size: 0.85em;
      }
      .delta {
        font-weight: 600;
        color: var(--success-color, #43a047);
      }
      .delta.minus {
        color: var(--error-color, #db4437);
      }
      .add {
        display: flex;
        gap: 8px;
        margin-top: 12px;
        flex-wrap: wrap;
      }
      .add input:not(.cost) {
        flex: 1;
        min-width: 5em;
      }
      .add .cost {
        width: 7em;
      }
      .add .picture-grid {
        flex-basis: 100%;
      }
      .requests {
        border-color: var(--warning-color, #ffa600);
        border-width: 2px;
      }
      .message {
        padding: 8px 12px;
        border-radius: 8px;
        background: var(--secondary-background-color, #f5f5f5);
      }
      details summary {
        cursor: pointer;
        list-style: none;
      }
      details summary h2 {
        display: inline;
      }
    `,
  ];
}

define("hubbub-rewards-view", HubbubRewardsView);
