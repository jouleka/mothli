/** When a section's selection is reported (engine.ts, its `load` listener).
 *
 * A mouse selection ends in `pointerup` (a Shift selection in `keyup`), and is reported then, every
 * time, exactly as the web has always reported it. A touch selection may never end in a `pointerup`:
 * a long press that selects text hands the touch to the browser (Android WebView seen sending no
 * `pointerup`; whether it sends `pointercancel` instead was not seen), and dragging the selection
 * handles sends the page no pointer events at all. What every engine does send, for every change of
 * the selection however it was made, is `selectionchange` on the section's document, many times
 * while a handle is dragged. So a change that settles for `SELECTION_SETTLE_MS` is reported too,
 * unless it is the selection last reported; nothing here depends on which pointer event a long
 * press ends in. While a mouse or pen button is down the settled path stays quiet, so a mouse drag
 * that pauses is not reported half-way: its `pointerup` reports it. */

export const SELECTION_SETTLE_MS = 300;

/** The section's selection now: null when there is none (collapsed or no range), undefined when it
 * cannot be reported (outside every atom, or no text), and otherwise its value and a key that is
 * equal for equal selections. */
export type SelectionReading<T> = { key: string; value: T } | null | undefined;

export function watchSelection<T>(
  doc: Document,
  read: () => SelectionReading<T>,
  report: (value: T | null) => void,
  { isDead = () => false, settleMs = SELECTION_SETTLE_MS }: { isDead?: () => boolean; settleMs?: number } = {},
): void {
  /** The key last reported: undefined before the first report, null for "no selection". */
  let sent: string | null | undefined;
  /** A mouse or pen button is down (its `pointerup` will report). */
  let held = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const send = (always: boolean) => {
    if (isDead()) return;
    const now = read();
    if (now === undefined) return;
    const key = now ? now.key : null;
    if (!always && key === sent) return;
    sent = key;
    report(now ? now.value : null);
  };
  doc.addEventListener("pointerdown", (event) => { held = event.pointerType !== "touch"; }, true);
  doc.addEventListener("pointercancel", () => { held = false; }, true);
  // A mouse's (or pen's, or a test's untyped) pointerup reports every time, as the web always has;
  // a finger's only when the selection changed, so a long press whose pointerup does come after the
  // settled report is not reported twice.
  doc.addEventListener("pointerup", (event) => {
    held = false;
    clearTimeout(timer);
    send(event.pointerType !== "touch");
  });
  doc.addEventListener("keyup", (event) => {
    if (event.key === "Shift" || event.shiftKey) send(true);
  });
  doc.addEventListener("selectionchange", () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (!held && doc.defaultView) send(false);
    }, settleMs);
  });
}
