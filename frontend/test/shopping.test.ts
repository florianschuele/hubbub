import { describe, expect, it } from "vitest";

import { Replica } from "../src/data/replica";
import { addToShopping, openNames, QUICK_ITEMS, quickItemFor, quickName } from "../src/data/shopping";

describe("adding to a shopping list", () => {
  it("adds once, brings back what was bought, and leaves other lists alone", () => {
    const r = new Replica();
    const groceries = r.create("shopping_lists", { name: "Groceries" });
    const pharmacy = r.create("shopping_lists", { name: "Pharmacy" });
    r.create("shopping_items", { list_id: groceries, name: "Milk", position: 3 });
    const bread = r.create("shopping_items", { list_id: groceries, name: "Bread", checked: true, position: 1 });
    r.create("shopping_items", { list_id: pharmacy, name: "Bananas" });

    expect(addToShopping(r, groceries, "milk ")).toBe("present");
    expect(addToShopping(r, groceries, "BREAD")).toBe("back");
    expect(r.get("shopping_items", bread)).toMatchObject({ checked: false, position: 4 });
    expect(addToShopping(r, groceries, " Bananas")).toBe("added");
    expect(addToShopping(r, groceries, "Bananas")).toBe("present");

    const open = r.list("shopping_items").filter((i) => i.list_id === groceries && !i.checked);
    expect(open.map((i) => [i.name, i.position]).sort()).toEqual([["Bananas", 5], ["Bread", 4], ["Milk", 3]]);
    expect(openNames(r, groceries)).toEqual(new Set(["milk", "bread", "bananas"]));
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
