import { describe, expect, it } from "vitest";

import fixture from "../../tests/fixtures/aisles.json";
import { aisleIndex, aisleOf, AISLES, byAisle, chosenAisle, guessAisle } from "../src/data/aisles";
import { QUICK_ITEMS } from "../src/data/shopping";

describe("the order of the shop", () => {
  it("places names as the server does", () => {
    for (const [name, aisle] of Object.entries(fixture.names)) expect([name, guessAisle(name)]).toEqual([name, aisle]);
  });

  it("has a place for everything to tap", () => {
    for (const [, en, de] of QUICK_ITEMS) {
      expect(guessAisle(en)).not.toBe("other");
      expect(guessAisle(de)).not.toBe("other");
    }
  });

  it("lets a chosen group win, and sorts group by group", () => {
    expect(aisleOf({ name: "Gummibärchen", category: "household" })).toBe("household");
    expect(aisleOf({ name: "Gummibärchen", category: "Süßes" })).toBe("snacks");
    // picking the group the name has anyway stores none, so a new name can move it
    expect(chosenAisle("Gummibärchen", "snacks")).toBeNull();
    expect(chosenAisle("Gummibärchen", "household")).toBe("household");
    expect(AISLES.map((a) => a.id).at(-1)).toBe("other");
    expect(aisleIndex("nonsense")).toBe(AISLES.length - 1);
    const items = [
      { name: "Wine", category: null, position: 1 },
      { name: "Screws", category: null, position: 2 },
      { name: "Milk", category: null, position: 4 },
      { name: "Apples", category: null, position: 5 },
      { name: "Butter", category: null, position: 3 },
    ];
    const groups = byAisle(items, (a, b) => a.position - b.position);
    expect(groups.map((g) => [g.aisle.id, g.items.map((i) => i.name)])).toEqual([
      ["produce", ["Apples"]],
      ["dairy", ["Butter", "Milk"]],
      ["alcohol", ["Wine"]],
      ["other", ["Screws"]],
    ]);
  });
});
