/** The scripted reading sessions (reader-webview.md 7.2): the same steps for the web's `ReaderPage`
 * and for the host page driven through the protocol. Each fixture runs each script. */
export type Step =
  | { open: true; settle: number }
  | { turn: "next" | "prev"; times?: number; gap: number }
  | { wait: number }
  /** The barrier before a question; with `turnDuringFlush`, the reader turns a page while the
   * barrier's position flush (3.5 step 2) is still waiting on the server (W0 B3; consistency review
   * 2.1). The race is gated on what was sent, not on time: the server holds the flushed `PUT
   * position` until the runner has seen it arrive, the turn has finished on the page (and, on the
   * host path, its relocation has been processed by the session), and only then lets it go. So the
   * turn lands inside step 2 on both paths, every time. `holdMs` is only used with `--ungated`,
   * the old wall-clock race kept to reproduce the flake. */
  | { ask: true; turnDuringFlush?: boolean; holdMs?: number; settle: number }
  | { close: true }
  /** Hold the next `PUT position` (the race's gate): armed before the turn whose position the
   * barrier will flush, so it is held whether the debounce or the barrier sends it. */
  | { holdPosition: true };

export type Script = { name: string; bookmark: number; steps: Step[] };

export const SCRIPTS: Script[] = [
  {
    // From the second chapter's start: skim three pages, read one, turn, then ask while turning.
    name: "read-skim-and-ask",
    bookmark: 1,
    steps: [
      { open: true, settle: 5000 },
      { turn: "next", times: 3, gap: 2000 },
      { wait: 13_000 }, // long enough to count as read (pagesRead.ts: a quarter of reading time)
      { holdPosition: true },
      { turn: "next", gap: 300 },
      { ask: true, turnDuringFlush: true, holdMs: 1500, settle: 3000 },
      { turn: "next", times: 2, gap: 1500 },
      { close: true },
    ],
  },
  {
    // Resume at a chapter's start, read on across chapter boundaries, back across one, ask.
    name: "resume-cross-chapters-and-ask",
    bookmark: 3,
    steps: [
      { open: true, settle: 5000 },
      { turn: "next", times: 10, gap: 1200 },
      { turn: "prev", times: 3, gap: 1200 },
      { turn: "next", times: 2, gap: 1500 },
      { ask: true, settle: 3000 },
      { close: true },
    ],
  },
];

/** Short scripts for `--repeat` investigations, never golden: the race of the golden script where
 * Pride and Prejudice's second chapter ends, so the racing turn crosses into the next section. */
export const PROBE_SCRIPTS: Script[] = [
  {
    name: "probe-race-at-section-end",
    bookmark: 1,
    steps: [
      { open: true, settle: 3000 },
      { turn: "next", times: 3, gap: 800 },
      { holdPosition: true },
      { turn: "next", gap: 300 },
      { ask: true, turnDuringFlush: true, holdMs: 1500, settle: 1500 },
      { turn: "next", times: 2, gap: 800 },
      { close: true },
    ],
  },
];
