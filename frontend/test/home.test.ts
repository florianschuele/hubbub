import { describe, expect, it } from "vitest";

import { byArea, type HomeThing, homeRows, isHeating, joinGroups, stepTarget } from "../src/data/home";

const thing = (id: string, area: string | null, extra: Partial<HomeThing> = {}): HomeThing => ({
  id,
  name: id,
  area,
  kind: "climate",
  reachable: true,
  ...extra,
});

describe("byArea", () => {
  it("keeps the order things come in, and puts those without an area last", () => {
    const groups = byArea([
      thing("a", "Kitchen"),
      thing("b", null),
      thing("c", "Attic"),
      thing("d", "Kitchen"),
    ]);
    expect(groups.map(([area, things]) => [area, things.map((t) => t.id)])).toEqual([
      ["Kitchen", ["a", "d"]],
      ["Attic", ["c"]],
      [null, ["b"]],
    ]);
  });
});

describe("stepTarget", () => {
  it("goes up and down on the thermostat's own steps", () => {
    const living = thing("living", null, { step: 0.5, min: 7, max: 28 });
    expect(stepTarget(living, 21, 1)).toBe(21.5);
    expect(stepTarget(living, 21, -1)).toBe(20.5);
    // from an odd value onto the steps first
    expect(stepTarget(living, 21.3, 1)).toBe(22);
    // finer steps than half a degree: half a degree a tap all the same
    const fine = thing("fine", null, { step: 0.1 });
    expect(stepTarget(fine, 20, 1)).toBe(20.5);
    const whole = thing("whole", null, { step: 1 });
    expect(stepTarget(whole, 20, 1)).toBe(21);
  });

  it("stays within the thermostat's limits", () => {
    const limited = thing("limited", null, { step: 0.5, min: 16, max: 22 });
    expect(stepTarget(limited, 22, 1)).toBe(22);
    expect(stepTarget(limited, 16, -1)).toBe(16);
  });

  it("takes half a degree when the thermostat does not say", () => {
    expect(stepTarget(thing("plain", null), 20, 1)).toBe(20.5);
  });
});

describe("rows, groups and the heating", () => {
  const choice = {
    entity_ids: ["light.kitchen", "climate.living", "switch.heater", "climate.window", "climate.hall"],
    groups: [["climate.living", "climate.window"]],
  };

  it("makes one row of a group, where its first thermostat was picked", () => {
    expect(homeRows(choice)).toEqual([
      ["light.kitchen"],
      ["climate.living", "climate.window"],
      ["switch.heater"],
      ["climate.hall"],
    ]);
  });

  it("joins a row into another, and keeps only real groups", () => {
    expect(joinGroups(homeRows(choice), "climate.hall", "climate.living")).toEqual([
      ["climate.living", "climate.window", "climate.hall"],
    ]);
    // a group joining another brings all its thermostats
    const rows = [["climate.a", "climate.b"], ["climate.c"], ["light.x"]];
    expect(joinGroups(rows, "climate.a", "climate.c")).toEqual([["climate.c", "climate.a", "climate.b"]]);
  });

  it("puts thermostats and the switches an admin chose with the heating", () => {
    const thing = (kind: HomeThing["kind"], heating?: boolean): HomeThing => ({
      id: "x",
      name: "x",
      area: null,
      kind,
      reachable: true,
      heating,
    });
    expect(isHeating(thing("climate"))).toBe(true); // an older Hubbub says nothing
    expect(isHeating(thing("switch"))).toBe(false);
    expect(isHeating(thing("switch", true))).toBe(true);
    expect(isHeating(thing("light", false))).toBe(false);
  });
});
