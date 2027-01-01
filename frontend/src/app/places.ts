/**
 * Where things are in the phone app.
 *
 * The bar at the bottom has one tab per theme (Home and Hof only for a
 * household that has them). What belongs together shares
 * a tab and is switched at its top: rewards with the tasks that earn them,
 * the meal plan with the shopping it leads to. What is about this phone
 * (notifications, its calendar address, disconnecting) is behind the
 * owner's initials in the bar at the top.
 *
 * Notifications, the `hubbub.notify` action and what older versions of the
 * app remembered name places by older names; `placeOf` knows them all.
 */

export type Tab = "today" | "calendar" | "tasks" | "shopping" | "home" | "hof";
export const TABS: readonly Tab[] = ["today", "calendar", "tasks", "shopping", "home", "hof"];

/** A tab, or what is behind the initials. */
export type Screen = Tab | "me";

export type Part = "tasks" | "rewards" | "shopping" | "meals";
/** What a tab holds, the tab's own first. */
export const PARTS: Readonly<Partial<Record<Tab, readonly Part[]>>> = {
  tasks: ["tasks", "rewards"],
  shopping: ["shopping", "meals"],
};

export interface Place {
  screen: Screen;
  part?: Part;
}

/**
 * The place a name stands for, or null for a name nobody gave one.
 *
 * "meals" was a tab of its own and "more" the tab that began with the
 * rewards: a notification about a wish still says "more".
 */
export function placeOf(name: string | null | undefined): Place | null {
  switch (name) {
    case "today":
    case "calendar":
    case "home":
    case "hof":
    case "me":
      return { screen: name };
    case "tasks":
      return { screen: "tasks", part: "tasks" };
    case "rewards":
    case "more":
      return { screen: "tasks", part: "rewards" };
    case "shopping":
      return { screen: "shopping", part: "shopping" };
    case "meals":
      return { screen: "shopping", part: "meals" };
    default:
      return null;
  }
}

/** The name to remember a place by: the part where a tab has several. */
export function nameOf(place: Place): string {
  return place.part ?? place.screen;
}
