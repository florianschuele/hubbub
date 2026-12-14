import { describe, expect, it } from "vitest";

import { parseItem } from "../src/views/shopping-view";

describe("parseItem", () => {
  it.each([
    ["Milk", { name: "Milk" }],
    ["  Milk  ", { name: "Milk" }],
    ["2 kg Flour", { name: "Flour", quantity: 2, unit: "kg" }],
    ["3x Apples", { name: "Apples", quantity: 3, unit: undefined }],
    ["0,5 l Cream", { name: "Cream", quantity: 0.5, unit: "l" }],
    ["Eggs 10", { name: "Eggs", quantity: 10, unit: undefined }],
    ["7up", { name: "7up" }],
    ["", null],
  ])("%s", (input, expected) => {
    expect(parseItem(input)).toEqual(expected);
  });
});
