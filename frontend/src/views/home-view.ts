import { css, html, LitElement, nothing } from "lit";
import { define } from "../components/define";

import { byArea, type HomeApi, type HomeThing, isHeating, stepTarget } from "../data/home";
import type { Localize } from "../localize";
import { sharedStyles } from "../components/styles";

export type Part = "lights" | "heating";

/** How long after the last tap on − or + the temperature goes out. */
const SEND_AFTER_MS = 1200;
/** A tapped tile shows the new state this long at most, if Home Assistant does not follow. */
const PENDING_MS = 10_000;

/**
 * Lights and switches as big tiles to tap, thermostats with − and +: what an
 * admin picked for the phones. Shown on every paired device, children's too.
 */
export class HubbubHomeView extends LitElement {
  static override properties = {
    api: { attribute: false },
    things: { attribute: false },
    localize: { attribute: false },
    only: { attribute: false },
    wide: { type: Boolean, reflect: true },
    showing: { state: true },
    switched: { state: true },
    wanted: { state: true },
    error: { state: true },
  };

  declare api: HomeApi;
  declare things: HomeThing[];
  declare localize: Localize;
  /** one part only, without the switch between them (the wall has a tab for each) */
  declare only: Part | undefined;
  /** a big screen: the rooms side by side, bigger tiles */
  declare wide: boolean;
  declare showing: Part;
  /** tapped, not yet confirmed: shown so until Home Assistant agrees */
  declare switched: Record<string, boolean>;
  /** setpoints tapped in, sent a moment after the last tap */
  declare wanted: Record<string, number>;
  declare error: string | undefined;

  private timers = new Map<string, ReturnType<typeof setTimeout>>();

  constructor() {
    super();
    this.things = [];
    this.wide = false;
    this.switched = {};
    this.wanted = {};
    this.showing = localStorage.getItem("hubbub.app.home") === "heating" ? "heating" : "lights";
  }

  override disconnectedCallback() {
    super.disconnectedCallback();
    // a temperature still waiting goes out now rather than never
    for (const [id, timer] of this.timers) {
      clearTimeout(timer);
      void this.sendTemperature(id);
    }
    this.timers.clear();
  }

  override willUpdate(changed: Map<string, unknown>) {
    if (!changed.has("things")) return;
    // what Home Assistant now says wins
    const switched = { ...this.switched };
    for (const thing of this.things) {
      if (thing.id in switched && thing.on === switched[thing.id]) delete switched[thing.id];
    }
    this.switched = switched;
  }

  override render() {
    const t = this.localize;
    const lights = this.things.filter((thing) => !isHeating(thing));
    const heating = this.things.filter(isHeating);
    const part: Part = this.only ?? (!heating.length ? "lights" : !lights.length ? "heating" : this.showing);
    return html`
      ${lights.length && heating.length && !this.only
        ? html`<div class="parts" role="tablist">
            ${(["lights", "heating"] as Part[]).map(
              (p) => html`<button role="tab" aria-selected=${part === p ? "true" : "false"}
                class=${part === p ? "active" : ""} @click=${() => this.choose(p)}>
                <span aria-hidden="true">${p === "lights" ? "💡" : "🌡️"}</span>
                ${t(p === "lights" ? "home.lights" : "home.heating")}
              </button>`,
            )}
          </div>`
        : nothing}
      ${this.error
        ? html`<p class="error" role="alert" @click=${() => (this.error = undefined)}>${this.error}</p>`
        : nothing}
      ${byArea(part === "lights" ? lights : heating).map(
        ([area, things]) => html`<section>
          <h3>${area ?? t("home.no_area")}</h3>
          ${part === "lights"
            ? html`<div class="tiles">${things.map((thing) => this.renderTile(thing))}</div>`
            : html`<div class="rows">
                  ${things.filter((thing) => thing.kind === "climate").map((thing) => this.renderThermostat(thing))}
                </div>
                ${things.some((thing) => thing.kind !== "climate")
                  ? html`<div class="tiles with-heating">
                      ${things.filter((thing) => thing.kind !== "climate").map((thing) => this.renderTile(thing))}
                    </div>`
                  : nothing}`}
        </section>`,
      )}
    `;
  }

  private renderTile(thing: HomeThing) {
    const t = this.localize;
    const on = this.switched[thing.id] ?? thing.on ?? false;
    const state = !thing.reachable ? t("home.unreachable") : on ? t("home.on") : t("home.off");
    return html`<button class="tile ${thing.kind} ${on ? "on" : ""}" ?disabled=${!thing.reachable}
      aria-pressed=${on ? "true" : "false"} @click=${() => void this.toggle(thing, !on)}>
      <span class="symbol" aria-hidden="true">${thing.kind === "light" ? "💡" : "🔌"}</span>
      <span class="name">${thing.name}</span>
      <span class="state">${state}</span>
    </button>`;
  }

  private renderThermostat(thing: HomeThing) {
    const t = this.localize;
    const target = this.wanted[thing.id] ?? thing.target;
    const heats = thing.action === "heating";
    const settable = thing.reachable && typeof target === "number";
    return html`<div class="thermostat ${thing.reachable ? "" : "unreachable"}">
      <div class="about">
        <span class="name">${thing.name}</span>
        <span class="now ${heats ? "heats" : ""}">
          ${thing.reachable
            ? html`<span aria-hidden="true">🌡️</span> ${this.degrees(thing.current)}
                ${heats ? html`<span class="small">${t("home.heats")}</span>` : nothing}`
            : t("home.unreachable")}
        </span>
      </div>
      ${settable
        ? html`<button class="round" aria-label=${t("home.cooler")}
              @click=${() => this.step(thing, target, -1)}>−</button>
            <span class="target ${thing.id in this.wanted ? "pending" : ""}">${this.degrees(target)}</span>
            <button class="round" aria-label=${t("home.warmer")}
              @click=${() => this.step(thing, target, 1)}>+</button>`
        : nothing}
    </div>`;
  }

  private degrees(value: number | null | undefined): string {
    if (typeof value !== "number") return "–";
    return `${value.toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}°`;
  }

  private choose(part: Part) {
    this.showing = part;
    localStorage.setItem("hubbub.app.home", part);
  }

  private async toggle(thing: HomeThing, on: boolean) {
    this.switched = { ...this.switched, [thing.id]: on };
    this.error = undefined;
    setTimeout(() => {
      if (this.switched[thing.id] !== on) return;
      const { [thing.id]: _, ...rest } = this.switched;
      this.switched = rest;
    }, PENDING_MS);
    try {
      this.publish(await this.api.switchTo(thing.id, on));
    } catch (err) {
      const { [thing.id]: _, ...rest } = this.switched;
      this.switched = rest;
      this.error = this.localize("home.failed", { error: errorMessage(err) });
    }
  }

  private step(thing: HomeThing, from: number, direction: 1 | -1) {
    this.wanted = { ...this.wanted, [thing.id]: stepTarget(thing, from, direction) };
    clearTimeout(this.timers.get(thing.id));
    this.timers.set(
      thing.id,
      setTimeout(() => {
        this.timers.delete(thing.id);
        void this.sendTemperature(thing.id);
      }, SEND_AFTER_MS),
    );
  }

  private async sendTemperature(id: string) {
    const temperature = this.wanted[id];
    if (temperature === undefined) return;
    this.error = undefined;
    try {
      this.publish(await this.api.setTemperature(id, temperature));
    } catch (err) {
      this.error = this.localize("home.failed", { error: errorMessage(err) });
    } finally {
      // the next tap starts from what was sent, or what Home Assistant says
      if (this.wanted[id] === temperature) {
        const { [id]: _, ...rest } = this.wanted;
        this.wanted = rest;
      }
    }
  }

  /** New states from an answer, for the app to keep. */
  private publish(things: HomeThing[]) {
    this.dispatchEvent(new CustomEvent("home-things", { detail: things }));
  }

  static override styles = [
    sharedStyles,
    css`
      .parts {
        display: flex;
        gap: 8px;
        margin-bottom: 12px;
      }
      .parts button {
        flex: 1;
        min-height: 48px;
        border: 1px solid var(--divider-color, #e0e0e0);
        border-radius: 24px;
        font-size: 1rem;
      }
      .parts button.active {
        background: var(--primary-color, #03a9f4);
        border-color: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #fff);
      }
      h3 {
        margin: 16px 0 8px;
        font-size: 0.95rem;
        font-weight: 500;
        color: var(--secondary-text-color, #727272);
      }
      .tiles {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(104px, 1fr));
        gap: 10px;
      }
      .tile {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 4px;
        padding: 12px 6px;
        min-height: 104px;
        border: 2px solid var(--divider-color, #e0e0e0);
        border-radius: 16px;
        background: var(--ha-card-background, var(--card-background-color, #fff));
      }
      .tile .symbol {
        font-size: 1.8rem;
        filter: grayscale(1);
        opacity: 0.6;
      }
      .tile.on .symbol {
        filter: none;
        opacity: 1;
      }
      .tile.light.on {
        border-color: #f2c94c;
        background: rgba(242, 201, 76, 0.15);
      }
      .tile.switch.on {
        border-color: #43a047;
        background: rgba(67, 160, 71, 0.12);
      }
      .tile .name {
        font-weight: 500;
        max-width: 100%;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .tile .state,
      .small {
        font-size: 0.8rem;
        color: var(--secondary-text-color, #727272);
      }
      .tile:disabled {
        opacity: 0.5;
        cursor: default;
      }
      :host([wide]) {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
        gap: 4px 28px;
        align-content: start;
      }
      :host([wide]) .parts,
      :host([wide]) .error {
        grid-column: 1 / -1;
      }
      :host([wide]) .tiles {
        grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
        gap: 14px;
      }
      :host([wide]) .tile {
        min-height: 140px;
        justify-content: center;
        font-size: 1.15rem;
      }
      :host([wide]) .tile .symbol {
        font-size: 2.6rem;
      }
      :host([wide]) h3 {
        font-size: 1.05rem;
      }
      .rows {
        display: flex;
        flex-direction: column;
        gap: 10px;
      }
      .rows + .tiles {
        margin-top: 10px;
      }
      .thermostat {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 10px 12px;
        border: 1px solid var(--divider-color, #e0e0e0);
        border-radius: 16px;
        background: var(--ha-card-background, var(--card-background-color, #fff));
      }
      .thermostat.unreachable {
        opacity: 0.6;
      }
      .about {
        flex: 1;
        min-width: 0;
        display: flex;
        flex-direction: column;
      }
      .about .name {
        font-weight: 500;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .now {
        font-size: 1.3rem;
        color: var(--secondary-text-color, #727272);
      }
      .now.heats {
        color: #e8833a;
      }
      .round {
        width: 48px;
        height: 48px;
        border-radius: 50%;
        font-size: 1.5rem;
        background: var(--secondary-background-color, #f5f5f5);
        padding: 0;
      }
      .target {
        min-width: 4.2em;
        text-align: center;
        font-size: 1.3rem;
        font-variant-numeric: tabular-nums;
      }
      .target.pending {
        color: var(--primary-color, #03a9f4);
      }
      .error {
        padding: 8px 12px;
        border-radius: 8px;
        background: var(--error-color, #db4437);
        color: #fff;
      }
    `,
  ];
}

function errorMessage(err: unknown): string {
  if (err && typeof err === "object" && "message" in err) return String(err.message);
  return String(err);
}

define("hubbub-home-view", HubbubHomeView);
