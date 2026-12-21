import { css, html, LitElement, nothing } from "lit";
import { live } from "lit/directives/live.js";
import { repeat } from "lit/directives/repeat.js";
import { define } from "../components/define";

import { avatar } from "../components/avatar";
import { aisleName, aisleOf, AISLES, byAisle, chosenAisle } from "../data/aisles";
import type { Replica } from "../data/replica";
import type { HaAdmin, ShoppingSources } from "../data/ha-transport";
import { addedBy } from "../data/shopping";
import type { ShoppingItem, ShoppingList } from "../data/types";
import type { Localize } from "../localize";
import { avatarStyles, sharedStyles } from "../components/styles";

const SELECTED_KEY = "hubbub.selectedList";

const byPosition = (a: { position: number | null; created_at: string }, b: typeof a) =>
  (a.position ?? 0) - (b.position ?? 0) || a.created_at.localeCompare(b.created_at);

/**
 * Shopping lists: pick a list, add, check and remove items; each says who put
 * it there. What is left to buy comes in the order of the shop, group by group
 * (a group can be chosen per item); what is in the cart comes last. In the
 * panel an admin can pick a to-do list in Home Assistant (Alexa's, for
 * example) whose items move to the list.
 */
export class HubbubShoppingView extends LitElement {
  static override properties = {
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    selected: { state: true },
    admin: { attribute: false },
    sources: { state: true },
    sourceError: { state: true },
  };

  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  declare selected: string | undefined;
  /** only for admins in the panel */
  declare admin: HaAdmin | undefined;
  declare sources: ShoppingSources | undefined;
  declare sourceError: string | undefined;
  private recheck?: ReturnType<typeof setTimeout>;

  constructor() {
    super();
    this.selected = localStorage.getItem(SELECTED_KEY) ?? undefined;
  }

  override disconnectedCallback() {
    super.disconnectedCallback();
    clearTimeout(this.recheck);
  }

  private async loadSources() {
    try {
      this.sources = await this.admin?.shoppingSources();
    } catch {
      this.sources = undefined; // an older Hubbub, or no admin: no picker
    }
  }

  private async pickSource(listId: string, entityId: string | null) {
    if (!this.admin) return;
    this.sourceError = undefined;
    try {
      this.sources = await this.admin.selectShoppingSource(listId, entityId);
    } catch (err) {
      const error = (err as { message?: string })?.message ?? String(err);
      this.sourceError = this.localize("shopping.source.error", { error });
      await this.loadSources();
      return;
    }
    // the first look happens right after; show what it found
    clearTimeout(this.recheck);
    this.recheck = setTimeout(() => void this.loadSources(), 5000);
  }

  override updated(changed: Map<string, unknown>) {
    if (changed.has("admin") && this.admin) void this.loadSources();
    // What is saved, not what was last chosen: a select keeps a refused choice,
    // and the same select shows the next list's source after switching lists.
    const select = this.renderRoot.querySelector<HTMLSelectElement>(".source select");
    if (select && this.sources) {
      select.value = this.sources.sources[select.dataset.list ?? ""] ?? "";
    }
    if (changed.has("selected")) {
      if (this.selected) localStorage.setItem(SELECTED_KEY, this.selected);
      else localStorage.removeItem(SELECTED_KEY);
    }
  }

  private lists(): ShoppingList[] {
    return this.replica.list("shopping_lists").sort(byPosition);
  }

  private items(listId: string): ShoppingItem[] {
    return this.replica
      .list("shopping_items")
      .filter((i) => i.list_id === listId)
      .sort((a, b) => Number(!!a.checked) - Number(!!b.checked) || byPosition(a, b));
  }

  override render() {
    const t = this.localize;
    const lists = this.lists();
    const current = lists.find((l) => l.id === this.selected) ?? lists[0];
    return html`
      <div class="chips" role="tablist" aria-label=${t("shopping.lists")}>
        ${lists.map(
          (list) => html`
            <button
              role="tab"
              class="chip ${list.id === current?.id ? "active" : ""}"
              aria-selected=${list.id === current?.id}
              @click=${() => (this.selected = list.id)}
            >
              ${list.name}
              <span class="count">${this.items(list.id).filter((i) => !i.checked).length}</span>
            </button>
          `,
        )}
        <form class="inline" @submit=${this.addList}>
          <input name="name" placeholder=${t("shopping.new_list")} maxlength="60" required />
          <button class="icon" type="submit" aria-label=${t("shopping.new_list")}>+</button>
        </form>
      </div>
      ${current ? this.renderList(current) : html`<p class="empty">${t("shopping.no_lists")}</p>`}
    `;
  }

  private renderList(list: ShoppingList) {
    const t = this.localize;
    const items = this.items(list.id);
    const hasChecked = items.some((i) => i.checked);
    const groups = byAisle(
      items.filter((i) => !i.checked),
      byPosition,
    );
    const lang = t("wall.lang");
    return html`
      <section class="card">
        <header>
          <h2>${list.name}</h2>
          <div class="actions">
            <button class="text" @click=${() => this.renameList(list)}>
              ${t("shopping.rename")}
            </button>
            <button class="text danger" @click=${() => this.deleteList(list)}>
              ${t("shopping.delete_list")}
            </button>
          </div>
        </header>
        ${this.renderSource(list)}
        <form class="add" @submit=${(e: Event) => this.addItem(e, list.id)}>
          <input name="name" placeholder=${t("shopping.add_item")} maxlength="120" required
            autocomplete="off" />
          <button type="submit" class="primary">+</button>
        </form>
        ${items.length === 0 ? html`<p class="empty">${t("shopping.empty")}</p>` : nothing}
        ${groups.map(
          (group) => html`${groups.length > 1
              ? html`<h3 class="aisle-head"><span aria-hidden="true">${group.aisle.emoji}</span>
                  ${aisleName(group.aisle, lang)}</h3>`
              : nothing}
            <ul>
              ${this.renderItems(group.items)}
            </ul>`,
        )}
        ${hasChecked
          ? html`<h3 class="aisle-head">${t("shopping.checked")}</h3>
              <ul>
                ${this.renderItems(items.filter((i) => i.checked))}
              </ul>`
          : nothing}
        ${hasChecked
          ? html`<button class="text" @click=${() => this.clearChecked(items)}>
              ${t("shopping.clear_checked")}
            </button>`
          : nothing}
      </section>
    `;
  }

  /** Where the list takes items from (admins in the panel). */
  private renderSource(list: ShoppingList) {
    const sources = this.sources;
    if (!this.admin || !sources) return nothing;
    const t = this.localize;
    const current = sources.sources[list.id] ?? "";
    // a to-do list that feeds another shopping list is not offered here
    const taken = new Set(
      Object.entries(sources.sources)
        .filter(([listId]) => listId !== list.id)
        .map(([, entityId]) => entityId),
    );
    const problem = sources.problems[list.id];
    return html`<div class="source">
      <label>${t("shopping.source")}
        <select data-list=${list.id} @change=${(e: Event) =>
          void this.pickSource(list.id, (e.target as HTMLSelectElement).value || null)}>
          <option value="" ?selected=${!current}>${t("shopping.source_none")}</option>
          ${sources.candidates
            .filter((c) => !taken.has(c.entity_id))
            .map(
              (c) => html`<option value=${c.entity_id} ?selected=${c.entity_id === current}>
                ${c.name}</option>`,
            )}
        </select>
      </label>
      ${current ? html`<p class="hint">${t("shopping.source_hint")}</p>` : nothing}
      ${current && problem
        ? html`<p class="problem" role="status">${t(`shopping.source.${problem}`)}</p>`
        : nothing}
      ${this.sourceError ? html`<p class="problem" role="alert">${this.sourceError}</p>` : nothing}
    </div>`;
  }

  /**
   * Each row belongs to its item: a row that took over the next item when one
   * above it left would keep what was tapped in it (the tick, the group).
   */
  private renderItems(items: ShoppingItem[]) {
    return repeat(items, (item) => item.id, (item) => this.renderItem(item));
  }

  private renderItem(item: ShoppingItem) {
    const amount =
      item.quantity != null ? `${item.quantity}${item.unit ? " " + item.unit : ""}` : "";
    const by = addedBy(this.replica, item);
    const aisle = aisleOf(item);
    const lang = this.localize("wall.lang");
    return html`
      <li class=${item.checked ? "checked" : ""}>
        <label>
          <input
            type="checkbox"
            .checked=${live(!!item.checked)}
            @change=${(e: Event) =>
              this.replica.put("shopping_items", item.id, {
                checked: (e.target as HTMLInputElement).checked,
              })}
          />
          <span class="name">${item.name}</span>
          ${amount ? html`<span class="amount">${amount}</span>` : nothing}
          ${by
            ? html`<span class="by" title=${this.localize("shopping.added_by", { name: by.name })}>
                ${avatar(by)}<span class="by-name">${by.name}</span>
              </span>`
            : nothing}
        </label>
        ${item.checked
          ? nothing
          : html`<span class="aisle" title=${this.localize("shopping.aisle")}>
              <span aria-hidden="true">${AISLES.find((a) => a.id === aisle)?.emoji}</span>
              <select aria-label=${this.localize("shopping.aisle")} .value=${live(aisle)}
                @change=${(e: Event) =>
                  this.replica.put("shopping_items", item.id, {
                    category: chosenAisle(item.name, (e.target as HTMLSelectElement).value),
                  })}>
                ${AISLES.map(
                  (a) => html`<option value=${a.id} ?selected=${a.id === aisle}>${a.emoji} ${aisleName(a, lang)}</option>`,
                )}
              </select>
            </span>`}
        <button
          class="icon"
          aria-label=${this.localize("shopping.delete_item")}
          @click=${() => this.replica.delete("shopping_items", item.id)}
        >
          ×
        </button>
      </li>
    `;
  }

  private addList(e: Event) {
    e.preventDefault();
    const form = e.target as HTMLFormElement;
    const name = new FormData(form).get("name")?.toString().trim();
    if (!name) return;
    const position = Math.max(0, ...this.lists().map((l) => l.position ?? 0)) + 1;
    this.selected = this.replica.create("shopping_lists", { name, position });
    form.reset();
  }

  private addItem(e: Event, listId: string) {
    e.preventDefault();
    const form = e.target as HTMLFormElement;
    const parsed = parseItem(new FormData(form).get("name")?.toString() ?? "");
    if (!parsed) return;
    const position = Math.max(0, ...this.items(listId).map((i) => i.position ?? 0)) + 1;
    this.replica.create("shopping_items", { list_id: listId, position, checked: false, ...parsed });
    form.reset();
  }

  private renameList(list: ShoppingList) {
    const name = prompt(this.localize("shopping.list_name"), list.name)?.trim();
    if (name && name !== list.name) this.replica.put("shopping_lists", list.id, { name });
  }

  private deleteList(list: ShoppingList) {
    if (confirm(this.localize("shopping.confirm_delete", { name: list.name }))) {
      this.replica.delete("shopping_lists", list.id);
      this.selected = undefined;
    }
  }

  private clearChecked(items: ShoppingItem[]) {
    for (const item of items) if (item.checked) this.replica.delete("shopping_items", item.id);
  }

  static override styles = [
    sharedStyles,
    avatarStyles,
    css`
      .chips {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        align-items: center;
        margin-bottom: 16px;
      }
      .chip .count {
        margin-left: 6px;
        opacity: 0.7;
        font-size: 0.85em;
      }
      .inline {
        display: flex;
        gap: 4px;
      }
      .inline input {
        width: 9em;
      }
      .source {
        margin: 4px 0 8px;
        color: var(--secondary-text-color);
        font-size: 0.9em;
      }
      .source label {
        display: flex;
        align-items: center;
        gap: 8px;
        flex-wrap: wrap;
      }
      .source p {
        margin: 4px 0 0;
      }
      .source .problem {
        color: var(--warning-color, #ffa600);
      }
      .add {
        display: flex;
        gap: 8px;
        margin: 8px 0 12px;
      }
      .add input {
        flex: 1;
      }
      ul {
        list-style: none;
        margin: 0;
        padding: 0;
      }
      li {
        display: flex;
        align-items: center;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
        min-height: 44px;
      }
      li label {
        flex: 1;
        display: flex;
        align-items: center;
        gap: 12px;
        cursor: pointer;
        padding: 6px 0;
      }
      li input[type="checkbox"] {
        width: 20px;
        height: 20px;
        accent-color: var(--primary-color);
      }
      li.checked .name {
        text-decoration: line-through;
        color: var(--secondary-text-color);
      }
      .amount {
        color: var(--secondary-text-color);
        font-size: 0.9em;
      }
      .by {
        margin-left: auto;
        display: inline-flex;
        align-items: center;
        gap: 6px;
        min-width: 0;
        color: var(--secondary-text-color);
        font-size: 0.85em;
      }
      .by .avatar {
        width: 22px;
        height: 22px;
        font-size: 10px;
      }
      .by-name {
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        max-width: 7em;
      }
      li.checked .by {
        opacity: 0.6;
      }
      .aisle-head {
        margin: 14px 0 2px;
        font-size: 0.85em;
        font-weight: 500;
        color: var(--secondary-text-color);
        text-transform: uppercase;
        letter-spacing: 0.04em;
      }
      /* the group's picture; tapped, the phone's own list of groups (an unseen select on top) */
      .aisle {
        position: relative;
        flex: none;
        width: 1.8em;
        text-align: center;
        font-size: 1.1em;
        opacity: 0.75;
      }
      .aisle select {
        position: absolute;
        inset: 0;
        width: 100%;
        opacity: 0;
        cursor: pointer;
      }
      .aisle:focus-within {
        opacity: 1;
        outline: 2px solid var(--primary-color);
        border-radius: 4px;
      }
    `,
  ];
}

/** "2 kg Flour", "Milk 2", "3x Apples" → name, quantity, unit. */
export function parseItem(input: string): { name: string; quantity?: number; unit?: string } | null {
  const text = input.trim();
  if (!text) return null;
  const leading = text.match(/^(\d+(?:[.,]\d+)?)\s*(x|kg|g|l|ml|pcs|stk|pck)?\.?\s+(.+)$/i);
  if (leading) {
    const unit = leading[2] && leading[2].toLowerCase() !== "x" ? leading[2] : undefined;
    return { name: leading[3], quantity: Number(leading[1].replace(",", ".")), unit };
  }
  const trailing = text.match(/^(.+?)\s+(\d+(?:[.,]\d+)?)\s*(kg|g|l|ml)?$/i);
  if (trailing) {
    return {
      name: trailing[1],
      quantity: Number(trailing[2].replace(",", ".")),
      unit: trailing[3] || undefined,
    };
  }
  return { name: text };
}

define("hubbub-shopping-view", HubbubShoppingView);
