/** Transport over the user's own sync gateway, with signed requests. */

import type { Identity } from "./identity";
import { signRequest } from "./identity";
import type { Op, SyncResponse, Transport } from "./types";

const PREFIX = "/api/hubbub/v1";
const encoder = new TextEncoder();

export class GatewayError extends Error {
  constructor(readonly status: number) {
    super(`gateway answered ${status}`);
  }
}

type SigningIdentity = Pick<Identity, "gatewayUrl" | "deviceId" | "privateKey">;

export async function signedFetch(
  identity: SigningIdentity,
  method: string,
  endpoint: string,
  payload?: unknown,
  signal?: AbortSignal,
): Promise<Response> {
  const path = PREFIX + endpoint;
  const body = payload === undefined ? new Uint8Array() : encoder.encode(JSON.stringify(payload));
  const headers = await signRequest(identity, method, path, body);
  if (payload !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(new URL(path, identity.gatewayUrl), {
    method,
    headers,
    body: payload === undefined ? undefined : body,
    credentials: "omit",
    cache: "no-store",
    referrerPolicy: "no-referrer",
    signal,
  });
  if (!response.ok) throw new GatewayError(response.status);
  return response;
}

/** Register a new device during an open pairing window (unsigned). */
export async function pairDevice(
  gatewayUrl: string,
  credential: { secret: string } | { code: string },
  publicKey: string,
  name: string,
): Promise<string> {
  const response = await fetch(new URL(PREFIX + "/pair", gatewayUrl), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...credential, public_key: publicKey, name }),
    credentials: "omit",
    cache: "no-store",
    referrerPolicy: "no-referrer",
  });
  if (response.status !== 201) throw new GatewayError(response.status);
  return ((await response.json()) as { device_id: string }).device_id;
}

export interface PairStatus {
  status: "pending" | "active";
  member_id?: string;
  household_name?: string;
  capabilities?: string[];
}

export async function pairStatus(identity: SigningIdentity): Promise<PairStatus> {
  return (await signedFetch(identity, "GET", "/pair/status")).json() as Promise<PairStatus>;
}

export async function signOut(identity: SigningIdentity): Promise<void> {
  await signedFetch(identity, "DELETE", "/device");
}

export class GatewayTransport implements Transport {
  constructor(private readonly identity: SigningIdentity) {}

  async sync(cursor: number | null, ops: Op[]): Promise<SyncResponse> {
    const response = await signedFetch(this.identity, "POST", "/sync", { cursor, ops });
    return (await response.json()) as SyncResponse;
  }

  /** Live nudges over a streamed fetch (EventSource cannot send signed headers). */
  async subscribe(onNudge: (cursor: number) => void): Promise<() => void> {
    const controller = new AbortController();
    let retry = 2_000;
    const loop = async () => {
      while (!controller.signal.aborted) {
        try {
          const response = await signedFetch(
            this.identity,
            "GET",
            "/stream",
            undefined,
            controller.signal,
          );
          retry = 2_000;
          await readLines(response, (line) => {
            const message = JSON.parse(line) as { cursor?: number };
            if (typeof message.cursor === "number") onNudge(message.cursor);
          });
        } catch {
          if (controller.signal.aborted) return;
          retry = Math.min(retry * 2, 60_000);
        }
        await new Promise((resolve) => setTimeout(resolve, retry));
      }
    };
    void loop();
    return () => controller.abort();
  }
}

async function readLines(response: Response, onLine: (line: string) => void): Promise<void> {
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    let index: number;
    while ((index = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, index).trim();
      buffer = buffer.slice(index + 1);
      if (line) onLine(line);
    }
  }
}
