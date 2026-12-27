/** The reading session: the reader's place and what Mothli may know of it (reader-webview.md 3.5,
 * 3.6, 4.3). It opens a book (the data, then the engine), owns the reading state the server's
 * answers move (reading pass, version, the jump guard's memory, the chapter counter), builds the
 * four reporters (position, read frontier, pages read, preferences) with their delivery rules, and
 * runs the pre-question barrier, Start over, Finish book, the read-map changes and the marks.
 *
 * Moved unchanged out of `ReaderPage.tsx`: the order of every request, storage write and screen
 * change is the web's, held to it by `ReaderPage.golden.test.tsx`. No DOM, no React: the network,
 * storage, timers, the page's lifecycle and the screen are reached through `ports.ts`, and the book
 * page through the engine (`engine.ts`). */
import type {
  HighlightMark,
  Position,
  PutPosition,
  ReadAnchor,
  ReaderMark,
  ReaderMarkAnchor,
  ReadFrontier,
  ReadOffer,
} from "../../api";
import { forgetLastPassage } from "../lastPassage";
import { PagesRead, sameLayoutPage, type PageAt } from "../pagesRead";
export { sameLayoutPage, type PageAt } from "../pagesRead";
import { nextPositionClientSequence, positionClientId } from "../positionClient";
import { ReadFrontierReporter } from "../readFrontier";
import {
  localAnnotation,
  localBookmark,
  localHighlight,
  readLocalReaderMarks,
  visibleReaderMarks,
  writeLocalReaderMarks,
} from "../readerMarks";
import {
  cacheReaderPreferences,
  normalizeReaderPreferences,
  ReaderPreferenceSaver,
  type ReaderPreferences,
  withAppTheme,
} from "../readerPreferenceState";
import { PositionReporter, type PendingPosition } from "../reporter";
import type { EngineState } from "./engine";
import type { ReaderPagePort } from "./pagePort";
import { firstChapter, resumeTarget } from "./placing";
import type {
  AnchorSource,
  BookDownload,
  FinishCandidate,
  IsApiFailure,
  KeyValueStore,
  OpeningStage,
  PickedText,
  PositionOutbox,
  ReaderApi,
  ReaderLifecycle,
  ReaderUi,
  Timers,
} from "./ports";

/** How long a book may take to open before the reader hears it is stuck. */
export const OPENING_PATIENCE_MS = 20_000;
/** How long the barrier before a question waits for the page to replace the blank page foliate shows
 * while a section loads (`engine.ts` `isBlankPage`): past it, no question is sent. W0 measured
 * section loads of 1.6-2.9 s on an Android emulator. */
export const BLANK_PAGE_PATIENCE_MS = 10_000;

/** Everything the session reaches outside itself. */
export type SessionPorts = {
  api: ReaderApi;
  isApiFailure: IsApiFailure;
  store: KeyValueStore;
  outbox: PositionOutbox;
  lifecycle: ReaderLifecycle;
  timers: Timers;
  download: BookDownload;
  ui: ReaderUi;
};

/** The reading state: what `ReaderPage` kept in refs, in one place. */
export type ReadingState = EngineState & {
  /** The optimistic clock returned by the hosted merge protocol. */
  version: number;
  /** The bookmark the current manifest labels were clamped at. */
  manifestBookmark: number;
  /** Present (including null) on servers that can verify a return at the page anchor. */
  openingGap?: number | null;
  /** The chapter counter as far as the reader's own word moved it ("I've read up to here", the
   * first-open question, the contents list). Chapters counted that way are not celebrated.
   * Infinity while such a word is on its way, so a page report that lands first is quiet too. */
  toldThrough: number;
  /** The bookmark the screen last saw (for the notes after a chapter). */
  lastSeenBookmark: number | null;
  /** Marks come from the server (hosted, and local servers with the marks route). */
  hostedMarks: boolean;
  /** Local mode's marks, all of them, kept on the device. */
  localMarks: ReaderMark[];
  preferences: ReaderPreferences;
  /** A retry after a stall while finding the saved page opens at the start of that chapter. */
  fromChapterStart: boolean;
};

type Delivered = "saved" | "kept" | "conflict" | "queued" | undefined;

const normalizePosition = (saved: Position | PutPosition): PutPosition => ({
  ...saved,
  bookmark: saved.bookmark,
  current_chapter:
    "current_chapter" in saved ? saved.current_chapter : saved.bookmark + 1,
  chapter_progress:
    "chapter_progress" in saved ? saved.chapter_progress : 0,
  position_epoch: saved.position_epoch,
});

export class ReaderSession {
  readonly state: ReadingState;
  /** Where an open that has not finished is. */
  stage: OpeningStage = "fetching";
  reporter: PositionReporter | null = null;
  readReporter: ReadFrontierReporter | null = null;
  /** Which pages Mothli may count as read. */
  pagesRead: PagesRead | null = null;
  preferenceSaver: ReaderPreferenceSaver | null = null;
  /** The page anchors of the last admitted relocation. */
  anchors: AnchorSource | null = null;
  /** The book page: the engine in this page (the web), or the mobile page across the bridge. */
  engine!: ReaderPagePort;
  /** Whether a book is open (between `open` and the function it returns). */
  private opened = false;
  // A slower chapter refresh cannot restore pages revoked by a newer edit or reset.
  private mapVersion = 0;
  private pendingEdits = 0;
  // A temporary network failure is not evidence that this server uses legacy bookmarks.
  private legacySearch = false;
  get searchMapKnown(): boolean {
    return this.state.mapped || this.legacySearch;
  }
  /** The page on screen is foliate's blank page while a section loads (not a place). */
  private blank = false;
  private placedWaiters: (() => void)[] = [];

  /** A session reads one book: `bookId` is fixed for its life, and every call is about that book.
   * The next book gets a new session (README.md, "Lifecycle"): the reading state here (pass,
   * version, the jump guard, the chapter counter) must never carry over to another book's
   * permanent bookmark (pass-2 F4, review S4). */
  constructor(readonly ports: SessionPorts, readonly bookId: string, preferences: ReaderPreferences) {
    if (!bookId) throw new Error("A reader session needs the id of the book it reads.");
    this.state = {
      epoch: 0, version: 0, paused: false,
      lastAtom: 0, maxAtom: 0, allowJump: false, mapped: false,
      finished: 0, manifestBookmark: 0, toldThrough: -1, lastSeenBookmark: null,
      hostedMarks: true, localMarks: [], marks: [], sectionAtom: [],
      preferences, fromChapterStart: false,
    };
  }

  /** Open a book: returns what closes it again (the web: the opening effect and its cleanup). */
  open(hosted: boolean): () => void {
    // One open at a time: the web closes before it opens again (a retry, a 409 from another pass).
    if (this.opened) throw new Error(`The reader session for ${this.bookId} is already open; close it first.`);
    this.opened = true;
    this.blank = false;
    const { api, isApiFailure, store, outbox, lifecycle, timers, download: downloadBook, ui } = this.ports;
    const { state, engine, bookId } = this;
    let dead = false;
    // Set when the server says this open's view belongs to an earlier reading pass (`retire`).
    let retired = false;
    const owner = outbox.owner();
    ui.setReaderReady(false);
    ui.setFinishCandidate(null);
    ui.setFatal(null);
    ui.setStuck(null);
    this.stage = "fetching";
    let openingError: string | null = null;
    const stopNoting = lifecycle.onUncaughtError((reason) => {
      openingError = String(reason instanceof Error ? reason.message : reason ?? "").slice(0, 160) || null;
    });
    const stopWatching = () => {
      timers.clearTimeout(openingWatch);
      stopNoting();
    };
    const openingWatch = timers.setTimeout(() => {
      if (!dead) ui.setStuck({ stage: this.stage, error: openingError });
    }, OPENING_PATIENCE_MS);
    ui.setReadFrontier(null);
    this.anchors = null;
    let pageContextDisabled = false;
    const publishFrontier = (point: ReadFrontier | null) => {
      if (dead || !point || point.position_epoch !== state.epoch) return;
      ui.setReadFrontier((previous) => !previous || previous.position_epoch !== point.position_epoch
        || point.atom > previous.atom || (point.atom === previous.atom && point.offset >= previous.offset)
        ? point : previous);
    };
    const readReporter = new ReadFrontierReporter(async (anchor) => {
      if (dead || retired || pageContextDisabled || anchor.position_epoch !== state.epoch) return null;
      try {
        // The exact source endpoint deliberately rejects an anchor whose chapter has
        // not been admitted by /position yet. Its debounce is shorter than position's.
        await this.reporter?.flushAndWait();
        if (dead || retired || anchor.position_epoch !== state.epoch) return null;
        const point = await api.readFrontier(bookId, anchor);
        publishFrontier(point);
        return point;
      } catch (error) {
        if (isApiFailure(error) && error.status === 404) { pageContextDisabled = true; return null; }
        throw error;
      }
    });
    this.readReporter = readReporter;
    let mapOff = false;
    const pagesRead = new PagesRead(async (start, end, skimmed) => {
      // A page stayed on long enough to read is a reading day. Opening a book, turning pages
      // quickly, or saying chapters were read elsewhere is not.
      if (!dead && !skimmed) ui.readingDay();
      if (dead || retired || mapOff || !api.readPage || start.position_epoch !== state.epoch) return;
      try {
        const point = await api.readPage(bookId, start, end, skimmed);
        // The page now counts as read: its chapter is at least part read. The full map is asked
        // for only when the reader changes what is read by hand; this keeps a reply kept from
        // this page in the Notebook (and the contents list) without asking again per page.
        if (!dead && !skimmed && point && start.position_epoch === state.epoch) {
          ui.setReadShare((shares) => {
            const touched = [start.atom - 1, end.atom - 1].filter((index) => index in shares && !(shares[index] > 0));
            return touched.length ? { ...shares, ...Object.fromEntries(touched.map((index) => [index, 0.0001])) } : shares;
          });
        }
        // Settled on a page with chapters gone past before it: ask once whether they were read.
        const skipped = point?.skipped;
        if (!dead && skipped) {
          let declined: number[] = [];
          try {
            declined = JSON.parse(store.getItem(`rc:skipped-declined:${bookId}`) ?? "[]");
          } catch {
            /* no storage: ask */
          }
          const open = skipped.atoms.filter((atom) => !declined.includes(atom));
          if (open.length === skipped.atoms.length) {
            ui.setReadOffer((current) => current ?? {
              kind: "skipped", sources: [], finished_on: null, chapter: null,
              atoms: skipped.atoms, chapters: skipped.chapters, skimmed: skipped.skimmed });
          }
        }
      } catch (error) {
        if (isApiFailure(error) && error.status === 404) mapOff = true;
        else throw error;
      }
    });
    this.pagesRead = pagesRead;
    ui.setMapped(false);
    state.mapped = false;
    ui.setReadOffer(null);
    ui.setAskStart(false);
    // Known before the book opens: with the map, landing where the reader left off is not a leap.
    this.legacySearch = !api.readMap;
    const openingMap = ++this.mapVersion;
    const mapProbe = api.readMap?.(bookId)?.then(async (map) => {
      if (dead || openingMap !== this.mapVersion) return;
      state.mapped = true;
      ui.setMapped(true);
      ui.setReadShare(Object.fromEntries(map.chapters.map((chapter) => [chapter.atom - 1, chapter.read])));
      let declined = false;
      let asked = false;
      try {
        declined = store.getItem(`rc:read-offer-declined:${bookId}`) === "yes";
        asked = store.getItem(startingPlaceKey(bookId)) === "yes";
      } catch { /* no storage */ }
      let offer: ReadOffer | null = null;
      // The hosted server keeps no reading history from other apps and has no route for the
      // offer: nothing is asked, so no 404 on every book opened (L7 of the plan walk).
      if (!declined && !hosted && api.readOffer) {
        try {
          offer = (await api.readOffer(bookId)).offer;
        } catch {
          /* No reading history here. */
        }
      }
      if (dead) return;
      if (offer) ui.setReadOffer(offer);
      // Nothing read here yet and never asked: has the reader started this book elsewhere? Once
      // anything is read the map says so, on every device, and the question is not asked.
      else if (!asked && map.chapters.every((chapter) => !(chapter.read > 0))) ui.setAskStart(true);
    }).catch(error => {
      if (!dead && openingMap === this.mapVersion && isApiFailure(error) && error.status === 404)
        this.legacySearch = true;
    });
    const download = new AbortController();
    const opened = engine.begin();
    let initializing = true;
    const clientId = positionClientId(store);
    const preferenceSaver = new ReaderPreferenceSaver(
      async (pending) => {
        try {
          const { preference_version: _version, ...body } = pending;
          const saved = normalizeReaderPreferences(
            await api.putReaderPreferences(bookId, body),
          );
          if (!dead) {
            state.preferences = saved;
            ui.setPreferences(saved);
            cacheReaderPreferences(bookId, saved, store);
          }
        } catch (error) {
          // Local mode predates the hosted preference route; its constrained cache remains durable.
          if (isApiFailure(error) && error.status === 404) return;
          throw error;
        }
      },
      350,
      (status) => {
        if (!dead) ui.setPreferenceStatus(status);
      },
    );
    this.preferenceSaver = preferenceSaver;
    // A stale renderer belongs to the old pass (ADR 0031: a reset invalidates every delayed write
    // from the prior pass). Once the server says the pass changed under this open, nothing of its
    // view is reported, anchored, counted as read or kept for later, whatever the view does before
    // the reopen tears it down: its relocations are dropped (`isDead`, by the web's engine and the
    // mobile page alike), its reporters stop, and only then does the session take the new pass.
    const retire = () => {
      retired = true;
      reporter.cancel();
      if (this.reporter === reporter) this.reporter = null;
      readReporter.dispose();
      if (this.readReporter === readReporter) this.readReporter = null;
      if (this.pagesRead === pagesRead) this.pagesRead = null;
      this.anchors = null;
      // Reopen from canonical position before permitting a new epoch, rather than relabeling its
      // queued old-page reports.
      ui.reopen();
    };
    const putReport = async (
      cfi: string, offset: number, completedChapter: number, requestEpoch: number, again = true,
    ): Promise<Delivered> => {
        if (retired || outbox.owner() !== owner || requestEpoch !== state.epoch)
          return "conflict";
        const baseVersion = state.version;
        try {
          const p = await api.putPosition(
            bookId,
            cfi,
            offset,
            completedChapter,
            requestEpoch,
            baseVersion,
            clientId,
            nextPositionClientSequence(store),
          );
          if (dead || outbox.owner() !== owner || p.position_epoch !== state.epoch) return;
          state.version = p.position_version ?? baseVersion + 1;
          ui.setPos((current) =>
            normalizePosition(
              p.queued && current
                ? {
                    ...p,
                    bookmark: Math.max(current.bookmark, p.bookmark),
                    completed_chapter: Math.max(
                      current.completed_chapter ?? current.bookmark,
                      p.completed_chapter ?? p.bookmark,
                    ),
                    high_water_offset: Math.max(
                      current.high_water_offset ?? 0,
                      p.high_water_offset ?? 0,
                    ),
                  }
                : p,
            ),
          );
          // labels are clamped server-side to bookmark+1: a newly completed chapter unlocks the
          // next label, so refresh the manifest (structural fields never change). The ref advances
          // only on SUCCESS — a failed refetch retries on the next PUT instead of skipping the unlock.
          if (!p.queued && p.bookmark > state.manifestBookmark) {
            const fresh = await api.manifest(bookId);
            state.manifestBookmark = p.bookmark;
            if (!dead) ui.setManifest(fresh);
            try {
              const freshMarks = state.hostedMarks
                ? (await api.readerMarks(bookId)).marks
                : visibleReaderMarks(state.localMarks, p.bookmark);
              if (!dead) this.publishMarks(freshMarks);
            } catch {
              if (!dead)
                ui.setMarksStatus(
                  "marks will refresh when the service reconnects",
                );
            }
          }
          // Not applied: another device's newer progress was kept. It already covers this page
          // (the server applies anything that advances), so the place is settled: asking about
          // this page must not wait on it (M4 of the plan walk, 23 November 2026).
          return p.queued
            ? "queued"
            : p.applied === false
              ? "kept"
              : "saved";
        } catch (error) {
          if (isApiFailure(error) && error.status === 409) {
            if (dead || outbox.owner() !== owner) return "conflict";
            const canonical = await api.position(bookId);
            if (!dead && outbox.owner() === owner) {
              if (canonical.position_epoch !== requestEpoch) retire();
              state.epoch = canonical.position_epoch;
              state.version = canonical.position_version ?? 0;
              ui.setPos(normalizePosition(canonical));
              // Same reading pass, the server's version taken: send this page again, once, by
              // itself, so the reader is not left on a place only a reload would refresh.
              if (again && canonical.position_epoch === requestEpoch)
                return putReport(cfi, offset, completedChapter, requestEpoch, false);
            }
            return "conflict";
          }
          throw error;
        }
    };
    const reporter = new PositionReporter(
      (cfi, offset, completedChapter, requestEpoch) => putReport(cfi, offset, completedChapter, requestEpoch),
      700,
      (syncState) => {
        if (!dead) ui.setSyncState(syncState);
      },
      (error) =>
        !isApiFailure(error) ||
        error.status === 429 ||
        error.status >= 500,
    );
    this.reporter = reporter;
    const retainPosition = (pending: Readonly<PendingPosition>) => {
      if (retired || outbox.owner() !== owner || pending.positionEpoch !== state.epoch) return;
      outbox.queuePosition(bookId, `/api/books/${bookId}/position`, {
        cfi: pending.cfi,
        offset: pending.offset,
        completed_chapter: pending.completedChapter,
        position_epoch: pending.positionEpoch,
        base_version: state.version,
        client_id: clientId,
        client_sequence: nextPositionClientSequence(store),
      });
    };
    const flush = () => {
      reporter.retain(retainPosition);
      reporter.flush();
      preferenceSaver.flush();
    };
    const retry = () => {
      reporter.retry();
      preferenceSaver.retry();
    };
    const reconcileOffline = (detail: { bookId?: string; failed?: boolean } | undefined) => {
      if (detail?.bookId !== bookId) return;
      void Promise.all([
        api.position(bookId),
        api.readerMarks(bookId),
        api.manifest(bookId),
      ])
        .then(([fresh, readerMarks, freshManifest]) => {
          if (dead || outbox.owner() !== owner) return;
          if (fresh.position_epoch !== state.epoch) retire();
          state.epoch = fresh.position_epoch;
          state.version =
            fresh.position_version ?? state.version;
          ui.setPos(normalizePosition(fresh));
          this.publishMarks(readerMarks.marks);
          state.manifestBookmark = fresh.bookmark;
          ui.setManifest(freshManifest);
          ui.setMarksStatus(
            detail.failed
              ? "an offline change could not be applied"
              : "offline changes synced",
          );
        })
        .catch(() => {});
    };
    const stopPageHide = lifecycle.onPageHide(flush);
    const stopOnline = lifecycle.onOnline(retry);
    const stopOfflineSync = lifecycle.onOfflineSync(reconcileOffline);

    (async () => {
      try {
        const [
          loadedManifest,
          books,
          saved,
          remotePreferences,
          remoteMarks,
          modules,
          file,
        ] = await Promise.all([
          api.manifest(bookId),
          api.books(),
          api.position(bookId),
          api.readerPreferences(bookId).catch((error) => {
            if (isApiFailure(error) && error.status === 404)
              return state.preferences;
            throw error;
          }),
          api.readerMarks(bookId).then(
            (value) => ({ status: "fulfilled" as const, value }),
            (reason: unknown) => ({ status: "rejected" as const, reason }),
          ),
          engine.loadFoliate(),
          downloadBook(bookId, download.signal),
        ]);
        if (dead) return;
        const m = {
          ...loadedManifest,
          atoms: loadedManifest.atoms.map((atom) =>
            typeof atom.href === "string" ? atom : { ...atom, href: "" },
          ),
        };
        // The book's own type and layout, in the app's light or dark (one choice for the whole app).
        const loadedPreferences = withAppTheme(normalizeReaderPreferences(remotePreferences), store);
        let loadedMarks: ReaderMark[];
        if (remoteMarks.status === "fulfilled") {
          loadedMarks = remoteMarks.value.marks;
          state.hostedMarks = true;
        } else {
          const error = remoteMarks.reason;
          if (isApiFailure(error) && error.status === 404) {
            state.hostedMarks = false;
            state.localMarks = readLocalReaderMarks(bookId, undefined, store);
            loadedMarks = visibleReaderMarks(
              state.localMarks,
              saved.bookmark,
            );
          } else {
            state.hostedMarks = true;
            loadedMarks = [];
            ui.setMarksStatus("marks are temporarily unavailable");
          }
        }
        this.publishMarks(loadedMarks);
        state.preferences = loadedPreferences;
        ui.setPreferences(loadedPreferences);
        cacheReaderPreferences(bookId, loadedPreferences, store);
        ui.setManifest(m);
        state.manifestBookmark = saved.bookmark;
        state.openingGap = saved.read_gap_seconds;
        state.epoch = saved.position_epoch ?? 0;
        void api.readFrontier(bookId).then(publishFrontier).catch(() => {});
        state.version = saved.position_version ?? 0;
        ui.setTitle(books.find((b) => b.book_id === bookId)?.title ?? bookId);
        // seed the companion with the SAVED position so a resumed session shows the memory
        // immediately (the ribbon/recap must not claim "nothing read" until the first page turn);
        // the guard seeds the same way: the reader stands in atom[bookmark] (0-based)
        ui.setPos({
          bookmark: saved.bookmark,
          read_gap_seconds: saved.read_gap_seconds,
          current_chapter: saved.bookmark + 1,
          chapter_progress: 0,
          position_epoch: saved.position_epoch ?? 0,
        });
        state.lastAtom = saved.bookmark;
        state.maxAtom = Math.max(saved.bookmark, firstChapter(m.atoms)); // opening there is no leap
        state.finished = saved.bookmark;
        ui.setCurrentAtom(saved.bookmark);

        // Reflow can move the start of the opening page several paragraphs back.
        // Keep the synced CFI until a page turn instead of drifting on every device switch.
        let restoring = !!saved.cfi && !state.fromChapterStart && saved.current_offset != null &&
          !saved.queued && !api.needsPositionConfirmation?.(bookId);
        let landing: PageAt | null | undefined;
        this.stage = "unpacking";
        ui.keepSourceFile(file);
        const live = await engine.open(opened, file, modules, {
          bookId,
          manifest: m,
          isDead: () => dead || retired,
          pagesRead,
          readReporter,
          setAnchors: (anchors) => { this.anchors = anchors; },
          setBlank: (blank) => { if (!dead && !retired) this.setBlank(blank); },
          report: (cfi, offset, completedChapter, geometry) => {
            if (retired) return;
            if (restoring && state.epoch === saved.position_epoch && completedChapter <= saved.bookmark &&
                (landing === undefined || sameLayoutPage(landing, geometry))) {
              landing = geometry ?? null;
              return;
            }
            restoring = false;
            this.report(cfi, offset, completedChapter);
          },
          owner: () => outbox.owner(),
        }, loadedPreferences, (stage) => { this.stage = stage; });
        if (!live) return;
        // The map only decides whether to ask where the reader is up to; it never holds the book shut.
        this.stage = "map";
        await Promise.race([mapProbe, new Promise((resolve) => timers.setTimeout(() => resolve(undefined), 5000))]);
        this.stage = "placing";
        const target = resumeTarget(saved, state.fromChapterStart, m.atoms, m.mode,
          opened.sectionAtom, opened.sectionIds);
        state.fromChapterStart = false;
        await engine.place(opened, target);
        if (dead) return;
        engine.ready(opened);
        stopWatching();
        ui.setStuck(null);
        ui.setReaderReady(true);
        opened.updateHistory();
      } catch (e) {
        stopWatching();
        download.abort();
        opened.release();
        // Not on this reader's shelf (removed, or never theirs): the kind line, not the error.
        if (!dead && isApiFailure(e) && e.status === 404) ui.setGone(true);
        else if (!dead) ui.setFatal(e instanceof Error ? e.message : String(e));
      } finally {
        initializing = false;
        if (dead) opened.release();
      }
    })();
    return () => {
      this.opened = false;
      pagesRead.leave(); // closing the book: the page on screen counts if it was read
      if (this.pagesRead === pagesRead) this.pagesRead = null;
      dead = true;
      this.mapVersion++;
      readReporter.dispose();
      if (this.readReporter === readReporter) this.readReporter = null;
      this.anchors = null;
      stopWatching();
      download.abort();
      stopPageHide();
      stopOnline();
      stopOfflineSync();
      // Persist before disposal, including a Finish book affirmation waiting behind a live PUT.
      // Replay follows that PUT's acknowledgment so the old request cannot overwrite a newer CFI.
      void reporter.drainAndDispose(retainPosition).then(() => {
        if (outbox.owner() === owner) return outbox.flush();
      }).catch(() => {});
      if (this.reporter === reporter) this.reporter = null;
      preferenceSaver.drainAndDispose();
      if (this.preferenceSaver === preferenceSaver) this.preferenceSaver = null;
      engine.close(opened, initializing);
    };
  }

  /** The barrier before a question about the book, and before the book-end note
   * (reader-webview.md 3.5): every pending position, then the page's end anchor and the page on
   * screen, are delivered before the server's read frontier is asked for. Resolves the frontier,
   * `null` when the read map is off, or throws. The companion core's `PrepareReadContext`. */
  async prepareReadContext(): Promise<ReadFrontier | null> {
    const { api, isApiFailure } = this.ports;
    const { bookId } = this;
    if (this.state.paused) throw new Error("Finish changing the reading pass first.");
    await this.reporter?.flushAndWait();
    // While foliate shows its blank page during a section load, the reader is between pages: wait
    // for the real one (whose position the read anchor's delivery flushes first), or send nothing.
    // No await otherwise, so the web's order of effects is unchanged.
    while (this.blank) await this.realPage();
    // The web's engine answers at once (no await, so nothing can come between): the page in
    // front of the reader now. A host whose page answers later also waits for the page's earlier
    // relocations to be scheduled before going on.
    const asked = this.anchors?.("end");
    let anchor: ReadAnchor | null | undefined;
    if (asked instanceof Promise) {
      const reply = await asked;
      await reply.drained;
      anchor = reply.anchor;
    } else anchor = asked;
    if (anchor) this.readReporter?.schedule(anchor);
    await this.readReporter?.flush();
    try {
      // The reader is asking about the page in front of them, so it counts as read now.
      await this.pagesRead?.confirmCurrent();
    } catch {
      /* The page could not be placed in the book; Mothli answers from what it already has. */
    }
    try {
      const point = await api.readFrontier(bookId);
      if (point && point.position_epoch !== this.state.epoch)
        throw new Error("Your reading pass changed. Reload before continuing.");
      return point;
    } catch (error) {
      if (isApiFailure(error) && error.status === 404) return null;
      throw error;
    }
  }

  private setBlank(blank: boolean): void {
    this.blank = blank;
    if (blank) return;
    const waiters = this.placedWaiters;
    this.placedWaiters = [];
    for (const placed of waiters) placed();
  }

  /** Resolves when the page shows a real page again; rejects (no question) past the patience. */
  private realPage(): Promise<void> {
    const { timers } = this.ports;
    return new Promise((resolve, reject) => {
      const placed = () => { timers.clearTimeout(timer); resolve(); };
      const timer = timers.setTimeout(() => {
        this.placedWaiters = this.placedWaiters.filter((waiter) => waiter !== placed);
        reject(new Error("The page is still loading. Ask again in a moment."));
      }, BLANK_PAGE_PATIENCE_MS);
      this.placedWaiters.push(placed);
    });
  }

  /** A position to report, unless a reading-pass change is being decided. */
  report(cfi: string, offset: number, completedChapter: number): void {
    if (!this.state.paused) {
      this.reporter?.schedule(cfi, offset, completedChapter, this.state.epoch);
    }
  }

  /** "Finish book": the explicit affirmation that the final chapter is complete. */
  finishBook(candidate: FinishCandidate, completedChapter: number): void {
    if (this.state.paused) return;
    this.reporter?.complete(candidate.cfi, candidate.offset, completedChapter, this.state.epoch);
  }

  /** New type, layout or theme, from the reader. */
  changePreferences(next: ReaderPreferences): void {
    const { bookId } = this;
    const normalized = normalizeReaderPreferences(next);
    this.state.preferences = normalized;
    this.ports.ui.setPreferences(normalized);
    cacheReaderPreferences(bookId, normalized, this.ports.store);
    this.engine.applyPreferences(normalized);
    this.preferenceSaver?.schedule(normalized);
  }

  publishMarks(next: ReaderMark[]): void {
    this.state.marks = next;
    this.ports.ui.setMarks(next);
  }

  /** A page report marks its chapter at least part-read. Check for newly whole chapters
   * only when entering search with a gap, without delaying page turns or questions. */
  async refreshSearchMap(): Promise<void> {
    if (this.legacySearch || this.pendingEdits) return;
    const { api, ui, outbox } = this.ports;
    const version = this.mapVersion;
    const epoch = this.state.epoch;
    const owner = outbox.owner();
    try {
      const map = await api.readMap?.(this.bookId);
      if (map && version === this.mapVersion && epoch === this.state.epoch && owner === outbox.owner()) {
        ui.setReadShare(Object.fromEntries(map.chapters.map(c => [c.atom - 1, c.read])));
        if (!this.state.mapped) {
          this.state.mapped = true;
          ui.setMapped(true);
        }
      }
    } catch { /* Keep the last confirmed shares. */ }
  }

  /** The read map changed by the reader's hand: take the new map, the chapter titles it allows,
   * and the chapter counter it moved. */
  async refreshReadShare(): Promise<void> {
    const { api, ui } = this.ports;
    const { state, bookId } = this;
    ui.readChanged();
    const version = ++this.mapVersion;
    const epoch = state.epoch;
    const current = () => version === this.mapVersion && epoch === state.epoch && !this.pendingEdits;
    try {
      const map = await api.readMap?.(bookId);
      if (!current()) return;
      if (map) ui.setReadShare(Object.fromEntries(map.chapters.map((chapter) => [chapter.atom - 1, chapter.read])));
      // What counts as read decides which chapter titles the contents list may show.
      const manifest = await api.manifest(bookId);
      if (current()) ui.setManifest(manifest);
    } catch {
      /* The contents list simply shows no read marks. */
    }
    try {
      // Saying chapters were read moves the chapter counter without a page turn: take the new
      // counter now, and refresh the cast and recap as those chapters are extracted.
      const fresh = await api.position(bookId);
      if (current() && fresh.position_epoch === state.epoch) {
        state.toldThrough = fresh.bookmark;
        ui.setPos((current) => (current ? { ...current, bookmark: fresh.bookmark,
                                          ingest_progress: fresh.ingest_progress } : current));
        ui.watchMemory(bookId, fresh.bookmark);
      }
    } catch {
      /* The views catch up at the next page turn. */
    } finally {
      // Never left waiting: whatever the counter says now came from the reader's word.
      if (state.toldThrough === Infinity) state.toldThrough = state.lastSeenBookmark ?? -1;
    }
  }

  /** Say chapters were read, by the read map's own route. The counter it moves is not celebrated. */
  async tellRead(atoms: number[], source: "told" | "import" = "told"): Promise<void> {
    const { state, bookId } = this;
    state.toldThrough = Infinity;
    try {
      await this.ports.api.readChapters?.(bookId, atoms, true, source);
    } catch (error) {
      state.toldThrough = state.lastSeenBookmark ?? -1;
      throw error;
    }
  }

  /** "I've read this" / "I haven't read this" in the contents. */
  async markRead(atom: number, read: boolean): Promise<void> {
    const { api, ui } = this.ports;
    const { bookId } = this;
    // "I haven't read this": the conversation leaves the screen now, whether or not the chat
    // panel is open, and comes back from the server with only the turns it still shows.
    this.mapVersion++;
    this.pendingEdits++;
    if (!read) ui.hideConversation();
    // Kept replies about this chapter leave the Notebook now too, not once the map is back.
    if (!read) ui.setReadShare((shares) => (atom in shares ? { ...shares, [atom]: 0 } : shares));
    try {
      if (read) await this.tellRead([atom + 1]);
      else await api.readChapters?.(bookId, [atom + 1], read);
    } finally {
      this.pendingEdits--;
      if (!this.pendingEdits) await this.refreshReadShare();
    }
  }

  /** The reader's answer to the offer of chapters read elsewhere (or skipped). */
  async answerOffer(offer: ReadOffer, accept: boolean): Promise<void> {
    const { store } = this.ports;
    const { bookId } = this;
    try {
      // Declining is remembered on this device; the offer also ends once anything is read here.
      if (accept) await this.tellRead(offer.atoms, offer.kind === "skipped" ? "told" : "import");
      else if (offer.kind === "skipped") {
        // "I skipped them" is remembered for these chapters, so Mothli does not ask again.
        const key = `rc:skipped-declined:${bookId}`;
        const before: number[] = JSON.parse(store.getItem(key) ?? "[]");
        store.setItem(key, JSON.stringify([...new Set([...before, ...offer.atoms])]));
      } else store.setItem(`rc:read-offer-declined:${bookId}`, "yes");
    } catch {
      /* Storage or the network failed; the reader can still use "I've read this" in contents. */
    }
    if (accept) await this.refreshReadShare();
  }

  /** "Start over": a new reading pass on the server, then everything of the old one forgotten.
   * Throws when the server refused; the reporting pause stays on then. `onReset` runs as soon as
   * the server has said yes (the web: the chat in flight is dropped and its panel closed);
   * `forgetWelcomeBack` where the welcome-back timer is forgotten; `onStarted` once the new pass
   * is in place (the web: the Start over note closes). */
  async startNewPass(
    fresh: boolean,
    hooks: { onReset(): void; forgetWelcomeBack(): void; onStarted(): void },
  ): Promise<void> {
    const { api, ui, store, outbox } = this.ports;
    const { state, bookId } = this;
    // Nothing of the old pass may race the reset (a PUT it refuses would reopen the book), so the
    // pending position is set aside first; a reset the server refuses changes nothing, so the
    // reader then has it back, exactly where they were (ADR 0031: failures are retained).
    const reporter = this.reporter;
    const setAside = reporter?.cancel();
    let reset: Awaited<ReturnType<typeof api.resetPosition>>;
    try {
      reset = fresh
        ? await api.resetPosition(bookId, state.epoch, true)
        : await api.resetPosition(bookId, state.epoch);
    } catch (error) {
      if (reporter && setAside && this.reporter === reporter) reporter.restore(setAside);
      throw error;
    }
    hooks.onReset();
    state.epoch = reset.position_epoch;
    // "Read it fresh" empties the read map, "read again" keeps it: until the server says which,
    // nothing counts as read (replies kept earlier wait in the Notebook), then its map stands.
    ui.setReadShare((shares) => Object.fromEntries(Object.keys(shares).map((index) => [index, 0])));
    const resetMap = ++this.mapVersion;
    void api.readMap?.(bookId)?.then((map) => {
      if (resetMap === this.mapVersion && state.epoch === reset.position_epoch)
        ui.setReadShare(Object.fromEntries(map.chapters.map((chapter) => [chapter.atom - 1, chapter.read])));
    }).catch(() => {});
    ui.setReadFrontier(null);
    this.anchors = null;
    state.version =
      reset.position_version ?? state.version + 1;
    state.lastAtom = 0;
    state.maxAtom = 0;
    ui.setCurrentAtom(0);
    ui.setSelection(null);
    state.manifestBookmark = 0;
    state.allowJump = false;
    ui.setPendingJump(null);
    state.toldThrough = -1;
    hooks.forgetWelcomeBack();
    forgetLastPassage(outbox.owner(), bookId, store);
    ui.setPos({
      bookmark: 0,
      current_chapter: 1,
      chapter_progress: 0,
      position_epoch: reset.position_epoch,
    });
    const followups = await Promise.allSettled([
      api.manifest(bookId).then((manifest) => ui.setManifest(manifest)),
      state.hostedMarks
        ? api.readerMarks(bookId).then((value) => this.publishMarks(value.marks))
        : Promise.resolve(
            this.publishMarks(visibleReaderMarks(state.localMarks, 0)),
          ),
      this.engine.resetPass(reset.position_epoch) ?? Promise.resolve(),
    ]);
    for (const result of followups) {
      if (result.status === "rejected")
        console.error("new-pass view refresh failed", result.reason);
    }
    state.paused = false;
    ui.setSyncState("saved");
    hooks.onStarted();
  }

  // Marks: hosted marks through the server (queued offline by the API client), local mode's in
  // the store. Highlights are drawn on the page by the engine.

  private appendMark(mark: ReaderMark): void {
    const { state, bookId } = this;
    if (!state.hostedMarks) {
      state.localMarks = [...state.localMarks, mark];
      writeLocalReaderMarks(bookId, state.localMarks, this.ports.store);
    }
    this.publishMarks([...state.marks, mark]);
  }

  clearSelection(): void {
    this.engine.deselect();
    this.ports.ui.setSelection(null);
  }

  // ADR 0035: the server can verify an out-of-order mark against the saved place. Send
  // the position before the mark, without touching the read map or counting a page as read.
  // Offline the API can still queue the mark. Never give an old draft a new reading pass.
  private async prepareMark(atom: number): Promise<void> {
    const pass = this.state.epoch;
    const owner = this.ports.outbox.owner();
    const reporter = this.reporter;
    if (!this.state.hostedMarks || atom <= this.state.finished + 1) return;
    await reporter?.flushAndWait().catch(() => {});
    if (pass !== this.state.epoch || owner !== this.ports.outbox.owner() || this.reporter !== reporter)
      throw new Error("The reading session changed.");
  }

  async saveHighlight(selection: PickedText | null, color: HighlightMark["color"]): Promise<void> {
    const { api, ui } = this.ports;
    const { bookId } = this;
    if (!selection) return;
    ui.setMarksStatus("saving highlight…");
    try {
      await this.prepareMark(selection.anchor.atom);
      const mark = this.state.hostedMarks
        ? await api.createHighlight(bookId, {
            anchor: selection.anchor,
            color,
            selected_text: selection.text,
          }, this.state.epoch)
        : localHighlight(selection.anchor, selection.text, color);
      this.appendMark(mark);
      await this.engine.addHighlight(mark);
      this.clearSelection();
      ui.setMarksStatus(
        mark.pending ? "highlight queued for sync" : "highlight saved",
      );
    } catch {
      ui.setMarksStatus("highlight could not be saved");
    }
  }

  async saveAnnotation(selection: PickedText | null, body: string): Promise<void> {
    const { api, ui } = this.ports;
    const { bookId } = this;
    if (!selection) return;
    ui.setMarksStatus("saving note…");
    try {
      await this.prepareMark(selection.anchor.atom);
      const mark = this.state.hostedMarks
        ? await api.createAnnotation(bookId, {
            anchor: selection.anchor,
            body,
          }, this.state.epoch)
        : localAnnotation(selection.anchor, body);
      this.appendMark(mark);
      this.clearSelection();
      ui.setMarksStatus(mark.pending ? "note queued for sync" : "note saved");
    } catch {
      ui.setMarksStatus("note could not be saved");
    }
  }

  async saveBookmark(anchor: ReaderMarkAnchor | null, label: string): Promise<void> {
    const { api, ui } = this.ports;
    const { bookId } = this;
    if (!anchor) return;
    ui.setMarksStatus("saving bookmark…");
    try {
      await this.prepareMark(anchor.atom);
      const mark = this.state.hostedMarks
        ? await api.createBookmark(bookId, {
            anchor,
            ...(label ? { label } : {}),
          }, this.state.epoch)
        : localBookmark(anchor, label);
      this.appendMark(mark);
      ui.setMarksStatus(
        mark.pending ? "bookmark queued for sync" : "bookmark saved",
      );
    } catch {
      ui.setMarksStatus("bookmark could not be saved");
    }
  }

  async deleteMark(mark: ReaderMark): Promise<void> {
    const { api, ui } = this.ports;
    const { bookId } = this;
    const { state } = this;
    ui.setMarksStatus(`deleting ${mark.kind}…`);
    try {
      if (state.hostedMarks) await api.deleteReaderMark(bookId, mark);
      else {
        state.localMarks = state.localMarks.filter(
          (item) => item.id !== mark.id,
        );
        writeLocalReaderMarks(bookId, state.localMarks, this.ports.store);
      }
      this.publishMarks(state.marks.filter((item) => item.id !== mark.id));
      if (mark.kind === "highlight") {
        await this.engine.deleteHighlight(mark);
      }
      ui.setMarksStatus(`${mark.kind} deleted`);
    } catch {
      ui.setMarksStatus(`${mark.kind} could not be deleted`);
    }
  }
}

/** Where this device remembers that the first-open question was answered for a book. */
export const startingPlaceKey = (bookId: string) => `rc:starting-place-asked:${bookId}`;
