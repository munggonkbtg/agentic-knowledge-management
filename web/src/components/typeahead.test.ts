import { expect, test } from "vitest";
import { typeahead } from "./typeahead";

const labels = ["Force", "Grid", "guides/a.md", "guides/b.md"];

test("one letter cycles through the matches and wraps", () => {
  expect(typeahead(labels, "g", -1)).toBe(1);
  expect(typeahead(labels, "g", 1)).toBe(2);
  expect(typeahead(labels, "gg", 3)).toBe(1);
});

test("a longer text stays on the current option while it matches", () => {
  expect(typeahead(labels, "gu", 3)).toBe(3);
  expect(typeahead(labels, "guides/b", 2)).toBe(3);
  expect(typeahead(labels, "x", 0)).toBe(-1);
  expect(typeahead([], "x", 0)).toBe(-1);
});
