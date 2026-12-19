import { describe, expect, it } from "vitest";

import { Replica } from "../src/data/replica";
import { addedBy, openNames, QUICK_ITEMS, quickItemFor, quickName } from "../src/data/shopping";

describe("what is on a shopping list", () => {
  it("names what is still to buy, list by list", () => {
    const r = new Replica();
    const groceries = r.create("shopping_lists", { name: "Groceries" });
    const pharmacy = r.create("shopping_lists", { name: "Pharmacy" });
    r.create("shopping_items", { list_id: groceries, name: "Milk ", position: 3 });
    r.create("shopping_items", { list_id: groceries, name: "Bread", checked: true, position: 1 });
    r.create("shopping_items", { list_id: pharmacy, name: "Plasters" });
    expect(openNames(r, groceries)).toEqual(new Set(["milk"]));
  });

  it("knows who put something on it", () => {
    const r = new Replica();
    const mia = r.create("members", { name: "Mia", kind: "child" });
    const list = r.create("shopping_lists", { name: "Groceries" });
    const bears = r.create("shopping_items", { list_id: list, name: "Gummy bears", added_by: mia });
    const milk = r.create("shopping_items", { list_id: list, name: "Milk", added_by: null });
    const gone = r.create("shopping_items", { list_id: list, name: "Cake", added_by: "01REMOVED0000000000000000" });
    expect(addedBy(r, r.get("shopping_items", bears)!)?.name).toBe("Mia");
    expect(addedBy(r, r.get("shopping_items", milk)!)).toBeUndefined();
    expect(addedBy(r, r.get("shopping_items", gone)!)).toBeUndefined();
  });
});

describe("pictures of things to buy", () => {
  it("finds a picture by its name in either language", () => {
    expect(quickItemFor("Milch")?.[0]).toBe("🥛");
    expect(quickItemFor(" milk")?.[0]).toBe("🥛");
    expect(quickItemFor("Äpfel")?.[0]).toBe("🍎");
    expect(quickItemFor("Spaghetti")).toBeUndefined();
  });

  it("names each in the language of the texts", () => {
    const [milk] = QUICK_ITEMS;
    expect(quickName(milk, "de")).toBe("Milch");
    expect(quickName(milk, "en")).toBe("Milk");
  });
});
