// @vitest-environment node
/** Review M1 (reader-host-review.md): foliate's blank page between two sections is not a place.
 *
 * The relocations here are the ones the engine hands the session (`applyRelocation`) on both
 * paths: the web's engine in the same turn, the phones' page through the protocol. The blank one is
 * built as the engine before the fix built it (admitted, with a report and anchors on the
 * chapter's first text "II"), flagged `blank` as the engine now flags it, so this test fails on the
 * session side too if the flag were ignored. Before the fix, a book closed while the next section
 * loaded saved the start of the chapter just finished as the reader's place. */
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { Manifest, PutPosition, ReadAnchor, ReaderMark } from "../../api";
import type { Relocation } from "../host/protocol";
import { DEFAULT_READER_PREFERENCES } from "../readerPreferenceState";
import { applyRelocation, type PageAnchors } from "./applyRelocation";
import type { PageReporting } from "./engine";
import type { ReaderPagePort } from "./pagePort";
import type { ReaderApi, ReaderUi } from "./ports";
import { BLANK_PAGE_PATIENCE_MS, ReaderSession } from "./session";

const manifest = {
  book_id: "b", atom_set_version: "v", mode: "file-driven",
  atoms: [1, 2, 3].map((ordinal) => ({ ordinal, href: `c${ordinal}.xhtml`, title: `Chapter ${ordinal}`, part_label: "", char_len: 4000 })),
} as Manifest;
let log: string[];
const frontier = (atom = 1) => ({ id: "f", atom, offset: 1, position_epoch: 0, available_chapter: 3 });
function api(): ReaderApi {
  const answer = async <T>(line: string, value: T) => { log.push(line); return value; };
  return {
    manifest: () => answer("GET manifest", manifest),
    books: () => answer("GET books", [{ book_id: "b", title: "B", author: null }]),
    position: () => answer("GET position", { bookmark: 1, cfi: "epubcfi(/6/6!/4/2/1:0)", position_epoch: 0, position_version: 1 } as never),
    readerPreferences: () => answer("GET preferences", {}),
    putReaderPreferences: () => answer("PUT preferences", {}),
    readerMarks: () => answer("GET marks", { as_of_chapter: 1, marks: [] as ReaderMark[] }),
    createHighlight: () => { throw new Error("not used"); },
    createAnnotation: () => { throw new Error("not used"); },
    createBookmark: () => { throw new Error("not used"); },
    deleteReaderMark: () => { throw new Error("not used"); },
    putPosition: (_id, cfi, offset, completed) => answer(`PUT position ${cfi} ${offset} ${completed}`, { bookmark: completed, position_epoch: 0, position_version: 2 } as PutPosition),
    resetPosition: () => { throw new Error("not used"); },
    readFrontier: (_id, sent?: ReadAnchor) => sent ? answer(`PUT read-frontier ${sent.quote}`, frontier(sent.atom)) : answer("GET read-frontier", frontier()),
    readMap: () => answer("GET read-map", { chapters: [1, 2, 3].map((atom) => ({ atom, read: 0 })) }),
    readPage: (_id, start, end, skimmed) => answer(`PUT read-page ${start.quote}..${end.quote}${skimmed ? " skimmed" : ""}`, { ...frontier(), skipped: null }),
    readChapters: () => answer("PUT read-chapters", frontier()),
    readOffer: () => answer("GET read-offer", { offer: null }),
  };
}

/** A page of chapter 2 (`page` of 5, with 1..3 the text pages), as the engine computes it. */
function page(cfi: string, quote: string, { blank = false, atom = 1 } = {}): { relocation: Relocation; anchors: PageAnchors } {
  const anchors: PageAnchors = (edge) => ({ atom: atom + 1, quote: `${quote} ${edge}`, prefix: "", cfi, position_epoch: 0 });
  return {
    anchors,
    relocation: {
      cfi, section: atom + 1, geometry: { section: atom + 1, page: blank ? 4 : 2, pages: 5 }, blank,
      admitted: {
        atom, currentAnchor: { cfi, atom: atom + 1 }, report: { cfi, offset: atom * 4000 + (blank ? 3200 : 1600), completedChapter: atom },
        finishCandidate: null, page: { start: anchors("start"), end: anchors("end"), words: 30 }, minutesLeft: 1, lastPassageText: quote,
      },
    },
  };
}
const TEXT_PAGE = page("epubcfi(/6/6!/4/2,/10/1:0,/12/1:80)", "the last text page of chapter 2");
// Before the fix the engine admitted the blank page with anchors on the chapter's first text.
const BLANK_PAGE = page("epubcfi(/6/6!/4)", "II", { blank: true });
const NEXT_PAGE = page("epubcfi(/6/8!/4/2,/2,/4/1:90)", "chapter 3 begins", { atom: 2 });

let session: ReaderSession;
let close: () => void;
let show: (p: { relocation: Relocation; anchors: PageAnchors }) => void;

beforeEach(async () => {
  vi.useFakeTimers({ now: new Date("2026-12-01T09:00:00Z") });
  log = [];
  let reporting!: PageReporting;
  const displayed = { cfi: null as string | null };
  const port: ReaderPagePort = {
    begin: () => ({ sectionIds: [], sectionAtom: [], release: () => {}, updateHistory: () => {} }),
    loadFoliate: async () => [{ makeBook: async () => ({}) }, { Overlayer: { highlight: null } }],
    open: async (_opened, _file, _modules, context) => { reporting = context; return true; },
    place: async () => {}, ready: () => {}, close: () => {}, deselect: () => {}, applyPreferences: () => {},
    goTo: async () => {}, resetPass: async () => {}, addHighlight: async () => {}, deleteHighlight: async () => {},
  };
  session = new ReaderSession({
    api: api(), isApiFailure: (_reason): _reason is never => false,
    store: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
    outbox: { owner: () => "local", queuePosition: () => {}, flush: async () => {} },
    lifecycle: { onPageHide: () => () => {}, onOnline: () => () => {}, onOfflineSync: () => () => {}, onUncaughtError: () => () => {} },
    timers: { setTimeout: (callback, ms) => setTimeout(callback, ms), clearTimeout: (handle) => clearTimeout(handle as never) },
    download: async () => new Blob(["epub"]),
    ui: new Proxy({} as ReaderUi, { get: () => () => {} }),
  }, "b", { ...DEFAULT_READER_PREFERENCES });
  session.engine = port;
  close = session.open(false);
  await vi.advanceTimersByTimeAsync(6000);
  show = (p) => applyRelocation(p.relocation, p.anchors, {
    reporting, ui: session.ports.ui, store: session.ports.store, paused: () => session.state.paused, displayed,
  });
  show(TEXT_PAGE);
  await vi.advanceTimersByTimeAsync(3000); // its position and anchor are delivered
  log.length = 0;
});
afterEach(() => {
  close?.();
  vi.useRealTimers();
});

describe("foliate's blank page while the next section loads", () => {
  test("is not reported, anchored or counted, and closing the book on it keeps the real page as the place", async () => {
    show(BLANK_PAGE);
    await vi.advanceTimersByTimeAsync(2000); // past the position debounce: the next section is slow
    close();
    await vi.advanceTimersByTimeAsync(2000);
    expect(log.filter((line) => line.includes("epubcfi(/6/6!/4)") || line.includes(" II "))).toEqual([]);
    expect(log.filter((line) => line.startsWith("PUT position"))).toEqual([]); // nothing new: the text page was saved
    // The page left before it still counts (it was read for 5 s).
    expect(log).toContain("PUT read-page the last text page of chapter 2 start..the last text page of chapter 2 end");
  });

  test("a question asked on it waits for the real page, and is about that page", async () => {
    show(BLANK_PAGE);
    let settled = false;
    const asked = session.prepareReadContext().then(() => { settled = true; });
    await vi.advanceTimersByTimeAsync(1500);
    expect(settled).toBe(false);
    expect(log).not.toContain("GET read-frontier");
    show(NEXT_PAGE);
    await vi.advanceTimersByTimeAsync(3000);
    await asked;
    const sent = log.filter((line) => line.startsWith("PUT position") || line.startsWith("PUT read-frontier") || line === "GET read-frontier");
    expect(sent).toEqual([
      "PUT position epubcfi(/6/8!/4/2,/2,/4/1:90) 9600 2",
      "PUT read-frontier chapter 3 begins end",
      "GET read-frontier",
    ]);
  });

  test("a question asked on it when the page never comes is not sent", async () => {
    show(BLANK_PAGE);
    const asked = session.prepareReadContext().then(() => "asked", (error: Error) => error.message);
    await vi.advanceTimersByTimeAsync(BLANK_PAGE_PATIENCE_MS + 100);
    expect(await asked).toBe("The page is still loading. Ask again in a moment.");
    expect(log).not.toContain("GET read-frontier");
    expect(log.filter((line) => line.includes("epubcfi(/6/6!/4)"))).toEqual([]);
  });
});

describe("the page on screen announced again", () => {
  // foliate snaps at the end of every touch and announces the page it lands on; after a tap that is
  // the page already on screen. The phones' first full run: the page was reported read at the tap
  // and then, at the turn a moment later, skimmed.
  const FOLLOWING = page("epubcfi(/6/6!/4/2,/12/1:80,/14/1:40)", "the page after it");
  FOLLOWING.relocation.geometry = { section: 2, page: 3, pages: 5 };

  test("is one visit: the page is reported read once, never skimmed, and its place is not sent again", async () => {
    await vi.advanceTimersByTimeAsync(10_000); // on screen long enough to be read
    log.length = 0;
    show({ anchors: TEXT_PAGE.anchors, relocation: structuredClone(TEXT_PAGE.relocation) }); // the snap after a tap
    await vi.advanceTimersByTimeAsync(40);
    show(FOLLOWING); // the turn the tap asked for
    await vi.advanceTimersByTimeAsync(3000);
    expect(log.filter((line) => line.startsWith("PUT read-page the last text page"))).toEqual([
      "PUT read-page the last text page of chapter 2 start..the last text page of chapter 2 end",
    ]);
    expect(log.filter((line) => line.startsWith("PUT position"))).toEqual(["PUT position epubcfi(/6/6!/4/2,/12/1:80,/14/1:40) 5600 1"]);
  });
});
