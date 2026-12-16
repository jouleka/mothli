/** The engine's guards, through its ports: what a relocation may report, anchor or offer, which
 * links and contents jumps are held, how a confirmation token is spent, and what search may show.
 * Each test here pins a spoiler- or position-relevant rule that a mutation survived elsewhere
 * (reader-core-review.md S3) or a neighbouring guard of the same kind. foliate's view is a small
 * fake custom element; the documents and ranges are real. */
import { beforeEach, describe, expect, test } from "vitest";
import type { Manifest, ReadAnchor } from "../../api";
import { DEFAULT_READER_PREFERENCES } from "../readerPreferenceState";
import type { ReaderTocItem } from "../readerNavigation";
import { ReaderEngine, type EngineState, type FoliateModules, type PageReporting } from "./engine";
import type { ReaderUi } from "./ports";

const SECTIONS = ["cover.xhtml", "c1.xhtml", "c2.xhtml", "c3.xhtml"];
const cfiOf = (section: number, page = 0) => `epubcfi(/6/${2 * (section + 1)}!/4/${2 * (page + 1)}/1:0)`;
const sectionOf = (cfi: string) => Number(/^epubcfi\(\/6\/(\d+)/.exec(cfi)![1]) / 2 - 1;

let calls: string[];
let goToFails: boolean;
class FakeView extends HTMLElement {
  /** The section last shown, for the paginator's snap to announce a page of. */
  section = 1;
  /** How many snaps reached foliate's own snap. */
  snaps = 0;
  /** A paginator whose pages are a fractional number of pixels wide, as on a phone; its `snap` is
   * foliate's (paginator.js 835-853): the page whose middle is on screen, plus the velocity. */
  renderer = Object.defineProperty(Object.assign(document.createElement("div"), {
    page: 1, pages: 5, setStyles: () => {}, start: 373.875, size: 373.875, end: 0,
    snap: (vx: number) => {
      this.snaps += 1;
      const r = this.renderer;
      const page = Math.floor((r.start + r.end) / 2 / r.size + vx);
      Object.assign(r, { page, start: page * r.size });
      this.dispatchEvent(new CustomEvent("relocate", { detail: { cfi: cfiOf(this.section, page), range: pageRange(), section: { current: this.section } } }));
    },
  }), "end", { get(this: { start: number; size: number }) { return this.start + this.size; } });
  history = Object.assign(new EventTarget(), { canGoBack: false, canGoForward: false });
  async open() {}
  async addAnnotation() {}
  async init() {}
  async goTo(target: string | number) {
    calls.push(`goTo ${target}`);
    await Promise.resolve();
    if (goToFails) throw new Error("the section did not load");
  }
  getCFI() { return cfiOf(1); }
  async *search({ index }: { query: string; index: number }) {
    calls.push(`search ${index}`);
    yield { cfi: cfiOf(index), excerpt: { pre: "", match: "lantern", post: "" } };
    yield "done";
  }
  clearSearch() { calls.push("clearSearch"); }
  async getTOCItemOf(cfi: string) { return { href: SECTIONS[sectionOf(cfi)] }; }
  resolveNavigation(cfi: string) { return { index: sectionOf(cfi) }; }
}
customElements.define("foliate-view", FakeView);

function pageRange(text = "Oren read the harbour letters aloud to the sleeping house while the lantern burned.") {
  const doc = document.implementation.createHTMLDocument("section");
  doc.body.innerHTML = `<p>${text}</p>`;
  const node = doc.querySelector("p")!.firstChild!;
  const range = doc.createRange();
  range.setStart(node, 0);
  range.setEnd(node, text.length);
  return range;
}

const atoms = (numbered = false) => ["c1.xhtml", "c2.xhtml", "c3.xhtml"].map((href, index) => ({
  ordinal: index + 1, href, title: `Chapter ${index + 1}`, part_label: "", char_len: 1000,
  // Numbered by the server: the second piece is in no chapter (an interlude, a Gutenberg page).
  ...(numbered ? { content_number: index === 1 ? null : index + 1 } : {}),
}));
let state: EngineState;
let ui: Record<string, unknown[]>;
let anchors: ((edge: "start" | "end") => ReadAnchor | null) | null;
let reported: unknown[];
let blanks: boolean[];
let shown: unknown[];
let scheduled: unknown[];
let engine: ReaderEngine;
let view: FakeView;

async function openEngine(mode = "file-driven", numbered = false) {
  const recordingUi = new Proxy({} as ReaderUi, {
    get: (_target, name: string) => (...args: unknown[]) => { (ui[name] ??= []).push(args[0]); },
  });
  engine = new ReaderEngine(state, recordingUi, { getItem: () => null, setItem: () => {}, removeItem: () => {} }, () => null);
  const modules = [
    { makeBook: async () => ({ sections: SECTIONS.map((id) => ({ id })), toc: SECTIONS.map((href) => ({ href })) }) },
    { Overlayer: { highlight: null } },
  ] as unknown as FoliateModules;
  const reporting: PageReporting = {
    bookId: "b",
    manifest: { book_id: "b", mode, atoms: atoms(numbered) } as unknown as Manifest,
    isDead: () => false,
    pagesRead: { leave: () => {}, show: (start: unknown, end: unknown) => shown.push([start, end]) } as never,
    readReporter: { schedule: (anchor: unknown) => scheduled.push(anchor) } as never,
    setAnchors: (source) => { anchors = source; },
    report: (cfi, offset, completed) => reported.push({ cfi, offset, completed }),
    owner: () => "local",
    setBlank: (blank) => blanks.push(blank),
  };
  const opened = engine.begin();
  await engine.open(opened, new Blob(), modules, reporting, { ...DEFAULT_READER_PREFERENCES }, () => {});
  engine.ready(opened);
  view = opened.view as unknown as FakeView;
}
function relocate(section: number, { page = 1, pages = 5, range = pageRange() as Range | undefined } = {}) {
  Object.assign(view.renderer, { page, pages, start: page * view.renderer.size });
  view.section = section;
  view.dispatchEvent(new CustomEvent("relocate", { detail: { cfi: cfiOf(section, page), range, section: { current: section } } }));
}

beforeEach(() => {
  calls = [];
  goToFails = false;
  // The reader is in chapter 1 (atom 0): chapter 2 is the next one, chapter 3 is a leap.
  state = { lastAtom: 0, maxAtom: 0, allowJump: false, mapped: false, finished: 0, epoch: 0, paused: false, marks: [], sectionAtom: [] };
  ui = {};
  anchors = null;
  reported = [];
  blanks = [];
  shown = [];
  scheduled = [];
});

describe("relocations", () => {
  // Review M1 (reader-host-review.md): foliate shows a section's blank padding page while the next
  // section loads. Its range clamps to the section's first text, so it was reported as the start
  // of the chapter just finished: the position the book reopens at, and the page counted as read.
  test.each([
    ["the blank page after a section's last page (turning on)", 4, 5],
    ["the blank page before a section's first page (turning back)", 0, 5],
  ])("%s is not a place: nothing reported, anchored or counted", async (_name, page, pages) => {
    await openEngine();
    relocate(2, { page: 2, pages: 5 }); // a text page of chapter 2
    reported.length = 0; scheduled.length = 0; shown.length = 0;
    const before = anchors;
    relocate(2, { page, pages });
    expect(reported).toEqual([]);
    expect(scheduled).toEqual([]);
    expect(shown).toEqual([]);
    expect(anchors).toBe(before); // the barrier still has the last real page's anchors
    expect(blanks.at(-1)).toBe(true);
    expect((ui.setCurrentAnchor ?? []).at(-1)).toMatchObject({ cfi: cfiOf(2, 2) });
    relocate(3, { page: 1, pages: 5 }); // the next section, laid out
    expect(blanks.at(-1)).toBe(false);
    expect(reported).toEqual([{ cfi: cfiOf(3, 1), offset: 2000, completed: 2 }]);
  });

  test("a section's text pages are places, its first and last included", async () => {
    await openEngine();
    relocate(2, { page: 1, pages: 5 });
    relocate(2, { page: 3, pages: 5 });
    expect(reported).toHaveLength(2);
    expect(blanks).toEqual([false, false]);
  });

  test("a page is anchored and reported as the chapter it is in", async () => {
    await openEngine();
    relocate(2);
    expect(reported).toEqual([{ cfi: cfiOf(2, 1), offset: 1000, completed: 1 }]);
    expect(anchors?.("end")).toMatchObject({ atom: 2, position_epoch: 0 });
    expect(scheduled).toHaveLength(1);
  });

  // Review S3 (1): relocations kept producing anchors while Start over was being decided.
  test("while a reading-pass change is decided, a page gives no anchors and offers no Finish book", async () => {
    await openEngine();
    state.lastAtom = state.maxAtom = 2;
    state.paused = true;
    relocate(3, { page: 3, pages: 5 }); // the book's last page
    expect(anchors).not.toBeNull();
    expect(anchors!("start")).toBeNull();
    expect(anchors!("end")).toBeNull();
    expect(scheduled).toEqual([]);
    expect(shown).toEqual([[null, null]]);
    expect((ui.setFinishCandidate ?? []).filter(Boolean)).toEqual([]);
    state.paused = false;
    expect(anchors!("end")).toMatchObject({ atom: 3 });
  });

  test("the book's last page offers Finish book once the pass is settled", async () => {
    await openEngine();
    state.lastAtom = state.maxAtom = 2;
    relocate(3, { page: 3, pages: 5 });
    expect(ui.setFinishCandidate).toContainEqual({ cfi: cfiOf(3, 3), offset: 3000 });
  });

  test("front matter is not a place in the book: nothing reported, anchored or remembered", async () => {
    await openEngine();
    relocate(0);
    expect(reported).toEqual([]);
    expect(anchors).toBeNull();
    expect(engine.visibleRange).toBeNull();
    expect(ui.setCurrentAtom).toBeUndefined();
  });

  test("a page of a piece in no chapter is reported as a place but gives no anchors", async () => {
    await openEngine("file-driven", true);
    relocate(2);
    expect(reported).toHaveLength(1);
    expect(anchors!("start")).toBeNull();
    expect(scheduled).toEqual([]);
  });

  test("a far landing without the reader's word is neither reported nor anchored", async () => {
    await openEngine();
    relocate(3);
    expect(reported).toEqual([]);
    expect(anchors).toBeNull();
    expect(state).toMatchObject({ lastAtom: 0, maxAtom: 0 });
  });
});

describe("links and contents", () => {
  test("a link past the next chapter is held for the reader's word; a near one is followed", async () => {
    await openEngine();
    const far = new CustomEvent("link", { detail: { href: "c3.xhtml" }, cancelable: true });
    expect(view.dispatchEvent(far)).toBe(false);
    expect(ui.setPendingJump).toEqual([{ href: "c3.xhtml", chapter: 3 }]);
    const near = new CustomEvent("link", { detail: { href: "c2.xhtml" }, cancelable: true });
    expect(view.dispatchEvent(near)).toBe(true);
    expect(ui.setPendingJump).toHaveLength(1);
  });

  test("a contents entry past the next chapter is held; a near one is opened", async () => {
    await openEngine();
    engine.navigateToToc({ id: "toc-3", href: "c3.xhtml", atom: 2, children: [] });
    expect(ui.setPendingJump).toEqual([{ href: "c3.xhtml", chapter: 3 }]);
    expect(calls).toEqual([]);
    engine.navigateToToc({ id: "toc-2", href: "c2.xhtml", atom: 1, children: [] });
    expect(calls).toEqual(["goTo c2.xhtml"]);
  });

  // Review S3 (6): a confirmed jump whose goTo failed left the token for an unrelated far drift.
  test("a confirmed jump that fails spends its token all the same", async () => {
    await openEngine();
    goToFails = true;
    await expect(engine.followJump({ href: "c3.xhtml", chapter: 3 })).rejects.toThrow();
    expect(state.allowJump).toBe(false);
    relocate(3);
    expect(reported).toEqual([]);
  });

  test("the chapter picked at the first-open question spends its token, even when it fails to open", async () => {
    await openEngine();
    goToFails = true;
    await engine.goToChapter(2, [] as ReaderTocItem[]);
    expect(calls).toEqual(["goTo 3"]);
    expect(state.allowJump).toBe(false);
  });
});

describe("search over the chapters already read (ADR 0033)", () => {
  const toc: ReaderTocItem[] = SECTIONS.map((href, index) => ({ id: `toc-${index}`, href, atom: index - 1, children: [] }));

  // Review S3 (5): the per-result check admitted the chapter the reader is in.
  test("only finished chapters are scanned or shown, never the one being read", async () => {
    await openEngine();
    state.sectionAtom = [-1, 0, 1, 2];
    const results = await engine.search("lantern", 1, toc, "file-driven");
    expect(results.map((result) => result.atom)).toEqual([0]);
    expect(calls.filter((call) => call.startsWith("search"))).toEqual(["search 1"]);
  });

  test("the per-result check holds even where the unread file is scanned (shared files)", async () => {
    await openEngine();
    state.sectionAtom = [-1, 0, 0, 0]; // the scan cannot tell the chapters apart; the contents can
    const results = await engine.search("lantern", 1, toc, "file-driven");
    expect(calls.filter((call) => call.startsWith("search"))).toEqual(["search 1", "search 2", "search 3"]);
    expect(results.map((result) => result.atom)).toEqual([0]);
  });

  test("a section search reuses its matched chapter without exposing raw links or unresolved matches", async () => {
    await openEngine("anchor-driven");
    state.sectionAtom = [-1, 0, -1, -1];
    const excerpt = { pre: "", match: "lantern", post: "" };
    engine.view!.search = async function* ({ resultsOnly }) {
      expect(resultsOnly).toBe(true);
      yield { cfi: cfiOf(1), excerpt, tocHref: SECTIONS[1] };
      yield { cfi: cfiOf(1, 1), excerpt, tocHref: SECTIONS[2] };
      yield { cfi: cfiOf(1, 2), excerpt, tocHref: null };
    };
    engine.view!.getTOCItemOf = async () => { throw new Error("section parsed again"); };
    expect(await engine.search("lantern", 1, toc, "anchor-driven")).toEqual([
      { cfi: cfiOf(1), atom: 0, excerpt },
    ]);
  });

  test("an anchor-driven match no contents entry places fails closed", async () => {
    await openEngine("anchor-driven");
    state.sectionAtom = [-1, 0, 1, 2];
    expect(await engine.search("lantern", 3, [], "anchor-driven")).toEqual([]);
  });

  test("a search superseded by another, or by a new reading pass, shows nothing", async () => {
    await openEngine();
    state.sectionAtom = [-1, 0, 1, 2];
    const first = engine.search("lantern", 3, toc, "file-driven");
    const second = engine.search("harbour", 3, toc, "file-driven");
    expect(await first).toEqual([]);
    expect((await second).length).toBe(3);
    const third = engine.search("lantern", 3, toc, "file-driven");
    state.epoch = 1;
    expect(await third).toEqual([]);
  });
});

describe("selection", () => {
  test("text picked on a page of no chapter is not offered for marks", async () => {
    await openEngine();
    const pick = (index: number) => {
      const frame = document.createElement("iframe");
      document.body.append(frame);
      const doc = frame.contentDocument!;
      doc.body.innerHTML = "<p>The harbour letters, read aloud to the sleeping house.</p>";
      view.dispatchEvent(new CustomEvent("load", { detail: { doc, index } }));
      doc.getSelection()!.selectAllChildren(doc.body);
      doc.dispatchEvent(new Event("pointerup"));
    };
    pick(0); // the cover
    expect((ui.setSelection ?? []).filter(Boolean)).toEqual([]);
    pick(1); // chapter one: offered, as the chapter it is in
    expect((ui.setSelection ?? []).filter(Boolean)).toMatchObject([{ anchor: { atom: 1 } }]);
  });
});

describe("a touch on the page, through the engine (a second line after touchCancel.test.ts and blankPage.test.ts)", () => {
  const touch = (type: string, remaining: number) => {
    const event = new Event(type);
    Object.defineProperty(event, "touches", { value: { length: remaining } });
    view.renderer.dispatchEvent(event);
  };
  /** A finger on the page and off it, the page following it `by` px, then foliate's snap with the
   * touch's velocity (`paginator.js` #onTouchEnd). */
  const tap = (by: number, velocity: number) => {
    touch("touchstart", 1);
    view.renderer.start += by;
    if (by) touch("touchmove", 1);
    touch("touchend", 0);
    view.renderer.snap(velocity);
  };

  test("a tap that did not move the page announces nothing, so nothing is reported again", async () => {
    await openEngine();
    relocate(2, { page: 2 });
    reported.length = 0;
    tap(0, 0);
    expect(view.snaps).toBe(0); // foliate's snap did not run: no animation, no announcement
    expect(reported).toEqual([]);
    expect(view.renderer.page).toBe(2);
  });

  test("a tap whose finger moved the page a little settles on that page, however fast, and is not reported again", async () => {
    await openEngine();
    relocate(2, { page: 2 });
    reported.length = 0;
    tap(4, 2); // 4 px in 2 ms: foliate's velocity would snap two pages on
    expect(view.renderer.page).toBe(2);
    expect(reported).toEqual([]); // the same page announced again, nothing else changed
  });

  test("a swipe still turns the page, and the page it lands on is reported", async () => {
    await openEngine();
    relocate(2, { page: 2 });
    reported.length = 0;
    tap(200, 0.5);
    expect(view.renderer.page).toBe(3);
    expect(reported).toEqual([{ cfi: cfiOf(2, 3), offset: expect.any(Number), completed: 1 }]);
  });
});
