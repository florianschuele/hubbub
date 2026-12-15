import { describe, expect, it } from "vitest";

import cases from "../../tests/fixtures/ingredients.json";
import {
  addToList,
  ingredients,
  mainMeal,
  mealsOn,
  nextNotePosition,
  notesOn,
  parseIngredient,
  weekStart,
} from "../src/data/meals";
import { Replica } from "../src/data/replica";
import type { Meal } from "../src/data/types";

describe("parseIngredient", () => {
  // the same cases run against the server's parser (tests/domain/test_meals.py)
  it.each(cases as [string, string | null, number | null, string | null][])(
    "%j",
    (line, name, quantity, unit) => {
      expect(parseIngredient(line)).toEqual(name === null ? null : { name, quantity, unit });
    },
  );

  it("caps long lists", () => {
    const lines = Array.from({ length: 60 }, (_, n) => `item ${n}`).join("\n");
    expect(ingredients({ ingredients: lines })).toHaveLength(40);
  });
});

describe("meal plan", () => {
  it("orders a day's meals and picks the main one", () => {
    const r = new Replica();
    r.create("meals", { date: "2026-12-15", title: "Pasta" });
    r.create("meals", { date: "2026-12-15", slot: "breakfast", title: "Porridge" });
    r.create("meals", { date: "2026-12-15", slot: "lunch", title: "Soup" });
    r.create("meals", { date: "2026-12-16", title: "Pizza" });
    const day = mealsOn(r, "2026-12-15");
    expect(day.map((m) => m.title)).toEqual(["Porridge", "Soup", "Pasta"]);
    expect(mainMeal(day)?.title).toBe("Pasta");
    expect(mainMeal(day.slice(0, 2))?.title).toBe("Soup");
    expect(mainMeal([])).toBeUndefined();
  });

  it("puts ingredients on a list once", () => {
    const r = new Replica();
    const list = r.create("shopping_lists", { name: "Groceries" });
    r.create("shopping_items", { list_id: list, name: "MILK", position: 4 });
    r.create("shopping_items", { list_id: list, name: "Onion", checked: true });
    const id = r.create("meals", {
      date: "2026-12-15",
      title: "Pasta",
      ingredients: "500 g pasta\n\n- 1 onion\n200 ml milk\nsalt\nSalt\n",
    });
    const meal = r.get("meals", id) as Meal;
    expect(addToList(r, meal, list)).toEqual({ added: 3, skipped: 2 });
    const added = r.list("shopping_items").filter((i) => !i.checked && i.name !== "MILK");
    expect(added.map((i) => [i.name, i.quantity ?? null, i.unit ?? null, i.position])).toEqual([
      ["pasta", 500, "g", 5],
      ["onion", 1, null, 6],
      ["salt", null, null, 7],
    ]);
    expect(addToList(r, meal, list)).toEqual({ added: 0, skipped: 5 });
  });

  it("finds the Monday of a week", () => {
    expect(weekStart("2026-12-15")).toBe("2026-12-14");
    expect(weekStart("2026-12-14")).toBe("2026-12-14");
    expect(weekStart("2026-12-20")).toBe("2026-12-14");
    expect(weekStart("2027-01-01")).toBe("2026-12-28");
  });
});

describe("pinboard", () => {
  it("shows current notes, newest first", () => {
    const r = new Replica();
    r.create("notes", { text: "Old", until: "2026-12-14", position: nextNotePosition(r) });
    r.create("notes", { text: "Wifi", position: nextNotePosition(r) });
    r.create("notes", { text: "Sleepover", until: "2026-12-15", position: nextNotePosition(r) });
    expect(notesOn(r, "2026-12-15").map((n) => n.text)).toEqual(["Sleepover", "Wifi"]);
    expect(notesOn(r, "2026-12-16").map((n) => n.text)).toEqual(["Wifi"]);
  });
});
