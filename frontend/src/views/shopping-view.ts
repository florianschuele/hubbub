import { css, html, LitElement, nothing } from "lit";
import { live } from "lit/directives/live.js";
import { repeat } from "lit/directives/repeat.js";
import { define } from "../components/define";

import { avatar } from "../components/avatar";
import { aisleName, aisleOf, AISLES, byAisle, chosenAisle } from "../data/aisles";
import type { Replica } from "../data/replica";
import type { HaAdmin, ShoppingSources } from "../data/ha-transport";
import { addedBy, QUICK_ITEMS, quickName } from "../data/shopping";
import type { ShoppingItem, ShoppingList } from "../data/types";
import type { Localize } from "../localize";
import { avatarStyles, sharedStyles } from "../components/styles";

const SELECTED_KEY = "hubbub.selectedList";
const SUGGESTIONS = 8;
/** how far a row is swiped to the left to remove it, and how long "Undo" stays */
const SWIPE_REMOVE = 90;
const UNDO_MS = 6000;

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
    docked: { type: Boolean, reflect: true },
    menuOpen: { state: true },
    cartOpen: { state: true },
    removed: { state: true },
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
  /** in the phone app: the field for new items sits at the bottom, above the tabs */
  declare docked: boolean;
  declare menuOpen: boolean;
  declare cartOpen: boolean;
  /** the item removed last, while it can be brought back */
  declare removed: ShoppingItem | undefined;
  private recheck?: ReturnType<typeof setTimeout>;
  private forget?: ReturnType<typeof setTimeout>;
  private drag?: { row: HTMLElement; x: number; y: number; dx: number };

  constructor() {
    super();
    this.docked = false;
    this.menuOpen = false;
    this.cartOpen = false;
    this.selected = localStorage.getItem(SELECTED_KEY) ?? undefined;
  }

  override disconnectedCallback() {
    super.disconnectedCallback();
    clearTimeout(this.recheck);
    clearTimeout(this.forget);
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
        <button class="chip new" @click=${this.addList}>+ ${t("shopping.new_list")}</button>
      </div>
      ${current ? this.renderList(current) : html`<p class="empty">${t("shopping.no_lists")}</p>`}
      ${this.removed
        ? html`<div class="snack" role="status">
            <span>${t("shopping.removed", { name: this.removed.name })}</span>
            <button class="text" @click=${this.undoRemove}>${t("tasks.undo")}</button>
          </div>`
        : nothing}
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
    const checked = items.filter((i) => i.checked);
    const onList = new Set(items.filter((i) => !i.checked).map((i) => i.name.toLocaleLowerCase()));
    const suggestions = QUICK_ITEMS.map((q) => quickName(q, lang))
      .filter((name) => !onList.has(name.toLocaleLowerCase()))
      .slice(0, SUGGESTIONS);
    return html`
      <section class="card">
        <header>
          <h2>${list.name}</h2>
          <button class="icon" aria-label=${t("app.more")} aria-expanded=${this.menuOpen}
            @click=${() => (this.menuOpen = !this.menuOpen)}>⋮</button>
          ${this.menuOpen
            ? html`<div class="menu-backdrop" @click=${() => (this.menuOpen = false)}></div>
                <div class="menu" role="menu" @click=${() => (this.menuOpen = false)}>
                  <button role="menuitem" @click=${() => this.renameList(list)}>
                    ${t("shopping.rename")}</button>
                  <button role="menuitem" class="danger" @click=${() => this.deleteList(list)}>
                    ${t("shopping.delete_list")}</button>
                </div>`
            : nothing}
        </header>
        ${this.renderSource(list)}
        <div class="addbar">
          <div class="suggest">
            ${suggestions.map(
              (name) => html`<button class="chip" type="button"
                @click=${() => this.add(list.id, name)}>${name}</button>`,
            )}
          </div>
          <form class="add" @submit=${(e: Event) => this.addItem(e, list.id)}>
            <input name="name" placeholder=${t("shopping.add_item")} maxlength="120" required
              autocomplete="off" enterkeyhint="send" />
            <button type="submit" class="primary" aria-label=${t("shopping.add_item")}>+</button>
          </form>
        </div>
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
          ? html`<details class="cart" ?open=${this.cartOpen}
              @toggle=${(e: Event) => (this.cartOpen = (e.target as HTMLDetailsElement).open)}>
              <summary>${t("shopping.checked")} (${checked.length})</summary>
              <ul>
                ${this.renderItems(checked)}
              </ul>
              <button class="text" @click=${() => this.clearChecked(items)}>
                ${t("shopping.clear_checked")}
              </button>
            </details>`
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
      <li class=${item.checked ? "checked" : ""} @touchstart=${this.dragStart}
        @touchmove=${this.dragMove} @touchend=${() => this.dragEnd(item)}
        @touchcancel=${() => this.dragEnd()}>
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
                ${avatar(by)}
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
          class="icon remove"
          aria-label=${this.localize("shopping.delete_item")}
          @click=${() => this.removeItem(item)}
        >
          ×
        </button>
      </li>
    `;
  }

  private addList = () => {
    const name = prompt(this.localize("shopping.list_name"))?.trim().slice(0, 60);
    if (!name) return;
    const position = Math.max(0, ...this.lists().map((l) => l.position ?? 0)) + 1;
    this.selected = this.replica.create("shopping_lists", { name, position });
  };

  private addItem(e: Event, listId: string) {
    e.preventDefault();
    const form = e.target as HTMLFormElement;
    this.add(listId, new FormData(form).get("name")?.toString() ?? "");
    form.reset();
    // the keyboard stays for the next item, also after a tap on "+"
    form.querySelector("input")?.focus();
  }

  private add(listId: string, text: string) {
    const parsed = parseItem(text);
    if (!parsed) return;
    const position = Math.max(0, ...this.items(listId).map((i) => i.position ?? 0)) + 1;
    this.replica.create("shopping_items", { list_id: listId, position, checked: false, ...parsed });
  }

  /** Remove an item; for a moment it can be brought back. */
  private removeItem(item: ShoppingItem) {
    this.replica.delete("shopping_items", item.id);
    this.removed = item;
    clearTimeout(this.forget);
    this.forget = setTimeout(() => (this.removed = undefined), UNDO_MS);
  }

  private undoRemove = () => {
    const item = this.removed;
    this.removed = undefined;
    if (!item) return;
    this.replica.create("shopping_items", {
      list_id: item.list_id,
      name: item.name,
      quantity: item.quantity,
      unit: item.unit,
      note: item.note,
      category: item.category,
      checked: item.checked,
      position: item.position,
    });
  };

  // a row swiped to the left is removed; up and down the page scrolls as ever
  private dragStart = (e: TouchEvent) => {
    const touch = e.touches[0];
    this.drag =
      e.touches.length === 1 && touch
        ? { row: e.currentTarget as HTMLElement, x: touch.clientX, y: touch.clientY, dx: 0 }
        : undefined;
  };

  private dragMove = (e: TouchEvent) => {
    const drag = this.drag;
    const touch = e.touches[0];
    if (!drag || !touch) return;
    const dx = Math.min(0, touch.clientX - drag.x);
    if (!drag.dx && Math.abs(touch.clientY - drag.y) > Math.abs(dx)) {
      this.drag = undefined; // scrolling
      return;
    }
    drag.dx = dx;
    drag.row.style.transform = `translateX(${dx}px)`;
    drag.row.style.opacity = String(Math.max(0.3, 1 + dx / 300));
  };

  private dragEnd(item?: ShoppingItem) {
    const drag = this.drag;
    this.drag = undefined;
    if (!drag) return;
    drag.row.style.transform = "";
    drag.row.style.opacity = "";
    if (item && drag.dx < -SWIPE_REMOVE) this.removeItem(item);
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
        gap: 8px;
        align-items: center;
        margin: 0 -16px 12px;
        padding: 2px 16px;
        overflow-x: auto;
        scrollbar-width: none;
      }
      .chips::-webkit-scrollbar {
        display: none;
      }
      .chip {
        flex: none;
        white-space: nowrap;
      }
      .chip.new {
        color: var(--secondary-text-color);
        border-style: dashed;
      }
      header {
        position: relative;
        flex-wrap: nowrap;
      }
      .menu-backdrop {
        position: fixed;
        inset: 0;
        z-index: 19;
      }
      .menu {
        position: absolute;
        top: 36px;
        right: 0;
        z-index: 20;
        min-width: 190px;
        padding: 6px 0;
        border-radius: 12px;
        background: var(--ha-card-background, var(--card-background-color, #fff));
        border: 1px solid var(--divider-color, #e0e0e0);
        box-shadow: 0 6px 20px rgb(0 0 0 / 40%);
      }
      .menu button {
        display: block;
        width: 100%;
        min-height: 44px;
        text-align: left;
        color: inherit;
        border-radius: 0;
      }
      .menu button.danger {
        color: var(--error-color, #db4437);
      }
      .suggest {
        display: flex;
        gap: 6px;
        overflow-x: auto;
        scrollbar-width: none;
      }
      .suggest::-webkit-scrollbar {
        display: none;
      }
      .suggest .chip {
        min-height: 30px;
        font-size: 0.9em;
        color: var(--secondary-text-color);
      }
      /* in the phone app: within the thumb's reach, above the tabs */
      :host([docked]) {
        padding-bottom: 96px;
      }
      :host([docked]) .addbar {
        position: fixed;
        left: 0;
        right: 0;
        bottom: var(--hubbub-bottom-bar, 0px);
        z-index: 8;
        padding: 8px 12px;
        box-sizing: border-box;
        background: var(--ha-card-background, var(--card-background-color, #fff));
        border-top: 1px solid var(--divider-color, #e0e0e0);
      }
      :host([docked]) .add {
        margin: 8px 0 0;
      }
      :host([docked]) .add input {
        border-radius: 22px;
        padding: 10px 16px;
      }
      :host([docked]) .add .primary {
        width: 44px;
        min-height: 44px;
        padding: 0;
        border-radius: 50%;
        font-size: 1.4em;
      }
      .snack {
        position: fixed;
        left: 12px;
        right: 12px;
        bottom: calc(var(--hubbub-bottom-bar, 0px) + 12px);
        z-index: 9;
        max-width: 480px;
        margin: 0 auto;
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 6px 6px 6px 14px;
        border-radius: 10px;
        background: var(--primary-text-color, #212121);
        color: var(--primary-background-color, #fff);
        box-shadow: 0 4px 14px rgb(0 0 0 / 40%);
      }
      :host([docked]) .snack {
        bottom: calc(var(--hubbub-bottom-bar, 0px) + 116px);
      }
      .snack span {
        flex: 1;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .snack button {
        font-weight: 700;
        color: inherit;
      }
      .cart summary {
        margin: 14px 0 2px;
        min-height: 36px;
        display: flex;
        align-items: center;
        gap: 6px;
        cursor: pointer;
        list-style: none;
        font-size: 0.85em;
        font-weight: 500;
        color: var(--secondary-text-color);
        text-transform: uppercase;
        letter-spacing: 0.04em;
      }
      .cart summary::-webkit-details-marker {
        display: none;
      }
      .cart summary::before {
        content: "▸";
      }
      .cart[open] summary::before {
        content: "▾";
      }
      /* a touch screen swipes a row away; a mouse gets the button */
      @media (hover: none) {
        .remove {
          display: none;
        }
      }
      .chip .count {
        margin-left: 6px;
        opacity: 0.7;
        font-size: 0.85em;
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
        min-height: 48px;
        touch-action: pan-y;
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
