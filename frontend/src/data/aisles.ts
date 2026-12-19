/**
 * Where a shopping item is in a supermarket, so lists read in the order one
 * shops. The groups and their words are in the integration's aisles.json,
 * shared with custom_components/hubbub/domain/aisles.py, which places names
 * the same way (both are tested with tests/fixtures/aisles.json). An item's
 * `category`, if it names a group, wins over the guess.
 */

import table from "../../../custom_components/hubbub/domain/aisles.json";
import type { ShoppingItem } from "./types";

export interface Aisle {
  id: string;
  emoji: string;
  en: string;
  de: string;
}

/** Plural and compound endings a key may carry (Banane/Bananen, egg/eggs, Ei/Eier). */
const ENDINGS = ["", "s", "es", "n", "en", "e", "er"];
/** Runs of letters and their marks (as the server splits names). */
const WORD = /[\p{L}\p{M}]+/gu;

interface Keys {
  id: string;
  markers: string[];
  phrases: string[];
  words: string[];
}

const KEYS: Keys[] = table.aisles.map((a) => ({
  id: a.id,
  markers: a.keys.filter((k) => k.startsWith("!")).map((k) => k.slice(1)),
  phrases: a.keys.filter((k) => k.includes(" ") && !k.startsWith("!")),
  words: a.keys.filter((k) => !k.includes(" ") && !k.startsWith("!")),
}));

/** The groups in the order one walks through the shop, "other" last. */
export const AISLES: readonly Aisle[] = [
  ...table.aisles.map(({ id, emoji, en, de }) => ({ id, emoji, en, de })),
  table.other,
];
export const OTHER = table.other.id;

/** Lower case, ß as ss, accents composed (as the keys are written). */
export const normalize = (text: string) => text.normalize("NFC").toLowerCase().replaceAll("ß", "ss");

function wordMatches(key: string, word: string): boolean {
  const forced = key.startsWith("*");
  const stem = key.replace(/^\*+/, "");
  const compound = forced || [...stem].length >= 4;
  return ENDINGS.some((ending) => word === stem + ending || (compound && word.endsWith(stem + ending)));
}

/**
 * The group a name belongs in, by its words; "other" if none fits. A marker
 * decides wherever it is. Otherwise the last word that has a key decides
 * ("orange juice", "red wine vinegar"), a phrase counting at its last word; of
 * several keys there, the longest ("peanut butter" over "butter").
 */
export function guessAisle(name: string): string {
  const words = normalize(name).match(WORD) ?? [];
  for (const aisle of KEYS) {
    if (aisle.markers.some((m) => words.some((w) => w.startsWith(m)))) return aisle.id;
  }
  for (let end = words.length - 1; end >= 0; end--) {
    const head = words.slice(0, end + 1).join(" ");
    let best: [number, string] | undefined;
    for (const aisle of KEYS) {
      for (const phrase of aisle.phrases) {
        const length = [...phrase].length;
        const matches = ENDINGS.some((ending) => head === phrase + ending || head.endsWith(` ${phrase}${ending}`));
        if (matches && (!best || length > best[0])) best = [length, aisle.id];
      }
      for (const key of aisle.words) {
        const length = [...key.replace(/^\*+/, "")].length;
        if (wordMatches(key, words[end]) && (!best || length > best[0])) best = [length, aisle.id];
      }
    }
    if (best) return best[1];
  }
  return OTHER;
}

/** The group of a shopping item: the one chosen for it, or the guess. */
export const aisleOf = (item: Pick<ShoppingItem, "name" | "category">): string =>
  AISLES.some((a) => a.id === item.category) ? item.category! : guessAisle(item.name ?? "");

/** Where a group comes in the shop (unknown ones with "other", last). */
export function aisleIndex(id: string): number {
  const found = AISLES.findIndex((a) => a.id === id);
  return found < 0 ? AISLES.length - 1 : found;
}

export const aisleName = (aisle: Aisle, lang: string) => (lang === "de" ? aisle.de : aisle.en);

/**
 * Items in the order of the shop, group by group; within a group as `within`
 * sorts them. Only groups with something in them.
 */
export function byAisle<T extends Pick<ShoppingItem, "name" | "category">>(
  items: T[],
  within: (a: T, b: T) => number,
): { aisle: Aisle; items: T[] }[] {
  const groups = new Map<string, T[]>();
  for (const item of items) {
    const id = aisleOf(item);
    groups.set(id, [...(groups.get(id) ?? []), item]);
  }
  return AISLES.filter((a) => groups.has(a.id)).map((aisle) => ({
    aisle,
    items: groups.get(aisle.id)!.sort(within),
  }));
}

/**
 * What an item's `category` becomes when someone picks a group for it: none
 * when it is where its name puts it anyway (so a renamed item can still move).
 */
export const chosenAisle = (name: string, aisle: string): string | null =>
  aisle === guessAisle(name) ? null : aisle;
