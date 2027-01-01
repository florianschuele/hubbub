/**
 * The phone app (PWA). Served centrally from hubbub.schuele-embedded.de and, from the
 * same build, by the integration at /hubbub-app/. It talks only to the user's
 * own gateway, with requests signed by a non-extractable device key.
 */

import { css, html, LitElement, nothing, svg } from "lit";
import { avatar } from "../components/avatar";
import { define } from "../components/define";

import { avatarStyles, sharedStyles } from "../components/styles";
import {
  GatewayError,
  PairingProofError,
  GatewayTransport,
  pairDevice,
  pairStatus,
  signOut,
} from "../data/gateway-transport";
import {
  checkDigits,
  createKeyPair,
  forgetEverything,
  type Identity,
  loadIdentity,
  saveIdentity,
} from "../data/identity";
import { unsubscribePush } from "../data/push";
import { ensurePush } from "./push-settings";
import { idbPersistence } from "../data/idb-persistence";
import { type RejectedOp, Replica } from "../data/replica";
import { SyncEngine } from "../data/sync-engine";
import { localizer } from "../localize";
import "../views/calendar-view";
import "../views/meals-view";
import "../views/rewards-view";
import "../views/today-view";
import "../views/shopping-view";
import "../views/tasks-view";
import "../views/home-view";
import "../views/hof-view";
import { type HomeApi, type HomeThing, phoneHome } from "../data/home";
import { normalizeGatewayUrl, type PairingInvite, parsePairingFragment } from "./pairing-link";
import { phoneFeeds } from "../data/feeds";
import type { IcsDrafts } from "../data/ics-import";
import "../views/feeds";
import { nameOf, type Part, PARTS, type Place, placeOf, type Screen as AppScreen, type Tab, TABS } from "./places";

const SUSPECT_RETRY_MS = 15 * 60 * 1000;

type Screen = "loading" | "welcome" | "invite" | "checking" | "ready" | "revoked";

const icon = (paths: ReturnType<typeof svg>) =>
  html`<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${paths}</svg>`;
const TAB_ICONS: Record<Tab, ReturnType<typeof html>> = {
  today: icon(svg`<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M5 19l1.5-1.5M17.5 6.5L19 5"/>`),
  calendar: icon(svg`<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M3 10h18M8 3v4M16 3v4"/>`),
  tasks: icon(svg`<path d="M5 12.5l4.5 4.5L19 7.5"/>`),
  shopping: icon(svg`<path d="M3 4h2l2.4 11h10.2L20 7H6.2"/><circle cx="9" cy="19" r="1.4"/><circle cx="17" cy="19" r="1.4"/>`),
  home: icon(svg`<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.3 1 2.1h5c0-.8.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>`),
  hof: icon(svg`<path d="M12 21v-8M12 13c0-3.6-2.6-6-7.5-6 0 4 2.8 6 7.5 6zM12 15.5c0-3 2.3-5 7.5-5 0 3.4-2.8 5-7.5 5z"/>`),
};

const isIos = () => /iPad|iPhone|iPod/.test(navigator.userAgent);
const isStandalone = () =>
  matchMedia("(display-mode: standalone)").matches ||
  (navigator as Navigator & { standalone?: boolean }).standalone === true;

function defaultDeviceName(): string {
  const ua = navigator.userAgent;
  if (/iPhone/.test(ua)) return "iPhone";
  if (/iPad/.test(ua)) return "iPad";
  if (/Android/.test(ua)) return "Android";
  return "Browser";
}

export class HubbubApp extends LitElement {
  static override properties = {
    screen: { state: true },
    tab: { state: true },
    parts: { state: true },
    identity: { state: true },
    invite: { state: true },
    error: { state: true },
    busy: { state: true },
    revision: { state: true },
    scanning: { state: true },
    homeThings: { state: true },
  };

  declare screen: Screen;
  /** the tab shown, or "me": what is behind the initials */
  declare tab: AppScreen;
  /** which part of a tab with several was shown last */
  declare parts: Partial<Record<Tab, Part>>;
  declare identity: Identity | undefined;
  declare invite: PairingInvite | undefined;
  declare error: string | undefined;
  declare busy: boolean;
  declare revision: number;
  declare scanning: boolean;
  /** the lights and thermostats an admin picked; none: no Home tab */
  declare homeThings: HomeThing[];

  private localize = localizer(navigator.language);
  private replica?: Replica;
  private engine?: SyncEngine;
  private readIcs?: (text: string) => Promise<IcsDrafts>;
  private pollTimer?: ReturnType<typeof setTimeout>;
  private scanStream?: MediaStream;
  private home?: HomeApi;
  private homeStale = false;
  private homeLoading = false;
  /** where the initials lead back to */
  private lastTab: Tab = "today";

  constructor() {
    super();
    // dates and the family's own words are in the phone's language: for screen readers and hyphenation
    document.documentElement.lang = navigator.language;
    this.screen = "loading";
    // a tapped notification opens the app at what it was about
    const asked = new URLSearchParams(location.search).get("view");
    const place = placeOf(asked) ?? placeOf(localStorage.getItem("hubbub.app.tab")) ?? { screen: "today" };
    this.tab = place.screen;
    this.parts = place.part && place.screen !== "me" ? { [place.screen]: place.part } : {};
    if (asked) history.replaceState(null, "", location.pathname + location.hash);
    this.busy = false;
    this.revision = 0;
    this.scanning = false;
    this.homeThings = [];
  }

  override connectedCallback() {
    super.connectedCallback();
    void this.boot();
    window.addEventListener("hashchange", this.onHashChange);
    navigator.serviceWorker?.addEventListener("message", this.onWorkerMessage);
  }

  override disconnectedCallback() {
    super.disconnectedCallback();
    window.removeEventListener("hashchange", this.onHashChange);
    navigator.serviceWorker?.removeEventListener("message", this.onWorkerMessage);
    this.engine?.stop();
    clearTimeout(this.pollTimer);
    this.stopScan();
  }

  private readonly onHashChange = () => {
    const invite = parsePairingFragment(location.hash);
    if (invite && this.screen === "welcome") {
      this.invite = invite;
      this.screen = "invite";
    }
  };

  /** From the service worker: a notification was tapped, or acted on. */
  private readonly onWorkerMessage = (event: MessageEvent) => {
    const message = event.data as { type?: string; view?: string };
    const place = message?.type === "open" ? placeOf(message.view) : null;
    if (place) this.go(place);
    if (message?.type === "open" || message?.type === "sync") void this.engine?.syncNow();
  };

  private async boot() {
    const identity = await loadIdentity();
    if (identity?.status === "active") {
      this.identity = identity;
      await this.startSync(identity);
      return;
    }
    if (identity?.status === "pending") {
      this.identity = identity;
      this.screen = "checking";
      this.pollStatus();
      return;
    }
    const invite = parsePairingFragment(location.hash);
    if (invite) {
      this.invite = invite;
      this.screen = "invite";
    } else {
      this.screen = "welcome";
    }
  }

  // ---------------------------------------------------------------- pairing

  private async pair(gatewayUrl: string, credential: { secret: string } | { code: string },
    name: string) {
    this.busy = true;
    this.error = undefined;
    try {
      const { privateKey, publicKey } = await createKeyPair();
      const via = "secret" in credential ? "secret" : "code";
      const secret = "secret" in credential ? credential.secret : normalizeCode(credential.code);
      const deviceId = await pairDevice(gatewayUrl, via, secret, publicKey, name);
      const identity: Identity = {
        gatewayUrl,
        deviceId,
        privateKey,
        publicKey,
        status: "pending",
        check: await checkDigits(secret, publicKey),
      };
      await saveIdentity(identity);
      history.replaceState(null, "", location.pathname + location.search);
      this.identity = identity;
      this.screen = "checking";
      this.pollStatus();
    } catch (err) {
      this.error = this.localize(
        err instanceof PairingProofError
          ? "app.pair_unproven"
          : err instanceof GatewayError
            ? "app.pair_failed"
            : "app.unreachable",
      );
    } finally {
      this.busy = false;
    }
  }

  private pollStatus() {
    clearTimeout(this.pollTimer);
    const identity = this.identity;
    if (!identity) return;
    this.pollTimer = setTimeout(async () => {
      try {
        const status = await pairStatus(identity);
        if (status.status === "active") {
          const active: Identity = {
            ...identity,
            status: "active",
            memberId: status.member_id,
            householdName: status.household_name,
          };
          await saveIdentity(active);
          this.identity = active;
          await this.startSync(active);
          return;
        }
      } catch (err) {
        if (err instanceof GatewayError && err.status === 404) {
          // rejected in Home Assistant, or the gateway was switched off
          this.screen = "revoked";
          return;
        }
      }
      this.pollStatus();
    }, 2000);
  }

  // ------------------------------------------------------------------- sync

  private async startSync(identity: Identity) {
    const replica = new Replica(idbPersistence());
    await replica.load();
    replica.addEventListener("change", () => this.revision++);
    replica.addEventListener("rejected", (e) => {
      const [first] = (e as CustomEvent<RejectedOp[]>).detail;
      this.error = this.localize("error.rejected", { error: first.error });
    });
    this.replica = replica;
    const transport = new GatewayTransport(identity);
    this.readIcs = (text: string) => transport.readIcs(text);
    this.home = phoneHome(identity);
    transport.onHome(() => this.homeChanged());
    void this.loadHome();
    const engine = new SyncEngine(replica, transport);
    engine.addEventListener("status", () => {
      this.requestUpdate();
      if (engine.status === "offline") void this.checkStillPaired(identity);
    });
    this.engine = engine;
    this.screen = "ready";
    await engine.start();
    void ensurePush(identity).catch(() => undefined);
  }

  /** A gateway that answers 404 to everything may mean this device was revoked. */
  private async checkStillPaired(identity: Identity) {
    const error = this.engine?.lastError;
    if (!(error instanceof GatewayError) || error.status !== 404 || !navigator.onLine) return;
    try {
      await pairStatus(identity);
    } catch (err) {
      if (err instanceof GatewayError && err.status === 404) {
        // Revoked, or remote access switched off: the gateway cannot tell us which.
        // Keep the data, stop hammering the gateway, and look again much later.
        this.error = this.localize("app.revoked");
        this.engine?.stop();
        clearTimeout(this.pollTimer);
        this.pollTimer = setTimeout(() => void this.resume(identity), SUSPECT_RETRY_MS);
      }
    }
  }

  private async resume(identity: Identity) {
    try {
      await pairStatus(identity);
    } catch {
      this.pollTimer = setTimeout(() => void this.resume(identity), SUSPECT_RETRY_MS);
      return;
    }
    this.error = undefined;
    await this.engine?.start();
  }

  private async disconnect() {
    if (!confirm(this.localize("app.confirm_sign_out"))) return;
    // Notifications stop even if Home Assistant cannot be told: the push
    // service then reports the subscription gone, and Home Assistant drops it.
    await unsubscribePush().catch(() => undefined);
    let signedOut = true;
    if (this.identity) {
      signedOut = await signOut(this.identity).then(
        () => true,
        () => false,
      );
    }
    await this.startOver();
    // still listed (and allowed) in Home Assistant until an admin revokes it
    if (!signedOut) this.error = this.localize("app.sign_out_offline");
  }

  private async startOver() {
    this.engine?.stop();
    clearTimeout(this.pollTimer);
    await forgetEverything();
    this.engine = undefined;
    this.replica = undefined;
    this.identity = undefined;
    this.error = undefined;
    this.screen = "welcome";
  }

  // --------------------------------------------------------------- scanning

  private async scan() {
    const Detector = (globalThis as { BarcodeDetector?: new (o: object) => {
      detect(source: CanvasImageSource): Promise<{ rawValue: string }[]>;
    } }).BarcodeDetector;
    if (!Detector) {
      this.error = this.localize("app.scan_unsupported");
      return;
    }
    const detector = new Detector({ formats: ["qr_code"] });
    this.scanning = true;
    await this.updateComplete;
    const video = this.renderRoot.querySelector("video")!;
    try {
      this.scanStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
      });
    } catch {
      this.scanning = false;
      return;
    }
    video.srcObject = this.scanStream;
    await video.play();
    const tick = async () => {
      if (!this.scanning) return;
      const [code] = await detector.detect(video).catch(() => []);
      const hash = code ? new URL(code.rawValue, location.href).hash : "";
      const invite = parsePairingFragment(hash);
      if (invite) {
        this.stopScan();
        this.invite = invite;
        this.screen = "invite";
        return;
      }
      requestAnimationFrame(() => void tick());
    };
    void tick();
  }

  private stopScan() {
    this.scanning = false;
    this.scanStream?.getTracks().forEach((t) => t.stop());
    this.scanStream = undefined;
  }

  // ----------------------------------------------------------------- render

  override render() {
    switch (this.screen) {
      case "loading":
        return nothing;
      case "welcome":
        return this.renderWelcome();
      case "invite":
        return this.renderInvite();
      case "checking":
        return this.renderChecking();
      case "revoked":
        return this.renderRevoked();
      case "ready":
        return this.renderReady();
    }
  }

  private renderError() {
    return this.error ? html`<p class="error" role="alert">${this.error}</p>` : nothing;
  }

  private renderIosHint() {
    return isIos() && !isStandalone()
      ? html`<p class="hint">${this.localize("app.ios_hint")}</p>`
      : nothing;
  }

  private renderWelcome() {
    const t = this.localize;
    return html`
      <main class="center">
        <img class="logo" src="./icon.svg" alt="" width="72" height="72" />
        <h1>${t("app.welcome")}</h1>
        <p>${t("app.welcome_text")}</p>
        ${this.renderIosHint()} ${this.renderError()}
        ${this.scanning
          ? html`<video playsinline muted></video>
              <button class="text" @click=${() => this.stopScan()}>${t("common.cancel")}</button>`
          : html`<button class="primary wide" @click=${() => this.scan()}>${t("app.scan")}</button>`}
        <form class="card" @submit=${this.submitManual}>
          <label>${t("app.address")}
            <input name="url" inputmode="url" autocomplete="url" required
              placeholder="https://home.example.org" />
          </label>
          <label>${t("app.code")}
            <input name="code" autocomplete="one-time-code" required placeholder="ABCD-EFGH"
              autocapitalize="characters" maxlength="12" />
          </label>
          <label>${t("app.device_name")}
            <input name="name" required maxlength="60" .value=${defaultDeviceName()} />
          </label>
          <button class="primary wide" ?disabled=${this.busy}>${t("app.pair")}</button>
        </form>
      </main>
    `;
  }

  private submitManual(e: Event) {
    e.preventDefault();
    const data = new FormData(e.target as HTMLFormElement);
    const url = normalizeGatewayUrl(String(data.get("url") ?? ""));
    if (!url) {
      this.error = this.localize("app.unreachable");
      return;
    }
    void this.pair(url, { code: String(data.get("code")) }, String(data.get("name")).trim());
  }

  private renderInvite() {
    const t = this.localize;
    const invite = this.invite!;
    return html`
      <main class="center">
        <img class="logo" src="./icon.svg" alt="" width="72" height="72" />
        <h1>${t("app.welcome")}</h1>
        <p>${t("app.pair_with", { url: new URL(invite.gatewayUrl).host })}</p>
        ${this.renderIosHint()} ${this.renderError()}
        <form class="card" @submit=${(e: Event) => {
          e.preventDefault();
          const name = String(new FormData(e.target as HTMLFormElement).get("name")).trim();
          void this.pair(invite.gatewayUrl, { secret: invite.secret }, name);
        }}>
          <label>${t("app.device_name")}
            <input name="name" required maxlength="60" .value=${defaultDeviceName()} />
          </label>
          <button class="primary wide" ?disabled=${this.busy}>${t("app.pair")}</button>
        </form>
      </main>
    `;
  }

  private renderChecking() {
    const t = this.localize;
    return html`
      <main class="center">
        <h1>${t("app.check_title")}</h1>
        <p>${t("app.check_text")}</p>
        <p class="check" aria-live="polite">${this.identity?.check}</p>
        <p class="muted">${t("app.waiting")}</p>
        <button class="text" @click=${() => this.startOver()}>${t("app.start_over")}</button>
      </main>
    `;
  }

  private renderRevoked() {
    const t = this.localize;
    return html`
      <main class="center">
        <p class="error">${t("app.revoked")}</p>
        <button class="primary wide" @click=${() => this.startOver()}>
          ${t("app.start_over")}
        </button>
      </main>
    `;
  }

  private renderReady() {
    const t = this.localize;
    const status = this.engine?.status ?? "syncing";
    const member = this.identity?.memberId
      ? this.replica?.get("members", this.identity.memberId)
      : undefined;
    return html`
      <header class="bar">
        <h1>${this.identity?.householdName ?? "Hubbub"}</h1>
        <span class="status ${status}" role="status" title=${t(`sync.${status}`)}
          aria-label=${t(`sync.${status}`)}></span>
        <button class="me" aria-label=${t("app.me")} title=${t("app.me")}
          aria-pressed=${this.tab === "me"}
          @click=${() => this.go({ screen: this.tab === "me" ? this.lastTab : "me" })}>
          ${avatar(member)}
        </button>
      </header>
      ${status === "offline" ? html`<p class="banner">${t("app.offline_banner")}</p>` : nothing}
      ${this.error
        ? html`<p class="error" role="alert" @click=${() => (this.error = undefined)}>
            ${this.error}
          </p>`
        : nothing}
      <main class="content">${this.renderTab()}</main>
      <nav class="tabs">
        ${TABS.filter((tab) => this.shows(tab)).map((tab) => {
          const active = this.tab === tab;
          return html`<button class=${active ? "active" : ""}
              aria-current=${active ? "page" : "false"} @click=${() => this.go({ screen: tab })}>
              ${TAB_ICONS[tab]}
              ${t(`tab.${tab}`)}
            </button>`;
        })}
      </nav>
    `;
  }

  /**
   * Whether this device's member is an adult, from the synced members (as the
   * server decides it, with every request). A child's device hides what the
   * server would refuse anyway: approving, points and approval on chores.
   * Until the members are known, the app assumes a child.
   */
  private isAdult(): boolean {
    const me = this.identity?.memberId;
    return !!me && this.replica?.get("members", me)?.kind === "adult";
  }

  /** Show a place, and remember it for the next start (not what is behind the initials). */
  private go(place: Place) {
    if (this.tab !== "me") this.lastTab = this.tab;
    this.tab = place.screen;
    if (place.screen === "me") return;
    if (place.part) this.parts = { ...this.parts, [place.screen]: place.part };
    localStorage.setItem("hubbub.app.tab", nameOf({ screen: place.screen, part: this.shownPart(place.screen) }));
    if (place.screen === "home" && this.homeStale) void this.loadHome();
  }

  private shows(tab: Tab): boolean {
    if (tab === "home") return this.homeThings.length > 0;
    // a module: only where the household switched it on
    if (tab === "hof") return this.replica?.offers("hof") ?? false;
    return true;
  }

  /** The parts of a tab this household has: no meal plan on a Hubbub before 0.8. */
  private partsOf(tab: Tab): readonly Part[] {
    return (PARTS[tab] ?? []).filter((part) => part !== "meals" || (this.replica?.supports("meals") ?? true));
  }

  /** The part of a tab that is shown: the one seen last, or the tab's own. */
  private shownPart(tab: Tab): Part | undefined {
    const parts = this.partsOf(tab);
    const last = this.parts[tab];
    return last && parts.includes(last) ? last : parts[0];
  }

  // ------------------------------------------------------------------- home

  /**
   * Something picked changed. On the Home tab: fetch the states now; elsewhere
   * only when the tab opens, unless there is no tab yet (an admin may have
   * just picked something).
   */
  private homeChanged() {
    if (this.tab === "home" || !this.homeThings.length) void this.loadHome();
    else this.homeStale = true;
  }

  private async loadHome() {
    if (!this.home || this.homeLoading) {
      this.homeStale = true;
      return;
    }
    this.homeLoading = true;
    this.homeStale = false;
    try {
      // a Hubbub before 1.5 has no such thing: no tab
      this.homeThings = this.replica?.supports("home") === false ? [] : await this.home.things();
    } catch {
      // offline, or an older Hubbub: keep what was there
    } finally {
      this.homeLoading = false;
    }
    if (this.homeStale && this.tab === "home") void this.loadHome();
  }

  /** The switch at the top of a tab with several parts. */
  private renderParts(tab: Tab) {
    const parts = this.partsOf(tab);
    if (parts.length < 2) return nothing;
    const shown = this.shownPart(tab);
    return html`<div class="parts" role="tablist">
      ${parts.map(
        (part) => html`<button role="tab" class="chip ${part === shown ? "active" : ""}"
          aria-selected=${part === shown} @click=${() => this.go({ screen: tab, part })}>
          ${this.localize(`tab.${part}`)}</button>`,
      )}
    </div>`;
  }

  private renderTab() {
    if (!this.replica) return nothing;
    const me = this.identity?.memberId ?? null;
    const tab = this.tab === "me" || this.shows(this.tab) ? this.tab : "today";
    switch (tab) {
      case "today":
        return html`<hubbub-today-view .replica=${this.replica} .localize=${this.localize}
          .revision=${this.revision} .me=${me}
          @hubbub-open=${(e: CustomEvent<string>) => this.go(placeOf(e.detail) ?? { screen: "today" })}></hubbub-today-view>`;
      case "tasks":
        return html`${this.renderParts(tab)}
          ${this.shownPart(tab) === "rewards"
            ? html`<hubbub-rewards-view .replica=${this.replica} .localize=${this.localize}
                .revision=${this.revision} .me=${me} .isAdult=${this.isAdult()}></hubbub-rewards-view>`
            : html`<hubbub-tasks-view .replica=${this.replica} .localize=${this.localize}
                .revision=${this.revision} .me=${me} .isAdult=${this.isAdult()}></hubbub-tasks-view>`}`;
      case "calendar":
        return html`<hubbub-calendar-view .replica=${this.replica} .localize=${this.localize}
          .revision=${this.revision} .me=${me} .readIcs=${this.readIcs}
          .maxImportBytes=${240_000}></hubbub-calendar-view>`;
      case "shopping":
        return html`${this.renderParts(tab)}
          ${this.shownPart(tab) === "meals"
            ? html`<hubbub-meals-view .replica=${this.replica} .localize=${this.localize}
                .revision=${this.revision}></hubbub-meals-view>`
            : html`<hubbub-shopping-view .replica=${this.replica} .localize=${this.localize}
                .revision=${this.revision} docked></hubbub-shopping-view>`}`;
      case "hof":
        return html`<hubbub-hof-view .replica=${this.replica} .localize=${this.localize}
          .revision=${this.revision} .me=${me} .isAdult=${this.isAdult()}></hubbub-hof-view>`;
      case "home":
        return html`<hubbub-home-view .api=${this.home} .things=${this.homeThings}
          .localize=${this.localize}
          @home-things=${(e: CustomEvent<HomeThing[]>) => (this.homeThings = e.detail)}></hubbub-home-view>`;
      default:
        return this.renderMe();
    }
  }

  /** Behind the initials: what is about this phone and whose it is. */
  private renderMe() {
    const t = this.localize;
    const member = this.identity?.memberId
      ? this.replica?.get("members", this.identity.memberId)
      : undefined;
    return html`
      ${this.identity
        ? html`<hubbub-push-settings .identity=${this.identity} .localize=${this.localize}
            .isAdult=${this.isAdult()}></hubbub-push-settings>`
        : nothing}
      ${this.identity && this.replica?.supports("calendar_feeds")
        ? html`<hubbub-feeds .api=${phoneFeeds(this.identity)} .replica=${this.replica}
            .localize=${this.localize} .revision=${this.revision}
            .memberId=${this.identity.memberId} .canCreate=${this.isAdult()}></hubbub-feeds>`
        : nothing}
      <section class="card">
        <dl>
          <dt>${t("app.household")}</dt>
          <dd>${this.identity?.householdName}</dd>
          ${member ? html`<dt>${t("members.name")}</dt><dd>${member.name}</dd>` : nothing}
          <dt>${t("app.connected_to")}</dt>
          <dd>${this.identity ? new URL(this.identity.gatewayUrl).host : ""}</dd>
          <dt>${t("app.pending_changes")}</dt>
          <dd>${this.replica?.pending ?? 0}</dd>
        </dl>
      </section>
      <button class="text danger" @click=${() => this.disconnect()}>${t("app.sign_out")}</button>
    `;
  }

  static override styles = [
    sharedStyles,
    avatarStyles,
    css`
      :host {
        display: flex;
        flex-direction: column;
        min-height: 100dvh;
        background: var(--primary-background-color);
      }
      .center {
        max-width: 440px;
        margin: 0 auto;
        padding: max(24px, env(safe-area-inset-top)) 20px 24px;
        display: flex;
        flex-direction: column;
        gap: 12px;
        text-align: center;
      }
      .center form {
        display: flex;
        flex-direction: column;
        gap: 12px;
        text-align: left;
      }
      .logo {
        align-self: center;
      }
      h1 {
        margin: 0;
        font-size: 1.5rem;
        font-weight: 600;
      }
      label {
        display: flex;
        flex-direction: column;
        gap: 4px;
        font-size: 0.9em;
        color: var(--secondary-text-color);
      }
      label input {
        font-size: 1rem;
        color: var(--primary-text-color);
      }
      button.wide {
        width: 100%;
        min-height: 48px;
        font-weight: 600;
      }
      .check {
        font-size: 3rem;
        font-weight: 700;
        letter-spacing: 0.3em;
        margin: 16px 0;
        font-variant-numeric: tabular-nums;
      }
      .muted,
      .hint {
        color: var(--secondary-text-color);
      }
      .hint {
        background: var(--secondary-background-color);
        border-radius: 8px;
        padding: 8px 12px;
      }
      .error,
      .banner {
        margin: 8px 16px;
        padding: 8px 12px;
        border-radius: 8px;
        background: var(--error-color);
        color: #fff;
        text-align: left;
      }
      .banner {
        background: var(--warning-color);
      }
      video {
        width: 100%;
        border-radius: 12px;
        background: #000;
      }
      .bar {
        display: flex;
        align-items: center;
        /* left and right: the camera of a phone held sideways */
        padding: max(6px, env(safe-area-inset-top)) max(16px, env(safe-area-inset-right)) 6px
          max(16px, env(safe-area-inset-left));
        background: var(--primary-color);
        color: var(--text-primary-color);
        position: sticky;
        top: 0;
        z-index: 1;
      }
      .bar h1 {
        flex: 1;
        font-size: 1.05rem;
        line-height: 24px;
      }
      .status {
        width: 10px;
        height: 10px;
        border-radius: 50%;
        background: var(--success-color);
        box-shadow: 0 0 0 2px rgb(255 255 255 / 60%);
      }
      .status.syncing {
        background: var(--warning-color);
      }
      .status.offline {
        background: var(--error-color);
      }
      .content {
        flex: 1;
        padding: 16px max(16px, env(safe-area-inset-right)) 88px max(16px, env(safe-area-inset-left));
        /* for what a view pins below the bar at the top, and above the tabs */
        --hubbub-top-bar: calc(max(6px, env(safe-area-inset-top)) + 30px);
        --hubbub-bottom-bar: calc(57px + env(safe-area-inset-bottom));
      }
      .tabs {
        position: fixed;
        bottom: 0;
        left: 0;
        right: 0;
        display: flex;
        background: var(--card-background-color);
        border-top: 1px solid var(--divider-color);
        padding: 0 env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);
        /* above what a view stacks (the calendar's event bars) */
        z-index: 10;
      }
      .tabs button {
        flex: 1;
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        padding: 4px 2px;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        gap: 2px;
        min-height: 56px;
        font-size: 0.75rem;
        color: var(--secondary-text-color);
        border-radius: 0;
      }
      .tabs button.active {
        color: var(--primary-color);
      }
      .bar .me {
        flex: none;
        min-width: 0;
        min-height: 0;
        margin-left: 12px;
        padding: 0;
        border-radius: 50%;
        box-shadow: 0 0 0 2px rgb(255 255 255 / 60%);
      }
      .bar .me[aria-pressed="true"] {
        box-shadow: 0 0 0 2px var(--text-primary-color);
      }
      .bar .me .avatar {
        display: flex;
      }
      /* the parts of a tab: the same switch as the calendar's views */
      .parts {
        display: flex;
        max-width: 420px;
        margin-bottom: 12px;
        padding: 3px;
        border-radius: 12px;
        background: var(--card-background-color);
      }
      .parts .chip {
        flex: 1;
        border: none;
        border-radius: 9px;
        min-height: 36px;
      }
      .parts .chip:not(.active) {
        background: none;
        color: var(--secondary-text-color);
      }
      /* a phone held sideways has little height: lower tabs, each symbol next to its name */
      @media (orientation: landscape) and (max-height: 500px) {
        .content {
          padding-top: 12px;
          padding-bottom: 68px;
          --hubbub-bottom-bar: calc(45px + env(safe-area-inset-bottom));
        }
        .tabs button {
          flex-direction: row;
          gap: 6px;
          min-height: 44px;
        }
        .tabs svg.icon {
          width: 20px;
          height: 20px;
        }
      }
      svg.icon {
        width: 24px;
        height: 24px;
        flex: none;
        fill: none;
        stroke: currentColor;
        stroke-width: 1.8;
        stroke-linecap: round;
        stroke-linejoin: round;
      }
      dl {
        display: grid;
        /* a long label wraps instead of leaving the value a column one letter wide */
        grid-template-columns: fit-content(45%) minmax(0, 1fr);
        gap: 8px 16px;
        margin: 0;
      }
      dt {
        color: var(--secondary-text-color);
      }
      dd {
        margin: 0;
        word-break: break-all;
      }
    `,
  ];
}

function normalizeCode(value: string): string {
  const raw = value.toUpperCase().replace(/[^A-Z0-9]/g, "");
  return raw.length === 8 ? `${raw.slice(0, 4)}-${raw.slice(4)}` : raw;
}

define("hubbub-app", HubbubApp);

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("./sw.js", { scope: "./" }).catch(() => undefined);
}
