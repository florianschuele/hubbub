import { css, html, LitElement, nothing } from "lit";
import { define } from "../components/define";
import { styleMap } from "lit/directives/style-map.js";

import { avatar } from "../components/avatar";
import { picture } from "../components/pictures";
import { avatarStyles, pictureStyles, sharedStyles } from "../components/styles";
import { addDays, covers, dayStart, localDay } from "../data/agenda";
import { balance, bucket, byDue, memberName, reserved, responsible } from "../data/chores";
import type { HaError, HaWall, WallSession } from "../data/ha-transport";
import { mainMeal, mealsOn } from "../data/meals";
import { localToday } from "../data/recurrence";
import type { Replica } from "../data/replica";
import type { SyncStatus } from "../data/sync-engine";
import { occurrencesBetween, weatherOf } from "../data/today";
import { hiddenCalendars } from "../data/hidden-calendars";
import type { Member, Op, Task } from "../data/types";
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
import "./pinboard";
import { occurrenceColor, occurrenceTitle, time, weatherBlock, weatherStyles } from "./today-view";

const IDLE_MS = 60_000;
const WAKE_MS = 2 * 60_000;
const WEEK_ITEMS_PER_DAY = 4;
const SHOPPING_ITEMS = 14;

/** The part of the Screen Wake Lock API we use. */
interface WakeLockSentinel {
  release(): Promise<void>;
}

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
    status: { attribute: false },
    settings: { state: true },
    showSettings: { state: true },
    wakeUntil: { state: true },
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
  declare status: SyncStatus;
  declare settings: WallSettings;
  declare showSettings: boolean;
  declare wakeUntil: number;

  private clock?: number;
  private idle?: number;
  private toastTimer?: number;
  private wakeLock?: WakeLockSentinel;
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
    // a fresh page respects night mode right away (it may be the nightly reload)
    this.wakeUntil = 0;
  }

  override connectedCallback() {
    super.connectedCallback();
    this.clock = window.setInterval(() => this.tick(), 15_000);
    this.addEventListener("pointerdown", this.onActivity, { capture: true });
    document.addEventListener("visibilitychange", this.onVisibility);
    void this.keepAwake();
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
    void this.lock();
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
    return !this.session && !this.pinFor && Date.now() > this.wakeUntil && isNight(this.now, this.settings);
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
    if (this.dimmed) return this.renderNight();
    const weather = weatherOf(this.replica);
    return html`
      <header class="top">
        <div>
          <div class="time">${time(this.now)}</div>
          <div class="date">${this.now.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}</div>
        </div>
        ${weather ? html`<div class="weather-now">${weatherBlock(weather, t, 0)}</div>` : nothing}
        <div class="household">${this.householdName}</div>
        ${this.status === "offline"
          ? html`<span class="offline" role="status" title=${t("wall.offline")}>⚠ ${t("wall.offline")}</span>`
          : nothing}
        <button class="icon" aria-label=${t("wall.settings")} @click=${() => (this.showSettings = true)}>⚙</button>
        <button class="text exit" @click=${() => this.dispatchEvent(new Event("exit"))}>
          ${t("wall.exit")}</button>
      </header>
      ${this.session ? this.renderMember(this.session) : this.renderOverview()}
      ${this.pinFor ? this.renderPinPad(this.pinFor) : nothing}
      ${this.showSettings ? this.renderSettings() : nothing}
      ${this.toast ? html`<div class="toast" role="status">${this.toast}</div>` : nothing}
    `;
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

  private renderOverview() {
    const t = this.localize;
    return html`
      <div class="overview">
        ${this.renderWeek()}
        <section class="people">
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
          ${shown.slice(0, WEEK_ITEMS_PER_DAY).map(
            (o) => html`<div class="entry">
              <span class="dot" style=${styleMap({ background: occurrenceColor(o, this.replica) })}></span>
              <span class="when">${o.allDay ? "" : o.startDay === day ? time(o.start) : "→"}</span>
              <span class="what">${occurrenceTitle(o, t)}</span>
            </div>`,
          )}
          ${shown.length > WEEK_ITEMS_PER_DAY
            ? html`<div class="empty">${t("calendar.more", { n: String(shown.length - WEEK_ITEMS_PER_DAY) })}</div>`
            : nothing}
          ${meal
            ? html`<div class="entry meal">
                <span class="dot" aria-hidden="true"></span>
                <span class="when" aria-label=${t("meals.title")}>🍽</span>
                <span class="what">${meal.title}</span>
              </div>`
            : nothing}
        </div>`;
      })}
    </section>`;
  }

  private renderShopping() {
    const t = this.localize;
    const lists = this.replica.list("shopping_lists").sort((a, b) => a.created_at.localeCompare(b.created_at));
    if (!lists.length) return nothing;
    const list = lists.find((l) => l.id === this.settings.list) ?? lists[0];
    const items = this.replica
      .list("shopping_items")
      .filter((i) => i.list_id === list.id && !i.checked)
      .sort((a, b) => (a.position ?? 0) - (b.position ?? 0) || a.created_at.localeCompare(b.created_at));
    return html`<section class="card shopping">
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
                return html`<button class="reward" ?disabled=${asked || available < r.cost}
                  @click=${() =>
                    this.act(
                      [this.put("redemptions", ulid(), { reward_id: r.id, member_id: session.member_id })],
                      session.is_adult ? t("wall.great") : t("wall.ask_sent"),
                    )}>
                  ${picture(r.icon)}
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

define("hubbub-wall-view", HubbubWallView);
