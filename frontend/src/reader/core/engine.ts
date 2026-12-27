/** The reader engine: everything that touches the book's DOM and foliate's `<foliate-view>`
 * (reader-webview.md 4.2, 4.3), moved unchanged out of `ReaderPage.tsx` so it runs the same in the
 * web page and, later, in the mobile apps' WebView host page. It opens and lays out the book,
 * turns each relocation into the page's place and anchors (the decisions are `relocation.ts`'s),
 * guards links and contents jumps, applies highlights and preferences, searches the chapters
 * already read and marks the names Mothli knows. It reaches the screen only through `ReaderUi`
 * and keeps nothing on the device but through the store it is given.
 *
 * DOM: yes (ranges, documents, the custom element). Network: none; the session (`session.ts`)
 * owns every request. */
import type { GraphNode, HighlightMark, Manifest, ReadAnchor, ReaderMark } from "../../api";
import { chapterNumber } from "../chapterPlace";
import { jumpsAhead } from "../guard";
import type { Relocation } from "../host/protocol";
import { buildNameMatcher, markNames, nameAtPoint, rectInTopWindow, type NameIndex, type NameMatcher } from "../nameTaps";
import { buildSectionAtomMap, normalizeHref } from "../offset";
import type { PagesRead } from "../pagesRead";
import { atomAtRange, minutesToNextChapter, pageAnchor, type ReadFrontierReporter } from "../readFrontier";
import { HIGHLIGHT_COLORS } from "../readerMarks";
import {
  mapReaderToc,
  tocAtomForHref,
  type EpubTocItem,
  type ReaderSearchExcerpt,
  type ReaderSearchResult,
  type ReaderTocItem,
} from "../readerNavigation";
import { reportReaderPagePress } from "../readerPagePress";
import { applyReaderPreferences, bindReaderMotion, type ReaderPreferences } from "../readerPreferences";
import type { FoliateTTS } from "../tts";
import type { KeyValueStore, OpeningStage, PendingJump, PickedText, ReaderUi } from "./ports";
import { applyRelocation, type PageAnchors } from "./applyRelocation";
import { firstChapter, type ResumeTarget } from "./placing";
import { admitInto, pageReport, sharedPageAtom, type GuardState } from "./relocation";
import { watchSelection, type SelectionReading } from "./selectionWatch";
import { sectionIsRtl, touchGestures, type SnapRenderer } from "./touchCancel";

export type FoliateView = HTMLElement & {
  open: (book: unknown) => Promise<void>;
  goTo: (target: number | string) => Promise<void>;
  select: (target: string) => Promise<void>;
  getCFI: (index: number, range?: Range) => string;
  addAnnotation: (annotation: {
    value: string;
    color: string;
    note?: string;
  }) => Promise<unknown>;
  deleteAnnotation: (annotation: {
    value: string;
    color: string;
    note?: string;
  }) => Promise<unknown>;
  deselect: () => void;
  goToFraction: (f: number) => Promise<void>;
  init: (opts: { lastLocation?: string }) => Promise<void>;
  prev: () => Promise<void>;
  next: () => Promise<void>;
  initTTS: (
    granularity?: "word" | "sentence",
    highlight?: (range: Range) => void,
  ) => Promise<void>;
  tts: FoliateTTS | null;
  search: (options: {
    query: string;
    index?: number;
    draw?: () => SVGElement;
    resultsOnly?: boolean;
  }) => AsyncGenerator<
    | string
    | {
        cfi?: string;
        excerpt?: ReaderSearchExcerpt;
        tocHref?: string | null;
        progress?: number;
        subitems?: { cfi: string; excerpt: ReaderSearchExcerpt }[];
      }
  >;
  clearSearch: () => void;
  getTOCItemOf: (target: string) => Promise<EpubTocItem | undefined>;
  resolveNavigation: (target: string) => { index: number } | undefined;
  history: {
    back: () => void;
    forward: () => void;
    canGoBack: boolean;
    canGoForward: boolean;
    addEventListener: (name: "index-change", listener: () => void) => void;
    removeEventListener: (name: "index-change", listener: () => void) => void;
  };
  renderer: {
    pages?: number;
    page?: number;
    scrolled?: boolean;
    setStyles?: (styles: string) => void;
    scrollToAnchor?: (range: Range, smooth?: boolean) => void;
  } & HTMLElement;
  book: { sections: { id: string; createDocument(): Promise<Document> }[]; toc?: EpubTocItem[] | null };
};

/** The engine's share of the reading state, which the session owns (`session.ts`). */
export type EngineState = GuardState & {
  /** The chapter counter as the server last said it: how many pieces of the book are finished. */
  finished: number;
  /** The reading pass (`position_epoch`) the page's anchors belong to. */
  epoch: number;
  /** A reading-pass change is being decided: old relocations are frozen. */
  paused: boolean;
  /** The marks on the page (highlights are drawn from these). */
  marks: ReaderMark[];
  /** The book's spine mapped to manifest atoms, once per open. */
  sectionAtom: number[];
};

/** foliate's two modules the engine needs, loaded when a book opens. */
export type FoliateModules = [
  { makeBook: (file: Blob) => Promise<unknown> },
  { Overlayer: { highlight: unknown } },
];

/** One open attempt's book and view, released together (what `ReaderPage` called `releaseBook`). */
export class OpenedBook {
  view: FoliateView | null = null;
  book: { destroy?: () => void } | null = null;
  /** The book's spine section ids, and each one's manifest atom (-1: none). */
  sectionIds: string[] = [];
  sectionAtom: number[] = [];
  disposeHistory = () => {};
  disposeMotion = () => {};
  updateHistory = () => {};

  release(): void {
    this.disposeHistory();
    this.disposeMotion();
    // A partially initialized paginator has no current document yet. Its destroy method may
    // reject that state; removal and EPUB object-URL cleanup must still happen.
    try {
      (this.view as { close?: () => void } | null)?.close?.();
    } catch {
      /* teardown only */
    }
    this.view?.remove();
    this.view = null;
    this.book?.destroy?.();
    this.book = null;
  }
}

/** What one open's relocations report into (the session's per-open reporters and its place). */
export type PageReporting = {
  bookId: string;
  /** The manifest, with every atom's href a string. */
  manifest: Manifest;
  isDead(): boolean;
  pagesRead: PagesRead;
  readReporter: ReadFrontierReporter;
  /** The page anchors of the last admitted relocation (the session's `AnchorSource`). */
  setAnchors(anchors: ((edge: "start" | "end") => ReadAnchor | null) | null): void;
  /** A position to report (dropped while a reading-pass change is decided). */
  report(cfi: string, offset: number, completedChapter: number, geometry?: Relocation["geometry"]): void;
  /** Who is signed in on this device. */
  owner(): string;
  /** Whether the page on screen is a blank page while a section loads (the barrier waits). */
  setBlank?(blank: boolean): void;
};

/** What one open's relocations go to on a page whose session is elsewhere (the mobile host page,
 * `host/page.ts`): each one as plain data, with the anchors to answer `anchors` from. */
export type PageSink = {
  /** The manifest, with every atom's href a string. */
  manifest: Manifest;
  isDead(): boolean;
  relocate(relocation: Relocation, anchors: PageAnchors | null): void;
};

/** A section's selection. Through the prototype: in a text/html section an element named
 * `getSelection` shadows the document's own method (review N2). */
export function selectionOf(doc: Document): Selection | null {
  return Document.prototype.getSelection.call(doc);
}

/** The page the paginator shows and its page count, when they are known: whole numbers. foliate
 * computes them from its size (`page` = floor(middle / size), `pages` = round(viewSize / size),
 * paginator.js:810-815); before it has one (just after the page reloads, or laid out at zero size)
 * they are NaN or Infinity, which pass `typeof`, become `null` in JSON and fail the protocol's
 * schema (reader-view device re-run, Android, after a page kill). Not known, then: no geometry, not
 * a blank page, and the offset of the page's chapter start (what NaN gave `pageReport` before). */
export function shownGeometry(renderer: { page?: number; pages?: number }): { page: number; pages: number } | null {
  const { page, pages } = renderer;
  return Number.isSafeInteger(page) && Number.isSafeInteger(pages) && page! >= 0 && pages! >= 1
    ? { page: page!, pages: pages! } : null;
}

/** Whether the paginator is showing one of a section's two blank padding pages (paginated layout
 * only; a scrolled layout has none; not when the geometry is not known). */
export function isBlankPage(renderer: { page?: number; pages?: number; scrolled?: boolean }): boolean {
  const shown = shownGeometry(renderer);
  if (renderer.scrolled || !shown || shown.pages < 3) return false;
  return shown.page <= 0 || shown.page >= shown.pages - 1;
}

/** The contents entry that opens exactly the piece at ``atom`` (0-based), if there is one. */
export function findTocHref(items: ReaderTocItem[], atom: number): string | null {
  for (const item of items) {
    if (item.atom === atom && item.href) return item.href;
    const child = findTocHref(item.children, atom);
    if (child) return child;
  }
  return null;
}

export class ReaderEngine {
  /** The view once a book is open and placed (null while opening, after closing, or never). */
  view: FoliateView | null = null;
  /** foliate's exact current viewport anchor, for read aloud. */
  visibleRange: Range | null = null;
  // Tap a name in the text: the cast known up to the reader's frontier, and where it appears on
  // each loaded page. Kept outside the EPUB DOM so positions and highlights are untouched.
  private cast: GraphNode[] = [];
  private nameMatcher: NameMatcher = buildNameMatcher([]);
  private readonly nameDocs = new Map<Document, NameIndex>();
  private searchGeneration = 0;

  constructor(
    private readonly state: EngineState,
    private readonly ui: ReaderUi,
    private readonly store: KeyValueStore,
    /** The element the book is laid out in. */
    private readonly host: () => HTMLElement | null,
  ) {}

  /** A new open attempt's book and view, empty until `open`. */
  begin(): OpenedBook {
    return new OpenedBook();
  }

  /** foliate's view and overlayer modules, loaded with the book. */
  loadFoliate(): Promise<FoliateModules> {
    return Promise.all([
      import("../../vendor/foliate-js/view.js"),
      import("../../vendor/foliate-js/overlayer.js"),
    ]) as unknown as Promise<FoliateModules>;
  }

  /** Unpack the book, lay out a view for it with every listener, open it, draw the highlights and
   * apply the preferences. False when the open was given up on the way (`reporting.isDead()`). */
  async open(
    opened: OpenedBook,
    file: Blob,
    [{ makeBook }, { Overlayer }]: FoliateModules,
    reporting: PageReporting | PageSink,
    preferences: ReaderPreferences,
    onStage: (stage: OpeningStage) => void,
  ): Promise<boolean> {
    const { ui, state } = this;
    const m = reporting.manifest;
    const dead = () => reporting.isDead();
    const book = await makeBook(file);
    opened.book = book as { destroy?: () => void };
    if (dead()) return false;
    const view = document.createElement("foliate-view") as FoliateView;
    opened.view = view;
    this.host()?.replaceChildren(view);

    // one spine-wide mapping — per-relocate href guessing is how front matter could
    // suffix-steal a late atom (see offset.ts)
    const openedBook = book as {
      sections: { id: string }[];
      toc?: EpubTocItem[] | null;
    };
    const bookSections = openedBook.sections;
    const sectionAtom = buildSectionAtomMap(
      m.atoms,
      bookSections.map((s) => s.id),
    );
    state.sectionAtom = sectionAtom;
    opened.sectionIds = bookSections.map((s) => s.id);
    opened.sectionAtom = sectionAtom;
    ui.setToc(
      mapReaderToc(
        openedBook.toc ?? [],
        bookSections.map((s) => s.id),
        sectionAtom,
        m.atoms,
      ),
    );
    const sectionIndexOf = (href: string) => {
      const clean = normalizeHref(href);
      return bookSections.findIndex((s) => normalizeHref(s.id) === clean);
    };
    const annotationFor = (mark: HighlightMark) => ({
      value: mark.anchor.cfi,
      color: HIGHLIGHT_COLORS[mark.color],
    });

    view.addEventListener("draw-annotation", (event) => {
      const detail = (
        event as CustomEvent<{
          draw: (renderer: unknown, options: { color: string }) => void;
          annotation: { color: string };
        }>
      ).detail;
      detail.draw(Overlayer.highlight, { color: detail.annotation.color });
    });
    view.addEventListener("create-overlay", () => {
      for (const mark of state.marks) {
        if (mark.kind === "highlight")
          void view.addAnnotation(annotationFor(mark));
      }
    });
    // A swipe the system takes over snaps back to its page (touchCancel.ts): on every section and,
    // once the book is open, on the paginator itself.
    let shownDoc: Document | null = null;
    // Where front matter shares the first chapter's file, that chapter starts a page of its own.
    const [firstFile, firstId] = (m.atoms[firstChapter(m.atoms)]?.href ?? "").split("#");
    const firstHeading = (doc: Document | null | undefined, index: number) =>
      firstId && normalizeHref(bookSections[index]?.id ?? "") === normalizeHref(firstFile)
        ? doc?.getElementById(firstId) ?? null : null;
    const gestures = touchGestures(() => view.renderer as unknown as SnapRenderer, () => sectionIsRtl(shownDoc));
    const watchTouches = gestures.watch;
    view.addEventListener("load", (event) => {
      const { doc, index } = (
        event as CustomEvent<{ doc: Document; index: number }>
      ).detail;
      shownDoc = doc;
      firstHeading(doc, index)?.style.setProperty("break-before", "column");
      watchTouches(doc);
      doc.addEventListener("pointerdown", () => {
        if (!dead()) reportReaderPagePress(view);
      }, true);
      // Reported when a mouse selection ends (pointerup, Shift keyup) and when any selection,
      // a touch one too, settles (selectionWatch.ts).
      const readSelection = (): SelectionReading<PickedText> => {
        const selected = selectionOf(doc);
        if (!selected || selected.rangeCount !== 1 || selected.isCollapsed) return null;
        const atom = sectionAtom[index] ?? -1;
        if (atom < 0) return undefined;
        const text = selected
          .toString()
          .replace(/\s+/g, " ")
          .trim()
          .slice(0, 2000);
        if (!text) return undefined;
        const cfi = view.getCFI(index, selected.getRangeAt(0).cloneRange());
        return {
          key: `${cfi}\u0000${text}`,
          value: {
            anchor: {
              cfi,
              atom: atom + 1,
              quote: { exact: text, prefix: "", suffix: "" },
            },
            text,
          },
        };
      };
      watchSelection(doc, readSelection, (selection) => ui.setSelection(selection), { isDead: dead });
      doc.addEventListener("keydown", (event) => {
        if (dead()) return;
        if (event.key === "Escape") reportReaderPagePress(view);
        ui.pageKey(event);
      });
      for (const known of [...this.nameDocs.keys()])
        if (!known.defaultView) this.nameDocs.delete(known);
      this.nameDocs.set(doc, markNames(doc, this.nameMatcher));
      doc.addEventListener("click", (event) => {
        if (dead()) return;
        const selected = selectionOf(doc);
        if (selected && !selected.isCollapsed) return;
        const names = this.nameDocs.get(doc);
        if (!names) return;
        const hit = nameAtPoint(doc, names, event.clientX, event.clientY);
        const person = hit && this.cast.find((item) => item.entity_id === hit.entityId);
        if (!hit || !person) return;
        event.preventDefault();
        const atom = atomAtRange(m.atoms, bookSections[index]?.id ?? "", hit.range, "start") ?? sectionAtom[index];
        const before = atom == null || atom < 0 ? null
          : pageAnchor(hit.range, atom, view.getCFI(index, hit.range), state.epoch);
        ui.setSelection(null);
        ui.setNameCard({ person, before, anchor: rectInTopWindow(hit.range), calledAs: hit.range.toString().replace(/\s+/g, " ").trim() });
      });
    });

    // A relocation becomes plain data here, on the page (the DOM ranges, the guard), and its effects
    // run on the host side (`applyRelocation.ts`): in this same turn on the web, from the page's
    // `relocate` events on mobile (reader-webview.md 3.3, 3.6).
    const displayed = { cfi: null as string | null };
    const deliver = "relocate" in reporting
      ? (relocation: Relocation, anchors: PageAnchors | null) => reporting.relocate(relocation, anchors)
      : (relocation: Relocation, anchors: PageAnchors | null) => applyRelocation(relocation, anchors, {
          reporting, ui, store: this.store, paused: () => state.paused, epoch: () => state.epoch, displayed,
        });
    view.addEventListener("relocate", (e) => {
      if (dead()) return;
      const d = (e as CustomEvent).detail as {
        cfi?: string;
        range?: Range;
        section?: { current: number };
        time?: { section?: number };
      };
      const idx = d.section?.current;
      const shown = shownGeometry(view.renderer);
      const relocation: Relocation = {
        cfi: d.cfi ?? null,
        section: idx ?? null,
        geometry: idx != null && shown ? { section: idx, ...shown } : null,
        blank: false,
        admitted: null,
      };
      if (d.cfi == null || idx == null) return deliver(relocation, null);
      // foliate lays a section out with a blank page at each end (text pages are 1..pages-2:
      // paginator.js #afterScroll, fraction (page-1)/(pages-2)). It scrolls onto one only on the
      // way to the next or previous section, and shows it while that section loads (#turnPage,
      // snap); anchors and placing land on text pages. Its range clamps to the section's first
      // text, so it would otherwise report the chapter's start as the reader's place. Not a place.
      if (isBlankPage(view.renderer)) {
        relocation.blank = true;
        return deliver(relocation, null);
      }
      let atom = d.range ? atomAtRange(m.atoms, bookSections[idx]?.id ?? "", d.range, "start")
        ?? sectionAtom[idx] ?? -1 : sectionAtom[idx] ?? -1;
      // A two-page spread can hold the end of the front matter on its left and the first chapter's
      // opening on its right: it counts from the chapter's heading.
      const heading = atom < 0 && d.range ? firstHeading(d.range.startContainer.ownerDocument, idx) : null;
      if (heading && d.range?.comparePoint(heading, 0) === 0) {
        d.range = d.range.cloneRange();
        d.range.setStart(heading, 0);
        d.cfi = relocation.cfi = view.getCFI(idx, d.range);
        atom = atomAtRange(m.atoms, bookSections[idx]?.id ?? "", d.range, "start") ?? -1;
      }
      const range = d.range;
      atom = sharedPageAtom(atom, state.finished,
        range ? () => atomAtRange(m.atoms, bookSections[idx]?.id ?? "", range, "end") : null);
      // Front/back matter, in a file of its own or ahead of chapter one in that chapter's file:
      // report nothing, never guess. It is not a place in the book, so the reader's place,
      // the page the book reopens on and "where you stopped" stay with the last chapter page.
      if (atom < 0) return deliver(relocation, null);
      this.visibleRange = d.range?.cloneRange() ?? null;
      // a far landing without explicit confirmation never reports
      if (!admitInto(atom, state)) return deliver(relocation, null);
      let anchors: PageAnchors | null = null;
      let page: NonNullable<Relocation["admitted"]>["page"] = null;
      if (d.range) {
        const readRange = d.range.cloneRange();
        const cfi = d.cfi;
        anchors = (edge: "start" | "end") => {
          if (state.paused || dead()) return null;
          const exactAtom = atomAtRange(m.atoms, bookSections[idx]?.id ?? "", readRange, edge);
          // A page of a piece in no chapter (a cover, Project Gutenberg's own page) reports
          // nothing, like a page ahead of chapter one in that chapter's file (6ab).
          return exactAtom === null || exactAtom < 0 || chapterNumber(m.atoms, exactAtom) === null ? null
            : pageAnchor(readRange, exactAtom, cfi, state.epoch, edge);
        };
        page = {
          start: anchors("start"),
          end: anchors("end"),
          words: readRange.toString().split(/\s+/u).filter(Boolean).length,
        };
      }
      const { finalOffset, offset } = pageReport(m.atoms, m.mode, atom, shown?.page ?? 1, shown?.pages ?? 1);
      relocation.admitted = {
        atom,
        currentAnchor: { cfi: d.cfi, atom: atom + 1 },
        report: offset != null ? { cfi: d.cfi, offset, completedChapter: atom } : null,
        finishCandidate: finalOffset !== null ? { cfi: d.cfi, offset: finalOffset } : null,
        page,
        minutesLeft: (d.range && minutesToNextChapter(m.atoms, atom, d.range))
          ?? (typeof d.time?.section === "number" ? d.time.section : null),
        lastPassageText: d.range ? d.range.toString() : null,
      };
      deliver(relocation, anchors);
    });

    // in-book links (the front-matter ToC links EVERY chapter): a leap past the next chapter
    // must be a deliberate act, because the bookmark it would set cannot be lowered again
    view.addEventListener("link", (e) => {
      const le = e as CustomEvent<{ href: string }>;
      const exact = m.atoms.findIndex((candidate) => candidate.href === le.detail.href);
      const target = exact >= 0 ? exact : sectionAtom[sectionIndexOf(le.detail.href)] ?? -1;
      if (jumpsAhead(target, state.lastAtom, state.maxAtom)) {
        e.preventDefault();
        ui.setPendingJump({ href: le.detail.href, chapter: target + 1 });
      }
    });

    onStage("opening");
    await view.open(book);
    if (dead()) return false;
    opened.disposeMotion = bindReaderMotion(view.renderer);
    watchTouches(view.renderer);
    gestures.guard(); // a tap does not snap, nor any touch while a turn is under way (touchCancel.ts)
    onStage("marks");
    for (const mark of state.marks) {
      if (mark.kind === "highlight")
        await view.addAnnotation(annotationFor(mark));
      if (dead()) return false;
    }
    const updateHistory = () =>
      ui.setHistoryState({
        back: view.history.canGoBack,
        forward: view.history.canGoForward,
      });
    view.history.addEventListener("index-change", updateHistory);
    opened.disposeHistory = () =>
      view.history.removeEventListener("index-change", updateHistory);
    opened.updateHistory = updateHistory;
    // Set both iframe typography and paginator geometry before the first section is initialized,
    // so remote preferences never cause a visible post-render reflow on resume.
    applyReaderPreferences(view.renderer, preferences);
    view.renderer.setAttribute("max-column-count", "2"); // a two-page spread whenever there is room
    // The engine drops to one page whenever the book area is taller than wide, even on a big
    // window. Spread by width instead: two pages once there is room for two readable columns.
    const syncSpread = () => {
      const width = this.host()?.clientWidth ?? 0;
      view.renderer.setAttribute("max-column-count-portrait", width >= 900 ? "2" : "1");
    };
    syncSpread();
    const spreadObserver = typeof ResizeObserver === "function" ? new ResizeObserver(syncSpread) : null;
    const holder = this.host();
    if (holder) spreadObserver?.observe(holder);
    const disposeReaderMotion = opened.disposeMotion;
    opened.disposeMotion = () => {
      disposeReaderMotion();
      spreadObserver?.disconnect();
    };
    return true;
  }

  /** Show the page the book opens on (`placing.ts`). */
  async place(opened: OpenedBook, target: ResumeTarget): Promise<void> {
    const view = opened.view!;
    if ("exact" in target) await view.init({ lastLocation: target.exact });
    else await view.goTo(target.goTo);
  }

  /** The book is open and placed: navigation and the reader's tools may drive it now. */
  ready(opened: OpenedBook): void {
    this.view = opened.view;
  }

  /** Closing one open: release it unless it is still initializing (its own `finally` releases it
   * then), and never let the keyboard or page controls drive a dead book's view. */
  close(opened: OpenedBook, initializing: boolean): void {
    const closingView = opened.view;
    if (!initializing) opened.release();
    if (this.view === closingView) {
      this.view = null; // the keyboard/page-nav handlers must never drive a dead book's view
      this.visibleRange = null;
    }
  }

  next() {
    return this.view?.next();
  }
  prev() {
    return this.view?.prev();
  }
  goTo(target: number | string) {
    return this.view?.goTo(target);
  }
  select(target: string) {
    return this.view?.select(target);
  }
  /** Start over: the session has already reset the shared state; show the book's first page. */
  resetPass(_epoch: number) {
    return this.view?.goTo(0);
  }
  deselect() {
    this.view?.deselect();
  }
  addHighlight(mark: HighlightMark) {
    return this.view?.addAnnotation({
      value: mark.anchor.cfi,
      color: HIGHLIGHT_COLORS[mark.color],
    });
  }
  deleteHighlight(mark: HighlightMark) {
    return this.view?.deleteAnnotation({
      value: mark.anchor.cfi,
      color: HIGHLIGHT_COLORS[mark.color],
    });
  }

  /** New type or layout on the open page. */
  applyPreferences(preferences: ReaderPreferences): void {
    if (this.view)
    {
      applyReaderPreferences(this.view.renderer, preferences);
      this.view.renderer.setAttribute("max-column-count", "2"); // a two-page spread whenever there is room
    }
  }

  /** A contents entry: followed, or held for the reader's word when it leaps past the next chapter. */
  navigateToToc(item: ReaderTocItem): void {
    if (!item.href || !this.view) return;
    const target = item.atom ?? -1;
    if (jumpsAhead(target, this.state.lastAtom, this.state.maxAtom)) {
      this.ui.setPendingJump({ href: item.href, chapter: target + 1 });
      return;
    }
    void this.view.goTo(item.href);
  }

  /** The reader confirmed a held jump. */
  async followJump(pendingJump: PendingJump | null): Promise<void> {
    if (!pendingJump || !this.view) return;
    this.state.allowJump = true;
    const { href } = pendingJump;
    this.ui.setPendingJump(null);
    try {
      await this.view.goTo(href);
    } finally {
      // the landing relocate is dispatched inside the goTo promise chain; anything still unspent
      // here is a leak (a failed goTo must not leave a token for an unrelated far drift)
      this.state.allowJump = false;
    }
  }

  /** Open the chapter the reader said they are at (the first-open question). */
  async goToChapter(index: number, toc: ReaderTocItem[]): Promise<void> {
    const view = this.view;
    const tocHref = findTocHref(toc, index);
    const section = this.state.sectionAtom.indexOf(index);
    const target = tocHref ?? (section >= 0 ? section : null);
    if (view && target != null) {
      this.state.allowJump = true;
      try {
        await view.goTo(target);
      } catch {
        /* The chapters are counted; the reader can open the chapter from the contents. */
      } finally {
        this.state.allowJump = false;
      }
    }
  }

  /** Search the chapters already finished (`completed` of them); results past them are dropped,
   * and a superseded search returns nothing. ADR 0033. */
  async search(
    query: string,
    completed: number,
    toc: ReaderTocItem[],
    mode: string | undefined,
  ): Promise<ReaderSearchResult[]> {
    const view = this.view;
    if (!view) return [];
    const generation = ++this.searchGeneration;
    const epoch = this.state.epoch;
    const current = () =>
      generation === this.searchGeneration &&
      this.view === view &&
      this.state.epoch === epoch;
    const results: ReaderSearchResult[] = [];
    const seen = new Set<string>();
    const include = async (candidate: {
      cfi: string;
      excerpt: ReaderSearchExcerpt;
      tocHref?: string | null;
    }) => {
      // A null href means the section search already tried to place this match.
      // Only legacy/grouped results need to resolve the CFI against a new document.
      const href = candidate.tocHref === undefined
        ? (await view.getTOCItemOf(candidate.cfi))?.href
        : candidate.tocHref;
      if (!current()) return;
      const section = view.resolveNavigation(candidate.cfi)?.index ?? -1;
      const tocAtom = tocAtomForHref(toc, href);
      const atom =
        tocAtom ??
        (mode === "anchor-driven"
          ? -1
          : (this.state.sectionAtom[section] ?? -1));
      if (
        atom >= 0 &&
        atom < completed &&
        results.length < 100 &&
        !seen.has(candidate.cfi)
      ) {
        seen.add(candidate.cfi);
        results.push({ cfi: candidate.cfi, excerpt: candidate.excerpt, atom });
      }
    };
    try {
      // Do not download, parse, and scan the unread spine just to discard its results. Shared-file
      // (anchor-driven) chapters still use the per-result frontier check below.
      for (let index = 0; index < this.state.sectionAtom.length; index += 1) {
        const atom = this.state.sectionAtom[index];
        if (atom < 0 || atom >= completed) continue;
        if (!current() || results.length >= 100) break;
        for await (const result of view.search({
          query,
          index,
          // The results list owns highlighting. Suppress raw engine annotations, including matches
          // in an unread fragment of an otherwise eligible shared-file chapter.
          resultsOnly: true,
          // Older engines ignore resultsOnly. Keep their overlay empty too.
          draw: () =>
            document.createElementNS("http://www.w3.org/2000/svg", "g"),
        })) {
          if (!current()) break;
          if (typeof result === "string") continue;
          if (result.cfi && result.excerpt)
            await include({ cfi: result.cfi, excerpt: result.excerpt, tocHref: result.tocHref });
          for (const candidate of result.subitems ?? [])
            await include(candidate);
          if (results.length >= 100) break;
        }
      }
    } finally {
      // A superseded search must not clear the current request's engine bookkeeping.
      if (generation === this.searchGeneration) view.clearSearch();
    }
    return current() ? results : [];
  }

  /** The cast Mothli may name, and whether names are tappable: re-marked on every loaded page. */
  setNames(cast: GraphNode[], on: boolean): void {
    this.cast = cast;
    this.nameMatcher = buildNameMatcher(on ? cast : []);
    for (const doc of [...this.nameDocs.keys()]) {
      if (!doc.defaultView) this.nameDocs.delete(doc);
      else this.nameDocs.set(doc, markNames(doc, this.nameMatcher));
    }
  }
}
