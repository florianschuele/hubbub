/**
 * Calendar feeds: an address a phone's own calendar app subscribes to, so
 * Hubbub's events show in that calendar and its widgets. The address holds a
 * secret and is shown once, when it is made; Home Assistant keeps only a hash.
 */

import { signedFetch } from "./gateway-transport";
import type { HaAdmin } from "./ha-transport";
import type { Identity } from "./identity";

export type FeedScope = "mine" | "family";

export interface Feed {
  id: string;
  member_id: string;
  scope: FeedScope;
  created_at: string;
  /** the phone that asked for it; null: made in the panel */
  device_id: string | null;
  name: string | null;
  last_used: string | null;
}

export interface CreatedFeed {
  feed: Feed;
  /** https address with the secret: shown this once */
  url: string;
}

/** What the feed settings need, from the panel (any member) or a phone (its own). */
export interface FeedApi {
  list(): Promise<Feed[]>;
  create(memberId: string, scope: FeedScope, name?: string): Promise<CreatedFeed>;
  revoke(feedId: string): Promise<void>;
}

/** The same address for calendar apps: webcal:// opens the calendar on iPhones and Macs. */
/** The address for calendar apps; null unless it is http(s) (never a javascript: link). */
export const webcalUrl = (url: string): string | null =>
  /^https?:\/\/[^/]/i.test(url) ? url.replace(/^https?:/i, "webcal:") : null;

export function panelFeeds(admin: HaAdmin): FeedApi {
  return {
    list: async () => (await admin.feeds()).feeds,
    create: (memberId, scope, name) => admin.createFeed(memberId, scope, name),
    revoke: async (feedId) => void (await admin.revokeFeed(feedId)),
  };
}

type SigningIdentity = Pick<Identity, "gatewayUrl" | "deviceId" | "privateKey">;

export function phoneFeeds(identity: SigningIdentity): FeedApi {
  return {
    list: async () => ((await (await signedFetch(identity, "GET", "/feeds")).json()) as { feeds: Feed[] }).feeds,
    // a phone only makes feeds for its own member; the gateway knows which
    create: async (_memberId, scope, name) =>
      (await (await signedFetch(identity, "POST", "/feeds", { scope, name })).json()) as CreatedFeed,
    revoke: async (feedId) => void (await signedFetch(identity, "DELETE", "/feeds", { id: feedId })),
  };
}
