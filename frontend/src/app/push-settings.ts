/** "Notifications" behind the initials: turn push on for this phone and choose what to get. */

import { LitElement, css, html, nothing } from "lit";

import { define } from "../components/define";
import { sharedStyles } from "../components/styles";
import type { Identity } from "../data/identity";
import {
  PUSH_TOPICS,
  type PushPrefs,
  type PushTopic,
  loadPushPrefs,
  savePushPrefs,
  sendSubscription,
  serverPushState,
  shoppingPushOffered,
  subscribe,
  topicsForServer,
} from "../data/push";
import type { Key, Localize } from "../localize";

const TOPIC_LABELS: Record<PushTopic, Key> = {
  reminders: "push.reminders",
  digest: "push.digest",
  tasks: "push.tasks",
  approvals: "push.approvals",
  shopping: "push.shopping",
};

/**
 * A child's device gets reminders of its own events and chores and the
 * answers to its own wishes (under "approvals"), never the family's summary.
 */
const CHILD_TOPICS: PushTopic[] = ["reminders", "tasks", "approvals"];
const CHILD_LABELS: Partial<Record<PushTopic, Key>> = { approvals: "push.answers" };

export function pushSupported(): boolean {
  return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
}

export function isIos(): boolean {
  return (
    /iPhone|iPad|iPod/.test(navigator.userAgent) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1)
  );
}

/**
 * At app start: keep the server's copy of the subscription current. The
 * browser may have replaced it, or the server may have dropped it after the
 * push service said it was gone.
 */
export async function ensurePush(identity: Identity): Promise<void> {
  if (!pushSupported()) return;
  const prefs = await loadPushPrefs();
  if (!prefs.enabled) return;
  const registration = await navigator.serviceWorker.ready;
  if (Notification.permission !== "granted") {
    // turned off in the browser's settings
    await sendSubscription(identity, null, prefs.topics).catch(() => undefined);
    await savePushPrefs({ ...prefs, enabled: false });
    return;
  }
  const [server, local] = await Promise.all([
    serverPushState(identity),
    registration.pushManager.getSubscription(),
  ]);
  // also when the server learned a topic (after an update at home) and does not have it yet
  const wanted = Object.entries(await topicsForServer(prefs.topics));
  const same = wanted.every(([topic, on]) => server.topics?.[topic as PushTopic] === on);
  if (!local || server.endpoint !== local.endpoint || !same) {
    await subscribe(registration, identity, prefs.topics);
  }
}

export class HubbubPushSettings extends LitElement {
  static override properties = {
    identity: { attribute: false },
    localize: { attribute: false },
    isAdult: { type: Boolean },
    prefs: { state: true },
    shopping: { state: true },
    busy: { state: true },
    problem: { state: true },
  };

  declare identity: Identity;
  declare localize: Localize;
  declare isAdult: boolean;
  declare prefs: PushPrefs | undefined;
  /** whether the server at home sends news of the shopping list */
  declare shopping: boolean;
  declare busy: boolean;
  declare problem: Key | undefined;

  constructor() {
    super();
    this.isAdult = true;
    this.shopping = false;
    this.busy = false;
  }

  override connectedCallback() {
    super.connectedCallback();
    void shoppingPushOffered().then((offered) => (this.shopping = offered));
    void loadPushPrefs().then((prefs) => {
      this.prefs = prefs;
      if (prefs.enabled && pushSupported() && Notification.permission === "denied") {
        this.problem = "push.denied";
      }
    });
  }

  override render() {
    const t = this.localize;
    if (!this.prefs) return nothing;
    if (!pushSupported()) {
      return html`<section class="card">
        <h2>${t("push.title")}</h2>
        <p class="hint">${t(isIos() ? "push.ios_hint" : "push.unsupported")}</p>
      </section>`;
    }
    const prefs = this.prefs;
    return html`<section class="card">
      <h2>${t("push.title")}</h2>
      <label class="switch">
        <input type="checkbox" name="push" .checked=${prefs.enabled} ?disabled=${this.busy}
          @change=${(e: Event) => this.toggle((e.target as HTMLInputElement).checked)} />
        ${t("push.enable")}
      </label>
      ${prefs.enabled
        ? html`<div class="topics">
            ${(this.isAdult ? PUSH_TOPICS : CHILD_TOPICS)
              .filter((topic) => topic !== "shopping" || this.shopping)
              .map(
              (topic) => html`<label>
                <input type="checkbox" name=${topic} .checked=${prefs.topics[topic]}
                  ?disabled=${this.busy}
                  @change=${(e: Event) =>
                    this.setTopic(topic, (e.target as HTMLInputElement).checked)} />
                ${t((!this.isAdult && CHILD_LABELS[topic]) || TOPIC_LABELS[topic])}
              </label>`,
            )}
          </div>`
        : nothing}
      ${this.problem ? html`<p class="hint" role="alert">${t(this.problem)}</p>` : nothing}
    </section>`;
  }

  private async toggle(on: boolean) {
    const prefs = this.prefs!;
    this.problem = undefined;
    if (on) {
      // asked right away: iOS allows the question only in direct reply to a tap
      const permission = await Notification.requestPermission();
      if (permission !== "granted") {
        this.problem = "push.denied";
        this.requestUpdate();
        return;
      }
    }
    this.busy = true;
    try {
      const registration = await navigator.serviceWorker.ready;
      if (on) {
        await subscribe(registration, this.identity, prefs.topics);
      } else {
        await (await registration.pushManager.getSubscription())?.unsubscribe();
        await sendSubscription(this.identity, null, prefs.topics);
        await savePushPrefs({ ...prefs, enabled: false });
      }
      this.prefs = await loadPushPrefs();
    } catch {
      this.problem = "push.failed";
    } finally {
      this.busy = false;
    }
  }

  private async setTopic(topic: PushTopic, value: boolean) {
    const prefs = { ...this.prefs!, topics: { ...this.prefs!.topics, [topic]: value } };
    this.busy = true;
    try {
      const registration = await navigator.serviceWorker.ready;
      const subscription = await registration.pushManager.getSubscription();
      await sendSubscription(this.identity, subscription?.toJSON() ?? null, prefs.topics);
      await savePushPrefs(prefs);
      this.prefs = prefs;
    } catch {
      this.problem = "push.failed";
    } finally {
      this.busy = false;
    }
  }

  static override styles = [
    sharedStyles,
    css`
      :host {
        display: block;
      }
      h2 {
        margin: 0 0 12px;
        font-size: 1.1rem;
      }
      label {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 6px 0;
      }
      .switch {
        font-weight: 500;
      }
      .topics {
        padding-left: 8px;
        border-left: 3px solid var(--divider-color, #e0e0e0);
        margin: 4px 0 0 8px;
      }
      input[type="checkbox"] {
        width: 20px;
        height: 20px;
      }
      .hint {
        color: var(--secondary-text-color);
        margin: 8px 0 0;
      }
    `,
  ];
}

define("hubbub-push-settings", HubbubPushSettings);
