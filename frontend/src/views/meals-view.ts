import { css, html, LitElement, nothing } from "lit";
import { define } from "../components/define";

import { avatar } from "../components/avatar";
import { avatarStyles, sharedStyles } from "../components/styles";
import { addDays, dayStart } from "../data/agenda";
import { addToList, ingredients, mealsOn, SLOTS, slotOf, weekStart } from "../data/meals";
import { localToday } from "../data/recurrence";
import type { Replica } from "../data/replica";
import type { Meal, MealSlot, ShoppingList } from "../data/types";
import type { Key, Localize } from "../localize";

const LIST_KEY = "hubbub.selectedList";
// The server only accepts http(s) links; a not yet synced edit is checked here too.
const WEB_LINK = /^https?:\/\/[^\s/@]+(\/\S*)?$/i;

const byPosition = (a: ShoppingList, b: ShoppingList) =>
  (a.position ?? 0) - (b.position ?? 0) || a.created_at.localeCompare(b.created_at);

/** The week's meals; ingredients go to a shopping list with one tap. */
export class HubbubMealsView extends LitElement {
  static override properties = {
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    week: { state: true },
    editing: { state: true },
    newDay: { state: true },
    message: { state: true },
  };

  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  /** Monday of the shown week */
  declare week: string;
  /** meal id, or "new" */
  declare editing: string | undefined;
  declare newDay: string;
  declare message: string | undefined;

  private messageTimer?: number;

  constructor() {
    super();
    this.week = weekStart(localToday());
    this.newDay = localToday();
  }

  override disconnectedCallback() {
    super.disconnectedCallback();
    clearTimeout(this.messageTimer);
  }

  private lists(): ShoppingList[] {
    return this.replica.list("shopping_lists").sort(byPosition);
  }

  /** The list the shopping view shows, else the first. */
  private defaultList(): ShoppingList | undefined {
    const lists = this.lists();
    return lists.find((l) => l.id === localStorage.getItem(LIST_KEY)) ?? lists[0];
  }

  override render() {
    const t = this.localize;
    const today = localToday();
    const days = Array.from({ length: 7 }, (_, i) => addDays(this.week, i));
    const fmt: Intl.DateTimeFormatOptions = { day: "numeric", month: "short" };
    return html`
      <div class="toolbar">
        <button class="icon" aria-label=${t("meals.previous_week")}
          @click=${() => (this.week = addDays(this.week, -7))}>‹</button>
        <h2>${dayStart(days[0]).toLocaleDateString(undefined, fmt)} –
          ${dayStart(days[6]).toLocaleDateString(undefined, fmt)}</h2>
        <button class="icon" aria-label=${t("meals.next_week")}
          @click=${() => (this.week = addDays(this.week, 7))}>›</button>
        ${this.week !== weekStart(today)
          ? html`<button class="text" @click=${() => (this.week = weekStart(today))}>
              ${t("meals.this_week")}</button>`
          : nothing}
      </div>
      ${this.message ? html`<p class="message" role="status">${this.message}</p>` : nothing}
      ${this.editing ? this.renderEditor() : nothing}
      <div class="week">${days.map((day) => this.renderDay(day, today))}</div>
    `;
  }

  private renderDay(day: string, today: string) {
    const t = this.localize;
    const meals = mealsOn(this.replica, day);
    const date = dayStart(day);
    return html`<section class="card day ${day === today ? "today" : ""} ${day < today ? "past" : ""}">
      <header>
        <span class="weekday">${date.toLocaleDateString(undefined, { weekday: "long" })}</span>
        <span class="date">${date.toLocaleDateString(undefined, { day: "numeric", month: "short" })}</span>
        <button class="icon add" aria-label=${t("meals.add_on", { day: date.toLocaleDateString(undefined, { weekday: "long" }) })}
          @click=${() => this.edit("new", day)}>+</button>
      </header>
      ${meals.length
        ? html`<ul>${meals.map((meal) => this.renderMeal(meal))}</ul>`
        : html`<p class="empty">${t("meals.nothing_planned")}</p>`}
    </section>`;
  }

  private renderMeal(meal: Meal) {
    const t = this.localize;
    const cook = meal.cook ? this.replica.get("members", meal.cook) : undefined;
    const count = ingredients(meal).length;
    return html`<li>
      <button class="meal" @click=${() => this.edit(meal.id)}>
        <span class="slot">${t(`meals.slot.${slotOf(meal)}` as Key)}</span>
        <span class="title">${meal.title}</span>
      </button>
      ${cook ? html`<span title=${t("meals.cook_is", { name: cook.name })}>${avatar(cook)}</span>` : nothing}
      ${count
        ? html`<button class="icon shop" title=${t("meals.to_list")} aria-label=${t("meals.to_list")}
            @click=${() => this.shop(meal)}>🛒</button>`
        : nothing}
    </li>`;
  }

  private edit(id: string, day?: string) {
    this.editing = id;
    if (day) this.newDay = day;
    this.updateComplete.then(() =>
      this.renderRoot.querySelector<HTMLInputElement>("form.editor input[name=title]")?.focus(),
    );
  }

  private renderEditor() {
    const t = this.localize;
    const meal = this.editing === "new" ? undefined : this.replica.get("meals", this.editing!);
    const members = this.replica
      .list("members")
      .sort((a, b) => a.name.localeCompare(b.name));
    const lists = this.lists();
    const preferred = this.defaultList();
    return html`<form class="card editor" @submit=${(e: Event) => this.save(e, meal)}>
      <h2>${meal ? t("meals.edit") : t("meals.add")}</h2>
      <input name="title" required maxlength="120" placeholder=${t("meals.title")}
        .value=${meal?.title ?? ""} />
      <div class="row">
        <label>${t("meals.date")}
          <input type="date" name="date" required .value=${meal?.date ?? this.newDay} />
        </label>
        <label>${t("meals.slot")}
          <select name="slot">
            ${SLOTS.map(
              (s) => html`<option value=${s} ?selected=${(meal ? slotOf(meal) : "dinner") === s}>
                ${t(`meals.slot.${s}` as Key)}</option>`,
            )}
          </select>
        </label>
        <label>${t("meals.cook")}
          <select name="cook">
            <option value="" ?selected=${!meal?.cook}>–</option>
            ${members.map(
              (m) => html`<option value=${m.id} ?selected=${meal?.cook === m.id}>${m.name}</option>`,
            )}
          </select>
        </label>
      </div>
      <label>${t("meals.ingredients")}
        <textarea name="ingredients" rows="6" maxlength="2000"
          placeholder=${t("meals.ingredients_hint")} .value=${meal?.ingredients ?? ""}></textarea>
      </label>
      <input type="url" name="url" maxlength="500" placeholder=${t("meals.url")}
        pattern="https?://.+" .value=${meal?.url ?? ""} />
      ${meal?.url && WEB_LINK.test(meal.url)
        ? html`<a href=${meal.url} target="_blank" rel="noopener noreferrer">${t("meals.open_recipe")}</a>`
        : nothing}
      <textarea name="notes" maxlength="1000" placeholder=${t("meals.notes")}
        .value=${meal?.notes ?? ""}></textarea>
      ${meal && ingredients(meal).length && lists.length
        ? html`<div class="row shop-row">
            <select name="list" aria-label=${t("meals.list")}>
              ${lists.map(
                (l) => html`<option value=${l.id} ?selected=${l.id === preferred?.id}>${l.name}</option>`,
              )}
            </select>
            <button type="button" @click=${(e: Event) => this.shopFromEditor(e, meal)}>
              🛒 ${t("meals.to_list")}</button>
          </div>`
        : nothing}
      <div class="actions">
        ${meal
          ? html`<button type="button" class="text danger" @click=${() => this.removeMeal(meal)}>
              ${t("meals.delete")}</button>`
          : nothing}
        <span class="spacer"></span>
        <button type="button" class="text" @click=${() => (this.editing = undefined)}>
          ${t("common.cancel")}</button>
        <button type="submit" class="primary">${t("common.save")}</button>
      </div>
    </form>`;
  }

  private save(e: Event, meal: Meal | undefined) {
    e.preventDefault();
    const data = new FormData(e.target as HTMLFormElement);
    const text = (name: string) => String(data.get(name) ?? "").trim() || null;
    const fields = {
      title: text("title"),
      date: text("date"),
      slot: (text("slot") ?? "dinner") as MealSlot,
      cook: text("cook"),
      ingredients: text("ingredients"),
      url: text("url"),
      notes: text("notes"),
    };
    if (!fields.title || !fields.date) return;
    if (meal) this.replica.put("meals", meal.id, fields);
    else this.replica.create("meals", fields);
    this.week = weekStart(fields.date);
    this.editing = undefined;
  }

  private removeMeal(meal: Meal) {
    if (confirm(this.localize("meals.confirm_delete", { name: meal.title }))) {
      this.replica.delete("meals", meal.id);
      this.editing = undefined;
    }
  }

  private shopFromEditor(e: Event, meal: Meal) {
    const form = (e.target as HTMLElement).closest("form")!;
    const listId = (form.querySelector("select[name=list]") as HTMLSelectElement).value;
    const list = this.replica.get("shopping_lists", listId);
    if (list) this.addIngredients(meal, list);
  }

  private shop(meal: Meal) {
    const list = this.defaultList();
    if (list) this.addIngredients(meal, list);
    else this.say(this.localize("meals.no_list"));
  }

  private addIngredients(meal: Meal, list: ShoppingList) {
    const t = this.localize;
    const { added, skipped } = addToList(this.replica, meal, list.id);
    let text = t("meals.added", { n: String(added), list: list.name });
    if (skipped) text += ` · ${t("meals.already_there", { n: String(skipped) })}`;
    this.say(text);
  }

  private say(text: string) {
    this.message = text;
    clearTimeout(this.messageTimer);
    this.messageTimer = window.setTimeout(() => (this.message = undefined), 5000);
  }

  static override styles = [
    sharedStyles,
    avatarStyles,
    css`
      .toolbar {
        display: flex;
        align-items: center;
        gap: 8px;
        margin-bottom: 12px;
      }
      .toolbar h2 {
        margin: 0;
        font-size: 1.1rem;
      }
      .message {
        background: var(--secondary-background-color, #f2f2f2);
        border-radius: 8px;
        padding: 8px 12px;
      }
      .week {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
        gap: 12px;
      }
      .week .card {
        margin: 0;
      }
      .day header {
        display: flex;
        align-items: baseline;
        gap: 8px;
      }
      .day .weekday {
        font-weight: 600;
      }
      .day .date {
        color: var(--secondary-text-color);
        flex: 1;
      }
      .day.today {
        border-color: var(--primary-color);
        box-shadow: inset 0 3px 0 var(--primary-color);
      }
      .day.past {
        opacity: 0.7;
      }
      .day .empty {
        margin: 8px 0 0;
      }
      ul {
        list-style: none;
        margin: 8px 0 0;
        padding: 0;
        display: flex;
        flex-direction: column;
        gap: 4px;
      }
      li {
        display: flex;
        align-items: center;
        gap: 6px;
      }
      button.meal {
        flex: 1;
        min-width: 0;
        display: flex;
        flex-direction: column;
        align-items: flex-start;
        text-align: left;
        background: none;
        padding: 4px 0;
        min-height: 44px;
        justify-content: center;
      }
      .meal .slot {
        font-size: 0.75rem;
        color: var(--secondary-text-color);
        text-transform: uppercase;
        letter-spacing: 0.04em;
      }
      .meal .title {
        overflow-wrap: anywhere;
      }
      .editor {
        display: flex;
        flex-direction: column;
        gap: 10px;
        margin-bottom: 16px;
      }
      .editor label {
        display: flex;
        flex-direction: column;
        gap: 4px;
        flex: 1;
      }
      .row {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
      }
      .shop-row select {
        flex: 1;
      }
      .spacer {
        flex: 1;
      }
    `,
  ];
}

define("hubbub-meals-view", HubbubMealsView);
