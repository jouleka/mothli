/** Everything the reader core needs from where it runs (reader-webview.md 4.3, review R10). The
 * core reaches the network, storage, timers and the page's lifecycle only through these, so a host
 * other than the web page (the mobile apps' WebView host and native `ReaderSession`) can supply its
 * own. The web's side is `core/web.ts`; `ReaderPage.tsx` passes it.
 *
 * Every port is synchronous except the API calls, the book download and an `AnchorSource` that
 * answers later (mobile). A port may throw where the browser object it stands for can throw
 * (storage that is full or blocked); the core catches exactly where the web always did. */
import type {
  AnnotationMark,
  Book,
  BookmarkMark,
  GraphNode,
  HighlightMark,
  Manifest,
  Position,
  PutPosition,
  ReadAnchor,
  ReaderMark,
  ReaderMarkAnchor,
  ReaderMarks,
  ReadFrontier,
  ReadMap,
  ReadOffer,
  SkippedChapters,
} from "../../api";
import type { TapRect } from "../nameTaps";
import type { ReaderTocItem } from "../readerNavigation";
import type { PreferenceSaveStatus, ReaderPreferences } from "../readerPreferenceState";
import type { PositionSyncState } from "../reporter";

/** Small string storage (the web: `localStorage`). Synchronous: a write is seen by the next read.
 * The same shape as the companion core's `KeyValueStore` (`companion/ports.ts`), so one store
 * object serves both. */
export interface KeyValueStore {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

/** A store that can also list its keys, as `localStorage` does (`key(i)` up to `length`). Only the
 * Notebook's kept replies need it, to find every reading pass a book has replies under. */
export interface ListableStore extends KeyValueStore {
  readonly length: number;
  key(index: number): string | null;
}

/** One-shot timers (the web: `window.setTimeout`). The reporters (`reporter.ts`,
 * `readFrontier.ts`, `readerPreferences.ts`) use the host's global `setTimeout` themselves, as
 * they always did; these are the core's own waits. */
export interface Timers {
  setTimeout(callback: () => void, ms: number): unknown;
  clearTimeout(handle: unknown): void;
}

/** What the server answered with when a call failed (the web's `ApiError`). */
export type ApiFailure = Error & { status: number; code?: string | null };
/** Tells a server failure from any other error (the web: `reason instanceof ApiError`). */
export type IsApiFailure = (reason: unknown) => reason is ApiFailure;

/** The routes the reader calls (the web: `api`, passed as the object itself so a route added or
 * removed later, as tests do, is seen). Optional routes may be absent on a server. */
export interface ReaderApi {
  manifest(id: string): Promise<Manifest>;
  books(): Promise<Book[]>;
  position(id: string): Promise<Position>;
  /** A cached landing still needs the version-checked write that reconciles a missed GET. */
  needsPositionConfirmation?(id: string): boolean;
  readerPreferences(id: string): Promise<unknown>;
  putReaderPreferences(id: string, preferences: Omit<ReaderPreferences, "preference_version">): Promise<unknown>;
  readerMarks(id: string): Promise<ReaderMarks>;
  createHighlight(id: string, value: { anchor: ReaderMarkAnchor; color: HighlightMark["color"]; selected_text: string }, epoch?: number): Promise<HighlightMark>;
  createAnnotation(id: string, value: { anchor: ReaderMarkAnchor; body: string; highlight_id?: string }, epoch?: number): Promise<AnnotationMark>;
  createBookmark(id: string, value: { anchor: ReaderMarkAnchor; label?: string }, epoch?: number): Promise<BookmarkMark>;
  deleteReaderMark(id: string, mark: ReaderMark): Promise<void>;
  putPosition(
    id: string, cfi: string, offset: number, completedChapter: number, positionEpoch: number,
    baseVersion: number, clientId: string, clientSequence: number,
  ): Promise<PutPosition>;
  resetPosition(id: string, positionEpoch: number, fresh?: boolean): Promise<Position>;
  readFrontier(id: string, anchor?: ReadAnchor): Promise<ReadFrontier>;
  readMap?(id: string): Promise<ReadMap>;
  readPage?(id: string, start: ReadAnchor, end: ReadAnchor, skimmed?: boolean): Promise<ReadFrontier & { skipped?: SkippedChapters | null }>;
  readChapters?(id: string, atoms: number[], read: boolean, source?: "told" | "import"): Promise<ReadFrontier>;
  readOffer?(id: string): Promise<{ offer: ReadOffer | null }>;
}

/** The book file: downloads the EPUB (the web: `fetch(api.epubUrl(id))`, failing with an
 * `ApiFailure` when it does not arrive). */
export type BookDownload = (bookId: string, signal: AbortSignal) => Promise<Blob>;

/** The offline outbox for positions (the web: `pwa/offline.ts`). */
export interface PositionOutbox {
  /** Who is signed in on this device, asked each time since it can change. */
  owner(): string;
  /** Keep a position to send later (`queuePosition`). */
  queuePosition(bookId: string, url: string, body: Record<string, unknown>): unknown;
  /** Send what is kept (`flushOfflineMutations`). */
  flush(): Promise<void>;
}

/** The page's lifecycle (the web: `window` events). Each returns its unsubscribe. */
export interface ReaderLifecycle {
  /** The page is going away (`pagehide`). */
  onPageHide(listener: () => void): () => void;
  /** The network is back (`online`). */
  onOnline(listener: () => void): () => void;
  /** The outbox delivered or dropped something (`litlet:offline-sync`). */
  onOfflineSync(listener: (detail: { bookId?: string; failed?: boolean } | undefined) => void): () => void;
  /** An uncaught error or rejection while a book opens (`error`, `unhandledrejection`), as the
   * thrown reason. */
  onUncaughtError(listener: (reason: unknown) => void): () => void;
}

/** A value, or a function of the previous value (React's `setState` argument). */
export type Update<T> = T | ((previous: T) => T);

/** Text picked on the page, as a portable mark anchor (`ReaderMarksPanel`'s `ReaderSelection`). */
export type PickedText = { anchor: ReaderMarkAnchor; text: string };
/** A name tapped in the text: who, where on screen, as it was written, and the page anchor before
 * it (for "their last scene"). */
export type NameTap = { person: GraphNode; anchor: TapRect; calledAs: string; before: ReadAnchor | null };
/** Where an open that never finished stopped. */
export type OpeningStage = "fetching" | "unpacking" | "opening" | "marks" | "map" | "placing";
export type FinishCandidate = { cfi: string; offset: number };
/** A link or contents entry that leaps past the next chapter, waiting for the reader's word
 * (chapter = 1-based ordinal). */
export type PendingJump = { href: string; chapter: number };

/** What the reader shows: every change of state the core makes that the screen draws. The web's
 * are `ReaderPage`'s state setters, called in the same order as before; an `Update` may be a
 * function of the previous value, exactly as React's. */
export interface ReaderUi {
  setReaderReady(ready: boolean): void;
  setFatal(message: string | null): void;
  setGone(gone: boolean): void;
  setStuck(stuck: { stage: OpeningStage; error: string | null } | null): void;
  /** The opened book file, for the scene preview. */
  keepSourceFile(file: Blob): void;
  setTitle(title: string): void;
  setManifest(manifest: Manifest): void;
  setPos(update: Update<PutPosition | null>): void;
  setReadFrontier(update: Update<ReadFrontier | null>): void;
  setSyncState(state: PositionSyncState): void;
  setPreferences(preferences: ReaderPreferences): void;
  setPreferenceStatus(status: PreferenceSaveStatus): void;
  setMarks(marks: ReaderMark[]): void;
  setMarksStatus(status: string): void;
  setToc(toc: ReaderTocItem[]): void;
  setCurrentAtom(atom: number): void;
  setCurrentAnchor(anchor: ReaderMarkAnchor | null): void;
  setMinutesLeft(minutes: number | null): void;
  setFinishCandidate(candidate: FinishCandidate | null): void;
  setHistoryState(state: { back: boolean; forward: boolean }): void;
  setPendingJump(jump: PendingJump | null): void;
  setSelection(selection: PickedText | null): void;
  setNameCard(card: NameTap | null): void;
  setMapped(mapped: boolean): void;
  setReadShare(update: Update<Record<number, number>>): void;
  setReadOffer(update: Update<ReadOffer | null>): void;
  setAskStart(ask: boolean): void;
  /** The book must be opened again (the web: `setLoadAttempt(attempt + 1)`). */
  reopen(): void;
  /** A page stayed on long enough to be read: today is a reading day (the web: the journey's
   * streak). */
  readingDay(): void;
  /** What counts as read changed by the reader's hand: the chat asks the server for its turns
   * again (the web: `readVersion`). */
  readChanged(): void;
  /** The chapter counter moved by the reader's word: refresh the cast and recap as those chapters
   * are extracted (the web: `watchMemory`). */
  watchMemory(bookId: string, bookmark: number): void;
  /** "I haven't read this": the conversation leaves the screen now. */
  hideConversation(): void;
  /** A key pressed inside the book page (an iframe), for the reader's shortcuts. */
  pageKey(event: KeyboardEvent): void;
}

/** The page anchor at one edge of the page on screen, for the read frontier. The web's engine
 * answers synchronously from the last admitted page, so the web's order of effects before a
 * question is unchanged; a host whose page answers later (mobile, reader-webview.md 3.5) returns a
 * promise of the anchor and of the moment the page's earlier events have been processed. */
export type AnchorSource = (edge: "start" | "end") =>
  | ReadAnchor
  | null
  | Promise<{ anchor: ReadAnchor | null; drained: Promise<void> }>;
