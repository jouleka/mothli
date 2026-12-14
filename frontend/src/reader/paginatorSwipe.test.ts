// @vitest-environment jsdom
import { describe, expect, test } from "vitest";
import { finishDrag, snapEasing } from "../vendor/foliate-js/paginator.js";

describe("page motion after a swipe", () => {
  test.each([1, -1])("starts at release speed and stops at the target (direction %i)", (sign) => {
    const distance = sign * 262;
    const speed = sign * 0.6;
    const duration = 150;
    const ease = snapEasing(distance, speed, duration);
    const dt = 0.001;
    expect((distance * ease(dt / duration)) / dt).toBeCloseTo(speed, 3);
    expect((distance * (1 - ease(1 - dt / duration))) / dt).toBeCloseTo(0, 3);
  });

  test.each([60, 30])("a short flick does not jump on the first frame at %i Hz", (hz) => {
    // A 112 px flick across a 374 px page used to move 53 / 103 px in one frame.
    const ease = snapEasing(262, 0.6, 150);
    const firstStep = 262 * ease(1000 / hz / 150);
    expect(firstStep).toBeGreaterThan(0);
    expect(firstStep).toBeLessThan(hz === 60 ? 22 : 50);
  });

  test.each([0, -2, 10, Infinity, NaN])("no overshoot or reversal at %s px/ms", (speed) => {
    const ease = snapEasing(5, speed, 80);
    let last = ease(0);
    expect(last).toBe(0);
    for (let i = 1; i <= 100; i++) {
      const next = ease(i / 100);
      expect(next).toBeGreaterThanOrEqual(last);
      expect(next).toBeLessThanOrEqual(1);
      last = next;
    }
    expect(last).toBe(1);
  });
});

describe("the last touch sample", () => {
  test.each([1, -1])("includes the final stretch of a coalesced Android swipe (direction %i)", (sign) => {
    // A 267 px swipe on a 383 px page. WebView delivered 122 px only on lift.
    const drag = { x: 194 * sign, y: 300, t: 90, dx: 145 * sign, dy: 0, vx: 1.5 * sign, vy: 0 };
    finishDrag(drag, { screenX: 72 * sign, screenY: 300 }, 233);
    expect(drag.dx).toBe(267 * sign);
    expect(drag.vx).toBeCloseTo(122 * sign / 143);
  });

  test("keeps the smoothed flick speed on immediate release and clears it after a hold", () => {
    const point = { screenX: 95, screenY: 124 };
    const drag = { x: 95, y: 124, t: 20, dx: 0, dy: 0, vx: 0.8, vy: -0.2 };
    finishDrag(drag, point, 20);
    expect(drag).toMatchObject({ dx: 0, dy: 0, vx: 0.8, vy: -0.2 });
    finishDrag(drag, point, 120);
    expect(drag).toMatchObject({ dx: 0, dy: 0, vx: 0, vy: 0 });
  });
});
