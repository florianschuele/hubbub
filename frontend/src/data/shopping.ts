/**
 * Things to tap instead of typing, on the wall's shopping list: (emoji, English, German,
 * color). The same list, in the same order, as QUICK_ITEMS in
 * custom_components/hubbub/domain/display.py, which the ESP32 display shows
 * (tests/domain/test_display.py compares them).
 */

import type { Replica } from "./replica";

export type QuickItem = readonly [emoji: string, en: string, de: string, color: string];

export const QUICK_ITEMS: readonly QuickItem[] = [
  ["🥛", "Milk", "Milch", "#8ecae6"],
  ["🍞", "Bread", "Brot", "#d9a05b"],
  ["🧈", "Butter", "Butter", "#f6d55c"],
  ["🧀", "Cheese", "Käse", "#f6ae2d"],
  ["🥚", "Eggs", "Eier", "#e9d8a6"],
  ["🥣", "Yogurt", "Joghurt", "#b8c0ff"],
  ["🍎", "Apples", "Äpfel", "#e94f37"],
  ["🍌", "Bananas", "Bananen", "#f6d32d"],
  ["🍇", "Grapes", "Trauben", "#8e5ea2"],
  ["🍓", "Strawberries", "Erdbeeren", "#e63946"],
  ["🍊", "Oranges", "Orangen", "#f79d2a"],
  ["🍋", "Lemons", "Zitronen", "#f6e05e"],
  ["🥕", "Carrots", "Karotten", "#f08a24"],
  ["🥒", "Cucumber", "Gurke", "#44af69"],
  ["🍅", "Tomatoes", "Tomaten", "#e94f37"],
  ["🫑", "Peppers", "Paprika", "#44af69"],
  ["🥬", "Lettuce", "Salat", "#7cc36e"],
  ["🥔", "Potatoes", "Kartoffeln", "#c9a66b"],
  ["🧅", "Onions", "Zwiebeln", "#c98bb9"],
  ["🍝", "Pasta", "Nudeln", "#f2c14e"],
  ["🍚", "Rice", "Reis", "#d8dee9"],
  ["🥫", "Canned tomatoes", "Dosentomaten", "#e76f51"],
  ["🍗", "Chicken", "Hähnchen", "#d9a05b"],
  ["🌭", "Sausages", "Würstchen", "#e07a5f"],
  ["🐟", "Fish", "Fisch", "#4fa3d1"],
  ["🍕", "Pizza", "Pizza", "#f4a259"],
  ["🥨", "Pretzels", "Brezeln", "#b5793f"],
  ["🥜", "Nuts", "Nüsse", "#c9a66b"],
  ["🍯", "Honey", "Honig", "#f6ae2d"],
  ["🧂", "Salt", "Salz", "#cfd8dc"],
  ["🍫", "Chocolate", "Schokolade", "#a0673f"],
  ["🍪", "Cookies", "Kekse", "#d4a373"],
  ["🍬", "Sweets", "Süßigkeiten", "#ff6f91"],
  ["🍦", "Ice cream", "Eis", "#ffc8dd"],
  ["🧃", "Juice", "Saft", "#f79d2a"],
  ["💧", "Water", "Wasser", "#4fa3d1"],
  ["☕", "Coffee", "Kaffee", "#a0673f"],
  ["🧻", "Toilet paper", "Klopapier", "#cfd8dc"],
  ["🧼", "Soap", "Seife", "#ff8fab"],
  ["🧴", "Shampoo", "Shampoo", "#2ec4b6"],
  ["🪥", "Toothpaste", "Zahnpasta", "#3f88c5"],
];

/** The item's name in the language of the texts ("de" or anything else for English). */
export const quickName = (item: QuickItem, lang: string) => (lang === "de" ? item[2] : item[1]);

const byName = new Map(QUICK_ITEMS.flatMap((item) => [[item[1].toLocaleLowerCase(), item], [item[2].toLocaleLowerCase(), item]]));

/** The picture for an item on a list, by its name in either language ("milch" finds the milk). */
export const quickItemFor = (name: string): QuickItem | undefined => byName.get(name.trim().toLocaleLowerCase());

export type Added = "added" | "back" | "present";

/**
 * Puts something on a list, as the display does: not twice (an unchecked item
 * with the same name, ignoring case, is already there), and something bought
 * comes back rather than being added again.
 */
export function addToShopping(replica: Replica, listId: string, name: string): Added {
  const key = name.trim().toLocaleLowerCase();
  const items = replica.list("shopping_items").filter((i) => i.list_id === listId);
  const same = items.filter((i) => i.name.trim().toLocaleLowerCase() === key);
  if (same.some((i) => !i.checked)) return "present";
  const position = Math.max(0, ...items.map((i) => i.position ?? 0)) + 1;
  const bought = same[0];
  if (bought) {
    replica.put("shopping_items", bought.id, { checked: false, position });
    return "back";
  }
  replica.create("shopping_items", { list_id: listId, name: name.trim(), checked: false, position });
  return "added";
}

/** Names of what is on a list and not yet bought, for marking pictures; lower case. */
export function openNames(replica: Replica, listId: string): Set<string> {
  return new Set(
    replica
      .list("shopping_items")
      .filter((i) => i.list_id === listId && !i.checked)
      .map((i) => i.name.trim().toLocaleLowerCase()),
  );
}
