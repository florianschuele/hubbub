/** The pairing link: `<app>#pair=<base64url JSON {v, u, s}>` (the fragment never reaches a server). */

import { fromB64url } from "../data/encoding";

export interface PairingInvite {
  gatewayUrl: string;
  secret: string;
}

export function parsePairingFragment(hash: string): PairingInvite | null {
  const match = /^#pair=([A-Za-z0-9_-]+)$/.exec(hash);
  if (!match) return null;
  try {
    const data = JSON.parse(new TextDecoder().decode(fromB64url(match[1]))) as {
      v?: number;
      u?: string;
      s?: string;
    };
    if (data.v !== 1 || typeof data.u !== "string" || typeof data.s !== "string") return null;
    const url = normalizeGatewayUrl(data.u);
    if (!url || !/^[A-Za-z0-9_-]{16,64}$/.test(data.s)) return null;
    return { gatewayUrl: url, secret: data.s };
  } catch {
    return null;
  }
}

/** https://host[:port] only; http only for loopback (development). */
export function normalizeGatewayUrl(value: string): string | null {
  let url: URL;
  try {
    url = new URL(value.includes("://") ? value.trim() : `https://${value.trim()}`);
  } catch {
    return null;
  }
  const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  if (url.protocol !== "https:" && !(url.protocol === "http:" && loopback)) return null;
  if (url.username || url.password || url.search || (url.pathname !== "/" && url.pathname !== ""))
    return null;
  return url.origin;
}
