import { expect, test, vi } from "vitest";
import { horizontalTurns, pageDirection } from "./pageInput";

test("read with arrows, page keys and space without taking editing shortcuts", () => {
  const key = (key: string, flags: Partial<KeyboardEvent> = {}) => pageDirection({ key, ...flags } as KeyboardEvent);
  for (const name of ["ArrowRight", "PageDown", " "]) expect(key(name)).toBe(1);
  for (const name of ["ArrowLeft", "PageUp"]) expect(key(name)).toBe(-1);
  expect(key(" ", { shiftKey: true })).toBe(-1);
  for (const flag of ["metaKey", "ctrlKey", "altKey", "shiftKey", "isComposing", "defaultPrevented"])
    expect(key("ArrowRight", { [flag]: true })).toBe(0);
  expect(key("n")).toBe(0);
});

test("one turn per horizontal gesture, even with momentum, and leave zoom and vertical scroll alone", () => {
  const step = horizontalTurns();
  const preventDefault = vi.fn();
  const wheel = (timeStamp: number, deltaX: number, props: Partial<WheelEvent> = {}) =>
    step({ timeStamp, deltaX, deltaY: 0, deltaMode: 0, preventDefault, ...props } as WheelEvent);
  expect(wheel(0, 90, { ctrlKey: true })).toBe(0);
  expect(wheel(1, 90, { deltaY: 150 })).toBe(0);
  expect(preventDefault).not.toHaveBeenCalled();
  expect(wheel(10, 25)).toBe(0);
  expect(wheel(30, 25)).toBe(1);
  for (let t = 40; t < 700; t += 30) expect(wheel(t, 75)).toBe(0);
  expect(wheel(1000, -3, { deltaMode: 1 })).toBe(-1);
  expect(wheel(1200, 1, { deltaMode: 2 })).toBe(1);
});
