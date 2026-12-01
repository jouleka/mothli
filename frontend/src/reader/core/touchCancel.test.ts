// @vitest-environment jsdom
/** A swipe the system takes over (touchcancel) snaps back to the page it began on (review of the
 * reader-view module, finding (g)). The renderer here does what foliate's paginator does with
 * `scrollBy` and `snap` (paginator.js:816-845): a page is `size` wide, `page` is the one whose middle
 * is on screen. */
import { describe, expect, test } from "vitest";
import { snapBackOnTouchCancel, type SnapRenderer } from "./touchCancel";

class Paginator implements SnapRenderer {
  scrolled = false;
  start: number;
  snaps: number[] = [];
  constructor(readonly size: number, page: number, readonly rtl = false) { this.start = page * size; }
  get end() { return this.start + this.size; }
  get page() { return Math.floor((this.start + this.end) / 2 / this.size); }
  /** foliate's snap, with its page choice (start and end are positive in both directions). */
  snap(vx: number, vy: number) {
    void vy;
    const d = vx * (this.rtl ? -this.size : this.size);
    const page = Math.floor(((this.start + this.end) / 2 + d) / this.size);
    this.snaps.push(page);
    this.start = page * this.size;
  }
}

const touch = (type: string, remaining: number) => {
  const event = new Event(type);
  Object.defineProperty(event, "touches", { value: { length: remaining } });
  return event;
};
function setUp(paginator: Paginator) {
  const doc = new EventTarget();
  snapBackOnTouchCancel(() => paginator, () => paginator.rtl)(doc);
  return {
    swipe(by: number, end: "touchend" | "touchcancel") {
      doc.dispatchEvent(touch("touchstart", 1));
      for (let i = 1; i <= 10; i += 1) {
        paginator.start += by / 10; // foliate's touchmove: the page follows the finger
        doc.dispatchEvent(touch("touchmove", 1));
      }
      doc.dispatchEvent(touch(end, 0));
    },
    doc,
  };
}

describe("a cancelled swipe", () => {
  test.each([
    ["a third of a page forward", 0.33],
    ["most of a page forward (the nearest page is the next one)", 0.8],
    ["most of a page back", -0.8],
  ])("%s: snaps back to the page it began on", (_name, fraction) => {
    const paginator = new Paginator(400, 5);
    setUp(paginator).swipe(fraction * 400, "touchcancel");
    expect(paginator.snaps).toEqual([5]);
    expect(paginator.start).toBe(5 * 400);
  });

  test("in a right-to-left book too", () => {
    const paginator = new Paginator(400, 5, true);
    setUp(paginator).swipe(0.8 * 400, "touchcancel");
    expect(paginator.snaps).toEqual([5]);
  });

  test("a swipe that ends normally is left to foliate (no snap from here)", () => {
    const paginator = new Paginator(400, 5);
    setUp(paginator).swipe(0.8 * 400, "touchend");
    expect(paginator.snaps).toEqual([]);
  });

  test("a long press cancelled without a move (a selection starting) is left alone", () => {
    const paginator = new Paginator(400, 5);
    const { doc } = setUp(paginator);
    doc.dispatchEvent(touch("touchstart", 1));
    doc.dispatchEvent(touch("touchcancel", 0));
    expect(paginator.snaps).toEqual([]);
  });

  test("a scrolled layout has no pages to snap to", () => {
    const paginator = new Paginator(400, 5);
    paginator.scrolled = true;
    setUp(paginator).swipe(200, "touchcancel");
    expect(paginator.snaps).toEqual([]);
  });
});
