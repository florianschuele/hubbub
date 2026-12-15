import { describe, expect, it } from "vitest";

import { localizer, TABLES } from "../src/localize";

const placeholders = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

describe("translations", () => {
  it.each(Object.keys(TABLES).filter((l) => l !== "en"))("%s has the same placeholders as English", (lang) => {
    const wrong = Object.entries(TABLES.en)
      .filter(([key, text]) => placeholders(TABLES[lang][key as keyof typeof TABLES.en]).join() !== placeholders(text).join())
      .map(([key]) => key);
    expect(wrong).toEqual([]);
  });

  it("has no empty texts", () => {
    for (const table of Object.values(TABLES)) {
      expect(Object.entries(table).filter(([, text]) => !text.trim())).toEqual([]);
    }
  });

  it("fills in placeholders and falls back to English", () => {
    expect(localizer("de-AT")("meals.added", { n: "3", list: "Einkauf" })).toBe("3 auf Einkauf gesetzt");
    expect(localizer("fr")("tab.meals")).toBe("Meals");
  });
});
