/** Lovelace cards, the full part (loaded by loader.ts when a card is shown). */

import { css, html, LitElement, nothing, type PropertyValues, type TemplateResult } from "lit";
import { styleMap } from "lit/directives/style-map.js";

import { avatar } from "../components/avatar";
import { define } from "../components/define";
import { picture } from "../components/pictures";
import { avatarStyles, pictureStyles, sharedStyles } from "../components/styles";
import { addDays, covers, dayStart, localDay } from "../data/agenda";
import { balance, candidates, defaultDoer, reserved, responsible } from "../data/chores";
import type { HaConnection } from "../data/ha-transport";
import { mealsOn, slotOf } from "../data/meals";
import type { Task } from "../data/types";
import { concerns, dueTasks, occurrencesBetween } from "../data/today";
import { hiddenCalendars } from "../data/hidden-calendars";
import { type Key, type Localize, localizer } from "../localize";
import { parseItem } from "../views/shopping-view";
import { byAisle } from "../data/aisles";
import { addedBy } from "../data/shopping";
import "../views/today-view";
import { occurrenceColor, occurrenceTitle, time } from "../views/today-view";
import { storeFor, type Store } from "./store";

interface Hass {
  connection: HaConnection;
  language?: string;
  locale?: { language?: string };
}

interface CardConfig {
  type: string;
  title?: string;
  member?: string;
  days?: number;
  upcoming?: boolean;
  list?: string;
}

abstract class HubbubCard extends LitElement {
  static override properties = {
    hass: { attribute: false },
    config: { state: true },
    revision: { state: true },
  };

  declare hass: Hass | undefined;
  declare config: CardConfig;
  declare revision: number;

  protected store?: Store;
  protected localize: Localize = localizer(undefined);
  private readonly onChange = () => this.revision++;

  constructor() {
    super();
    this.revision = 0;
    this.config = { type: "" };
  }

  setConfig(config: CardConfig) {
    this.config = config;
  }

  override willUpdate(changed: PropertyValues<this>) {
    if (changed.has("hass") && this.hass) {
      this.localize = localizer(this.hass.locale?.language ?? this.hass.language);
      const store = storeFor(this.hass.connection);
      if (store !== this.store) {
        this.store?.replica.removeEventListener("change", this.onChange);
        this.store = store;
        store.replica.addEventListener("change", this.onChange);
        void store.ready.then(() => this.revision++);
      }
    }
  }

  override disconnectedCallback() {
    super.disconnectedCallback();
    this.store?.replica.removeEventListener("change", this.onChange);
    this.store = undefined;
  }

  /** "me", a member's name, or nothing (everyone). */
  protected member(): string | null {
    const wanted = this.config.member?.trim().toLowerCase();
    if (!wanted || !this.store) return null;
    if (wanted === "me") return this.store.info?.member_id ?? null;
    return this.store.replica.list("members").find((m) => m.name.toLowerCase() === wanted)?.id ?? null;
  }

  override render() {
    const store = this.store;
    let body: TemplateResult | typeof nothing;
    if (!store) body = nothing;
    else if (store.error) body = html`<p class="empty">${this.localize("error.not_loaded")}</p>`;
    else if (!store.info) body = html`<p class="empty">…</p>`;
    else body = this.body(store);
    return html`<ha-card .header=${this.config.title ?? this.defaultTitle()}>
      <div class="card-content">${body}</div>
    </ha-card>`;
  }

  protected abstract defaultTitle(): string | undefined;
  protected abstract body(store: Store): TemplateResult;

  static override styles = [
    sharedStyles,
    avatarStyles,
    pictureStyles,
    css`
      :host {
        display: block;
      }
      .card-content {
        padding: 0 16px 16px;
      }
      ul {
        list-style: none;
        margin: 0;
        padding: 0;
      }
      li {
        display: flex;
        align-items: center;
        gap: 10px;
        min-height: 40px;
      }
      .title {
        flex: 1;
        min-width: 0;
      }
      .meta,
      .when {
        color: var(--secondary-text-color, #727272);
        font-size: 0.9em;
      }
      .when {
        min-width: 4.8em;
        font-variant-numeric: tabular-nums;
      }
      .dot {
        width: 10px;
        height: 10px;
        border-radius: 50%;
        flex: none;
      }
      .day {
        margin: 10px 0 2px;
        font-weight: 500;
        color: var(--secondary-text-color, #727272);
        font-size: 0.9em;
      }
      button.check {
        width: 36px;
        height: 36px;
        border-radius: 50%;
        border: 2px solid var(--primary-color, #03a9f4);
        color: var(--primary-color, #03a9f4);
        padding: 0;
        flex: none;
      }
      .chip {
        display: inline-flex;
        align-items: center;
        gap: 6px;
      }
    `,
  ];
}

class TodayCard extends HubbubCard {
  protected defaultTitle() {
    return undefined;
  }

  protected body(store: Store) {
    return html`<hubbub-today-view compact .replica=${store.replica} .localize=${this.localize}
      .revision=${this.revision} .me=${this.member()}></hubbub-today-view>`;
  }
}

class AgendaCard extends HubbubCard {
  protected defaultTitle() {
    return this.localize("tab.calendar");
  }

  protected body(store: Store) {
    const t = this.localize;
    const days = Math.min(Math.max(Number(this.config.days) || 5, 1), 31);
    const first = localDay(new Date());
    const member = this.member();
    const all = occurrencesBetween(store.replica, new Date(), dayStart(addDays(first, days)), hiddenCalendars()).filter((o) =>
      concerns(o, member),
    );
    const sections = Array.from({ length: days }, (_, i) => addDays(first, i))
      .map((day) => [day, all.filter((o) => covers(o, day))] as const)
      .filter(([, items]) => items.length);
    if (!sections.length) return html`<p class="empty">${t("calendar.empty")}</p>`;
    return html`${sections.map(
      ([day, items]) => html`<div class="day">${day === first
          ? t("tasks.today")
          : dayStart(day).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}</div>
        <ul>${items.map((o) => html`<li>
          <span class="dot" style=${styleMap({ background: occurrenceColor(o, store.replica) })}></span>
          <span class="when">${o.allDay ? t("calendar.all_day") : o.startDay === day ? time(o.start) : "→"}</span>
          <span class="title">${occurrenceTitle(o, t)}</span>
        </li>`)}</ul>`,
    )}`;
  }
}

class TasksCard extends HubbubCard {
  static override properties = { ...HubbubCard.properties, choosing: { state: true } };
  declare choosing: string | undefined;

  protected defaultTitle() {
    return this.localize("today.tasks");
  }

  protected body(store: Store) {
    const t = this.localize;
    const today = localDay(new Date());
    const member = this.member();
    let tasks = dueTasks(store.replica, today, member);
    if (this.config.upcoming) {
      const soon = addDays(today, 7);
      tasks = [
        ...tasks,
        ...store.replica
          .list("tasks")
          .filter((task) => !task.done && task.due && task.due > today && task.due <= soon)
          .filter((task) => !member || responsible(task, member)),
      ];
    }
    if (!tasks.length) return html`<p class="empty">${t("today.all_done")}</p>`;
    return html`<ul>${tasks.map((task) => html`<li>
        <button class="check" aria-label=${t("tasks.check")} @click=${() => this.check(store, task)}>✓</button>
        ${picture(task.icon)}
        <span class="title">${task.title}
          ${task.due && task.due < today ? html`<span class="meta">· ${t("tasks.overdue")}</span>` : nothing}
          ${task.due && task.due > today
            ? html`<span class="meta">· ${dayStart(task.due).toLocaleDateString(undefined, { weekday: "short" })}</span>`
            : nothing}</span>
        ${task.points ? html`<span class="points">★ ${task.points}</span>` : nothing}
      </li>
      ${this.choosing === task.id
        ? html`<li>${candidates(task, store.replica.list("members")).map(
            (m) => html`<button class="chip" @click=${() => this.complete(store, task, m.id)}>${avatar(m)} ${m.name}</button>`,
          )}</li>`
        : nothing}`)}</ul>`;
  }

  private check(store: Store, task: Task) {
    const doer = defaultDoer(task, this.member() ?? store.info?.member_id ?? null);
    if (doer) this.complete(store, task, doer);
    else this.choosing = this.choosing === task.id ? undefined : task.id;
  }

  private complete(store: Store, task: Task, memberId: string) {
    this.choosing = undefined;
    store.replica.create("completions", { task_id: task.id, member_id: memberId, due: task.due });
  }
}

class PointsCard extends HubbubCard {
  protected defaultTitle() {
    return this.localize("cards.points");
  }

  protected body(store: Store) {
    const members = store.replica.list("members").sort((a, b) => a.created_at.localeCompare(b.created_at));
    return html`<ul>${members.map((m) => {
      const total = balance(store.replica, m.id);
      const held = reserved(store.replica, m.id);
      return html`<li>
        ${avatar(m)}
        <span class="title">${m.name}</span>
        ${held ? html`<span class="meta">(${total - held})</span>` : nothing}
        <span class="points">★ ${total}</span>
      </li>`;
    })}</ul>`;
  }
}

class ShoppingCard extends HubbubCard {
  protected defaultTitle() {
    return this.localize("tab.shopping");
  }

  private list(store: Store) {
    const lists = store.replica.list("shopping_lists").sort((a, b) => a.created_at.localeCompare(b.created_at));
    const wanted = this.config.list?.trim().toLowerCase();
    return (wanted && lists.find((l) => l.name.toLowerCase() === wanted)) || lists[0];
  }

  protected body(store: Store) {
    const t = this.localize;
    const list = this.list(store);
    if (!list) return html`<p class="empty">${t("wall.list_empty")}</p>`;
    // in the order of the shop
    const items = byAisle(
      store.replica.list("shopping_items").filter((i) => i.list_id === list.id && !i.checked),
      (a, b) => (a.position ?? 0) - (b.position ?? 0) || a.created_at.localeCompare(b.created_at),
    ).flatMap((group) => group.items);
    return html`
      ${this.config.title === undefined ? html`<div class="day">${list.name}</div>` : nothing}
      <ul>${items.map((i) => {
        const by = addedBy(store.replica, i);
        return html`<li>
          <button class="check" aria-label=${t("tasks.check")}
            @click=${() => store.replica.put("shopping_items", i.id, { checked: true })}>✓</button>
          <span class="title">${i.name}</span>
          ${i.quantity ? html`<span class="meta">${i.quantity}${i.unit ? ` ${i.unit}` : ""}</span>` : nothing}
          ${by ? html`<span class="meta" title=${t("shopping.added_by", { name: by.name })}>${by.name}</span>` : nothing}
        </li>`;
      })}</ul>
      ${items.length ? nothing : html`<p class="empty">${t("wall.list_empty")}</p>`}
      <form @submit=${(e: Event) => {
        e.preventDefault();
        const input = (e.target as HTMLFormElement).querySelector("input")!;
        const parsed = parseItem(input.value);
        if (parsed) store.replica.create("shopping_items", { list_id: list.id, ...parsed });
        input.value = "";
      }}><input placeholder=${t("shopping.add_item")} aria-label=${t("shopping.add_item")} /></form>
    `;
  }

  static override styles = [
    ...HubbubCard.styles,
    css`
      form input {
        width: 100%;
        box-sizing: border-box;
        margin-top: 8px;
      }
    `,
  ];
}

class MealsCard extends HubbubCard {
  protected defaultTitle() {
    return this.localize("tab.meals");
  }

  protected body(store: Store) {
    const t = this.localize;
    const days = Math.min(Math.max(Number(this.config.days) || 3, 1), 14);
    const first = localDay(new Date());
    const rows = Array.from({ length: days }, (_, i) => addDays(first, i))
      .map((day) => ({ day, meals: mealsOn(store.replica, day) }))
      .filter((row) => row.meals.length);
    if (!rows.length) return html`<p class="empty">${t("meals.nothing_planned")}</p>`;
    return html`${rows.map(
      ({ day, meals }) => html`<div class="day">
          ${day === first
            ? t("tasks.today")
            : dayStart(day).toLocaleDateString(undefined, { weekday: "long" })}
        </div>
        <ul>${meals.map((meal) => {
          const cook = meal.cook ? store.replica.get("members", meal.cook) : undefined;
          return html`<li>
            <span class="when">${t(`meals.slot.${slotOf(meal)}` as Key)}</span>
            <span class="title">${meal.title}</span>
            ${cook ? avatar(cook) : nothing}
          </li>`;
        })}</ul>`,
    )}`;
  }
}

define("hubbub-today-card-impl", TodayCard);
define("hubbub-agenda-card-impl", AgendaCard);
define("hubbub-tasks-card-impl", TasksCard);
define("hubbub-points-card-impl", PointsCard);
define("hubbub-shopping-card-impl", ShoppingCard);
define("hubbub-meals-card-impl", MealsCard);
