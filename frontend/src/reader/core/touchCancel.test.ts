// @vitest-environment jsdom
/** A swipe the system takes over (touchcancel) snaps back to the page it began on (review of the
 * reader-view module, finding (g)). The renderer here does what foliate's paginator does with
 * `scrollBy` and `snap` (paginator.js:816-845): a page is `size` wide, `page` is the one whose middle
 * is on screen. */
import { describe, expect, test, vi } from "vitest";
import { TURN_HOLD_MAX_MS, touchGestures, type SnapRenderer } from "./touchCancel";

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
  touchGestures(() => paginator, () => paginator.rtl).watch(doc);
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

describe("foliate's snap at the end of a touch, guarded", () => {
  /** What foliate's touchend does a frame later (`paginator.js` #onTouchEnd): snap with the
   * touch's velocity, through the element's `snap`. */
  const foliateSnaps = (paginator: Paginator) => paginator.snap(0, 0);
  function guarded(paginator: Paginator & { next?: () => Promise<void> }) {
    const doc = new EventTarget();
    const gestures = touchGestures(() => paginator, () => false);
    gestures.watch(doc);
    gestures.guard();
    return doc;
  }

  test("cancelling the second drag keeps the first flick's destination", () => {
    const paginator = new Paginator(400, 5);
    paginator.start += 112; // in the first flick's animation, still nearer page 5
    const doc = new EventTarget();
    // Foliate installs this listener before the engine watches the chapter.
    doc.addEventListener("touchstart", () => { paginator.start = 6 * paginator.size; });
    const gestures = touchGestures(() => paginator, () => false);
    gestures.watch(doc);
    gestures.guard();
    doc.dispatchEvent(touch("touchstart", 1));
    paginator.start += 85;
    doc.dispatchEvent(touch("touchmove", 1));
    doc.dispatchEvent(touch("touchcancel", 0));
    expect(paginator.snaps).toEqual([6]);
  });

  test("a tap, which did not move the page, does not snap: no animation back onto it, no announcement", () => {
    const paginator = new Paginator(373.875, 5);
    const doc = guarded(paginator);
    doc.dispatchEvent(touch("touchstart", 1));
    doc.dispatchEvent(touch("touchend", 0));
    foliateSnaps(paginator);
    expect(paginator.snaps).toEqual([]);
  });

  test("a tap whose finger moved a little settles on its page, however fast it moved", () => {
    const paginator = new Paginator(373.875, 5);
    const doc = guarded(paginator);
    doc.dispatchEvent(touch("touchstart", 1));
    paginator.start += 4; // foliate's page follows the finger's jitter
    doc.dispatchEvent(touch("touchmove", 1));
    doc.dispatchEvent(touch("touchend", 0));
    paginator.snap(2, 2); // 4 px in 2 ms: foliate's velocity would snap a page on
    expect(paginator.snaps).toEqual([5]);
  });

  test("a swipe, which moved the page, snaps as foliate means it to", () => {
    const paginator = new Paginator(373.875, 5);
    const doc = guarded(paginator);
    doc.dispatchEvent(touch("touchstart", 1));
    paginator.start += 200;
    doc.dispatchEvent(touch("touchmove", 1));
    doc.dispatchEvent(touch("touchend", 0));
    foliateSnaps(paginator);
    expect(paginator.snaps).toEqual([6]);
  });

  test("no snap while a turn is under way; the turn lands on its page itself", async () => {
    let finish!: () => void;
    const paginator = Object.assign(new Paginator(373.875, 5), {
      next: () => new Promise<void>((resolve) => { finish = resolve; }),
    });
    const doc = guarded(paginator);
    const turn = paginator.next();
    doc.dispatchEvent(touch("touchstart", 1));
    paginator.start += 120; // the turn's animation under way
    doc.dispatchEvent(touch("touchend", 0));
    foliateSnaps(paginator); // would have animated back to page 5 and ended after the turn
    expect(paginator.snaps).toEqual([]);
    finish();
    await turn;
    expect(paginator.snaps).toEqual([5]); // the page the finger moved is put on a whole page now
    doc.dispatchEvent(touch("touchstart", 1));
    paginator.start += 200;
    doc.dispatchEvent(touch("touchend", 0));
    foliateSnaps(paginator);
    expect(paginator.snaps).toHaveLength(2); // after the turn, snaps again
  });

  test("a swipe ending in a turn's last 100 ms leaves the page on a whole page once the turn ends", async () => {
    let finish!: () => void;
    const paginator = Object.assign(new Paginator(373.875, 5), {
      next: () => new Promise<void>((resolve) => { finish = resolve; }),
    });
    const doc = guarded(paginator);
    const turn = paginator.next();
    paginator.start = Math.round(6 * 373.875); // the turn's animation is done (#turnPage still waits)
    doc.dispatchEvent(touch("touchstart", 1));
    paginator.start += 90; // a swipe starts and ends inside the wait
    doc.dispatchEvent(touch("touchmove", 1));
    doc.dispatchEvent(touch("touchend", 0));
    foliateSnaps(paginator);
    expect(paginator.snaps).toEqual([]);
    finish();
    await turn;
    expect(paginator.snaps).toEqual([6]);
    expect(paginator.start).toBe(6 * 373.875);
  });

  test("a turn that never settles holds snaps back no longer than TURN_HOLD_MAX_MS", async () => {
    vi.useFakeTimers();
    try {
      const paginator = Object.assign(new Paginator(373.875, 5), { next: () => new Promise<void>(() => {}) });
      const doc = guarded(paginator);
      void paginator.next();
      const swipe = () => {
        doc.dispatchEvent(touch("touchstart", 1));
        paginator.start += 200;
        doc.dispatchEvent(touch("touchend", 0));
        foliateSnaps(paginator);
      };
      swipe();
      expect(paginator.snaps).toEqual([]);
      await vi.advanceTimersByTimeAsync(TURN_HOLD_MAX_MS);
      expect(paginator.snaps).toEqual([]); // the held-back snap waits for the turn to settle
      swipe();
      expect(paginator.snaps).toHaveLength(1); // but snaps work again
    } finally {
      vi.useRealTimers();
    }
  });

  test("a turn that fails still ends: the snap is not held back for good", async () => {
    const paginator = Object.assign(new Paginator(373.875, 5), {
      next: () => Promise.reject(new Error("the section did not load")),
    });
    const doc = guarded(paginator);
    await expect(paginator.next()).rejects.toThrow("the section did not load");
    doc.dispatchEvent(touch("touchstart", 1));
    paginator.start += 200;
    doc.dispatchEvent(touch("touchend", 0));
    foliateSnaps(paginator);
    expect(paginator.snaps).toHaveLength(1);
  });
});

describe("a crossing whose section loads for longer than the hold (re-review S5)", () => {
  test("no snap on its blank page while it loads, however long; a moved page lands once it has settled", async () => {
    vi.useFakeTimers();
    try {
      // foliate at a section's end: the turn scrolls onto the blank page (page 6 of 7) and loads the
      // next section for 5 s. A snap on that blank page would send foliate on to the section after
      // the one loading (paginator.js snap).
      let land!: () => void;
      const crossings: number[] = [];
      const paginator = Object.assign(new Paginator(373.875, 5), {
        pages: 7,
        next() {
          paginator.start = 6 * paginator.size;
          return new Promise<void>((resolve) => { land = () => { paginator.start = 1 * paginator.size; resolve(); }; });
        },
      });
      const snap = paginator.snap.bind(paginator);
      paginator.snap = (vx: number, vy: number) => {
        if (paginator.page >= paginator.pages - 1) crossings.push(paginator.page); // foliate's #goTo
        snap(vx, vy);
      };
      const doc = new EventTarget();
      const gestures = touchGestures(() => paginator, () => false);
      gestures.watch(doc);
      gestures.guard();
      const turn = paginator.next();
      await vi.advanceTimersByTimeAsync(TURN_HOLD_MAX_MS + 500); // past the hold, still loading
      doc.dispatchEvent(touch("touchstart", 1));
      paginator.start += 60; // a swipe on the blank page
      doc.dispatchEvent(touch("touchmove", 1));
      doc.dispatchEvent(touch("touchend", 0));
      paginator.snap(1, 1);
      expect(crossings).toEqual([]);
      expect(paginator.snaps).toEqual([]);
      setTimeout(land, 500); // the section has loaded: page 1 of the next section
      await vi.advanceTimersByTimeAsync(600);
      await turn;
      expect(crossings).toEqual([]);
      expect(paginator.page).toBe(1);
    } finally {
      vi.useRealTimers();
    }
  });
});
