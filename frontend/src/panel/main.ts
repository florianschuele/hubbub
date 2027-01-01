/**
 * The Hubbub panel in Home Assistant's sidebar. HA creates <hubbub-panel> and
 * sets `hass`, `narrow` and `panel` on it.
 */

import { css, html, LitElement, nothing } from "lit";
import { define } from "../components/define";

import {
  HaAdmin,
  type HaConnection,
  HaTransport,
  type HaUser,
  HaHome,
  HaWall,
  type HubbubInfo,
} from "../data/ha-transport";
import { Replica, type RejectedOp } from "../data/replica";
import { SyncEngine } from "../data/sync-engine";
import { localizer, type Localize } from "../localize";
import { sharedStyles } from "../components/styles";
import "../views/calendar-view";
import type { HaCalendar } from "../views/calendar-view";
import "../views/devices-view";
import "../views/hof-view";
import "../views/meals-view";
import "../views/members-view";
import "../views/rewards-view";
import "../views/shopping-view";
import "../views/tasks-view";
import "../views/today-view";
import type { HaWeatherEntity } from "../views/today-view";
import "../views/wall-view";
import type { IcsDrafts } from "../data/ics-import";

interface Hass {
  connection: HaConnection;
  language?: string;
  locale?: { language?: string };
  states?: Record<string, { entity_id: string; attributes: Record<string, unknown> }>;
  entities?: Record<string, { platform?: string }>;
}

type Tab =
  | "today"
  | "tasks"
  | "calendar"
  | "meals"
  | "shopping"
  | "rewards"
  | "hof"
  | "members"
  | "devices";

interface Route {
  prefix: string;
  path: string;
}

export class HubbubPanel extends LitElement {
  static override properties = {
    hass: { attribute: false },
    narrow: { type: Boolean },
    route: { attribute: false },
    tab: { state: true },
    info: { state: true },
    users: { state: true },
    error: { state: true },
    revision: { state: true },
  };

  declare hass: Hass | undefined;
  declare narrow: boolean;
  declare route: Route | undefined;
  declare tab: Tab;
  declare info: HubbubInfo | undefined;
  declare users: HaUser[];
  declare error: string | undefined;
  declare revision: number;

  private replica?: Replica;
  private engine?: SyncEngine;
  private readIcs?: (text: string) => Promise<IcsDrafts>;
  private admin?: HaAdmin;
  private wall?: HaWall;
  private home?: HaHome;
  private localize: Localize = localizer(undefined);
  private connected = false;

  constructor() {
    super();
    this.tab = (localStorage.getItem("hubbub.tab") as Tab | null) ?? "today";
    this.users = [];
    this.revision = 0;
    this.narrow = false;
  }

  override willUpdate(changed: Map<string, unknown>) {
    if (changed.has("hass") && this.hass) {
      this.localize = localizer(this.hass.locale?.language ?? this.hass.language);
      if (!this.replica) void this.startSync();
    }
  }

  override connectedCallback() {
    super.connectedCallback();
    this.connected = true;
    if (this.hass && !this.replica) void this.startSync();
  }

  override disconnectedCallback() {
    super.disconnectedCallback();
    this.connected = false;
    this.engine?.stop();
    this.engine = undefined;
    this.replica = undefined;
  }

  private async startSync() {
    if (!this.hass || !this.connected) return;
    const transport = new HaTransport(this.hass.connection);
    this.readIcs = (text: string) => transport.readIcs(text);
    this.admin = new HaAdmin(this.hass.connection);
    this.wall = new HaWall(this.hass.connection);
    this.home = new HaHome(this.hass.connection);
    const replica = new Replica();
    this.replica = replica;
    replica.addEventListener("change", () => this.revision++);
    replica.addEventListener("rejected", (e) => {
      const [first] = (e as CustomEvent<RejectedOp[]>).detail;
      this.error = this.localize("error.rejected", { error: first.error });
    });
    try {
      this.info = await transport.info();
    } catch {
      this.error = this.localize("error.not_loaded");
      return;
    }
    const engine = new SyncEngine(replica, transport);
    this.engine = engine;
    engine.addEventListener("status", () => this.requestUpdate());
    await engine.start();
    if (this.info.is_admin) {
      this.users = await transport.users().catch(() => []);
    }
  }

  private get wallMode(): boolean {
    return this.route?.path?.startsWith("/wall") ?? false;
  }

  private navigate(path: string) {
    window.history.pushState(null, "", `${this.route?.prefix ?? "/hubbub"}${path}`);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }

  private selectTab(tab: Tab) {
    this.tab = tab;
    localStorage.setItem("hubbub.tab", tab);
  }

  override render() {
    if (this.wallMode) {
      return this.replica && this.info && this.wall
        ? html`<hubbub-wall-view .replica=${this.replica} .localize=${this.localize}
            .revision=${this.revision} .wall=${this.wall} .home=${this.home}
            .householdName=${this.info.household_name} .status=${this.engine?.status ?? "idle"}
            @exit=${() => this.navigate("")}></hubbub-wall-view>`
        : nothing;
    }
    const t = this.localize;
    const status = this.engine?.status ?? "syncing";
    return html`
      <div class="toolbar">
        <ha-menu-button .hass=${this.hass} .narrow=${this.narrow}></ha-menu-button>
        <h1>${this.info?.household_name ?? "Hubbub"}</h1>
        <button class="wall-button" @click=${() => this.navigate("/wall")}>
          ${t("tab.wall")}</button>
        <span class="status ${status}" title=${t(`sync.${status}`)} role="status"
          aria-label=${t(`sync.${status}`)}></span>
      </div>
      <nav role="tablist">
        ${this.tabs().map(
          (tab) => html`<button role="tab" aria-selected=${this.tab === tab}
              class=${this.tab === tab ? "active" : ""} @click=${() => this.selectTab(tab)}>
              ${t(`tab.${tab}`)}
            </button>`,
        )}
      </nav>
      ${this.error
        ? html`<div class="error" role="alert">
            ${this.error}
            <button class="icon" @click=${() => (this.error = undefined)}>×</button>
          </div>`
        : nothing}
      <main>${this.replica && this.info ? this.renderTab() : nothing}</main>
    `;
  }

  private tabs(): Tab[] {
    // the Hof is a module: there for everyone once it is on, and for an admin to switch it on
    const hof = this.replica?.offers("hof") || this.info?.is_admin;
    const tabs: Tab[] = ["today", "tasks", "calendar", "meals", "shopping", "rewards"];
    if (hof) tabs.push("hof");
    tabs.push("members");
    return this.info?.is_admin ? [...tabs, "devices"] : tabs;
  }

  /** Calendars in Home Assistant that can be shown in Hubbub (not Hubbub's own). */
  private haCalendars(): HaCalendar[] {
    return this.haEntities("calendar");
  }

  /** Entities of a domain in Home Assistant, except Hubbub's own. */
  private haEntities(domain: string): HaWeatherEntity[] {
    const own = (id: string) => this.hass?.entities?.[id]?.platform === "hubbub";
    return Object.values(this.hass?.states ?? {})
      .filter((s) => s.entity_id.startsWith(`${domain}.`) && !own(s.entity_id))
      .map((s) => ({
        entity_id: s.entity_id,
        name: String(s.attributes.friendly_name ?? s.entity_id),
      }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }

  private renderTab() {
    const tab = this.tabs().includes(this.tab) ? this.tab : "today";
    switch (tab) {
      case "today":
        return html`<hubbub-today-view .replica=${this.replica} .localize=${this.localize}
          .revision=${this.revision} .me=${this.info!.member_id} .isAdmin=${this.info!.is_admin}
          .admin=${this.admin} .weatherEntities=${this.haEntities("weather")}
          @hubbub-open=${(e: CustomEvent<string>) => e.detail === "hof" && this.selectTab("hof")}></hubbub-today-view>`;
      case "tasks":
        return html`<hubbub-tasks-view .replica=${this.replica} .localize=${this.localize}
          .revision=${this.revision} .me=${this.info!.member_id}
          .isAdult=${this.info!.is_adult}></hubbub-tasks-view>`;
      case "calendar":
        return html`<hubbub-calendar-view .replica=${this.replica} .localize=${this.localize}
          .revision=${this.revision} .me=${this.info!.member_id} .isAdmin=${this.info!.is_admin}
          .haCalendars=${this.haCalendars()} .admin=${this.admin}
          .readIcs=${this.readIcs}></hubbub-calendar-view>`;
      case "rewards":
        return html`<hubbub-rewards-view .replica=${this.replica} .localize=${this.localize}
          .revision=${this.revision} .me=${this.info!.member_id} .isAdult=${this.info!.is_adult}
          .isAdmin=${this.info!.is_admin} .admin=${this.admin}></hubbub-rewards-view>`;
      case "meals":
        return html`<hubbub-meals-view .replica=${this.replica} .localize=${this.localize}
          .revision=${this.revision}></hubbub-meals-view>`;
      case "shopping":
        return html`<hubbub-shopping-view .replica=${this.replica} .localize=${this.localize}
          .revision=${this.revision}
          .admin=${this.info!.is_admin ? this.admin : undefined}></hubbub-shopping-view>`;
      case "hof":
        return this.renderHof();
      case "members":
        return html`<hubbub-members-view .replica=${this.replica} .localize=${this.localize}
          .revision=${this.revision} .isAdmin=${this.info!.is_admin} .users=${this.users}
          .admin=${this.admin}
          .currentMemberId=${this.info!.member_id}></hubbub-members-view>`;
      case "devices":
        return html`<hubbub-devices-view .admin=${this.admin} .replica=${this.replica}
          .localize=${this.localize} .revision=${this.revision}></hubbub-devices-view>`;
    }
  }

  private async setHof(on: boolean) {
    if (!on && !confirm(this.localize("hof.confirm_turn_off"))) return;
    try {
      // the server tells every client to ask again; the tab follows
      await this.admin?.setModules(on ? ["hof"] : []);
    } catch (err) {
      this.error = this.localize("error.rejected", { error: (err as { message?: string }).message ?? "" });
    }
  }

  private renderHof() {
    const t = this.localize;
    if (!this.replica!.offers("hof")) {
      return html`<section class="card module">
        <h2>${t("hof.off_title")}</h2>
        <p>${t("hof.off_text")}</p>
        <button class="primary" @click=${() => this.setHof(true)}>${t("hof.turn_on")}</button>
      </section>`;
    }
    return html`<hubbub-hof-view .replica=${this.replica} .localize=${this.localize}
        .revision=${this.revision} .me=${this.info!.member_id}
        .isAdult=${this.info!.is_adult}></hubbub-hof-view>
      ${this.info!.is_admin
        ? html`<button class="text module-off" @click=${() => this.setHof(false)}>${t("hof.turn_off")}</button>`
        : nothing}`;
  }

  static override styles = [
    sharedStyles,
    css`
      :host {
        background: var(--primary-background-color, #fafafa);
      }
      .module {
        max-width: 560px;
      }
      .module p {
        color: var(--secondary-text-color, #727272);
        line-height: 1.5;
      }
      .module-off {
        margin-top: 24px;
        color: var(--secondary-text-color, #727272);
      }
      :host {
        min-height: 100vh;
      }
      .toolbar {
        display: flex;
        align-items: center;
        gap: 8px;
        height: var(--header-height, 56px);
        padding: 0 12px;
        background: var(--app-header-background-color, var(--primary-color, #03a9f4));
        color: var(--app-header-text-color, #fff);
      }
      h1 {
        flex: 1;
        margin: 0;
        font-size: 20px;
        font-weight: 400;
      }
      .wall-button {
        color: inherit;
        border: 1px solid currentColor;
        border-radius: 18px;
        min-height: 32px;
        opacity: 0.85;
      }
      .status {
        width: 10px;
        height: 10px;
        border-radius: 50%;
        margin-right: 8px;
        background: var(--success-color, #43a047);
      }
      .status.syncing {
        background: var(--warning-color, #ffa600);
      }
      .status.offline {
        background: var(--error-color, #db4437);
      }
      nav {
        display: flex;
        gap: 4px;
        padding: 0 12px;
        background: var(--app-header-background-color, var(--primary-color, #03a9f4));
      }
      nav button {
        color: var(--app-header-text-color, #fff);
        opacity: 0.75;
        border-radius: 0;
        border-bottom: 2px solid transparent;
        min-height: 44px;
      }
      nav button.active {
        opacity: 1;
        border-bottom-color: currentColor;
      }
      main {
        padding: 16px;
        max-width: 1000px;
        margin: 0 auto;
      }
      .error {
        margin: 16px;
        padding: 8px 12px;
        border-radius: 8px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        background: var(--error-color, #db4437);
        color: #fff;
      }
      .error button {
        color: inherit;
      }
    `,
  ];
}

define("hubbub-panel", HubbubPanel);
