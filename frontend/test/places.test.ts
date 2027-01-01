import { describe, expect, it } from "vitest";

import { nameOf, PARTS, placeOf, TABS } from "../src/app/places";
import { localizer } from "../src/localize";

describe("places in the phone app", () => {
  it("has a tab of its own for each theme", () => {
    expect(TABS).toEqual(["today", "calendar", "tasks", "shopping", "home", "hof"]);
  });

  it("keeps what belongs together in one tab, the tab's own part first", () => {
    expect(PARTS.tasks).toEqual(["tasks", "rewards"]);
    expect(PARTS.shopping).toEqual(["shopping", "meals"]);
    for (const tab of TABS) expect(PARTS[tab]?.[0] ?? tab).toBe(tab);
  });

  it("finds the rewards and the meal plan under the tab they moved to", () => {
    expect(placeOf("rewards")).toEqual({ screen: "tasks", part: "rewards" });
    expect(placeOf("meals")).toEqual({ screen: "shopping", part: "meals" });
  });

  it("opens every view a notification or hubbub.notify can name", () => {
    // services.py VIEWS, and View in data/push.ts
    expect(placeOf("today")).toEqual({ screen: "today" });
    expect(placeOf("calendar")).toEqual({ screen: "calendar" });
    expect(placeOf("tasks")).toEqual({ screen: "tasks", part: "tasks" });
    expect(placeOf("shopping")).toEqual({ screen: "shopping", part: "shopping" });
    expect(placeOf("meals")?.screen).toBe("shopping");
    // "more" was the tab that began with the rewards: a wish to approve says so
    expect(placeOf("more")).toEqual({ screen: "tasks", part: "rewards" });
    expect(placeOf("hof")).toEqual({ screen: "hof" });
  });

  it("knows nothing by a name nobody gave", () => {
    expect(placeOf("settings")).toBeNull();
    expect(placeOf("")).toBeNull();
    expect(placeOf(null)).toBeNull();
    expect(placeOf(undefined)).toBeNull();
  });

  it("remembers a place by a name that leads back to it", () => {
    for (const name of ["today", "calendar", "tasks", "rewards", "shopping", "meals", "home", "hof"]) {
      expect(nameOf(placeOf(name)!)).toBe(name);
    }
    // what an app before this one remembered
    expect(nameOf(placeOf("more")!)).toBe("rewards");
  });

  it("has a name for every tab and part in both languages", () => {
    for (const lang of ["en", "de"]) {
      const t = localizer(lang);
      for (const tab of TABS) {
        expect(t(`tab.${tab}`)).not.toBe(`tab.${tab}`);
        for (const part of PARTS[tab] ?? []) expect(t(`tab.${part}`)).not.toBe(`tab.${part}`);
      }
    }
  });
});
