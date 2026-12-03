/** The scripted reading sessions (reader-webview.md 7.2): the same steps for the web's `ReaderPage`
 * and for the host page driven through the protocol. Each fixture runs each script. */
export type Step =
  | { open: true; settle: number }
  /** A page turn; awaited until foliate has finished it, unless `noWait` (the book is then closed
   * or questioned while the turn is still under way). */
  | { turn: "next" | "prev"; times?: number; gap: number; noWait?: boolean; stayInSection?: boolean }
  /** Turn until the page shown is the last text page of its section (the next turn loads a section). */
  | { toSectionEnd: true; maxTurns: number }
  /** From now on every read of the book's bytes takes this many ms longer, on both paths: the host
   * page's Range reads through the scheme handler, the web's reads of its book in memory. A section
   * then loads past the 700 ms position debounce, as on a slow phone (review M1). */
  | { slowSections: number }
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
  | { holdPosition: true }
  /** A finger's tap on the middle of the page that turns nothing: touch events in the book. */
  | { touch: true }
  /** A tap whose finger moves the page a few pixels (4 px, within the tap's slop), as a finger on a
   * phone usually does: foliate's snap then runs and announces the page on screen again, which
   * must send nothing. Chromium only: the page is moved through the paginator's public scrollBy
   * between the DevTools touch events; Playwright's WebKit has only an atomic tap. */
  | { jitterTouch: true }
  /** A page turn the app makes for a tap: the turn starts (native answers the page's `tap` within a
   * frame) and the tap's touch ends on the page at once, so foliate's touch-end snap lands while
   * the turn is under way. On the web, the turn and a finger on the page at the same moment. */
  | { turnWithTouch: "next" | "prev"; times?: number; gap: number };

/** A phone's screen, for scripts that touch the page: both paths lay the book out at this size,
 * with touch input. Its pages are a fractional number of pixels wide, as on the phones. */
export type Frame = { width: number; height: number; scale: number };
export const PHONE: Frame = { width: 402, height: 874, scale: 3 }; // iPhone 17 Pro

export type Script = {
  name: string; bookmark: number; steps: Step[]; frame?: Frame;
  /** In this engine only, the opening page's first `PUT position` and first `PUT read-frontier`
   * (sent before that page is left, the first `PUT read-page`) are compared between the paths
   * without their CFI (and the position's offset, computed from the
   * same layout). At a phone's frame WebKit's web path lays the opening page out provisionally
   * first, and either report can carry that layout's range: the read frontier keeps the furthest
   * anchor it was offered, the position the last one before its debounce. Every other request,
   * those two reports' other fields, and each path against its golden stay byte for byte. */
  openingLayout?: "webkit";
};

export const SCRIPTS: Script[] = [
  {
    // The phones' first full run: every tap on the page re-announced the page on screen (its place
    // and read frontier sent again, the page reported read and then skimmed), and a tap the app
    // turned the page for could leave the page where it was. Read the opening page, tap it, turn,
    // then turn three times as the app does for taps.
    name: "touch-tap-and-turn",
    bookmark: 5,
    frame: PHONE,
    openingLayout: "webkit",
    steps: [
      { open: true, settle: 3000 },
      { wait: 12_000 }, // long enough to count as read
      { touch: true },
      { wait: 300 },
      { jitterTouch: true },
      { turn: "next", gap: 1500 },
      { turnWithTouch: "next", times: 3, gap: 1500 },
      { close: true },
    ],
  },
  {
    // Review M1: the reader turns past a chapter's last page, the next chapter loads slowly, and the
    // book is closed while foliate still shows its blank page. The last place saved must be the
    // last page the reader saw, on both paths.
    name: "slow-section-close",
    bookmark: 1,
    steps: [
      { open: true, settle: 3000 },
      { toSectionEnd: true, maxTurns: 40 },
      { wait: 2500 },
      { slowSections: 2500 },
      { turn: "next", gap: 1500, noWait: true },
      { close: true },
    ],
  },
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
    // Resume at a chapter's start, read on across chapter boundaries, back a few pages, ask.
    name: "resume-cross-chapters-and-ask",
    bookmark: 3,
    steps: [
      { open: true, settle: 5000 },
      { turn: "next", times: 10, gap: 1200 },
      // Back, but not across a section: foliate places a previous section's last page from a
      // provisional layout and re-anchors, and the intermediate relocations it announces meanwhile
      // vary run to run (the read-frontier reporter can keep one's start anchor, inside the page
      // shown). That is foliate's timing, the same on both paths, not something to compare.
      { turn: "prev", times: 3, gap: 1200, stayInSection: true },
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
