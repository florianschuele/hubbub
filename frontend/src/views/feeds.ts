import { css, html, LitElement, nothing } from "lit";

import { define } from "../components/define";
import { sharedStyles } from "../components/styles";
import { type CreatedFeed, type Feed, type FeedApi, type FeedScope, webcalUrl } from "../data/feeds";
import { GatewayError } from "../data/gateway-transport";
import type { Replica } from "../data/replica";
import type { Key, Localize } from "../localize";

const ERRORS: Record<string, Key> = {
  adults_only: "feeds.ask_adult",
  remote_access_off: "feeds.error.remote_access_off",
  too_many_feeds: "feeds.error.too_many_feeds",
  too_many_requests: "feeds.error.too_many_requests",
};

/**
 * "Calendar on the phone": subscription addresses for a phone's own calendar
 * app and its widgets. In the panel an admin makes them for anyone
 * (`memberId` unset: a member is picked); on a phone, for its own member.
 */
export class HubbubFeeds extends LitElement {
  static override properties = {
    api: { attribute: false },
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    memberId: { attribute: false },
    canCreate: { type: Boolean },
    feeds: { state: true },
    created: { state: true },
    scope: { state: true },
    member: { state: true },
    error: { state: true },
    busy: { state: true },
    copied: { state: true },
  };

  declare api: FeedApi;
  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  /** the phone's own member; unset in the panel */
  declare memberId: string | undefined;
  /** false on a child's device: an adult makes a child's address in the panel */
  declare canCreate: boolean;
  declare feeds: Feed[] | undefined;
  declare created: CreatedFeed | null;
  declare scope: FeedScope;
  declare member: string;
  declare error: string | null;
  declare busy: boolean;
  declare copied: boolean;

  constructor() {
    super();
    this.created = null;
    this.canCreate = true;
    this.scope = "mine";
    this.member = "";
    this.error = null;
    this.busy = false;
    this.copied = false;
  }

  override connectedCallback() {
    super.connectedCallback();
    void this.load();
  }

  private async load() {
    try {
      this.feeds = await this.api.list();
    } catch {
      this.feeds = undefined; // an older Home Assistant, or offline: say nothing
    }
  }

  private fail(err: unknown) {
    const code =
      err instanceof GatewayError
        ? (err.code ?? "")
        : err && typeof err === "object" && "message" in err
          ? String(err.message)
          : "";
    this.error = this.localize(ERRORS[code] ?? "feeds.error.failed");
  }

  private async create() {
    const memberId = this.memberId ?? (this.member || this.members()[0]?.id);
    if (!memberId) return;
    this.busy = true;
    this.error = null;
    this.copied = false;
    try {
      this.created = await this.api.create(memberId, this.scope);
      await this.load();
    } catch (err) {
      this.fail(err);
    } finally {
      this.busy = false;
    }
  }

  private async revoke(feed: Feed) {
    this.busy = true;
    this.error = null;
    try {
      await this.api.revoke(feed.id);
      if (this.created?.feed.id === feed.id) this.created = null;
      await this.load();
    } catch (err) {
      this.fail(err);
    } finally {
      this.busy = false;
    }
  }

  private members() {
    return this.replica.list("members").sort((a, b) => a.created_at.localeCompare(b.created_at));
  }

  override render() {
    const t = this.localize;
    if (!this.feeds) return nothing;
    const name = (id: string) => this.replica.get("members", id)?.name ?? "–";
    return html`<section class="card">
      <h2>${t("feeds.title")}</h2>
      <p class="muted">${t("feeds.hint")}</p>
      ${this.error ? html`<p class="error" role="alert">${this.error}</p>` : nothing}
      ${this.created ? this.renderCreated(this.created) : nothing}
      ${this.feeds.length
        ? html`<ul class="feeds">
            ${this.feeds.map(
              (f) => html`<li>
                <div class="grow">
                  <strong>${this.memberId ? t(`feeds.scope.${f.scope}`) : name(f.member_id)}</strong>
                  ${this.memberId ? nothing : html` · ${t(`feeds.scope.${f.scope}`)}`}
                  ${f.name ? html` · ${f.name}` : nothing}
                  <div class="muted small">
                    ${t("feeds.made")}: ${formatTime(f.created_at)} ·
                    ${t("feeds.last_used")}: ${f.last_used ? formatTime(f.last_used) : t("feeds.never")}
                  </div>
                </div>
                <button class="text danger" ?disabled=${this.busy} @click=${() => this.revoke(f)}>
                  ${t("feeds.revoke")}</button>
              </li>`,
            )}
          </ul>`
        : nothing}
      ${this.canCreate ? this.renderCreate() : html`<p class="muted">${t("feeds.ask_adult")}</p>`}
    </section>`;
  }

  private renderCreate() {
    const t = this.localize;
    return html`<div class="row">
      ${this.memberId
        ? nothing
        : html`<select aria-label=${t("feeds.for")} @change=${(e: Event) =>
            (this.member = (e.target as HTMLSelectElement).value)}>
            ${this.members().map(
              (m) => html`<option value=${m.id} ?selected=${this.member === m.id}>
                ${t("feeds.for")}: ${m.name}</option>`,
            )}
          </select>`}
      <select aria-label=${t("feeds.which")} @change=${(e: Event) =>
        (this.scope = (e.target as HTMLSelectElement).value as FeedScope)}>
        ${(["mine", "family"] as FeedScope[]).map(
          (s) => html`<option value=${s} ?selected=${this.scope === s}>${t(`feeds.scope.${s}`)}</option>`,
        )}
      </select>
      <button class="primary" ?disabled=${this.busy} @click=${() => this.create()}>
        ${t("feeds.create")}</button>
    </div>`;
  }

  private renderCreated(created: CreatedFeed) {
    const t = this.localize;
    return html`<div class="created" role="status">
      <p><strong>${t("feeds.created")}</strong> ${t("feeds.once")}</p>
      <input readonly aria-label=${t("feeds.address")} .value=${created.url}
        @focus=${(e: Event) => (e.target as HTMLInputElement).select()} />
      <div class="row">
        ${webcalUrl(created.url)
          ? html`<a class="button primary" href=${webcalUrl(created.url)}>${t("feeds.open")}</a>`
          : nothing}
        <button class="text" @click=${async () => {
          await navigator.clipboard?.writeText(created.url);
          this.copied = true;
        }}>${this.copied ? t("feeds.copied") : t("feeds.copy")}</button>
        <button class="text" @click=${() => {
          this.created = null;
          void this.load();
        }}>${t("feeds.done")}</button>
      </div>
      <p class="muted small">${t("feeds.how_iphone")}</p>
      <p class="muted small">${t("feeds.how_android")}</p>
    </div>`;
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
      .error {
        color: var(--error-color, #db4437);
      }
      ul.feeds {
        list-style: none;
        margin: 8px 0;
        padding: 0;
      }
      ul.feeds li {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 6px 0;
      }
      .grow {
        flex: 1;
      }
      .row {
        display: flex;
        gap: 8px;
        flex-wrap: wrap;
        align-items: center;
        margin-top: 8px;
      }
      .created {
        margin: 8px 0 12px;
        padding: 12px;
        border-radius: 8px;
        background: var(--secondary-background-color, #f2f2f2);
      }
      .created input {
        width: 100%;
        box-sizing: border-box;
        font-family: monospace;
      }
      a.button {
        display: inline-flex;
        align-items: center;
        min-height: 36px;
        padding: 0 12px;
        border-radius: 8px;
        text-decoration: none;
        background: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #fff);
      }
    `,
  ];
}

function formatTime(iso: string): string {
  return new Date(iso).toLocaleString([], { dateStyle: "short", timeStyle: "short" });
}

define("hubbub-feeds", HubbubFeeds);
