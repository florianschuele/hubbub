import { describe, expect, it } from "vitest";

import { pictureChoices, REWARD_PICTURES, TASK_PICTURES } from "../src/data/pictures";

describe("pictures", () => {
  it.each([
    ["tasks", TASK_PICTURES],
    ["rewards", REWARD_PICTURES],
  ])("offers each picture for %s once, as one code point the display's font can draw", (_name, pictures) => {
    expect(new Set(pictures).size).toBe(pictures.length);
    for (const emoji of pictures) expect([...emoji]).toHaveLength(1);
  });

  it("keeps a picture set elsewhere in front of the choices", () => {
    expect(pictureChoices(TASK_PICTURES, null)).toEqual(TASK_PICTURES);
    expect(pictureChoices(TASK_PICTURES, "")).toEqual(TASK_PICTURES);
    expect(pictureChoices(TASK_PICTURES, "🧹")).toEqual(TASK_PICTURES);
    expect(pictureChoices(REWARD_PICTURES, "🦄")).toEqual(["🦄", ...REWARD_PICTURES]);
    // a copy: the lists stay as they are
    pictureChoices(TASK_PICTURES, "🦄").pop();
    expect(TASK_PICTURES.at(-1)).toBe("🍳");
  });
});
