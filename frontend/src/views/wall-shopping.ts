import { css, html, LitElement, nothing } from "lit";
import { styleMap } from "lit/directives/style-map.js";

import { avatar } from "../components/avatar";
import { aisleName, aisleOf, AISLES, byAisle, chosenAisle } from "../data/aisles";
import { define } from "../components/define";
import { Hold } from "../components/hold";
import { avatarStyles, sharedStyles } from "../components/styles";
import type { HaWall } from "../data/ha-transport";
import type { Replica } from "../data/replica";
import { addedBy, openNames, QUICK_ITEMS, quickItemFor, quickName } from "../data/shopping";
import type { Fields, Member, ShoppingItem, ShoppingList } from "../data/types";
import type { Localize } from "../localize";

/**
 * The wall's shopping tab, as on the ESP32 display: everything left to buy, a
 * tap ticks it off, and "+" shows pictures of things a family buys often (a
 * child who cannot read yet taps the banana) with a field for everything else.
 * The list comes in the order of the shop, group by group; holding an item
 * changes, moves to another group or deletes it. Anyone may, as on the display.
 * Before adding, whoever it is taps their face (children press every
 * button, so each item says who put it there); no PIN, it is a name, not a
 * right. Fires `toast` (detail: text) after adding.
 */
export class HubbubWallShopping extends LitElement {
  static override properties = {
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    listId: { attribute: false },
    wall: { attribute: false },
    memberId: { attribute: false },
    picking: { state: true },
    adder: { state: true },
    added: { state: true },
    editing: { state: true },
    aisle: { state: true },
    sure: { state: true },
  };

  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  /** the list chosen (the wall settings' list at first) */
  declare listId: string | undefined;
  declare wall: HaWall;
  /** who tapped their name on the overview, if anyone: asked first when adding */
  declare memberId: string | undefined;
  declare picking: boolean;
  /** who is adding, once they tapped their face on the sheet */
  declare adder: string | undefined;
  /** names put on the list from this sheet, ticked before Home Assistant's change arrives */
  declare added: Set<string>;
  declare editing: ShoppingItem | undefined;
  /** the group shown in the sheet that changes an item, and whether someone tapped one */
  declare aisle: string;
  private aisleChosen = false;
  declare sure: boolean;

  private hold = new Hold();

  constructor() {
    super();
    this.picking = false;
    this.sure = false;
    this.added = new Set();
  }

  private members(): Member[] {
    return this.replica.list("members").sort((a, b) => a.created_at.localeCompare(b.created_at));
  }

  private lists(): ShoppingList[] {
    return this.replica
      .list("shopping_lists")
      .sort((a, b) => (a.position ?? 0) - (b.position ?? 0) || a.created_at.localeCompare(b.created_at));
  }

  private current(lists: ShoppingList[]): ShoppingList | undefined {
    return lists.find((l) => l.id === this.listId) ?? lists[0];
  }

  override render() {
    const t = this.localize;
    const lists = this.lists();
    const list = this.current(lists);
    if (!list) return html`<p class="empty">${t("meals.no_list")}</p>`;
    const items = this.replica.list("shopping_items").filter((i) => i.list_id === list.id && !i.checked);
    const groups = byAisle(
      items,
      (a, b) => (a.position ?? 0) - (b.position ?? 0) || a.created_at.localeCompare(b.created_at),
    );
    const lang = t("wall.lang");
    return html`
      ${lists.length > 1
        ? html`<div class="lists" role="tablist">
            ${lists.map(
              (l) => html`<button role="tab" aria-selected=${l.id === list.id ? "true" : "false"}
                class=${l.id === list.id ? "active" : ""} @click=${() => (this.listId = l.id)}>${l.name}</button>`,
            )}
          </div>`
        : html`<h2>${list.name}</h2>`}
      ${items.length === 0 ? html`<p class="empty">${t("wall.list_empty")}</p>` : nothing}
      <ul class="items">
        ${groups.map(
          (group) => html`${groups.length > 1
              ? html`<li class="aisle-head"><span aria-hidden="true">${group.aisle.emoji}</span>
                  ${aisleName(group.aisle, lang)}</li>`
              : nothing}
            ${group.items.map((item) => this.renderItem(item))}`,
        )}
      </ul>
      ${items.length ? html`<p class="hint">${t("wall.hold_hint")}</p>` : nothing}
      <button class="fab" aria-label=${t("wall.add")} @click=${() => this.openPicker()}>+</button>
      ${this.picking ? this.renderPicker(list) : nothing}
      ${this.editing ? this.renderEditor(this.editing) : nothing}
    `;
  }

  private renderItem(item: ShoppingItem) {
    const t = this.localize;
    const picture = quickItemFor(item.name);
    const by = addedBy(this.replica, item);
    return html`<li>
      <button class="item"
        @pointerdown=${(e: PointerEvent) => this.hold.down(e, () => this.edit(item))}
        @pointermove=${this.hold.move} @pointerup=${this.hold.cancel} @pointercancel=${this.hold.cancel}
        @pointerleave=${this.hold.cancel} @contextmenu=${this.hold.noMenu}
        @click=${() => this.hold.consumed() || this.tick(item)}
        aria-label=${`${t("tasks.check")}: ${item.name}${by ? ` (${t("shopping.added_by", { name: by.name })})` : ""}`}>
        <span class="tick" aria-hidden="true"></span>
        <span class="picture" aria-hidden="true">${picture?.[0] ?? ""}</span>
        <span class="name">${item.name}</span>
        ${item.quantity !== null && item.quantity !== undefined
          ? html`<span class="qty">${item.quantity}${item.unit ? ` ${item.unit}` : ""}</span>`
          : nothing}
        ${by ? html`<span class="by" title=${t("shopping.added_by", { name: by.name })}>${avatar(by)}${by.name}</span>` : nothing}
      </button>
    </li>`;
  }

  private renderPicker(list: ShoppingList) {
    const t = this.localize;
    const open = openNames(this.replica, list.id);
    for (const name of this.added) open.add(name);
    const adder = this.adder ? this.replica.get("members", this.adder) : undefined;
    // nobody in the household yet: nobody to ask
    const asking = !adder && this.members().length > 0;
    return html`<div class="overlay" @click=${(e: Event) => e.target === e.currentTarget && this.closePicker()}>
      <div class="sheet" role="dialog" aria-label=${t("wall.add")}>
        <header>
          <h2>${list.name}</h2>
          <button class="close" aria-label=${t("calendar.close")} @click=${() => this.closePicker()}>×</button>
        </header>
        ${asking ? html`<p class="who-prompt">${t("wall.who_are_you")}</p>` : nothing}
        <div class="who ${adder ? "" : "big"}" role="radiogroup" aria-label=${t("wall.who_are_you")}>
          ${this.members().map(
            (m) => html`<button role="radio" class="face ${m.id === adder?.id ? "chosen" : ""}"
              aria-checked=${m.id === adder?.id ? "true" : "false"}
              style=${styleMap({ "--avatar-color": m.color ?? "#9e9e9e" })}
              @click=${() => (this.adder = m.id)}>
              ${avatar(m, adder ? "" : "large")}<span>${m.name}</span>
            </button>`,
          )}
        </div>
        ${asking ? nothing : this.renderAdding(list, open)}
      </div>
    </div>`;
  }

  private renderAdding(list: ShoppingList, open: Set<string>) {
    const t = this.localize;
    const lang = t("wall.lang");
    return html`<form class="type" @submit=${(e: Event) => this.typed(e, list)}>
          <input name="name" maxlength="120" autocomplete="off" placeholder=${t("wall.type_it")} />
          <button type="submit" class="primary">${t("wall.add")}</button>
        </form>
        <div class="quick">
          ${QUICK_ITEMS.map((item) => {
            const name = quickName(item, lang);
            const there = open.has(item[1].toLocaleLowerCase()) || open.has(item[2].toLocaleLowerCase());
            return html`<button class="quick-item ${there ? "there" : ""}" aria-pressed=${there ? "true" : "false"}
              style=${styleMap({ "--tint": item[3] })} @click=${() => this.add(list, name)}>
              <span class="emoji" aria-hidden="true">${item[0]}</span>
              <span>${name}</span>
              ${there ? html`<span class="check" aria-hidden="true">✓</span>` : nothing}
            </button>`;
          })}
        </div>`;
  }

  private renderEditor(item: ShoppingItem) {
    const t = this.localize;
    return html`<div class="overlay" @click=${(e: Event) => e.target === e.currentTarget && this.closeEditor()}>
      <form class="sheet small" role="dialog" aria-label=${t("wall.edit_item")} @submit=${(e: Event) => this.rename(e, item)}>
        <h2>${t("wall.edit_item")}</h2>
        <input name="name" required maxlength="120" autocomplete="off" .value=${item.name} />
        <div class="aisles" role="radiogroup" aria-label=${t("shopping.aisle")}>
          ${AISLES.map(
            (a) => html`<button type="button" role="radio" class="aisle ${a.id === this.aisle ? "chosen" : ""}"
              aria-checked=${a.id === this.aisle ? "true" : "false"} @click=${() => {
                this.aisle = a.id;
                this.aisleChosen = true;
              }}>
              <span aria-hidden="true">${a.emoji}</span> ${aisleName(a, t("wall.lang"))}</button>`,
          )}
        </div>
        <div class="row">
          <button type="button" class="danger ${this.sure ? "sure" : ""}" @click=${() => this.removeItem(item)}>
            ${this.sure ? t("wall.delete_sure") : t("wall.delete")}</button>
          <span class="spacer"></span>
          <button type="button" @click=${() => this.closeEditor()}>${t("common.cancel")}</button>
          <button type="submit" class="primary">${t("common.save")}</button>
        </div>
      </form>
    </div>`;
  }

  // ------------------------------------------------------------- actions

  private tick(item: ShoppingItem) {
    this.replica.put("shopping_items", item.id, { checked: true });
  }

  private openPicker() {
    // whoever tapped their name on the overview is the likely one; their face can be changed
    this.adder = this.memberId && this.replica.get("members", this.memberId) ? this.memberId : undefined;
    this.added = new Set();
    this.picking = true;
  }

  private closePicker() {
    this.picking = false;
    this.adder = undefined;
  }

  private async add(list: ShoppingList, name: string) {
    const adder = this.adder;
    if (!adder && this.members().length > 0) return;
    let detail: string;
    try {
      const { status } = await this.wall.addItem(adder, list.id, name);
      if (status !== "present") this.added = new Set(this.added).add(name.trim().toLocaleLowerCase());
      const key = status === "added" ? "wall.added" : status === "back" ? "wall.back" : "wall.present";
      detail = this.localize(key, { name: name.trim() });
    } catch (err) {
      detail = this.localize("error.rejected", { error: (err as { message?: string }).message ?? "" });
    }
    this.dispatchEvent(new CustomEvent("toast", { detail }));
  }

  private typed(e: Event, list: ShoppingList) {
    e.preventDefault();
    const input = (e.target as HTMLFormElement).elements.namedItem("name") as HTMLInputElement;
    const name = input.value.trim();
    if (!name) return;
    void this.add(list, name);
    input.value = "";
  }

  private edit(item: ShoppingItem) {
    this.sure = false;
    this.aisle = aisleOf(item);
    this.aisleChosen = false;
    this.editing = item;
  }

  private closeEditor() {
    this.editing = undefined;
    this.sure = false;
  }

  private rename(e: Event, item: ShoppingItem) {
    e.preventDefault();
    const name = String(new FormData(e.target as HTMLFormElement).get("name") ?? "").trim() || item.name;
    const fields: Fields = {};
    if (name !== item.name) fields.name = name;
    if (this.aisleChosen) {
      const category = chosenAisle(name, this.aisle);
      if (category !== (item.category ?? null)) fields.category = category;
    }
    if (Object.keys(fields).length) this.replica.put("shopping_items", item.id, fields);
    this.closeEditor();
  }

  private removeItem(item: ShoppingItem) {
    if (!this.sure) {
      this.sure = true;
      return;
    }
    this.replica.delete("shopping_items", item.id);
    this.closeEditor();
  }

  static override styles = [
    sharedStyles,
    avatarStyles,
    css`
      :host {
        display: block;
        position: relative;
        padding-bottom: 96px;
      }
      h2 {
        margin: 0 0 12px;
      }
      .lists {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        margin-bottom: 12px;
      }
      .lists button {
        min-height: 48px;
        padding: 0 20px;
        border-radius: 24px;
        border: 1px solid var(--divider-color, #e0e0e0);
        font-size: 18px;
      }
      .lists button.active {
        background: var(--primary-color, #03a9f4);
        border-color: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #fff);
      }
      ul.items {
        list-style: none;
        margin: 0;
        padding: 0;
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
        gap: 10px;
      }
      .item {
        width: 100%;
        display: flex;
        align-items: center;
        gap: 14px;
        min-height: 68px;
        padding: 0 16px;
        border-radius: 14px;
        border: 1px solid var(--divider-color, #e0e0e0);
        background: var(--ha-card-background, var(--card-background-color, #fff));
        font-size: 20px;
        text-align: left;
        user-select: none;
        -webkit-user-select: none;
      }
      .tick {
        flex: none;
        width: 34px;
        height: 34px;
        border-radius: 50%;
        border: 3px solid var(--primary-color, #03a9f4);
      }
      .item:active .tick {
        background: var(--primary-color, #03a9f4);
      }
      .picture {
        flex: none;
        width: 1.6em;
        font-size: 30px;
        text-align: center;
      }
      .name {
        flex: 1;
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .qty {
        color: var(--secondary-text-color, #727272);
      }
      .aisle-head {
        grid-column: 1 / -1;
        margin: 10px 0 -2px;
        color: var(--secondary-text-color, #727272);
        font-size: 16px;
        font-weight: 500;
        text-transform: uppercase;
        letter-spacing: 0.04em;
      }
      .aisles {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
      }
      .aisles .aisle {
        min-height: 44px;
        padding: 0 14px;
        border-radius: 22px;
        border: 1px solid var(--divider-color, #e0e0e0);
        font-size: 16px;
      }
      .aisles .aisle.chosen {
        background: var(--primary-color, #03a9f4);
        border-color: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #fff);
      }
      .by {
        flex: none;
        display: inline-flex;
        align-items: center;
        gap: 6px;
        max-width: 30%;
        color: var(--secondary-text-color, #727272);
        font-size: 15px;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .who-prompt {
        margin: 0;
        font-size: 24px;
        text-align: center;
      }
      .who {
        display: flex;
        flex-wrap: wrap;
        gap: 10px;
      }
      .who.big {
        justify-content: center;
        gap: 16px;
      }
      .face {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        min-height: 52px;
        padding: 0 16px 0 8px;
        border-radius: 26px;
        border: 2px solid var(--divider-color, #e0e0e0);
        font-size: 18px;
      }
      .face.chosen {
        border-color: var(--avatar-color);
        background: color-mix(in srgb, var(--avatar-color) 22%, transparent);
        font-weight: 600;
      }
      .who.big .face {
        flex-direction: column;
        justify-content: center;
        gap: 8px;
        width: 150px;
        padding: 16px 8px;
        border-radius: 18px;
        font-size: 20px;
      }
      .hint {
        color: var(--secondary-text-color, #727272);
        font-size: 15px;
      }
      .fab {
        position: fixed;
        right: 32px;
        bottom: 112px;
        width: 76px;
        height: 76px;
        border-radius: 50%;
        background: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #fff);
        font-size: 44px;
        line-height: 1;
        padding: 0;
        box-shadow: 0 3px 10px rgba(0, 0, 0, 0.35);
        z-index: 5;
      }
      .overlay {
        position: fixed;
        inset: 0;
        background: rgba(0, 0, 0, 0.5);
        display: flex;
        align-items: center;
        justify-content: center;
        z-index: 10;
      }
      .sheet {
        background: var(--card-background-color, #fff);
        border-radius: 20px;
        padding: 20px 24px;
        width: min(1100px, 94vw);
        max-height: 88vh;
        overflow-y: auto;
        display: flex;
        flex-direction: column;
        gap: 14px;
      }
      .sheet.small {
        width: min(520px, 94vw);
      }
      .sheet input {
        font-size: 20px;
        min-height: 36px;
      }
      .close {
        font-size: 32px;
        width: 56px;
        height: 56px;
      }
      .type {
        display: flex;
        gap: 10px;
      }
      .type input {
        flex: 1;
      }
      .type button,
      .row button {
        min-height: 52px;
        padding: 0 24px;
        font-size: 18px;
      }
      .quick {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(118px, 1fr));
        gap: 10px;
      }
      .quick-item {
        position: relative;
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 4px;
        padding: 12px 4px;
        min-height: 108px;
        border-radius: 16px;
        border: 2px solid color-mix(in srgb, var(--tint) 55%, transparent);
        background: color-mix(in srgb, var(--tint) 14%, transparent);
        font-size: 16px;
      }
      .quick-item .emoji {
        font-size: 44px;
        line-height: 1.1;
      }
      .quick-item.there {
        border-color: #43a047;
        border-width: 3px;
      }
      .quick-item .check {
        position: absolute;
        top: 6px;
        right: 8px;
        width: 26px;
        height: 26px;
        border-radius: 50%;
        background: #43a047;
        color: #fff;
        font-size: 16px;
        line-height: 26px;
      }
      .row {
        display: flex;
        align-items: center;
        gap: 10px;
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

define("hubbub-wall-shopping", HubbubWallShopping);
