/** What a touch does to foliate's paginated page, beside foliate's own touch handlers
 * (`vendor/foliate-js/paginator.js:846-887`). The vendored paginator is not changed: everything here
 * goes through its public `snap`, `next` and `prev`.
 *
 * - A swipe the system takes over snaps back to the page it started on. foliate follows a finger
 *   with `touchmove` and snaps to a page on `touchend`, but has no `touchcancel` handler: when the
 *   system takes a touch over (Android's back gesture, iOS's edge swipe, an incoming call), the page
 *   stayed where the finger left it, part of one page and part of the next.
 * - A touch that did not move the page does not snap, and one that moved it less than a tap's slop
 *   settles where it is, never a page on. foliate snaps at the end of every touch, a tap included,
 *   with the touch's velocity. Its page offsets are fractional on a phone (a 373.875 px page), the scroll
 *   position is not, so the snap animates for 300 ms back onto the page it is on and then announces
 *   that page again: every tap re-sent the place, the read frontier and the page as read.
 * - No snap while a turn is under way (at most `TURN_HOLD_MAX_MS`), and never on the blank page of a
 *   crossing still under way however long it takes; a page the finger moved meanwhile is put on a
 *   whole page once the turn has settled. A tap the app turns the page for ends in a snap of the page
 *   the tap began on; when the turn starts first, the snap's animation writes after the turn's in
 *   every frame and ends last, so the page went back to where it was and the tap only re-announced
 *   it (`animate` writes absolute positions, `paginator.js:19-37`). At a section's end a snap seeing
 *   the blank page mid-turn crossed into the next section a second time, skipping a chapter. A turn
 *   lands on a whole page itself, so the snap has nothing to do. */

/** The paginator's public surface used here (`paginator.js:785-845`, `1089-1094`). */
export type SnapRenderer = {
  readonly scrolled?: boolean;
  readonly start: number;
  readonly end: number;
  readonly size: number;
  readonly page: number;
  snap(vx: number, vy: number): void;
  next?(distance?: number): Promise<void> | void;
  prev?(distance?: number): Promise<void> | void;
};

/** How far a finger may move the page and still be a tap (CSS px; Android's touch slop is 8 dp). */
export const TAP_SLOP_PX = 12;
/** The longest a turn holds snaps back: a turn is a 300 ms animation and, at a section's end, the
 * next section's load; foliate's own lock is released however the turn ends. */
export const TURN_HOLD_MAX_MS = 4000;

export type TouchGestures = {
  /** Listen on one target (a section document, the paginator element). */
  watch(target: EventTarget): void;
  /** Once the paginator exists: its snap waits for a touch that moved the page and for no turn
   * under way, and its turns are counted. Idempotent. */
  guard(): void;
};

export function touchGestures(
  renderer: () => SnapRenderer | null | undefined,
  isRtl: () => boolean,
): TouchGestures {
  let from: number | null = null;
  let moved = false;
  /** Where the page was scrolled when the touch began; a snap is needed only if it moved. */
  let startedAt: number | null = null;
  let turning = 0;
  const touches = (event: Event) => (event as TouchEvent).touches?.length ?? 0;
  const onStart = (event: Event) => {
    if (touches(event) > 1) return; // a second finger: the first one's start stands
    const paginator = renderer();
    const paged = !!paginator && typeof paginator.snap === "function" && !paginator.scrolled;
    from = paged ? paginator!.page : null;
    startedAt = paged ? paginator!.start : null;
    moved = false;
  };
  const onMove = () => {
    if (from !== null) moved = true;
  };
  const onEnd = (event: Event) => {
    if (!touches(event)) from = null; // foliate snaps on touchend itself
  };
  const onCancel = () => {
    const page = from;
    from = null;
    if (page === null || !moved) return; // a long press that never moved: nothing to put back
    const paginator = renderer();
    if (!paginator || paginator.scrolled || typeof paginator.snap !== "function" || !paginator.size) return;
    // `snap` lands on floor((middle + velocity * ±size) / size): aim at the middle of `page`.
    const offset = (page + 0.5) * paginator.size - (paginator.start + paginator.end) / 2;
    const velocity = (isRtl() ? -offset : offset) / paginator.size;
    paginator.snap(velocity, velocity);
  };
  const guarded = new WeakSet<object>();
  return {
    watch(target) {
      target.addEventListener("touchstart", onStart, { capture: true, passive: true });
      target.addEventListener("touchmove", onMove, { capture: true, passive: true });
      target.addEventListener("touchend", onEnd, { capture: true, passive: true });
      target.addEventListener("touchcancel", onCancel, { capture: true, passive: true });
    },
    guard() {
      const paginator = renderer();
      if (!paginator || guarded.has(paginator)) return;
      guarded.add(paginator);
      const own = paginator as SnapRenderer & Record<string, unknown>;
      const snap = paginator.snap;
      /** A snap held back during a turn after the finger moved the page: done when the turns end. */
      let heldBack = false;
      /** Turns started and not yet settled, however long they take (the hold above is capped). */
      let underWay = 0;
      /** foliate's blank page at a section's end or start, shown while a crossing loads. A snap
       * there sends foliate to the adjacent section (`paginator.js` snap): during a crossing that
       * would be a second one, a section further on. */
      const onBlankPage = () => {
        const { page, pages } = paginator as SnapRenderer & { pages?: number };
        return typeof pages === "number" && pages >= 3 && (page <= 0 || page >= pages - 1);
      };
      const settle = () => {
        // Only once every turn has settled: a turn the cap stopped holding for may still be
        // crossing, its page the blank one, the next section still loading.
        if (turning > 0 || underWay > 0 || !heldBack) return;
        heldBack = false;
        if (typeof snap !== "function" || paginator.scrolled || !paginator.size) return;
        // The turn has landed on a whole page; a finger that moved the page during its last
        // 100 ms (#turnPage's wait) or after its animation left it between two. Onto the nearest.
        const off = paginator.start % paginator.size;
        if (Math.min(off, paginator.size - off) > 1) snap.call(paginator, 0, 0);
      };
      if (typeof snap === "function") {
        own.snap = function (this: SnapRenderer, vx: number, vy: number) {
          const moved = startedAt === null ? Infinity : Math.abs(paginator.start - startedAt);
          if (turning > 0 || (underWay > 0 && onBlankPage())) {
            if (moved >= 0.5) heldBack = true;
            return;
          }
          if (moved < 0.5) return; // the page did not move: nothing to settle, nothing to announce
          // A finger's tap still moves a little, and foliate's page follows it; the velocity of a
          // few pixels in a few milliseconds is enough to snap a whole page on (a tap turned one
          // page and its snap another). Within a tap's slop the page settles where it is.
          if (moved < TAP_SLOP_PX) return snap.call(this, 0, 0);
          return snap.call(this, vx, vy);
        };
      }
      for (const name of ["next", "prev"] as const) {
        const turn = paginator[name];
        if (typeof turn !== "function") continue;
        own[name] = function (this: SnapRenderer, distance?: number) {
          turning += 1;
          underWay += 1;
          // A turn holds snaps back until it ends, and no longer than TURN_HOLD_MAX_MS: one that
          // never settles (a load that never ends) must not disable them for the rest of the view.
          // Past the cap, snaps run again, except on the blank page of a crossing still under way,
          // and a held-back snap waits for the turn to settle.
          let held = true;
          const release = () => {
            if (!held) return;
            held = false;
            clearTimeout(cap);
            turning -= 1;
            settle();
          };
          let open = true;
          const settled = () => {
            if (!open) return;
            open = false;
            underWay -= 1;
            release();
            settle();
          };
          const cap = setTimeout(release, TURN_HOLD_MAX_MS);
          let result: unknown;
          try {
            result = turn.call(this, distance);
          } catch (error) {
            settled();
            throw error;
          }
          return Promise.resolve(result).finally(settled) as Promise<void>;
        };
      }
    },
  };
}

/** foliate's own reading of a section's direction (`paginator.js:178-187`), which decides the sign
 * of `snap`'s velocity. */
export function sectionIsRtl(doc: Document | null | undefined): boolean {
  if (!doc?.body || !doc.defaultView) return false;
  const { direction } = doc.defaultView.getComputedStyle(doc.body);
  return doc.body.dir === "rtl" || direction === "rtl" || doc.documentElement.dir === "rtl";
}
