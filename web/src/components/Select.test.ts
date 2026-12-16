// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { Select } from "./Select";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const options = [
  { value: "a", label: "Alpha" },
  { value: "b", label: "Beta" },
];
let root: Root;
const onChange = vi.fn();
const render = (disabled = false) =>
  act(() => root.render(createElement(Select, { label: "Letter", value: "a", options, onChange, disabled })));
const trigger = () => document.querySelector<HTMLButtonElement>("[role=combobox]")!;
const list = () => document.querySelector("[role=listbox]");
const mouse = (el: Element, type: "pointerdown" | "pointerup") =>
  act(() => void el.dispatchEvent(new PointerEvent(type, { bubbles: true, button: 0, pointerType: "mouse" })));
const enter = (repeat: boolean) =>
  act(() => void trigger().dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", repeat, bubbles: true, cancelable: true })));

beforeEach(() => {
  document.body.innerHTML = "<div></div>";
  root = createRoot(document.body.firstElementChild!);
  onChange.mockClear();
  render();
});
afterEach(() => act(() => root.unmount()));

test("opens while the mouse is held, and releasing over an option picks it", () => {
  mouse(trigger(), "pointerdown");
  expect(list()).not.toBeNull();
  mouse(document.querySelectorAll("[role=option]")[1], "pointerup");
  expect(onChange).toHaveBeenCalledExactlyOnceWith("b");
  expect(list()).toBeNull();
});

test("does not open again by itself after it was disabled while open", () => {
  mouse(trigger(), "pointerdown");
  render(true);
  expect(list()).toBeNull();
  render(false);
  expect(list()).toBeNull();
});

test("a held Enter opens once", () => {
  enter(false);
  enter(true);
  expect(list()).not.toBeNull();
});
