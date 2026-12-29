import { describe, expect, it } from "vitest";

import { swipeDirection } from "../src/components/swipe";

describe("swipeDirection", () => {
  it("goes onwards on a swipe to the left and back on one to the right", () => {
    expect(swipeDirection(-120, 10)).toBe(1);
    expect(swipeDirection(120, -10)).toBe(-1);
  });

  it("takes a short move for a tap", () => {
    expect(swipeDirection(-40, 0)).toBe(0);
  });

  it("leaves scrolling alone", () => {
    expect(swipeDirection(-80, 200)).toBe(0);
    expect(swipeDirection(90, -60)).toBe(0);
  });
});
