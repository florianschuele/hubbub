import { css, html, LitElement, nothing } from "lit";
import { define } from "../components/define";
import { styleMap } from "lit/directives/style-map.js";

import { avatar } from "../components/avatar";
import { Hold } from "../components/hold";
import { picture } from "../components/pictures";
import { avatarStyles, pictureStyles, sharedStyles } from "../components/styles";
import { addDays, covers, dayStart, localDay, type Occurrence } from "../data/agenda";
import { byAisle } from "../data/aisles";
import { balance, bucket, byDue, memberName, reserved, responsible } from "../data/chores";
import type { HaError, HaHome, HaWall, WallSession } from "../data/ha-transport";
import { isHeating, type HomeThing } from "../data/home";
import { addToList, ingredients, mainMeal, mealsOn } from "../data/meals";
import { localToday } from "../data/recurrence";
import type { Replica } from "../data/replica";
import type { SyncStatus } from "../data/sync-engine";
import { occurrencesBetween, weatherOf } from "../data/today";
import { hiddenCalendars } from "../data/hidden-calendars";
import type { CalendarEvent, Fields, Meal, Member, Op, Task } from "../data/types";
import { ulid } from "../data/ulid";
import {
  burnInOffset,
  isNight,
  loadWallSettings,
  saveWallSettings,
  shouldReload,
  type WallSettings,
} from "../data/wall-settings";
import type { Localize } from "../localize";
import "./home-view";
import "./pinboard";
import "./time-grid";
import { occurrenceColor, occurrenceTitle, time, weatherBlock, weatherStyles } from "./today-view";
import "./wall-editor";
import "./wall-shopping";
import "./hof-glance";

/** After this long without a touch, the wall forgets who was using it and shows the overview. */
const IDLE_MS = 60_000;
const WAKE_MS = 2 * 60_000;
const WEEK_ITEMS_PER_DAY = 4;
const SHOPPING_ITEMS = 14;

type WallTab = "overview" | "calendar" | "shopping" | "hof" | "lights" | "heating";
type CalendarMode = "list" | "day" | "week";

const TAB_ICONS: Record<WallTab, string> = {
  overview: "🏠",
  calendar: "📅",
  shopping: "🛒",
  hof: "🌱",
  lights: "💡",
  heating: "🌡️",
};

/** What the sheet for events and tasks is open for. */
interface Editing {
  kind: "event" | "task" | "meal";
  event?: CalendarEvent;
  task?: Task;
  meal?: Meal;
  day: string;
}

/** The part of the Screen Wake Lock API we use. */
interface WakeLockSentinel {
  release(): Promise<void>;
}

/**
 * The wall tablet: everyone's day at a glance, and what the ESP32 display can
 * do, with a tab for each: the overview (tap your name, and your PIN if you
 * have one, to check off tasks and ask for rewards; parents with a PIN
 * approve), the calendar as a list or on a time grid, the shopping list with
 * pictures, and the lights and heating an admin picked. Shopping and notes
 * are free for all; adding or changing events and tasks takes an adult's PIN.
 * Changes go to Home Assistant as the member selected (events and tasks), as
 * whoever tapped their face (new shopping items) or as the tablet's own login
 * (ticking off, notes); the replica picks them up through the live nudge.
 */
export class HubbubWallView extends LitElement {
  static override properties = {
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    wall: { attribute: false },
    home: { attribute: false },
    householdName: { attribute: false },
    session: { state: true },
    adult: { state: true },
    pinFor: { state: true },
    pin: { state: true },
    pinError: { state: true },
    choosingAdult: { state: true },
    choosingKind: { state: true },
    editing: { state: true },
    cartFor: { state: true },
    toast: { state: true },
    now: { state: true },
    status: { attribute: false },
    settings: { state: true },
    showSettings: { state: true },
    wakeUntil: { state: true },
    tab: { state: true },
    calMode: { state: true },
    calDay: { state: true },
    things: { state: true },
  };

  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  declare wall: HaWall;
  declare home: HaHome | undefined;
  declare householdName: string;
  /** who tapped their name, for their tasks and rewards */
  declare session: WallSession | undefined;
  /** an adult who typed their PIN to add or change events and tasks (may be `session`) */
  declare adult: WallSession | undefined;
  declare pinFor: Member | undefined;
  declare pin: string;
  declare pinError: string | undefined;
  declare choosingAdult: boolean;
  /** the calendar's +: an event, a task or a meal? */
  declare choosingKind: boolean;
  declare editing: Editing | undefined;
  /** a meal whose ingredients go to a list, while the list is chosen */
  declare cartFor: Meal | undefined;
  declare toast: string | undefined;
  declare now: Date;
  declare status: SyncStatus;
  declare settings: WallSettings;
  declare showSettings: boolean;
  declare wakeUntil: number;
  declare tab: WallTab;
  declare calMode: CalendarMode;
  declare calDay: string;
  declare things: HomeThing[];

  private clock?: number;
  private idle?: number;
  private toastTimer?: number;
  private wakeLock?: WakeLockSentinel;
  private pinPurpose: "session" | "adult" = "session";
  private afterAdult?: () => void;
  private stopHome?: Promise<(() => Promise<void>) | undefined>;
  private hold = new Hold();
  private readonly onActivity = () => {
    this.armIdle();
    this.wakeUntil = Date.now() + WAKE_MS;
  };
  private readonly onVisibility = () => {
    if (document.visibilityState === "visible") {
      this.tick();
      void this.keepAwake();
    }
  };

  constructor() {
    super();
    this.pin = "";
    this.now = new Date();
    this.status = "idle";
    this.settings = loadWallSettings();
    this.showSettings = false;
    this.choosingAdult = false;
    this.choosingKind = false;
    this.tab = "overview";
    this.calMode = "day";
    this.calDay = localDay(this.now);
    this.things = [];
    // a fresh page respects night mode right away (it may be the nightly reload)
    this.wakeUntil = 0;
  }

  override connectedCallback() {
    super.connectedCallback();
    this.clock = window.setInterval(() => this.tick(), 15_000);
    this.addEventListener("pointerdown", this.onActivity, { capture: true });
    document.addEventListener("visibilitychange", this.onVisibility);
    void this.keepAwake();
    this.followHome();
  }

  override disconnectedCallback() {
    super.disconnectedCallback();
    clearInterval(this.clock);
    clearTimeout(this.idle);
    clearTimeout(this.toastTimer);
    this.removeEventListener("pointerdown", this.onActivity, { capture: true });
    document.removeEventListener("visibilitychange", this.onVisibility);
    void this.wakeLock?.release().catch(() => undefined);
    this.wakeLock = undefined;
    void this.stopHome?.then((stop) => stop?.()).catch(() => undefined);
    this.stopHome = undefined;
    void this.lock();
    void this.lockAdult();
  }

  override willUpdate(changed: Map<string, unknown>) {
    if (changed.has("home") && this.isConnected) this.followHome();
  }

  /** The lights and thermostats an admin picked, kept up to date (none with an older Hubbub). */
  private followHome() {
    if (!this.home || this.stopHome) return;
    this.stopHome = this.home
      .subscribe((things) => (this.things = things))
      .catch(() => undefined);
  }

  private tick() {
    this.now = new Date();
    if (shouldReload(this.now, this.settings, this.dimmed)) location.reload();
  }

  /** Keep the screen on (needs HTTPS; kiosk browsers do it themselves otherwise). */
  private async keepAwake() {
    const api = (navigator as Navigator & {
      wakeLock?: { request(type: "screen"): Promise<WakeLockSentinel> };
    }).wakeLock;
    if (!api || this.wakeLock) return;
    try {
      const sentinel = await api.request("screen");
      this.wakeLock = sentinel;
      (sentinel as unknown as EventTarget).addEventListener?.("release", () => {
        if (this.wakeLock === sentinel) this.wakeLock = undefined;
      });
    } catch {
      // not allowed (insecure context, battery saver): the kiosk browser decides
    }
  }

  private get dimmed(): boolean {
    return (
      !this.session &&
      !this.adult &&
      !this.pinFor &&
      this.tab === "overview" &&
      Date.now() > this.wakeUntil &&
      isNight(this.now, this.settings)
    );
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

  private tabs(): WallTab[] {
    const tabs: WallTab[] = ["overview", "calendar", "shopping"];
    // a module: only where the household switched it on
    if (this.replica.offers("hof")) tabs.push("hof");
    if (this.things.some((t) => !isHeating(t))) tabs.push("lights");
    if (this.things.some((t) => isHeating(t))) tabs.push("heating");
    return tabs;
  }

  override render() {
    const t = this.localize;
    if (this.dimmed) return this.renderNight();
    const weather = weatherOf(this.replica);
    const tabs = this.tabs();
    const tab = tabs.includes(this.tab) ? this.tab : "overview";
    return html`
      <header class="top">
        <div>
          <div class="time">${time(this.now)}</div>
          <div class="date">${this.now.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}</div>
        </div>
        ${weather ? html`<div class="weather-now">${weatherBlock(weather, t, 0)}</div>` : nothing}
        <div class="household">${this.householdName}</div>
        ${this.adult && !(tab === "overview" && this.session)
          ? html`<div class="adult-on">
              ${avatar(this.replica.get("members", this.adult.member_id))}
              <span>${t("wall.adult_on", { name: memberName(this.replica, this.adult.member_id) })}</span>
              <button class="primary" @click=${() => this.lockAdult()}>${t("wall.done")}</button>
            </div>`
          : nothing}
        ${this.status === "offline"
          ? html`<span class="offline" role="status" title=${t("wall.offline")}>⚠ ${t("wall.offline")}</span>`
          : nothing}
        <button class="icon" aria-label=${t("wall.settings")} @click=${() => (this.showSettings = true)}>⚙</button>
        <button class="text exit" @click=${() => this.dispatchEvent(new Event("exit"))}>
          ${t("wall.exit")}</button>
      </header>
      <main>
        ${tab === "overview" ? (this.session ? this.renderMember(this.session) : this.renderOverview()) : nothing}
        ${tab === "calendar" ? this.renderCalendar() : nothing}
        ${tab === "shopping"
          ? html`<hubbub-wall-shopping .replica=${this.replica} .localize=${this.localize}
              .revision=${this.revision} .listId=${this.settings.list} .wall=${this.wall}
              .memberId=${this.session?.member_id}
              @toast=${(e: CustomEvent<string>) => this.showToast(e.detail)}></hubbub-wall-shopping>`
          : nothing}
        ${tab === "hof"
          ? html`<hubbub-hof-glance .replica=${this.replica} .localize=${this.localize}
              .revision=${this.revision}></hubbub-hof-glance>`
          : nothing}
        ${tab === "lights" || tab === "heating"
          ? html`<hubbub-home-view class="home" wide .api=${this.home} .things=${this.things} .localize=${this.localize}
              .only=${tab} @home-things=${(e: CustomEvent<HomeThing[]>) => (this.things = e.detail)}></hubbub-home-view>`
          : nothing}
      </main>
      <nav class="tabbar" role="tablist">
        ${tabs.map(
          (name) => html`<button role="tab" aria-selected=${name === tab ? "true" : "false"}
            class=${name === tab ? "active" : ""} @click=${() => this.choose(name)}>
            <span class="tab-icon" aria-hidden="true">${TAB_ICONS[name]}</span>
            <span>${this.tabLabel(name)}</span>
          </button>`,
        )}
      </nav>
      ${this.choosingKind ? this.renderKinds() : nothing}
      ${this.choosingAdult ? this.renderAdults() : nothing}
      ${this.pinFor ? this.renderPinPad(this.pinFor) : nothing}
      ${this.editing
        ? html`<hubbub-wall-editor .kind=${this.editing.kind} .event=${this.editing.event} .task=${this.editing.task}
            .meal=${this.editing.meal} .day=${this.editing.day} .members=${this.members()} .localize=${this.localize}
            @save=${(e: CustomEvent<Fields>) => this.saveEdit(e.detail)} @delete=${() => this.deleteEdit()}
            @close=${() => (this.editing = undefined)}></hubbub-wall-editor>`
        : nothing}
      ${this.cartFor ? this.renderListChoice(this.cartFor) : nothing}
      ${this.showSettings ? this.renderSettings() : nothing}
      ${this.toast ? html`<div class="toast" role="status">${this.toast}</div>` : nothing}
    `;
  }

  private tabLabel(tab: WallTab): string {
    const t = this.localize;
    switch (tab) {
      case "overview":
        return t("wall.tab.overview");
      case "calendar":
        return t("wall.tab.calendar");
      case "shopping":
        return t("wall.tab.shopping");
      case "hof":
        return t("tab.hof");
      case "lights":
        return t("home.lights");
      case "heating":
        return t("home.heating");
    }
  }

  private choose(tab: WallTab) {
    this.tab = tab;
    if (tab === "calendar") this.calDay = localDay(this.now);
  }

  private renderNight() {
    const { x, y } = burnInOffset(this.now);
    return html`<div class="night" role="button" aria-label=${this.localize("wall.tap_to_wake")}
      @click=${() => (this.wakeUntil = Date.now() + WAKE_MS)}>
      <div class="night-clock" style=${styleMap({ transform: `translate(${x}px, ${y}px)` })}>
        <div class="time">${time(this.now)}</div>
        <div class="date">${this.now.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}</div>
      </div>
    </div>`;
  }

  // ------------------------------------------------------------ overview

  private renderOverview() {
    const t = this.localize;
    return html`
      <div class="overview">
        ${this.renderWeek()}
        <section class="people">
          <div class="people-head">
            <p class="hint">${t("wall.tap_name")}</p>
            <button class="add" aria-label=${t("wall.new_task")}
              @click=${() => this.needAdult(() => (this.editing = { kind: "task", day: localDay(this.now) }))}>
              + ${t("wall.new_task")}</button>
          </div>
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
        </section>
        <div class="side">
          ${this.renderShopping()}
          ${this.replica.supports("pinboard")
            ? html`<section class="card notes">
            <hubbub-pinboard large .replica=${this.replica} .localize=${this.localize}
              .revision=${this.revision}></hubbub-pinboard>
          </section>`
            : nothing}
        </div>
      </div>
    `;
  }

  private renderWeek() {
    const t = this.localize;
    const first = localDay(this.now);
    const all = occurrencesBetween(this.replica, dayStart(first), dayStart(addDays(first, 7)), hiddenCalendars());
    const days = Array.from({ length: 7 }, (_, i) => addDays(first, i));
    return html`<section class="card week">
      <h2>${t("wall.week")}</h2>
      ${days.map((day) => {
        const items = all.filter((o) => covers(o, day));
        const shown = day === first ? items.filter((o) => o.allDay || o.end > this.now) : items;
        const meal = mainMeal(mealsOn(this.replica, day));
        if (!shown.length && !meal && day !== first) return nothing;
        return html`<div class="week-day ${day === first ? "today" : ""}">
          <div class="label">${day === first
            ? t("tasks.today")
            : dayStart(day).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "numeric" })}</div>
          ${shown.length === 0 && !meal ? html`<div class="empty">${t("today.nothing_left")}</div>` : nothing}
          ${shown.slice(0, WEEK_ITEMS_PER_DAY).map((o) => this.renderEntry(o, day))}
          ${shown.length > WEEK_ITEMS_PER_DAY
            ? html`<div class="empty">${t("calendar.more", { n: String(shown.length - WEEK_ITEMS_PER_DAY) })}</div>`
            : nothing}
          ${meal ? this.renderMeal(meal) : nothing}
        </div>`;
      })}
    </section>`;
  }

  private renderEntry(o: Occurrence, day: string) {
    return html`<div class="entry" role="button" tabindex="0"
      @pointerdown=${(e: PointerEvent) => this.hold.down(e, () => this.holdEvent(o))}
      @pointermove=${this.hold.move} @pointerup=${this.hold.cancel} @pointercancel=${this.hold.cancel}
      @pointerleave=${this.hold.cancel} @contextmenu=${this.hold.noMenu} @click=${() => this.hold.consumed()}>
      <span class="dot" style=${styleMap({ background: occurrenceColor(o, this.replica) })}></span>
      <span class="when">${o.allDay ? "" : o.startDay === day ? time(o.start) : "→"}</span>
      <span class="what">${occurrenceTitle(o, this.localize)}</span>
    </div>`;
  }

  private renderMeal(meal: Meal) {
    const t = this.localize;
    const cart = ingredients(meal).length > 0 && this.replica.list("shopping_lists").length > 0;
    return html`<div class="entry meal" role="button" tabindex="0"
      @pointerdown=${(e: PointerEvent) => this.hold.down(e, () => this.holdMeal(meal))}
      @pointermove=${this.hold.move} @pointerup=${this.hold.cancel} @pointercancel=${this.hold.cancel}
      @pointerleave=${this.hold.cancel} @contextmenu=${this.hold.noMenu} @click=${() => this.hold.consumed()}>
      <span class="dot" aria-hidden="true"></span>
      <span class="when" aria-label=${t("meals.title")}>🍽</span>
      <span class="what">${meal.title}</span>
      ${cart
        ? html`<button class="cart" aria-label=${t("meals.to_list")} title=${t("meals.to_list")}
            @click=${(e: Event) => {
              e.stopPropagation(); // the row's click would end a hold that never was
              if (!this.hold.consumed()) this.toList(meal);
            }}>🛒</button>`
        : nothing}
    </div>`;
  }

  private renderShopping() {
    const t = this.localize;
    const lists = this.replica.list("shopping_lists").sort((a, b) => a.created_at.localeCompare(b.created_at));
    if (!lists.length) return nothing;
    const list = lists.find((l) => l.id === this.settings.list) ?? lists[0];
    // in the order of the shop
    const items = byAisle(
      this.replica.list("shopping_items").filter((i) => i.list_id === list.id && !i.checked),
      (a, b) => (a.position ?? 0) - (b.position ?? 0) || a.created_at.localeCompare(b.created_at),
    ).flatMap((group) => group.items);
    return html`<section class="card shopping" role="button" tabindex="0" @click=${() => this.choose("shopping")}>
      <h2>${t("wall.shopping")} · ${list.name}</h2>
      ${items.length === 0 ? html`<p class="empty">${t("wall.list_empty")}</p>` : nothing}
      <ul>
        ${items.slice(0, SHOPPING_ITEMS).map(
          (i) => html`<li>${i.quantity ? html`<span class="qty">${i.quantity}${i.unit ? ` ${i.unit}` : ""}</span>` : nothing}
            ${i.name}</li>`,
        )}
      </ul>
      ${items.length > SHOPPING_ITEMS
        ? html`<p class="empty">${t("wall.more_items", { n: String(items.length - SHOPPING_ITEMS) })}</p>`
        : nothing}
    </section>`;
  }

  // ------------------------------------------------------------ calendar

  private renderCalendar() {
    const t = this.localize;
    const today = localDay(this.now);
    const span = this.calMode === "day" ? 1 : 7;
    const occurrences = occurrencesBetween(
      this.replica,
      dayStart(this.calDay),
      dayStart(addDays(this.calDay, span)),
      hiddenCalendars(),
    );
    const label =
      this.calMode === "day"
        ? dayStart(this.calDay).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })
        : `${dayStart(this.calDay).toLocaleDateString(undefined, { day: "numeric", month: "short" })} – ${dayStart(
            addDays(this.calDay, 6),
          ).toLocaleDateString(undefined, { day: "numeric", month: "short" })}`;
    return html`<section class="calendar">
      <div class="cal-bar">
        <div class="modes" role="tablist">
          ${(["list", "day", "week"] as CalendarMode[]).map(
            (m) => html`<button role="tab" aria-selected=${m === this.calMode ? "true" : "false"}
              class=${m === this.calMode ? "active" : ""} @click=${() => (this.calMode = m)}>
              ${t(m === "list" ? "calendar.agenda" : m === "day" ? "calendar.day" : "calendar.week")}</button>`,
          )}
        </div>
        <button class="round" aria-label=${t("calendar.previous")} @click=${() => this.step(-1)}>‹</button>
        <button class="today ${this.calDay === today ? "active" : ""}" @click=${() => (this.calDay = today)}>
          ${t("tasks.today")}</button>
        <button class="round" aria-label=${t("calendar.next")} @click=${() => this.step(1)}>›</button>
        <span class="cal-label">${label}</span>
        <span class="hold-hint">${t("wall.hold_hint")}</span>
        <button class="fab-inline" aria-label=${t("wall.what_to_add")} @click=${() => (this.choosingKind = true)}>
          +</button>
      </div>
      ${this.calMode === "list"
        ? this.renderList(occurrences)
        : html`<hubbub-time-grid .mode=${this.calMode} .day=${this.calDay} .occurrences=${occurrences}
            .meals=${this.calMode === "day" ? mealsOn(this.replica, this.calDay) : []}
            @hold-meal=${(e: CustomEvent<Meal>) => this.holdMeal(e.detail)}
            .members=${this.members()} .colorOf=${(o: Occurrence) => occurrenceColor(o, this.replica)}
            .localize=${this.localize} .now=${this.now}
            @open-day=${(e: CustomEvent<string>) => {
              this.calMode = "day";
              this.calDay = e.detail;
            }}
            @hold=${(e: CustomEvent<Occurrence>) => this.holdEvent(e.detail)}></hubbub-time-grid>`}
    </section>`;
  }

  private step(direction: 1 | -1) {
    this.calDay = addDays(this.calDay, direction * (this.calMode === "day" ? 1 : 7));
  }

  /** The list: seven days from the one chosen, everything on them, and the meals. */
  private renderList(occurrences: Occurrence[]) {
    const t = this.localize;
    const today = localDay(this.now);
    const days = Array.from({ length: 7 }, (_, i) => addDays(this.calDay, i));
    return html`<div class="list">
      ${days.map((day) => {
        const items = occurrences.filter((o) => covers(o, day));
        const meals = mealsOn(this.replica, day);
        return html`<div class="card list-day ${day === today ? "today" : ""}">
          <div class="label">${day === today
            ? t("tasks.today")
            : dayStart(day).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}</div>
          ${!items.length && !meals.length ? html`<div class="empty">${t("wall.nothing_planned")}</div>` : nothing}
          ${items.map((o) => this.renderEntry(o, day))}
          ${meals.map((meal) => this.renderMeal(meal))}
        </div>`;
      })}
    </div>`;
  }

  /** Holding an event: change it (after an adult's PIN), if it is one Hubbub may change here. */
  private holdEvent(o: Occurrence) {
    const t = this.localize;
    if (o.kind === "external") return this.showToast(t("wall.other_calendar"));
    const event = o.event;
    if (o.kind !== "event" || !event || event.rrule || event.recurrence_of) {
      return this.showToast(t("wall.change_in_app"));
    }
    this.needAdult(() => (this.editing = { kind: "event", event, day: o.startDay }));
  }

  /** Holding a meal: change it (after an adult's PIN). Its recipe link stays. */
  private holdMeal(meal: Meal) {
    this.needAdult(() => (this.editing = { kind: "meal", meal, day: meal.date }));
  }

  /** The calendar's +: what to add, then an adult's PIN, then the sheet. */
  private renderKinds() {
    const t = this.localize;
    const today = localDay(this.now);
    const day = this.calDay < today ? today : this.calDay;
    const choose = (kind: Editing["kind"]) => {
      this.choosingKind = false;
      this.needAdult(() => (this.editing = { kind, day }));
    };
    return html`<div class="overlay" @click=${(e: Event) => e.target === e.currentTarget && (this.choosingKind = false)}>
      <div class="dialog kinds" role="dialog" aria-label=${t("wall.what_to_add")}>
        <h2>${t("wall.what_to_add")}</h2>
        <div class="kind-buttons">
          <button class="kind" @click=${() => choose("event")}><span aria-hidden="true">📅</span>${t("wall.kind_event")}</button>
          <button class="kind" @click=${() => choose("task")}><span aria-hidden="true">✅</span>${t("wall.kind_task")}</button>
          <button class="kind" @click=${() => choose("meal")}><span aria-hidden="true">🍽</span>${t("wall.kind_meal")}</button>
        </div>
        <button class="text" @click=${() => (this.choosingKind = false)}>${t("common.cancel")}</button>
      </div>
    </div>`;
  }

  private holdTask(task: Task) {
    if (task.repeat) return this.showToast(this.localize("wall.change_in_app"));
    this.needAdult(() => (this.editing = { kind: "task", task, day: task.due ?? localDay(this.now) }));
  }

  // --------------------------------------------------------------- meals

  /** A meal's ingredients to a shopping list (the list chosen first, with more than one). */
  private toList(meal: Meal, listId?: string) {
    const t = this.localize;
    const lists = this.replica.list("shopping_lists").sort((a, b) => a.created_at.localeCompare(b.created_at));
    const list = lists.find((l) => l.id === listId) ?? (lists.length === 1 ? lists[0] : undefined);
    if (!list) {
      this.cartFor = meal;
      return;
    }
    this.cartFor = undefined;
    const { added, skipped } = addToList(this.replica, meal, list.id);
    const parts = [
      ...(added ? [t("meals.added", { n: String(added), list: list.name })] : []),
      ...(skipped ? [t("meals.already_there", { n: String(skipped) })] : []),
    ];
    this.showToast(parts.join(" · "));
  }

  private renderListChoice(meal: Meal) {
    const t = this.localize;
    const lists = this.replica.list("shopping_lists").sort((a, b) => a.created_at.localeCompare(b.created_at));
    return html`<div class="overlay" @click=${(e: Event) => e.target === e.currentTarget && (this.cartFor = undefined)}>
      <div class="dialog" role="dialog" aria-label=${t("wall.pick_list")}>
        <h2>${t("wall.pick_list")}</h2>
        <p>${meal.title}</p>
        ${lists.map(
          (l) => html`<button class="primary big" @click=${() => this.toList(meal, l.id)}>${l.name}</button>`,
        )}
        <button class="text" @click=${() => (this.cartFor = undefined)}>${t("common.cancel")}</button>
      </div>
    </div>`;
  }

  // ------------------------------------------------------------ settings

  private renderSettings() {
    const t = this.localize;
    const s = this.settings;
    const update = (patch: Partial<WallSettings>) => {
      this.settings = { ...this.settings, ...patch };
      saveWallSettings(this.settings);
    };
    const lists = this.replica.list("shopping_lists");
    return html`<div class="overlay" @click=${(e: Event) => e.target === e.currentTarget && (this.showSettings = false)}>
      <div class="dialog" role="dialog" aria-label=${t("wall.settings")}>
        <h2>${t("wall.settings")}</h2>
        <label class="toggle"><input type="checkbox" name="night" .checked=${s.night}
          @change=${(e: Event) => update({ night: (e.target as HTMLInputElement).checked })} />
          ${t("wall.night")}</label>
        <div class="row">
          <label>${t("wall.night_from")} <input type="time" name="from" .value=${s.from}
            @change=${(e: Event) => update({ from: (e.target as HTMLInputElement).value || s.from })} /></label>
          <label>${t("wall.night_to")} <input type="time" name="to" .value=${s.to}
            @change=${(e: Event) => update({ to: (e.target as HTMLInputElement).value || s.to })} /></label>
        </div>
        <label class="toggle"><input type="checkbox" name="reload" .checked=${s.reload}
          @change=${(e: Event) => update({ reload: (e.target as HTMLInputElement).checked })} />
          ${t("wall.nightly_reload")}</label>
        ${lists.length > 1
          ? html`<label>${t("wall.list")}
              <select name="list" @change=${(e: Event) => update({ list: (e.target as HTMLSelectElement).value })}>
                ${lists.map((l) => html`<option value=${l.id} ?selected=${l.id === s.list}>${l.name}</option>`)}
              </select></label>`
          : nothing}
        <div class="actions">
          <button class="primary" @click=${() => (this.showSettings = false)}>${t("calendar.close")}</button>
        </div>
      </div>
    </div>`;
  }

  // -------------------------------------------------------------- member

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
      ${this.renderMyDay(session.member_id)}
      <section class="card">
        <header>
          <h2>${t("wall.your_tasks")}</h2>
          ${session.is_adult
            ? html`<button class="add" @click=${() =>
                this.needAdult(() => (this.editing = { kind: "task", day: localDay(this.now) }))}>
                + ${t("wall.new_task")}</button>`
            : nothing}
        </header>
        ${tasks.length === 0 ? html`<p class="empty">${t("wall.nothing")}</p>` : nothing}
        <ul class="tasks">
          ${tasks.map(
            (task) => html`<li
              @pointerdown=${(e: PointerEvent) => this.hold.down(e, () => this.holdTask(task))}
              @pointermove=${this.hold.move} @pointerup=${this.hold.cancel} @pointercancel=${this.hold.cancel}
              @pointerleave=${this.hold.cancel} @contextmenu=${this.hold.noMenu}>
              <button class="check" aria-label=${t("tasks.check")} @click=${() =>
                this.hold.consumed() ||
                this.act(
                  [this.put("completions", ulid(), { task_id: task.id, member_id: session.member_id, due: task.due })],
                  t("wall.great"),
                )}>✓</button>
              ${picture(task.icon)}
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
                const saved = Math.max(0, Math.min(available, r.cost));
                return html`<button class="reward" ?disabled=${asked || available < r.cost}
                  @click=${() =>
                    this.act(
                      [this.put("redemptions", ulid(), { reward_id: r.id, member_id: session.member_id })],
                      session.is_adult ? t("wall.great") : t("wall.ask_sent"),
                    )}>
                  ${picture(r.icon)}
                  <span class="title">${r.title}</span>
                  <span class="points">★ ${r.cost}</span>
                  ${asked
                    ? html`<span class="meta">${t("rewards.requested")}</span>`
                    : html`<span class="progress" aria-hidden="true">
                          <i style=${styleMap({ width: `${r.cost ? (saved / r.cost) * 100 : 100}%` })}></i></span>
                        <span class="meta">${available >= r.cost
                          ? t("wall.within_reach")
                          : t("wall.to_go", { n: String(r.cost - available) })}</span>`}
                </button>`;
              })}
            </div>
          </section>`
        : nothing}
    `;
  }

  private renderMyDay(memberId: string) {
    const day = localDay(this.now);
    const items = occurrencesBetween(this.replica, this.now, dayStart(addDays(day, 1)), hiddenCalendars()).filter(
      (o) => o.members.includes(memberId) || (o.members.length === 0 && o.kind !== "external"),
    );
    if (!items.length) return nothing;
    return html`<section class="card">
      <h2>${this.localize("wall.your_day")}</h2>
      <ul class="tasks">
        ${items.map((o) => html`<li>
          <span class="dot" style=${styleMap({ background: occurrenceColor(o, this.replica) })}></span>
          <span class="when">${o.allDay ? this.localize("calendar.all_day") : time(o.start)}</span>
          <span class="title">${occurrenceTitle(o, this.localize)}</span>
        </li>`)}
      </ul>
    </section>`;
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

  // ------------------------------------------------------------- PINs

  private renderAdults() {
    const t = this.localize;
    const adults = this.members().filter((m) => m.kind === "adult" && m.has_pin);
    return html`<div class="overlay" @click=${(e: Event) => e.target === e.currentTarget && this.cancelAdult()}>
      <div class="dialog adults" role="dialog" aria-label=${t("wall.which_adult")}>
        <h2>${t("wall.which_adult")}</h2>
        <div class="grid">
          ${adults.map(
            (m) => html`<button class="member small" @click=${() => {
              this.choosingAdult = false;
              this.askPin(m, "adult");
            }}>${avatar(m, "large")}<span class="name">${m.name}</span></button>`,
          )}
        </div>
        <button class="text" @click=${() => this.cancelAdult()}>${t("common.cancel")}</button>
      </div>
    </div>`;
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
        <div class="dots" aria-live="polite">${"●".repeat(this.pin.length) || " "}</div>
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
    if (member.has_pin) this.askPin(member, "session");
    else void this.unlock(member);
  }

  private askPin(member: Member, purpose: "session" | "adult") {
    this.pinPurpose = purpose;
    this.pin = "";
    this.pinError = undefined;
    this.pinFor = member;
  }

  private closePin() {
    if (this.pinPurpose === "adult") this.afterAdult = undefined;
    this.pinFor = undefined;
    this.pin = "";
    this.pinPurpose = "session";
  }

  /**
   * Run something only an adult may do at the wall (add or change an event or
   * a task): right away while an adult is on, else after an adult's PIN.
   */
  private needAdult(action: () => void) {
    if (!this.adult && this.session?.is_adult) this.adult = this.session;
    if (this.adult) {
      action();
      return;
    }
    const adults = this.members().filter((m) => m.kind === "adult" && m.has_pin);
    if (!adults.length) {
      this.showToast(this.localize("wall.no_adult_pin"));
      return;
    }
    this.afterAdult = action;
    if (adults.length === 1) this.askPin(adults[0], "adult");
    else this.choosingAdult = true;
  }

  private cancelAdult() {
    this.choosingAdult = false;
    this.afterAdult = undefined;
  }

  private async unlock(member: Member, pin?: string) {
    const purpose = this.pinPurpose;
    try {
      const session = await this.wall.unlock(member.id, pin);
      if (purpose === "adult") {
        const then = this.afterAdult;
        this.afterAdult = undefined;
        this.closePin();
        if (!session.is_adult) {
          await this.wall.lock(session.token).catch(() => undefined);
          this.showToast(this.localize("wall.no_adult_pin"));
          return;
        }
        this.adult = session;
        then?.();
      } else {
        this.session = session;
        this.tab = "overview";
        this.closePin();
      }
      this.armIdle();
    } catch (err) {
      const error = err as HaError;
      if (error.code === "pin_required") {
        this.askPin(member, purpose);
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
    const session = this.session;
    this.session = undefined;
    if (this.adult === session) this.adult = undefined;
    if (session) await this.wall.lock(session.token).catch(() => undefined);
  }

  private async lockAdult() {
    const adult = this.adult;
    this.adult = undefined;
    this.editing = undefined;
    if (adult && adult !== this.session) await this.wall.lock(adult.token).catch(() => undefined);
  }

  /** After a minute without a touch: nobody is on any more, and the overview shows. */
  private armIdle() {
    clearTimeout(this.idle);
    this.idle = window.setTimeout(() => {
      void this.lock();
      void this.lockAdult();
      this.cancelAdult();
      if (this.pinFor) this.closePin();
      this.cartFor = undefined;
      this.choosingKind = false;
      this.tab = "overview";
    }, IDLE_MS);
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

  /** Saves the sheet's event or task, as the adult who typed their PIN. */
  private async saveEdit(fields: Fields) {
    const editing = this.editing;
    if (!editing) return;
    const record = editing.kind === "event" ? editing.event : editing.kind === "meal" ? editing.meal : editing.task;
    if (editing.kind === "task" && editing.task && (fields.assignees as string[]).length) {
      // a changed task keeps how it is shared out (open to its people, or fixed)
      fields = { ...fields, assignment: editing.task.assignment ?? fields.assignment };
    }
    const collection = editing.kind === "event" ? "events" : editing.kind === "meal" ? "meals" : "tasks";
    if (await this.actAsAdult([this.put(collection, record?.id ?? ulid(), fields)], this.localize("wall.saved"))) {
      this.editing = undefined;
    }
  }

  private async deleteEdit() {
    const editing = this.editing;
    const record = editing?.kind === "event" ? editing.event : editing?.kind === "meal" ? editing.meal : editing?.task;
    if (!editing || !record) return;
    const op: Op = {
      id: ulid(),
      type: "delete",
      collection: editing.kind === "event" ? "events" : editing.kind === "meal" ? "meals" : "tasks",
      record_id: record.id,
    };
    if (await this.actAsAdult([op], this.localize("wall.deleted"))) this.editing = undefined;
  }

  private async actAsAdult(ops: Op[], success: string): Promise<boolean> {
    const adult = this.adult;
    if (!adult) return false;
    try {
      const { results } = await this.wall.act(adult.token, ops);
      const rejected = results.find((r) => r.status === "rejected");
      this.showToast(rejected ? this.localize("error.rejected", { error: rejected.error ?? "" }) : success);
      return !rejected;
    } catch {
      // the PIN is too long ago: ask again, the sheet stays open
      this.adult = undefined;
      if (this.session === adult) this.session = undefined;
      this.needAdult(() => undefined);
      return false;
    }
  }

  private showToast(text: string | undefined) {
    if (!text) return;
    clearTimeout(this.toastTimer);
    this.toast = text;
    this.toastTimer = window.setTimeout(() => (this.toast = undefined), 3000);
  }

  static override styles = [
    sharedStyles,
    avatarStyles,
    weatherStyles,
    pictureStyles,
    css`
      :host {
        /* full screen, over Home Assistant's sidebar and header */
        position: fixed;
        inset: 0;
        z-index: 8;
        overflow-y: auto;
        display: block;
        padding: 16px 24px 120px;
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
      .weather-now {
        font-size: 15px;
      }
      .offline {
        color: var(--error-color, #db4437);
        font-size: 16px;
      }
      .overview {
        display: grid;
        grid-template-columns: minmax(260px, 1.1fr) minmax(360px, 2fr) minmax(220px, 1fr);
        gap: 20px;
        align-items: start;
      }
      .overview > .card {
        margin: 0;
      }
      .side {
        display: flex;
        flex-direction: column;
        gap: 20px;
      }
      .side > .card {
        margin: 0;
      }
      .entry.meal .dot {
        background: transparent;
      }
      .people .hint {
        margin-top: 0;
      }
      .week h2,
      .shopping h2 {
        margin-top: 0;
      }
      .week-day {
        padding: 8px 0;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }
      .week-day:last-child {
        border-bottom: none;
      }
      .week-day .label {
        font-size: 15px;
        font-weight: 500;
        color: var(--secondary-text-color, #727272);
        margin-bottom: 4px;
      }
      .week-day.today .label {
        color: var(--primary-color, #03a9f4);
      }
      .entry {
        display: flex;
        align-items: baseline;
        gap: 8px;
        font-size: 17px;
        line-height: 1.5;
      }
      .entry .when,
      ul.tasks .when {
        flex: none;
        min-width: 4.6em;
        color: var(--secondary-text-color, #727272);
        font-variant-numeric: tabular-nums;
        font-size: 0.9em;
      }
      .entry .what {
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .dot {
        flex: none;
        width: 10px;
        height: 10px;
        border-radius: 50%;
        align-self: center;
      }
      .shopping ul {
        list-style: none;
        padding: 0;
        margin: 0;
        font-size: 18px;
        line-height: 1.8;
      }
      .shopping .qty {
        color: var(--secondary-text-color, #727272);
        margin-right: 4px;
      }
      .night {
        position: fixed;
        inset: 0;
        background: #000;
        color: #777;
        display: flex;
        align-items: center;
        justify-content: center;
        z-index: 30;
        cursor: pointer;
      }
      .night-clock {
        text-align: center;
        transition: transform 2s ease;
      }
      .night-clock .time {
        font-size: 96px;
        font-weight: 200;
        color: #888;
      }
      .night-clock .date {
        color: #555;
        font-size: 22px;
      }
      .dialog {
        background: var(--card-background-color, #fff);
        border-radius: 20px;
        padding: 24px;
        display: flex;
        flex-direction: column;
        gap: 14px;
        min-width: 360px;
        max-width: 90vw;
      }
      .dialog h2 {
        margin: 0;
      }
      .dialog label {
        display: flex;
        flex-direction: column;
        gap: 4px;
      }
      .dialog label.toggle {
        flex-direction: row;
        align-items: center;
        gap: 8px;
      }
      .dialog .row {
        display: flex;
        gap: 16px;
      }
      @media (max-width: 1100px) {
        .overview {
          grid-template-columns: 1fr 1fr;
        }
        .people {
          grid-column: 1 / -1;
          order: -1;
        }
      }
      @media (max-width: 700px) {
        .overview {
          grid-template-columns: 1fr;
        }
      }
      .exit {
        opacity: 0.6;
      }
      .hint {
        color: var(--secondary-text-color, #727272);
      }
      .grid {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
        gap: 16px;
      }
      button.member {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 8px;
        padding: 16px 12px;
        min-height: 170px;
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
      button.reward .picture {
        font-size: 2.4em;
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
        /* above the sheet for events and tasks (12): its PIN may be asked again */
        z-index: 14;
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

      /* ------------------------------------------------------------ tabs */
      .tabbar {
        position: fixed;
        left: 0;
        right: 0;
        bottom: 0;
        display: flex;
        justify-content: center;
        gap: 10px;
        padding: 10px 16px 14px;
        background: var(--card-background-color, #fff);
        border-top: 1px solid var(--divider-color, #e0e0e0);
        z-index: 6;
      }
      .tabbar button {
        flex: 1;
        max-width: 220px;
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 10px;
        min-height: 64px;
        border-radius: 32px;
        font-size: 19px;
        color: var(--secondary-text-color, #727272);
      }
      .tabbar button.active {
        background: color-mix(in srgb, var(--primary-color, #03a9f4) 18%, transparent);
        color: var(--primary-color, #03a9f4);
        font-weight: 500;
      }
      .tab-icon {
        font-size: 30px;
      }
      .adult-on {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 6px 6px 6px 10px;
        border-radius: 28px;
        border: 2px solid var(--warning-color, #ffa600);
        font-size: 16px;
      }
      .adult-on button {
        min-height: 44px;
        border-radius: 22px;
      }
      .people-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
        margin-bottom: 12px;
      }
      .people-head .hint {
        margin: 0;
      }
      button.add {
        min-height: 48px;
        padding: 0 18px;
        border-radius: 24px;
        border: 1px solid var(--divider-color, #e0e0e0);
        font-size: 17px;
      }
      .entry {
        border-radius: 6px;
        user-select: none;
        -webkit-user-select: none;
      }
      .entry .cart {
        margin-left: auto;
        min-height: 40px;
        min-width: 48px;
        font-size: 22px;
        padding: 0 8px;
      }
      .shopping {
        cursor: pointer;
      }
      ul.tasks li {
        user-select: none;
        -webkit-user-select: none;
      }
      .progress {
        width: 100%;
        height: 10px;
        border-radius: 5px;
        background: var(--secondary-background-color, #f0f0f0);
        overflow: hidden;
      }
      .progress i {
        display: block;
        height: 100%;
        background: var(--primary-color, #03a9f4);
        border-radius: 5px;
      }
      button.member.small {
        min-height: 130px;
      }
      .kind-buttons {
        display: grid;
        grid-template-columns: repeat(3, 1fr);
        gap: 14px;
      }
      button.kind {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 8px;
        min-height: 120px;
        min-width: 160px;
        border-radius: 20px;
        border: 2px solid var(--divider-color, #e0e0e0);
        font-size: 20px;
      }
      button.kind span {
        font-size: 40px;
      }
      .dialog.adults {
        min-width: min(720px, 90vw);
      }
      .dialog .big {
        min-height: 56px;
        font-size: 20px;
      }
      hubbub-home-view.home {
        font-size: 20px;
      }

      /* ----------------------------------------------------------- calendar */
      .calendar {
        display: flex;
        flex-direction: column;
        gap: 12px;
        height: calc(100dvh - 220px);
      }
      .calendar hubbub-time-grid {
        flex: 1;
        min-height: 0;
      }
      .cal-bar {
        display: flex;
        align-items: center;
        gap: 10px;
        flex-wrap: wrap;
      }
      .modes {
        display: flex;
        gap: 6px;
      }
      .modes button,
      .cal-bar .today {
        min-height: 52px;
        padding: 0 22px;
        border-radius: 26px;
        border: 1px solid var(--divider-color, #e0e0e0);
        font-size: 18px;
      }
      .modes button.active,
      .cal-bar .today.active {
        background: var(--primary-color, #03a9f4);
        border-color: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #fff);
      }
      .cal-bar .round {
        width: 52px;
        height: 52px;
        border-radius: 50%;
        font-size: 30px;
        padding: 0;
        background: var(--secondary-background-color, #f0f0f0);
      }
      .cal-label {
        font-size: 20px;
        font-weight: 500;
      }
      .hold-hint {
        flex: 1;
        text-align: right;
        color: var(--secondary-text-color, #727272);
        font-size: 15px;
      }
      .fab-inline {
        width: 60px;
        height: 60px;
        border-radius: 50%;
        background: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #fff);
        font-size: 36px;
        line-height: 1;
        padding: 0;
      }
      .list {
        flex: 1;
        min-height: 0;
        overflow-y: auto;
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(340px, 1fr));
        gap: 14px;
        align-content: start;
      }
      .list .card {
        margin: 0;
      }
      .list-day .label {
        font-weight: 500;
        color: var(--secondary-text-color, #727272);
        margin-bottom: 6px;
      }
      .list-day.today {
        border-color: var(--primary-color, #03a9f4);
      }
      .list-day.today .label {
        color: var(--primary-color, #03a9f4);
      }
    `,
  ];
}

define("hubbub-wall-view", HubbubWallView);
