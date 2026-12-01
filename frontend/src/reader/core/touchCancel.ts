/** A swipe the system takes over snaps back to the page it started on (review of the reader-view
 * module, finding (g)).
 *
 * foliate's paginator follows a finger with `touchmove` and snaps to a page on `touchend`
 * (`vendor/foliate-js/paginator.js:846-887`), but has no `touchcancel` handler. When the system
 * takes a touch over (Android's back gesture, iOS's edge swipe, an incoming call), the browser sends
 * `touchcancel` instead of `touchend`, and the page stays where the finger left it, part of one page
 * and part of the next, with no relocation. This listens beside foliate's own handlers, on the
 * section documents and on the paginator element, and on `touchcancel` after a move asks the
 * paginator to snap to the page the touch began on, through its public `snap`. The vendored
 * paginator is not changed. */

/** The paginator's public surface used here (`paginator.js:785-845`). */
export type SnapRenderer = {
  readonly scrolled?: boolean;
  readonly start: number;
  readonly end: number;
  readonly size: number;
  readonly page: number;
  snap(vx: number, vy: number): void;
};

/** Returns `watch(target)`, which listens on one target (a section document, the paginator). */
export function snapBackOnTouchCancel(
  renderer: () => SnapRenderer | null | undefined,
  isRtl: () => boolean,
): (target: EventTarget) => void {
  let from: number | null = null;
  let moved = false;
  const touches = (event: Event) => (event as TouchEvent).touches?.length ?? 0;
  const onStart = (event: Event) => {
    if (touches(event) > 1) return; // a second finger: the first one's start stands
    const paginator = renderer();
    from = paginator && typeof paginator.snap === "function" && !paginator.scrolled ? paginator.page : null;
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
  return (target) => {
    target.addEventListener("touchstart", onStart, { capture: true, passive: true });
    target.addEventListener("touchmove", onMove, { capture: true, passive: true });
    target.addEventListener("touchend", onEnd, { capture: true, passive: true });
    target.addEventListener("touchcancel", onCancel, { capture: true, passive: true });
  };
}

/** foliate's own reading of a section's direction (`paginator.js:178-187`), which decides the sign
 * of `snap`'s velocity. */
export function sectionIsRtl(doc: Document | null | undefined): boolean {
  if (!doc?.body || !doc.defaultView) return false;
  const { direction } = doc.defaultView.getComputedStyle(doc.body);
  return doc.body.dir === "rtl" || direction === "rtl" || doc.documentElement.dir === "rtl";
}
