import { css, html, LitElement, nothing, svg } from "lit";
import { live } from "lit/directives/live.js";
import { repeat } from "lit/directives/repeat.js";
import { define } from "../components/define";
import { encode } from "uqr";

import { type FeedApi, panelFeeds } from "../data/feeds";
import "./feeds";
import type {
  AuditEntry,
  DeviceInfo,
  GatewaySnapshot,
  HaAdmin,
  HomeCandidate,
  HomeChoice,
  NotificationTimes,
} from "../data/ha-transport";
import { homeRows, joinGroups } from "../data/home";
import type { Replica } from "../data/replica";
import type { Member } from "../data/types";
import type { Key, Localize } from "../localize";
import { sharedStyles } from "../components/styles";

/** Remote access, pairing and device management (HA admins only). */
export class HubbubDevicesView extends LitElement {
  static override properties = {
    admin: { attribute: false },
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    snapshot: { state: true },
    audit: { state: true },
    error: { state: true },
    pairingMember: { state: true },
    busy: { state: true },
    times: { state: true },
    tested: { state: true },
    home: { state: true },
    homeSearch: { state: true },
  };

  declare admin: HaAdmin;
  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  declare snapshot: GatewaySnapshot | undefined;
  declare audit: AuditEntry[];
  declare error: string | undefined;
  declare pairingMember: string | undefined;
  declare busy: boolean;
  declare times: NotificationTimes | undefined;
  declare tested: Record<string, string>;
  /** the lights and thermostats picked for the phones; undefined: an older Hubbub */
  declare home: HomeChoice | undefined;
  declare homeSearch: string;

  private unsubscribe?: () => Promise<void>;
  private feedApiFor?: [HaAdmin, FeedApi];
  private get feedApi(): FeedApi {
    if (this.feedApiFor?.[0] !== this.admin) this.feedApiFor = [this.admin, panelFeeds(this.admin)];
    return this.feedApiFor[1];
  }
  private ticker?: ReturnType<typeof setInterval>;

  constructor() {
    super();
    this.audit = [];
    this.busy = false;
    this.tested = {};
    this.homeSearch = "";
  }

  override connectedCallback() {
    super.connectedCallback();
    void this.load();
    // refresh countdowns and expiry of the pairing window
    this.ticker = setInterval(() => this.snapshot?.pairing && void this.refresh(), 5000);
  }

  override disconnectedCallback() {
    super.disconnectedCallback();
    clearInterval(this.ticker);
    void this.unsubscribe?.().catch(() => undefined);
    this.unsubscribe = undefined;
  }

  private async load() {
    await this.refresh();
    this.times = await this.admin.notificationTimes().catch(() => undefined);
    this.home = await this.admin.homeGet().catch(() => undefined);
    this.unsubscribe = await this.admin.subscribe(() => void this.refresh());
  }

  private async refresh() {
    try {
      [this.snapshot, this.audit] = await Promise.all([this.admin.get(), this.admin.audit()]);
    } catch (err) {
      this.error = errorMessage(err);
    }
  }

  private async run(action: () => Promise<GatewaySnapshot>) {
    this.busy = true;
    this.error = undefined;
    try {
      this.snapshot = await action();
      this.audit = await this.admin.audit();
    } catch (err) {
      const code = errorMessage(err);
      const known = SETTING_ERRORS[code];
      this.error = known ? this.localize(known) : code;
    } finally {
      this.busy = false;
    }
  }

  override render() {
    const snapshot = this.snapshot;
    if (!snapshot) return this.error ? html`<p class="error">${this.error}</p>` : nothing;
    const pending = snapshot.devices.filter((d) => d.status === "pending");
    return html`
      ${this.error ? html`<p class="error" role="alert">${this.error}</p>` : nothing}
      ${this.renderSettings(snapshot)}
      ${pending.map((d) => this.renderPending(d))}
      ${snapshot.settings.enabled ? this.renderPairing(snapshot) : nothing}
      ${this.renderDevices(snapshot)}
      ${this.replica.supports("calendar_feeds")
        ? html`<hubbub-feeds .api=${this.feedApi} .replica=${this.replica} .localize=${this.localize}
            .revision=${this.revision}></hubbub-feeds>`
        : nothing}
      ${this.renderHome()} ${this.renderTimes()} ${this.renderAudit()}
    `;
  }

  private renderSettings(snapshot: GatewaySnapshot) {
    const t = this.localize;
    const s = snapshot.settings;
    return html`
      <section class="card">
        <h2>${t("devices.remote_access")}</h2>
        <p class="muted">${t("devices.remote_access_text")}</p>
        <form class="row" @submit=${(e: Event) => {
          e.preventDefault();
          const url = String(new FormData(e.target as HTMLFormElement).get("url") ?? "").trim();
          void this.run(() => this.admin.update({ public_url: url || null }));
        }}>
          <label class="grow">${t("devices.public_url")}
            <input name="url" .value=${s.public_url ?? ""} placeholder="https://home.example.org"
              inputmode="url" aria-describedby="public-url-hint" />
          </label>
          <button class="primary" ?disabled=${this.busy}>${t("common.save")}</button>
        </form>
        <p id="public-url-hint" class="muted small">${t("devices.public_url_hint")}</p>
        <label class="check">
          <input type="checkbox" .checked=${s.enabled} ?disabled=${!s.public_url || this.busy}
            @change=${(e: Event) => this.run(() =>
              this.admin.update({ enabled: (e.target as HTMLInputElement).checked }))} />
          ${t("devices.enabled")}
        </label>
        <label class="check">
          <input type="checkbox" .checked=${s.allow_central_app} ?disabled=${this.busy}
            @change=${(e: Event) => this.run(() =>
              this.admin.update({ allow_central_app: (e.target as HTMLInputElement).checked }))} />
          ${t("devices.allow_central", { origin: snapshot.central_app_origin })}
        </label>
        <label class="check">
          <input type="checkbox" .checked=${s.serve_local_app} ?disabled=${this.busy}
            @change=${(e: Event) => this.run(() =>
              this.admin.update({ serve_local_app: (e.target as HTMLInputElement).checked }))} />
          ${t("devices.serve_local")}
        </label>
        ${s.enabled ? this.renderSelfcheck(snapshot) : nothing}
      </section>
    `;
  }

  private renderSelfcheck(snapshot: GatewaySnapshot) {
    const t = this.localize;
    const check = snapshot.selfcheck;
    const text = !check
      ? t("devices.selfcheck_none")
      : check.status === "ok"
        ? t("devices.selfcheck_ok")
        : check.status === "exposed"
          ? t("devices.selfcheck_exposed", { findings: check.findings.join(", ") })
          : t("devices.selfcheck_unreachable");
    return html`
      <div class="selfcheck ${check?.status ?? ""}" role=${check?.status === "exposed" ? "alert" : "status"}>
        <strong>${t("devices.selfcheck")}:</strong> ${text}
        <button class="text" ?disabled=${this.busy}
          @click=${() => this.run(() => this.admin.selfcheck())}>
          ${t("devices.selfcheck_run")}
        </button>
      </div>
    `;
  }

  private renderPending(device: DeviceInfo) {
    const t = this.localize;
    return html`
      <section class="card pending" role="alert">
        <h2>${t("devices.pending")}: ${device.name}</h2>
        <p>${t("devices.pending_text")}</p>
        <p class="digits">${device.check}</p>
        <div class="actions">
          <button class="primary" ?disabled=${this.busy}
            @click=${() => this.run(() => this.admin.device(device.id, "confirm"))}>
            ${t("devices.confirm")}
          </button>
          <button class="text danger" ?disabled=${this.busy}
            @click=${() => this.run(() => this.admin.device(device.id, "revoke"))}>
            ${t("devices.reject")}
          </button>
        </div>
      </section>
    `;
  }

  private renderPairing(snapshot: GatewaySnapshot) {
    const t = this.localize;
    // children may have a device of their own too: it acts as the child
    const order = (m: Member) => (m.kind === "adult" ? 0 : 1);
    const members = this.replica
      .list("members")
      .sort((a, b) => order(a) - order(b) || a.created_at.localeCompare(b.created_at));
    const pairing = snapshot.pairing;
    if (!pairing) {
      return html`
        <section class="card">
          <h2>${t("devices.add")}</h2>
          <form class="row" @submit=${(e: Event) => {
            e.preventDefault();
            const member = String(new FormData(e.target as HTMLFormElement).get("member"));
            void this.run(() => this.admin.openPairing(member));
          }}>
            <label class="grow">${t("devices.for_member")}
              <select name="member">
                ${members.map((m) => html`<option value=${m.id}>${m.name}</option>`)}
              </select>
            </label>
            <button class="primary" ?disabled=${this.busy || !members.length}>
              ${t("devices.add")}
            </button>
          </form>
          ${members.some((m) => m.kind !== "adult")
            ? html`<p class="muted">${t("devices.child_hint")}</p>`
            : nothing}
        </section>
      `;
    }
    const until = new Date(pairing.expires_at).toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
    });
    return html`
      <section class="card pairing">
        <header>
          <h2>${t("devices.pairing_title")}</h2>
          <button class="icon" aria-label=${t("common.cancel")}
            @click=${() => this.run(() => this.admin.closePairing())}>×</button>
        </header>
        <p>${t("devices.pairing_text", { time: until })}</p>
        ${pairing.link
          ? html`<div class="qr">${qr(pairing.link)}</div>
              <button class="text" @click=${() => navigator.clipboard?.writeText(pairing.link!)}>
                ${t("devices.copy_link")}
              </button>`
          : html`<p class="muted">${t("devices.no_app")}</p>`}
        <dl>
          <dt>${t("devices.public_url")}</dt>
          <dd>${snapshot.settings.public_url}</dd>
          <dt>${t("devices.code")}</dt>
          <dd class="code">${pairing.code ?? t("devices.code_used")}</dd>
        </dl>
      </section>
    `;
  }

  private renderDevices(snapshot: GatewaySnapshot) {
    const t = this.localize;
    const memberName = (id: string) => this.replica.get("members", id)?.name ?? "–";
    const devices = snapshot.devices.filter((d) => d.status !== "pending");
    return html`
      <section class="card">
        <h2>${t("tab.devices")}</h2>
        ${snapshot.settings.enabled ? nothing : html`<p class="muted">${t("devices.off_hint")}</p>`}
        ${devices.length === 0
          ? html`<p class="muted">${t("devices.none")}</p>`
          : html`<ul class="devices">
              ${devices.map(
                (d) => html`<li class=${d.status}>
                  <div class="grow">
                    <strong>${d.name}</strong> · ${memberName(d.member_id)}
                    <span class="badge">${t(`devices.status.${d.status}`)}</span>
                    <div class="muted small">
                      ${t("devices.last_seen")}: ${d.last_seen ? formatTime(d.last_seen) : t("devices.never")}
                      ${d.last_ip ? html`· ${d.last_ip}` : nothing}
                    </div>
                    ${d.status === "active" ? this.renderPush(d) : nothing}
                  </div>
                  ${d.status === "active"
                    ? html`<button class="text danger" ?disabled=${this.busy}
                        @click=${() => this.run(() => this.admin.device(d.id, "revoke"))}>
                        ${t("devices.revoke")}</button>`
                    : html`<button class="text" ?disabled=${this.busy}
                        @click=${() => this.run(() => this.admin.device(d.id, "remove"))}>
                        ${t("devices.remove")}</button>`}
                </li>`,
              )}
            </ul>`}
      </section>
    `;
  }

  private renderPush(d: DeviceInfo) {
    const t = this.localize;
    const push = d.push;
    return html`<div class="muted small push">
      ${t("devices.push")}:
      ${push ? t("devices.push_on", { service: push.service }) : t("devices.push_off")}
      ${push?.last_error ? html`· <span class="warn">${t("devices.push_error", { error: push.last_error })}</span>` : nothing}
      ${push
        ? html`<button class="text" ?disabled=${this.busy} @click=${() => this.testPush(d.id)}>
            ${this.tested[d.id] ?? t("devices.push_test")}</button>`
        : nothing}
    </div>`;
  }

  private async testPush(deviceId: string) {
    this.busy = true;
    try {
      const result = await this.admin.testPush(deviceId);
      this.tested = {
        ...this.tested,
        [deviceId]: result.sent
          ? this.localize("devices.push_test_ok")
          : this.localize("devices.push_error", { error: result.error ?? "?" }),
      };
    } catch (err) {
      this.error = errorMessage(err);
    } finally {
      this.busy = false;
    }
  }

  private renderHome() {
    const t = this.localize;
    const home = this.home;
    if (!home) return nothing;
    const picked = new Set(home.entity_ids);
    const search = this.homeSearch.trim().toLocaleLowerCase();
    const shown = home.candidates.filter(
      (c) =>
        !search ||
        `${c.name} ${c.area ?? ""} ${c.entity_id}`.toLocaleLowerCase().includes(search),
    );
    const areas = new Map<string, HomeCandidate[]>();
    for (const candidate of shown) {
      const area = candidate.area ?? t("home.no_area");
      areas.set(area, [...(areas.get(area) ?? []), candidate]);
    }
    const symbol = (domain: string) => (domain === "climate" ? "🌡️" : domain === "light" ? "💡" : "🔌");
    return html`<section class="card">
      <h2>${t("home.settings_title")}</h2>
      <p class="muted small">${t("home.settings_hint")}</p>
      <div class="row">
        <label class="grow">
          ${t("home.search")}
          <input type="search" .value=${this.homeSearch}
            @input=${(e: Event) => (this.homeSearch = (e.target as HTMLInputElement).value)} />
        </label>
        <span class="muted">${t("home.picked", { n: String(picked.size) })}</span>
      </div>
      ${home.candidates.length
        ? [...areas].map(
            ([area, candidates]) => html`<details class="area"
              ?open=${!!search || candidates.some((c) => picked.has(c.entity_id))}>
              <summary>
                ${area}
                <span class="muted small">
                  ${candidates.filter((c) => picked.has(c.entity_id)).length}/${candidates.length}
                </span>
              </summary>
              ${candidates.map(
                (c) => html`<label class="check">
                  <input type="checkbox" .checked=${picked.has(c.entity_id)} ?disabled=${this.busy}
                    @change=${(e: Event) =>
                      void this.pickHome(c.entity_id, (e.target as HTMLInputElement).checked)} />
                  <span aria-hidden="true">${symbol(c.domain)}</span>
                  <span>${c.name} <span class="muted small">${c.entity_id}</span></span>
                </label>`,
              )}
            </details>`,
          )
        : html`<p class="empty">${t("home.none_found")}</p>`}
      ${this.renderArrangement(home)}
    </section>`;
  }

  /** The picked rows: names of their own, a socket with the heating, thermostats as one. */
  private renderArrangement(home: HomeChoice) {
    const t = this.localize;
    const rows = homeRows(home);
    if (!rows.length) return nothing;
    const byId = new Map(home.candidates.map((c) => [c.entity_id, c]));
    const nameOf = (id: string) => byId.get(id)?.name ?? id;
    const thermostats = rows.filter((row) => row[0].startsWith("climate."));
    return html`<details class="area arrangement">
      <summary>${t("home.arrange")}</summary>
      <p class="muted small">${t("home.arrange_hint")}</p>
      ${repeat(rows, (row) => row[0], (row) => {
        const id = row[0];
        const climate = id.startsWith("climate.");
        const others = thermostats.filter((other) => other[0] !== id);
        return html`<div class="arranged">
          <label class="grow">
            <span class="muted small">${row.map(nameOf).join(" + ")}</span>
            <input name="name" maxlength="40" .value=${live(home.names[id] ?? "")} placeholder=${nameOf(id)}
              ?disabled=${this.busy} aria-label=${t("home.name")}
              @change=${(e: Event) => void this.nameHome(id, (e.target as HTMLInputElement).value)} />
          </label>
          ${!climate
            ? html`<label class="check">
                <input type="checkbox" .checked=${home.heating.includes(id)} ?disabled=${this.busy}
                  @change=${(e: Event) => void this.heatingHome(id, (e.target as HTMLInputElement).checked)} />
                ${t("home.with_heating")}
              </label>`
            : row.length > 1
              ? html`<button class="text" ?disabled=${this.busy} @click=${() => void this.splitHome(id)}>
                  ${t("home.separate")}</button>`
              : others.length
                ? html`<select aria-label=${t("home.together_with")} ?disabled=${this.busy} .value=${live("")}
                    @change=${(e: Event) => void this.joinHome(id, (e.target as HTMLSelectElement).value)}>
                    <option value="">${t("home.together_with")}</option>
                    ${others.map((other) => html`<option value=${other[0]}>
                      ${home.names[other[0]] ?? other.map(nameOf).join(" + ")}</option>`)}
                  </select>`
                : nothing}
        </div>`;
      })}
    </details>`;
  }

  private async pickHome(entityId: string, on: boolean) {
    if (!this.home) return;
    const now = this.home.entity_ids.filter((id) => id !== entityId);
    if (on) now.push(entityId);
    await this.saveHome({ entity_ids: now });
  }

  private async nameHome(id: string, name: string) {
    if (!this.home) return;
    await this.saveHome({ names: { ...this.home.names, [id]: name.trim() } });
  }

  private async heatingHome(id: string, on: boolean) {
    if (!this.home) return;
    const heating = this.home.heating.filter((other) => other !== id);
    if (on) heating.push(id);
    await this.saveHome({ heating });
  }

  /** This thermostat (row) joins another row; −/+ then sets them all. */
  private async joinHome(id: string, into: string) {
    if (!this.home || !into) return;
    await this.saveHome({ groups: joinGroups(homeRows(this.home), id, into) });
  }

  private async splitHome(id: string) {
    if (!this.home) return;
    await this.saveHome({ groups: this.home.groups.filter((group) => group[0] !== id) });
  }

  private async saveHome(change: Partial<Omit<HomeChoice, "candidates">>) {
    if (!this.home) return;
    this.busy = true;
    this.error = undefined;
    try {
      const saved = await this.admin.homeSelect(change.entity_ids ?? this.home.entity_ids, {
        groups: change.groups,
        heating: change.heating,
        names: change.names,
      });
      this.home = { ...this.home, ...saved };
    } catch (err) {
      this.error = errorMessage(err);
    } finally {
      this.busy = false;
    }
  }

  private renderTimes() {
    const t = this.localize;
    const times = this.times;
    if (!times) return nothing;
    const field = (key: keyof NotificationTimes, label: string) => html`<label>
      ${label}
      <input type="time" name=${key} .value=${times[key] ?? ""}
        @change=${(e: Event) => void this.setTime(key, (e.target as HTMLInputElement).value)} />
    </label>`;
    return html`<section class="card">
      <h2>${t("push.title")}</h2>
      <div class="row">
        ${field("digest_time", t("devices.digest_time"))}
        ${field("tasks_time", t("devices.tasks_time"))}
      </div>
      <p class="muted small">${t("devices.notifications_hint")}</p>
    </section>`;
  }

  private async setTime(key: keyof NotificationTimes, value: string) {
    try {
      this.times = await this.admin.setNotificationTimes({ [key]: value || null });
    } catch (err) {
      this.error = errorMessage(err);
    }
  }

  private renderAudit() {
    const t = this.localize;
    if (!this.audit.length) return nothing;
    return html`
      <details class="card">
        <summary><h2>${t("devices.audit")}</h2></summary>
        <ul class="audit">
          ${this.audit.slice(0, 100).map(
            (a) => html`<li>
              <time>${formatTime(a.at)}</time> <code>${a.kind}</code>
              ${a.source_ip ?? ""} ${a.detail ?? ""}
            </li>`,
          )}
        </ul>
      </details>
    `;
  }

  static override styles = [
    sharedStyles,
    css`
      .muted {
        color: var(--secondary-text-color);
      }
      .small {
        font-size: 0.85em;
      }
      .push button.text {
        padding: 0 6px;
        min-height: 0;
      }
      .warn {
        color: var(--error-color, #db4437);
      }
      .row {
        display: flex;
        gap: 8px;
        align-items: flex-end;
        flex-wrap: wrap;
        margin: 12px 0;
      }
      .grow {
        flex: 1;
        min-width: 12em;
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
        font-size: 1rem;
        color: var(--primary-text-color);
      }
      label.check {
        flex-direction: row;
        align-items: center;
        gap: 10px;
        font-size: 1rem;
        color: var(--primary-text-color);
        margin: 8px 0;
      }
      label.check input {
        width: 18px;
        height: 18px;
        accent-color: var(--primary-color);
      }
      .selfcheck {
        margin-top: 12px;
        padding: 8px 12px;
        border-radius: 8px;
        background: var(--secondary-background-color);
      }
      .selfcheck.ok {
        border-left: 4px solid var(--success-color, #43a047);
      }
      .selfcheck.exposed {
        background: var(--error-color);
        color: #fff;
      }
      .selfcheck.exposed button {
        color: #fff;
      }
      .pending {
        border: 2px solid var(--warning-color, #ffa600);
      }
      .digits {
        font-size: 2.5rem;
        font-weight: 700;
        letter-spacing: 0.3em;
        margin: 8px 0;
        font-variant-numeric: tabular-nums;
      }
      .qr {
        width: 240px;
        max-width: 100%;
        margin: 8px 0;
        background: #fff;
        padding: 8px;
        border-radius: 8px;
      }
      .qr svg {
        display: block;
        width: 100%;
        height: auto;
      }
      dl {
        display: grid;
        grid-template-columns: auto 1fr;
        gap: 4px 16px;
      }
      dt {
        color: var(--secondary-text-color);
      }
      dd {
        margin: 0;
        word-break: break-all;
      }
      .code {
        font-family: ui-monospace, monospace;
        font-size: 1.3em;
        letter-spacing: 0.1em;
      }
      ul {
        list-style: none;
        padding: 0;
        margin: 8px 0 0;
      }
      .devices li {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 8px 0;
        border-bottom: 1px solid var(--divider-color);
      }
      .devices li.revoked {
        opacity: 0.6;
      }
      .badge {
        font-size: 0.75em;
        padding: 1px 6px;
        border-radius: 8px;
        background: var(--secondary-background-color);
        margin-left: 4px;
      }
      summary {
        cursor: pointer;
      }
      details.area {
        border-bottom: 1px solid var(--divider-color);
        padding: 6px 0;
      }
      details.area label.check {
        margin: 4px 0 4px 8px;
      }
      details.arrangement summary {
        font-weight: 500;
      }
      .arranged {
        display: flex;
        flex-wrap: wrap;
        align-items: flex-end;
        gap: 8px 16px;
        padding: 6px 0 6px 8px;
      }
      .arranged label.grow {
        display: flex;
        flex-direction: column;
        gap: 2px;
        min-width: 220px;
      }
      .arranged label.check {
        margin: 0;
      }
      summary h2 {
        display: inline;
      }
      .audit li {
        font-size: 0.85em;
        padding: 3px 0;
        border-bottom: 1px solid var(--divider-color);
      }
      .error {
        padding: 8px 12px;
        border-radius: 8px;
        background: var(--error-color);
        color: #fff;
      }
    `,
  ];
}

function qr(text: string) {
  const { data, size } = encode(text, { ecc: "M", border: 0 });
  const cells = [];
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      if (data[y][x]) cells.push(svg`<rect x=${x} y=${y} width="1.02" height="1.02" />`);
    }
  }
  return html`<svg viewBox="0 0 ${size} ${size}" role="img" aria-label="QR code"
    shape-rendering="crispEdges">${cells}</svg>`;
}

function formatTime(iso: string): string {
  return new Date(iso).toLocaleString([], { dateStyle: "short", timeStyle: "short" });
}

/** Errors of the remote access settings that have their own explanation. */
const SETTING_ERRORS: Partial<Record<string, Key>> = {
  app_address: "devices.error.app_address",
  https_required: "devices.error.https_required",
  invalid_url: "devices.error.invalid_url",
  public_url_required: "devices.error.public_url_required",
};

function errorMessage(err: unknown): string {
  if (err && typeof err === "object" && "message" in err) return String(err.message);
  return String(err);
}

define("hubbub-devices-view", HubbubDevicesView);
