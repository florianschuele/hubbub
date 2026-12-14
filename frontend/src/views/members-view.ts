import { css, html, LitElement, nothing } from "lit";
import { define } from "../components/define";

import type { HaAdmin, HaUser } from "../data/ha-transport";
import type { Replica } from "../data/replica";
import type { Member } from "../data/types";
import type { Localize } from "../localize";
import { sharedStyles } from "../components/styles";

const PALETTE = ["#3f88c5", "#e94f37", "#44af69", "#f6ae2d", "#8e5ea2", "#2ec4b6", "#ff6f91"];

/** Household members; editable by HA admins only. */
export class HubbubMembersView extends LitElement {
  static override properties = {
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    isAdmin: { type: Boolean },
    users: { attribute: false },
    currentMemberId: { attribute: false },
    admin: { attribute: false },
  };

  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  declare isAdmin: boolean;
  declare users: HaUser[];
  declare currentMemberId: string | null;
  declare admin: HaAdmin | undefined;

  constructor() {
    super();
    this.users = [];
    this.isAdmin = false;
    this.currentMemberId = null;
  }

  override render() {
    const t = this.localize;
    const members = this.replica
      .list("members")
      .sort((a, b) => Number(a.kind === "child") - Number(b.kind === "child") ||
        a.name.localeCompare(b.name));
    return html`
      ${this.isAdmin ? nothing : html`<p class="empty">${t("members.admin_only")}</p>`}
      <div class="grid">${members.map((m) => this.renderMember(m))}</div>
      ${this.isAdmin ? this.renderAdd(members.length) : nothing}
      ${this.isAdmin ? html`<p class="empty">${t("members.pin_hint")}</p>` : nothing}
    `;
  }

  private async setPin(member: Member) {
    const pin = prompt(this.localize("members.pin_prompt", { name: member.name }))?.trim();
    if (!pin) return;
    if (!/^[0-9]{4,8}$/.test(pin)) {
      alert(this.localize("members.pin_prompt", { name: member.name }));
      return;
    }
    await this.admin!.setPin(member.id, pin);
  }

  private renderMember(member: Member) {
    const t = this.localize;
    const disabled = !this.isAdmin;
    const set = (fields: Record<string, unknown>) =>
      this.replica.put("members", member.id, fields);
    const value = (e: Event) => (e.target as HTMLInputElement).value;
    return html`
      <section class="card member" style="--member-color: ${member.color ?? "#9e9e9e"}">
        <header>
          <span class="avatar" aria-hidden="true">${member.name.slice(0, 1).toUpperCase()}</span>
          <h2>
            ${member.name}
            ${member.id === this.currentMemberId
              ? html`<small>(${t("members.you")})</small>`
              : nothing}
          </h2>
        </header>
        <label>
          ${t("members.name")}
          <input .value=${member.name} ?disabled=${disabled} maxlength="60" required
            @change=${(e: Event) => value(e).trim() && set({ name: value(e).trim() })} />
        </label>
        <label>
          ${t("members.kind")}
          <select ?disabled=${disabled} @change=${(e: Event) => set({ kind: value(e) })}>
            <option value="adult" ?selected=${member.kind === "adult"}>${t("members.adult")}</option>
            <option value="child" ?selected=${member.kind === "child"}>${t("members.child")}</option>
          </select>
        </label>
        <label>
          ${t("members.color")}
          <input type="color" .value=${member.color ?? "#9e9e9e"} ?disabled=${disabled}
            @change=${(e: Event) => set({ color: value(e) })} />
        </label>
        <label>
          ${t("members.birthday")}
          <input type="date" .value=${member.birthday ?? ""} ?disabled=${disabled}
            @change=${(e: Event) => set({ birthday: value(e) || null })} />
        </label>
        ${member.kind === "adult"
          ? html`<label>
              ${t("members.ha_user")}
              <select ?disabled=${disabled}
                @change=${(e: Event) => set({ ha_user_id: value(e) || null })}>
                <option value="">${t("members.no_user")}</option>
                ${this.userOptions(member)}
              </select>
            </label>`
          : nothing}
        ${this.isAdmin && this.admin
          ? html`<div class="pin">
              <span>${t("members.pin")}: ${member.has_pin ? "●●●●" : "–"}</span>
              <button class="text" @click=${() => this.setPin(member)}>
                ${t("members.set_pin")}</button>
              ${member.has_pin
                ? html`<button class="text" @click=${() => this.admin!.setPin(member.id, null)}>
                    ${t("members.clear_pin")}</button>`
                : nothing}
            </div>`
          : nothing}
        ${this.isAdmin
          ? html`<button class="text danger" @click=${() => this.removeMember(member)}>
              ${t("members.delete")}
            </button>`
          : nothing}
      </section>
    `;
  }

  private userOptions(member: Member) {
    const users = [...this.users];
    if (member.ha_user_id && !users.some((u) => u.id === member.ha_user_id)) {
      users.push({ id: member.ha_user_id, name: member.ha_user_id, is_admin: false });
    }
    return users.map(
      (u) => html`<option value=${u.id} ?selected=${u.id === member.ha_user_id}>${u.name}</option>`,
    );
  }

  private renderAdd(count: number) {
    const t = this.localize;
    return html`
      <form class="card add" @submit=${(e: Event) => this.add(e, count)}>
        <h2>${t("members.add")}</h2>
        <input name="name" placeholder=${t("members.name")} maxlength="60" required />
        <select name="kind" aria-label=${t("members.kind")}>
          <option value="adult">${t("members.adult")}</option>
          <option value="child">${t("members.child")}</option>
        </select>
        <button class="primary" type="submit">${t("common.save")}</button>
      </form>
    `;
  }

  private add(e: Event, count: number) {
    e.preventDefault();
    const form = e.target as HTMLFormElement;
    const data = new FormData(form);
    const name = data.get("name")?.toString().trim();
    if (!name) return;
    this.replica.create("members", {
      name,
      kind: data.get("kind")?.toString() ?? "adult",
      color: PALETTE[count % PALETTE.length],
    });
    form.reset();
  }

  private removeMember(member: Member) {
    if (confirm(this.localize("members.confirm_delete", { name: member.name }))) {
      this.replica.delete("members", member.id);
    }
  }

  static override styles = [
    sharedStyles,
    css`
      .grid {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
        gap: 16px;
      }
      .pin {
        display: flex;
        align-items: center;
        gap: 4px;
        flex-wrap: wrap;
        margin: 4px 0;
      }
      .member {
        display: flex;
        flex-direction: column;
        gap: 10px;
        border-top: 4px solid var(--member-color);
        margin: 0;
      }
      .member header {
        justify-content: flex-start;
      }
      .avatar {
        width: 40px;
        height: 40px;
        border-radius: 50%;
        background: var(--member-color);
        color: #fff;
        display: grid;
        place-items: center;
        font-weight: 600;
        font-size: 1.2em;
      }
      small {
        color: var(--secondary-text-color);
        font-weight: normal;
        font-size: 0.75em;
      }
      label {
        display: flex;
        flex-direction: column;
        gap: 4px;
        font-size: 0.85em;
        color: var(--secondary-text-color);
      }
      label input,
      label select {
        color: var(--primary-text-color);
        font-size: 1rem;
      }
      input[type="color"] {
        padding: 2px;
        height: 36px;
      }
      .add {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        align-items: center;
        margin-top: 16px;
      }
      .add h2 {
        width: 100%;
      }
      .add input {
        flex: 1;
        min-width: 10em;
      }
    `,
  ];
}

define("hubbub-members-view", HubbubMembersView);
