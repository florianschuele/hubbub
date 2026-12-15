/**
 * The meal plan and the pinboard. The ingredient parser follows
 * custom_components/hubbub/domain/meals.py rule for rule; both run the cases
 * in tests/fixtures/ingredients.json.
 */

import type { Replica } from "./replica";
import type { Fields, Meal, MealSlot, Note } from "./types";

export const SLOTS: MealSlot[] = ["breakfast", "lunch", "dinner", "snack"];
export const MAX_INGREDIENTS = 40;

const UNITS = new Set([
  ...["g", "kg", "mg", "ml", "cl", "dl", "l"],
  ...["tsp", "tbsp", "cup", "cups", "oz", "lb", "lbs", "pinch", "can", "cans", "pack", "packs"],
  ...["tl", "el", "prise", "prisen", "dose", "dosen", "pck", "pck.", "pkg", "packung"],
  ...["packungen", "bund", "becher", "glas", "gläser", "stück", "stk", "stk.", "zehe", "zehen"],
  ...["scheibe", "scheiben", "pcs", "x"],
  ...["clove", "cloves", "slice", "slices", "bunch", "jar", "jars", "tin", "tins", "bottle"],
  ...["bottles", "flasche", "flaschen"],
]);
const FRACTIONS: Record<string, number> = { "½": 0.5, "¼": 0.25, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3 };
// "500", "1,5", "1/2", "1 1/2", "1½", "½"
const AMOUNT = /^(\d+(?:[.,]\d+)?(?:\s+\d+\/\d+|\s*\/\s*\d+|\s?[½¼¾⅓⅔])?|[½¼¾⅓⅔])/;
const BULLET = /^\s*(?:[-*•·]|\d+[.)])\s+/;
// Python's str.strip() and str.isspace() for the characters people type
const SPACE = /\s/;

export interface Ingredient {
  name: string;
  quantity: number | null;
  unit: string | null;
}

function amount(raw: string): number {
  let text = raw.trim().replace(/\s*\/\s*/g, "/").replace(/,/g, ".");
  let total = 0;
  const last = text.at(-1)!;
  if (last in FRACTIONS) {
    total = FRACTIONS[last];
    text = text.slice(0, -1);
  }
  for (const part of text.split(/\s+/).filter(Boolean)) {
    const [top, bottom] = part.split("/");
    total += bottom && Number(bottom) ? Number(top) / Number(bottom) : Number(top);
  }
  return total;
}

/** "500 g pasta" → pasta, 500, g; empty lines → null. */
export function parseIngredient(line: string): Ingredient | null {
  const text = line.replace(BULLET, "").trim();
  if (!text) return null;
  const whole = { name: text.slice(0, 120), quantity: null, unit: null };
  const match = AMOUNT.exec(text);
  if (!match) return whole;
  let rest = text.slice(match[0].length);
  const glued = rest.length > 0 && !SPACE.test(rest[0]);
  rest = rest.trim();
  let unit: string | null = null;
  const space = rest.indexOf(" ");
  const first = space < 0 ? rest : rest.slice(0, space);
  if (UNITS.has(first.toLowerCase())) {
    unit = first.toLowerCase() === "x" ? null : first.slice(0, 20);
    rest = space < 0 ? "" : rest.slice(space + 1).trim();
  } else if (glued) {
    return whole; // "7-Up", "3rd": not an amount after all
  }
  if (!rest) return whole;
  const quantity = Math.round(amount(match[1]) * 100) / 100;
  return { name: rest.slice(0, 120), quantity, unit };
}

export function ingredients(meal: Pick<Meal, "ingredients">): Ingredient[] {
  return (meal.ingredients ?? "")
    .split(/\r?\n/)
    .map(parseIngredient)
    .filter((i): i is Ingredient => i !== null)
    .slice(0, MAX_INGREDIENTS);
}

export const slotOf = (meal: Pick<Meal, "slot">): MealSlot =>
  meal.slot && SLOTS.includes(meal.slot) ? meal.slot : "dinner";

/** Meals of one day, breakfast first. */
export function mealsOn(replica: Replica, day: string): Meal[] {
  return replica
    .list("meals")
    .filter((m) => m.date === day)
    .sort(
      (a, b) =>
        SLOTS.indexOf(slotOf(a)) - SLOTS.indexOf(slotOf(b)) ||
        a.created_at.localeCompare(b.created_at),
    );
}

/** The meal that stands for the day: dinner, else lunch, else the first. */
export function mainMeal(meals: Meal[]): Meal | undefined {
  return (
    meals.find((m) => slotOf(m) === "dinner") ??
    meals.find((m) => slotOf(m) === "lunch") ??
    meals[0]
  );
}

/**
 * The shopping items a meal's ingredients become on a list, and how many
 * were already on it (an unchecked item with the same name, ignoring case).
 */
export function itemsFor(
  replica: Replica,
  meal: Meal,
  listId: string,
): { items: Fields[]; skipped: number } {
  const present = new Set(
    replica
      .list("shopping_items")
      .filter((i) => i.list_id === listId && !i.checked)
      .map((i) => i.name.toLocaleLowerCase()),
  );
  let position = Math.max(
    0,
    ...replica
      .list("shopping_items")
      .filter((i) => i.list_id === listId)
      .map((i) => i.position ?? 0),
  );
  const items: Fields[] = [];
  let skipped = 0;
  for (const item of ingredients(meal)) {
    const key = item.name.toLocaleLowerCase();
    if (present.has(key)) {
      skipped++;
      continue;
    }
    present.add(key);
    const fields: Fields = {
      list_id: listId,
      name: item.name,
      checked: false,
      position: ++position,
    };
    if (item.quantity !== null) fields.quantity = item.quantity;
    if (item.unit) fields.unit = item.unit;
    items.push(fields);
  }
  return { items, skipped };
}

/** Puts a meal's ingredients on a list; returns how many were added and skipped. */
export function addToList(replica: Replica, meal: Meal, listId: string) {
  const { items, skipped } = itemsFor(replica, meal, listId);
  for (const fields of items) replica.create("shopping_items", fields);
  return { added: items.length, skipped };
}

/** Pinboard notes to show on a day, newest (highest position) first. */
export function notesOn(replica: Replica, day: string): Note[] {
  return replica
    .list("notes")
    .filter((n) => !n.until || n.until >= day)
    .sort((a, b) => (b.position ?? 0) - (a.position ?? 0) || b.seq - a.seq);
}

/** The position a new note gets, so it comes first. */
export const nextNotePosition = (replica: Replica) =>
  Math.max(0, ...replica.list("notes").map((n) => n.position ?? 0)) + 1;

/** Monday of the week a day is in. */
export function weekStart(day: string): string {
  const date = new Date(`${day}T12:00:00Z`);
  date.setUTCDate(date.getUTCDate() - ((date.getUTCDay() + 6) % 7));
  return date.toISOString().slice(0, 10);
}
