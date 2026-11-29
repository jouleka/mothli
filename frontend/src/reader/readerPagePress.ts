/** Each EPUB section has its own document. A press in it never bubbles into the reader shell.
 * Report the interaction from the book element without replaying a click or moving focus. */
const PAGE_PRESS = "mothli:reader-page-press";

export function reportReaderPagePress(view: HTMLElement) {
  view.dispatchEvent(new Event(PAGE_PRESS, { bubbles: true }));
}

export function listenForReaderPress(listener: (event: Event) => void) {
  document.addEventListener("pointerdown", listener, true);
  document.addEventListener(PAGE_PRESS, listener, true);
  return () => {
    document.removeEventListener("pointerdown", listener, true);
    document.removeEventListener(PAGE_PRESS, listener, true);
  };
}
