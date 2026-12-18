/**
 * Lights, switches and thermostats in the app (the Home tab). An admin picks
 * them in the panel; every paired phone and tablet may switch them, through
 * the gateway, and nothing else in Home Assistant.
 */

import { signedFetch } from "./gateway-transport";
import type { Identity } from "./identity";

export interface HomeThing {
  id: string;
  name: string;
  area: string | null;
  kind: "light" | "switch" | "climate";
  reachable: boolean;
  /** lights and switches */
  on?: boolean;
  /** thermostats: "heat", "off", ...; and what it does right now ("heating", "idle") */
  mode?: string | null;
  action?: string | null;
  current?: number | null;
  /** null: the thermostat only measures */
  target?: number | null;
  min?: number | null;
  max?: number | null;
  step?: number;
  unit?: string;
  /** on the heating part: thermostats, and switches an admin put there (older Hubbub: undefined) */
  heating?: boolean;
  /** several thermostats acting as one: their entities (the first is the row's ID) */
  members?: string[];
}

/** Whether a thing belongs with the heating (a heater's socket can, too). */
export function isHeating(thing: HomeThing): boolean {
  return thing.heating ?? thing.kind === "climate";
}

export interface HomeApi {
  things(): Promise<HomeThing[]>;
  switchTo(id: string, on: boolean): Promise<HomeThing[]>;
  setTemperature(id: string, temperature: number): Promise<HomeThing[]>;
}

type SigningIdentity = Pick<Identity, "gatewayUrl" | "deviceId" | "privateKey">;

export function phoneHome(identity: SigningIdentity): HomeApi {
  const post = async (body: Record<string, unknown>) => {
    const response = await signedFetch(identity, "POST", "/home", body);
    return ((await response.json()) as { things: HomeThing[] }).things;
  };
  return {
    things: async () => {
      const response = await signedFetch(identity, "GET", "/home");
      return ((await response.json()) as { things: HomeThing[] }).things;
    },
    switchTo: (id, on) => post({ entity_id: id, on }),
    setTemperature: (id, temperature) => post({ entity_id: id, temperature }),
  };
}

/** The things of one tab, by area in the order they come; those without an area last. */
export function byArea(things: HomeThing[]): [string | null, HomeThing[]][] {
  const groups = new Map<string | null, HomeThing[]>();
  for (const thing of things) {
    const group = groups.get(thing.area) ?? [];
    group.push(thing);
    groups.set(thing.area, group);
  }
  const named = [...groups].filter(([area]) => area !== null);
  const rest = groups.get(null);
  return rest ? [...named, [null, rest]] : named;
}

/**
 * The setpoint after a tap on − or +: on the thermostat's steps but at least half a
 * degree (a child should not need five taps for it), within its limits.
 */
export function stepTarget(thing: HomeThing, from: number, direction: 1 | -1): number {
  const step = Math.max(thing.step && thing.step > 0 ? thing.step : 0.5, 0.5);
  let next = Math.round(from / step) * step + direction * step;
  if (typeof thing.min === "number") next = Math.max(next, thing.min);
  if (typeof thing.max === "number") next = Math.min(next, thing.max);
  return Math.round(next * 10) / 10;
}

/** The picked entities as rows: one entity, or a group of thermostats (first one first). */
export function homeRows(choice: { entity_ids: string[]; groups: string[][] }): string[][] {
  const byFirst = new Map(choice.groups.map((group) => [group[0], group]));
  const later = new Set(choice.groups.flatMap((group) => group.slice(1)));
  return choice.entity_ids.filter((id) => !later.has(id)).map((id) => byFirst.get(id) ?? [id]);
}

/** The groups after the row ``id`` joined the row ``into`` (its thermostats go after). */
export function joinGroups(rows: string[][], id: string, into: string): string[][] {
  const moving = rows.find((row) => row[0] === id) ?? [id];
  return rows
    .filter((row) => row[0] !== id)
    .map((row) => (row[0] === into ? [...row, ...moving] : row))
    .filter((row) => row.length > 1);
}
