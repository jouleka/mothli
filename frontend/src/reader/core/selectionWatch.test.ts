// @vitest-environment jsdom
/** When a section's selection reaches the reader (selectionWatch.ts). The touch cases are the
 * reader-view device run's finding: on Android WebView a long press selected text and the page
 * never sent a `selection` event, because the page listened for `pointerup` alone. Each touch case
 * here failed with that listener; the mouse cases pin what the web has always sent. */
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { SELECTION_SETTLE_MS, watchSelection } from "./selectionWatch";

let frame: HTMLIFrameElement;
let doc: Document;
let reports: (string | null)[];

beforeEach(() => {
  vi.useFakeTimers();
  frame = document.createElement("iframe");
  document.body.append(frame);
  doc = frame.contentDocument!;
  doc.body.innerHTML = "<p>It was on a dreary night of November that I beheld the accomplishment of my toils.</p>";
  reports = [];
  watchSelection(doc, () => {
    const selection = doc.getSelection()!;
    if (selection.rangeCount !== 1 || selection.isCollapsed) return null;
    const text = selection.toString();
    return { key: text, value: text };
  }, (value) => reports.push(value));
});
afterEach(() => {
  frame.remove();
  vi.useRealTimers();
});

const text = () => doc.querySelector("p")!.firstChild!;
function select(from: number, to: number) {
  const range = doc.createRange();
  range.setStart(text(), from);
  range.setEnd(text(), to);
  const selection = doc.getSelection()!;
  selection.removeAllRanges();
  selection.addRange(range);
}
const collapse = () => doc.getSelection()!.removeAllRanges();
function pointer(type: string, pointerType: string) {
  const event = new Event(type, { bubbles: true });
  Object.defineProperty(event, "pointerType", { value: pointerType });
  doc.body.dispatchEvent(event);
}
/** selectionchange is queued (as browsers queue it); let it fire, then wait. */
const wait = (ms: number) => vi.advanceTimersByTimeAsync(ms);
const settle = () => wait(SELECTION_SETTLE_MS + 50);

describe("a touch selection", () => {
  test("a long press whose touch ends in pointercancel is reported once it settles", async () => {
    pointer("pointerdown", "touch");
    select(12, 18);
    pointer("pointercancel", "touch");
    await settle();
    expect(reports).toEqual(["dreary"]);
  });

  test("a long press whose touch ends in nothing at all is reported too (no pointer event is relied on)", async () => {
    pointer("pointerdown", "touch");
    select(12, 18);
    await settle();
    expect(reports).toEqual(["dreary"]);
  });

  test("dragging a handle: many changes, one report of the final range", async () => {
    pointer("pointerdown", "touch");
    select(12, 18);
    await settle();
    for (let end = 19; end <= 33; end += 2) {
      select(12, end);
      await wait(40); // a handle drag's selectionchange events, closer together than the settle time
    }
    select(12, 36);
    await settle();
    expect(reports).toEqual(["dreary", "dreary night of November"]);
  });

  test("a long press whose pointerup does come after the settled report is not reported twice", async () => {
    pointer("pointerdown", "touch");
    select(12, 18);
    await settle();
    pointer("pointerup", "touch");
    await settle();
    expect(reports).toEqual(["dreary"]);
  });

  test("a tap that clears it reports no selection once, as the web reports a clearing click", async () => {
    pointer("pointerdown", "touch");
    select(12, 18);
    await settle();
    pointer("pointerdown", "touch");
    collapse();
    pointer("pointerup", "touch");
    await settle();
    expect(reports).toEqual(["dreary", null]);
  });

  test("a selection cleared by the page (after Highlight, say) is reported as none", async () => {
    pointer("pointerdown", "touch");
    select(12, 18);
    await settle();
    collapse();
    await settle();
    expect(reports).toEqual(["dreary", null]);
  });

  test("the same text selected again after it was cleared is reported again", async () => {
    pointer("pointerdown", "touch");
    select(12, 18);
    await settle();
    collapse();
    await settle();
    pointer("pointerdown", "touch");
    select(12, 18);
    await settle();
    expect(reports).toEqual(["dreary", null, "dreary"]);
  });
});

describe("a mouse selection: what the web has always sent", () => {
  test("a drag that pauses is reported at pointerup only, once", async () => {
    pointer("pointerdown", "mouse");
    select(12, 14);
    await settle(); // the button is still down: nothing yet
    select(12, 18);
    await settle();
    expect(reports).toEqual([]);
    pointer("pointerup", "mouse");
    await settle();
    expect(reports).toEqual(["dreary"]);
  });

  test("every pointerup reports, a clearing click's too, each time", async () => {
    select(12, 18);
    pointer("pointerup", "mouse");
    pointer("pointerdown", "mouse");
    collapse();
    pointer("pointerup", "mouse");
    pointer("pointerdown", "mouse");
    pointer("pointerup", "mouse");
    await settle();
    expect(reports).toEqual(["dreary", null, null]);
  });

  test("a Shift selection by keyboard is reported at keyup, once", async () => {
    select(12, 18);
    doc.body.dispatchEvent(new KeyboardEvent("keyup", { key: "Shift", bubbles: true }));
    await settle();
    expect(reports).toEqual(["dreary"]);
  });
});
