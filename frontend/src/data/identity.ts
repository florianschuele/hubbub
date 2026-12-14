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
