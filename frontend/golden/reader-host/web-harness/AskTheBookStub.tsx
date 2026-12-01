/** The web harness's stand-in for the chat panel: the real module's exports, except that the
 * panel itself only hands the harness the barrier `ReaderPage` gives it (`prepareReadContext`),
 * so the runner can ask the way the panel does, without a chat (the golden test does the same with
 * a mock of this module). Wired in place of `./AskTheBook` for `ReaderPage.tsx` only. */
export * from "../../../src/reader/AskTheBook";

export function AskTheBook(props: { prepareReadContext?: () => Promise<unknown> }) {
  (window as unknown as { __goldenAsk?: typeof props }).__goldenAsk = props;
  return null;
}
