/**
 * The device's identity: a non-extractable ECDSA P-256 key pair (DESIGN.md 7.3).
 * Scripts can sign with the private key but can never read or export it.
 */

import { b64url, fromB64url, hex } from "./encoding";
import { kv } from "./idb";

export type DeviceStatus = "pending" | "active";

export interface Identity {
  gatewayUrl: string;
  deviceId: string;
  privateKey: CryptoKey;
  publicKey: string; // base64url SPKI
  status: DeviceStatus;
  check: string;
  memberId?: string;
  householdName?: string;
}

const KEY = "identity";
const encoder = new TextEncoder();

export const loadIdentity = () => kv.get<Identity>(KEY);
export const saveIdentity = (identity: Identity) => kv.set(KEY, identity);
export const forgetEverything = () => kv.clear();

export async function createKeyPair(): Promise<{ privateKey: CryptoKey; publicKey: string }> {
  const pair = await crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, false, [
    "sign",
    "verify",
  ]);
  const spki = await crypto.subtle.exportKey("spki", pair.publicKey);
  return { privateKey: pair.privateKey, publicKey: b64url(spki) };
}

/** Four digits the phone and the HA panel both show; they differ if a key was swapped. */
export async function checkDigits(credential: string, publicKey: string): Promise<string> {
  const prefix = encoder.encode(`hubbub-check\0${credential}\0`);
  const key = fromB64url(publicKey);
  const data = new Uint8Array(prefix.length + key.length);
  data.set(prefix);
  data.set(key, prefix.length);
  const digest = new DataView(await crypto.subtle.digest("SHA-256", data));
  return String(digest.getUint32(0) % 10000).padStart(4, "0");
}

// ----------------------------------------------------------------- pairing
// The phone proves it knows the pairing secret or code without sending it
// (custom_components/hubbub/gateway/pairing.py has the same derivation).

export type PairingVia = "secret" | "code";
export const CODE_ITERATIONS = 100_000;

function concat(...parts: Uint8Array[]): Uint8Array<ArrayBuffer> {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let offset = 0;
  for (const part of parts) {
    out.set(part, offset);
    offset += part.length;
  }
  return out;
}

/** The HMAC key both sides derive from the credential (slow for the short code). */
export async function pairingKey(
  credential: string,
  via: PairingVia,
  publicKey: string,
): Promise<CryptoKey> {
  let raw: Uint8Array<ArrayBuffer> = encoder.encode(credential);
  if (via === "code") {
    const base = await crypto.subtle.importKey("raw", raw, "PBKDF2", false, ["deriveBits"]);
    const salt = concat(encoder.encode("hubbub-code\0"), fromB64url(publicKey));
    const bits = await crypto.subtle.deriveBits(
      { name: "PBKDF2", hash: "SHA-256", salt, iterations: CODE_ITERATIONS },
      base,
      256,
    );
    raw = new Uint8Array(bits);
  }
  return crypto.subtle.importKey("raw", raw, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
}

/** What the phone sends instead of the credential. */
export async function phoneProof(key: CryptoKey, publicKey: string): Promise<string> {
  const message = concat(encoder.encode("hubbub-pair\0"), fromB64url(publicKey));
  return b64url(await crypto.subtle.sign("HMAC", key, message));
}

/** What Home Assistant must answer: it knew the credential too. */
export async function serverProof(
  key: CryptoKey,
  deviceId: string,
  publicKey: string,
): Promise<string> {
  const message = concat(
    encoder.encode(`hubbub-server\0${deviceId}\0`),
    fromB64url(publicKey),
  );
  return b64url(await crypto.subtle.sign("HMAC", key, message));
}

/** Headers for a signed gateway request. */
export async function signRequest(
  identity: Pick<Identity, "gatewayUrl" | "deviceId" | "privateKey">,
  method: string,
  path: string,
  body: Uint8Array<ArrayBuffer>,
  now: number = Date.now(),
): Promise<Record<string, string>> {
  const timestamp = String(now);
  const nonce = b64url(crypto.getRandomValues(new Uint8Array(16)));
  const host = new URL(identity.gatewayUrl).host;
  const bodyHash = hex(await crypto.subtle.digest("SHA-256", body));
  const message = ["HUBBUB1", host, method.toUpperCase(), path, timestamp, nonce, bodyHash].join(
    "\n",
  );
  const signature = await crypto.subtle.sign(
    { name: "ECDSA", hash: "SHA-256" },
    identity.privateKey,
    encoder.encode(message),
  );
  return {
    "X-Hubbub-Device": identity.deviceId,
    "X-Hubbub-Timestamp": timestamp,
    "X-Hubbub-Nonce": nonce,
    "X-Hubbub-Signature": b64url(signature),
  };
}
