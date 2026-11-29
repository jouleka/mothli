/** The split-pane reader (LIT-13): foliate-view on the book leaf, the companion on the bound-in
 * leaf. Position flows relocate -> conservative offset (offset.ts) -> jump guard (guard.ts) ->
 * debounced PUT /position (reporter.ts); the companion re-renders from the CLAMPED server responses
 * only. Spoiler discipline: sections map to atoms ONCE against the whole spine, far jumps (the real
 * Karamazov ToC links every chapter) never auto-report — the bookmark is a permanent ratchet — and
 * the pending report is FLUSHED, not dropped, when the reader leaves. */
import { type CSSProperties, useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  ApiError,
  type HighlightMark,
  type Manifest,
  type Position,
  type PutPosition,
  type ReaderMark,
  type ReaderMarkAnchor,
  type ReadFrontier,
  type ReadOffer,
  type SelectionAction,
} from "../api";
import { storedPanelWidth } from "./PanelResize";
import { AskTheBook, type AskSession, type CompanionSeed, type CompanionTab } from "./AskTheBook";
import { MothCorner, WelcomeBackCard, type CornerNote } from "./MothMoments";
import { crossedMilestone, milestoneLine, readingStreak, recordReadingDay, streakName, unlockCast } from "../journey/journey";
import { useCycle } from "../ui/useCycle";
import { Moth } from "../ui/Moth";
import { mothliClosed, mothliStanding, useMothliClosed, useMothliStanding } from "../ui/mothliStanding";
import { finishedTheBook, leaveBookEndNote } from "./bookEndNote";
import "./reader.css";
import "./panels.css";
import { keptPasses, keptReplyShown, readSavedReplies, writeSavedReplies, type SavedCompanionReply } from "./companionNotes";
import "./simple-reader.css";
import { admitRelocation, arrowPagingBlocked, jumpsAhead } from "./guard";
import { JumpNote } from "./JumpNote";
import { PagesRead } from "./pagesRead";
import { watchMemory } from "./memoryCatchUp";
import { ImportOffer } from "./ImportOffer";
import {
  buildSectionAtomMap,
  finalPageOffset,
  normalizeHref,
  offsetForAtom,
} from "./offset";
import { nextPositionClientSequence, positionClientId } from "./positionClient";
import { ReaderControls } from "./ReaderControls";
import { ReaderTTS } from "./ReaderTTS";
import { ReaderNavigation } from "./BookNavigation";
import { ReaderMarks, type ReaderSelection } from "./ReaderMarksPanel";
import { SelectionAssistant } from "./SelectionAssistant";
import {
  mapReaderToc,
  tocAtomForHref,
  type EpubTocItem,
  type ReaderSearchExcerpt,
  type ReaderSearchResult,
  type ReaderTocItem,
} from "./readerNavigation";
import {
  applyReaderPreferences,
  bindReaderMotion,
  cacheReaderPreferences,
  normalizeReaderPreferences,
  readCachedReaderPreferences,
  ReaderPreferenceSaver,
  type PreferenceSaveStatus,
  type ReaderPreferences,
  withAppTheme,
} from "./readerPreferences";
import { PositionReporter, type PendingPosition, type PositionSyncState } from "./reporter";
import { atomAtRange, pageAnchor, ReadFrontierReporter } from "./readFrontier";
import { chapterCount, chapterLine, chapterNumber, chaptersFinished, finishedNoteFor } from "./chapterPlace";
import { StartOverNote } from "./StartOverNote";
import { StartingPlace, type StartingChapter } from "./StartingPlace";
import { useWelcomeBack } from "./welcomeBack";
import { useCompactReaderShell } from "./mobileShell";
import { sceneCFI } from "./characterScene";
import type { LocatedScene, SceneLookup } from "./LastScene";
import { listenForReaderPress, reportReaderPagePress } from "./readerPagePress";
import { ScenePage } from "./ScenePage";
import { NameCard } from "./NameCard";
import { forgetLastPassage, minutesLeftLabel, saveLastPassage } from "./lastPassage";
import { buildNameMatcher, markNames, nameAtPoint, rectInTopWindow, type NameIndex, type NameMatcher, type TapRect } from "./nameTaps";
import type { EntityId, GraphNode } from "../api";
import {
  HIGHLIGHT_COLORS,
  localAnnotation,
  localBookmark,
  localHighlight,
  readLocalReaderMarks,
  visibleReaderMarks,
  writeLocalReaderMarks,
} from "./readerMarks";
import type { FoliateTTS } from "./tts";
import { Icon } from "../ui/Icon";
import { Button } from "../ui/Button";
import { presentationFor } from "./bookProfile";
import {
  activeOfflineOwner,
  BOOK_GONE_EVENT,
  BOOK_REMOVED_KEY,
  flushOfflineMutations,
  forgetBookOnDevice,
  queuePosition,
} from "../pwa/offline";

type FoliateView = HTMLElement & {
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
  }) => AsyncGenerator<
    | string
    | {
        cfi?: string;
        excerpt?: ReaderSearchExcerpt;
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
    setStyles?: (styles: string) => void;
    scrollToAnchor?: (range: Range, smooth?: boolean) => void;
  } & HTMLElement;
  book: { sections: { id: string; createDocument(): Promise<Document> }[]; toc?: EpubTocItem[] | null };
};

/** Said when the book is not on the reader's shelf: removed (here, in another tab, or on another
 * device), or a link to a book that was never theirs. Both modes. */
export const BOOK_GONE_TITLE = "I can’t find this book on your shelf.";
export const BOOK_GONE_LINE =
  "It may have been removed, here or on another device. Your other books are waiting for you.";

/** Where this device remembers that the first-open question was answered for a book. */
const startingPlaceKey = (bookId: string) => `rc:starting-place-asked:${bookId}`;

/** The contents entry that opens exactly the piece at ``atom`` (0-based), if there is one. */
function findTocHref(items: ReaderTocItem[], atom: number): string | null {
  for (const item of items) {
    if (item.atom === atom && item.href) return item.href;
    const child = findTocHref(item.children, atom);
    if (child) return child;
  }
  return null;
}

/** The name a saved book file gets: its title, as a file name every system accepts. */
export function bookFileName(title: string): string {
  const name = title.replace(/[\\/:*?"<>|\u0000-\u001f]+/g, " ").replace(/\s+/g, " ").trim();
  return `${name.slice(0, 80).trim() || "book"}.epub`;
}

/** Mothli's offer at the end of the note after a chapter. */
const NOTICED = " Want to hear what I noticed?";

/** The corner note as shown: for a reader without the plan (new, or ended), its first part
 * ("That’s Chapter 3 done!", and a milestone) without the offer, its button or its people. */
function shownNote(note: CornerNote | null, ended: boolean): CornerNote | null {
  if (!note || !ended || !note.text.endsWith(NOTICED)) return note;
  return { id: note.id, text: note.text.slice(0, -NOTICED.length) };
}

export function ReaderPage({
  bookId,
  onBack,
  hosted = false,
  chat = true,
}: {
  bookId: string;
  onBack: () => void;
  /** Hosted mode (signed-in readers): some help this server may not offer is asked about first. */
  hosted?: boolean;
  /** Whether this server has Mothli's chat (hosted mode says so at sign-in). Without it there is
   * no moth, no panel, no "Tell me", no "/" shortcut and no tappable names, and nothing about a
   * chat is asked of the server; hosted story memory needs the chat's settings, so there is none
   * of it either. Reading, marks and the read map are untouched. */
  chat?: boolean;
}) {
  const holder = useRef<HTMLDivElement>(null);
  const gridRef = useRef<HTMLDivElement>(null);
  const viewRef = useRef<FoliateView | null>(null);
  const [manifest, setManifest] = useState<Manifest | null>(null);
  const [title, setTitle] = useState("");
  const [pos, setPos] = useState<PutPosition | null>(null);
  const [fatal, setFatal] = useState<string | null>(null);
  // The book is not (or no longer) on this reader's shelf: a kind line and the way back.
  const [gone, setGone] = useState(false);
  const goneBackRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!gone) return;
    goneBackRef.current?.focus();
    // Removed on another device: what this one kept of the book (its offline copy) goes too.
    void forgetBookOnDevice(bookId);
  }, [gone, bookId]);
  // Help with a picked passage (Explain, Define, a question about it) is local mode's alone: hosted
  // mode has no route for it until it is built on the platform's models (ADR 0043). There the
  // selection tools offer only what works (highlight, note), the chat is never about the picked
  // passage, nothing dead is shown and nothing is asked of the server.
  const passageHelp = !hosted;
  // Hosted: the reader does not have the plan (ADR 0045, ADR 0046). Reading is untouched;
  // Mothli's own offers on the page are not made.
  const mothliEnded = useMothliClosed();
  // Hosted: the welcome back and the note at the end of a book are for a reader who pays.
  const mothliPaying = useMothliStanding()?.state === "paying";
  useEffect(() => {
    const owner = activeOfflineOwner();
    const onGone = (event: Event) => {
      if ((event as CustomEvent<string>).detail === bookId) setGone(true);
    };
    // Removed in another tab of this browser: heard at once, not at the next request.
    const onStorage = (event: StorageEvent) => {
      if (event.key !== BOOK_REMOVED_KEY || !event.newValue) return;
      try {
        const removed = JSON.parse(event.newValue) as { owner?: unknown; book?: unknown };
        if (removed.book === bookId && removed.owner === owner) setGone(true);
      } catch {
        /* not ours */
      }
    };
    window.addEventListener(BOOK_GONE_EVENT, onGone);
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener(BOOK_GONE_EVENT, onGone);
      window.removeEventListener("storage", onStorage);
    };
  }, [bookId]);
  const [readerReady, setReaderReady] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);
  // Opening a book never just spins: after a while the reader hears what's going on, can try
  // again, and sees (quietly) which step it stopped at. A retry after a stall while finding the
  // saved page opens at the start of that chapter instead of the exact spot.
  const [stuck, setStuck] = useState<{ stage: OpeningStage; error: string | null } | null>(null);
  const openingStageRef = useRef<OpeningStage>("fetching");
  const fromChapterStartRef = useRef(false);
  const [sourceReturn, setSourceReturn] = useState<{cfi:string; destination:"mothli"|"notebook"} | null>(null);
  const [notebookOpenRequest, setNotebookOpenRequest] = useState(0);
  // Which part of the Notebook a request opens on: Mothli's kept replies, after keeping one.
  const [notebookOpenTo, setNotebookOpenTo] = useState<"all" | "mothli">("all");
  // The width the reader gave Mothli's side panel, in this browser (null: its usual size).
  const [panelWidth, setPanelWidth] = useState<number | null>(storedPanelWidth);
  const [askOpen, setAskOpen] = useState(false);
  const [initialAction, setInitialAction] = useState<"recap" | null>(null);
  const [companionSeed, setCompanionSeed] = useState<CompanionSeed | null>(null);
  const [companionNav, setCompanionNav] = useState<{ tab: CompanionTab; personId: EntityId | null; nonce: number } | null>(null);
  const [cornerNotes, setCornerNotes] = useState<CornerNote[]>([]);
  const [streak, setStreak] = useState(0);
  const [replySnapshot, setReplySnapshot] = useState<{scope:string;kept:{pass:string;reply:SavedCompanionReply}[]}>({scope:"",kept:[]});
  const workspaceTriggerRef = useRef<HTMLElement | null>(null);
  const askSessionRef = useRef<AskSession | null>(null);
  const offlineOwner = activeOfflineOwner();
  useEffect(() => {
    const session = askSessionRef.current;
    if (session && (session.bookId !== bookId || session.owner !== offlineOwner)) {
      session.abandon();
      askSessionRef.current = null;
    }
  }, [bookId, offlineOwner]);
  // The book is closed: a reply still being written will never be shown, so stop it and the
  // server does not store it.
  useEffect(() => () => askSessionRef.current?.abandon(), []);
  const readingPass = pos?.position_epoch ?? 0;
  const replyScope = JSON.stringify([bookId, offlineOwner, readingPass]);
  // Every reply kept for this book, with the reading pass it was kept in.
  const keptReplies = pos != null && replySnapshot.scope === replyScope ? replySnapshot.kept : [];
  const savedReplies = keptReplies.filter((kept) => kept.pass === String(readingPass)).map((kept) => kept.reply);
  useEffect(() => {
    setReplySnapshot({scope:replyScope,kept:pos == null ? [] : keptPasses(bookId, offlineOwner)
      .filter((pass) => pass !== String(readingPass))
      .concat(String(readingPass))
      .flatMap((pass) => readSavedReplies(bookId, offlineOwner, pass).map((reply) => ({pass, reply})))});
  }, [bookId, offlineOwner, readingPass, replyScope, pos == null]);
  const saveReplies = (next: SavedCompanionReply[], pass = String(readingPass)) => {
    writeSavedReplies(bookId, offlineOwner, pass, next);
    setReplySnapshot({scope:replyScope,kept:[
      ...keptReplies.filter((kept) => kept.pass !== pass),
      ...next.map((reply) => ({pass, reply})),
    ].sort((left, right) => Number(left.pass) - Number(right.pass))});
  };
  const [selectionAssist, setSelectionAssist] = useState<{
    action: SelectionAction;
    selection: ReaderSelection;
  } | null>(null);
  const [startOverOpen, setStartOverOpen] = useState(false);
  const [startOverBusy, setStartOverBusy] = useState(false);
  const [startOverError, setStartOverError] = useState<string | null>(null);
  const [syncState, setSyncState] = useState<PositionSyncState>("idle");
  const [preferences, setPreferences] = useState<ReaderPreferences>(() =>
    withAppTheme(readCachedReaderPreferences(bookId)),
  );
  const [preferenceStatus, setPreferenceStatus] =
    useState<PreferenceSaveStatus>("saved");
  const [toc, setToc] = useState<ReaderTocItem[]>([]);
  const [currentAtom, setCurrentAtom] = useState(0);
  const [finishCandidate, setFinishCandidate] = useState<{
    cfi: string;
    offset: number;
  } | null>(null);
  const [historyState, setHistoryState] = useState({
    back: false,
    forward: false,
  });
  const compactShell = useCompactReaderShell();
  const [marks, setMarks] = useState<ReaderMark[]>([]);
  const [readerSelection, setReaderSelection] =
    useState<ReaderSelection | null>(null);
  const [currentAnchor, setCurrentAnchor] = useState<ReaderMarkAnchor | null>(
    null,
  );
  const [marksStatus, setMarksStatus] = useState("");
  // a link that leaps past the next chapter awaits explicit confirmation (chapter = 1-based ordinal)
  const [pendingJump, setPendingJump] = useState<{
    href: string;
    chapter: number;
  } | null>(null);
  const reporterRef = useRef<PositionReporter | null>(null);
  const preferenceSaverRef = useRef<ReaderPreferenceSaver | null>(null);
  const preferencesRef = useRef(preferences);
  const sectionAtomRef = useRef<number[]>([]);
  const marksRef = useRef<ReaderMark[]>([]);
  // Tap a name in the text: the cast known up to the reader's frontier, and where it appears on
  // each loaded page. Kept outside the EPUB DOM so positions and highlights are untouched.
  const [cast, setCast] = useState<GraphNode[]>([]);
  const sourceFile = useRef<File | null>(null);
  const [scenePage, setScenePage] = useState<{ result: LocatedScene; scope: string } | null>(null);
  const [nameCard, setNameCard] = useState<{ person: GraphNode; anchor: TapRect; calledAs: string; before: ReturnType<typeof pageAnchor> } | null>(null);
  const castRef = useRef<GraphNode[]>([]);
  const nameMatcherRef = useRef<NameMatcher>(buildNameMatcher([]));
  const nameDocsRef = useRef(new Map<Document, NameIndex>());
  const settingsMenu = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const stopListening = listenForReaderPress((event) => {
      const menu = settingsMenu.current;
      if (menu?.open && event.target instanceof Node && !menu.contains(event.target)) menu.open = false;
    });
    const onKey = (event: KeyboardEvent) => {
      const menu = settingsMenu.current;
      if (event.key !== "Escape" || event.defaultPrevented || !menu?.open
          || !(event.target instanceof Node) || !menu.contains(event.target)) return;
      menu.open = false;
      menu.querySelector("summary")?.focus();
    };
    window.addEventListener("keydown", onKey);
    return () => { stopListening(); window.removeEventListener("keydown", onKey); };
  }, []);
  const closeNameCard = useCallback(() => setNameCard(null), []);
  // The reader engine's own estimate of reading time left in this chapter, in minutes.
  const [minutesLeft, setMinutesLeft] = useState<number | null>(null);
  // Keys pressed while focus is inside the book page arrive here, since the page is an iframe.
  const shortcutRef = useRef<(event: KeyboardEvent) => void>(() => {});
  // A per-device choice, like the theme: some readers want the page completely plain.
  const [nameTapsOn, setNameTapsOn] = useState(() => {
    try {
      return localStorage.getItem("mothli.nameTaps") !== "off";
    } catch {
      return true;
    }
  });
  const changeNameTaps = (on: boolean) => {
    setNameTapsOn(on);
    if (!on) setNameCard(null);
    try {
      localStorage.setItem("mothli.nameTaps", on ? "on" : "off");
    } catch {
      /* optional preference */
    }
  };
  const localMarksRef = useRef<ReaderMark[]>([]);
  const hostedMarksRef = useRef(true);
  const lastAtomRef = useRef(0); // atom of the last accepted report (follows the reader backward)
  const maxAtomRef = useRef(0); // furthest atom ever accepted (returning there is never a jump)
  const allowJumpRef = useRef(false); // set by an explicit confirmation, spent by one relocation
  // The chapter counter as the server last said it: how many pieces of the book are finished,
  // so also the 0-based index of the first one that is not.
  const finishedRef = useRef(0);
  const manifestBmRef = useRef(0); // bookmark the current manifest labels were clamped at
  const positionEpochRef = useRef(0); // invalidates delayed reports from an earlier reading pass
  const positionVersionRef = useRef(0); // optimistic clock returned by the hosted merge protocol
  const positionReportingPausedRef = useRef(false); // the reset decision freezes old relocations
  const visibleRangeRef = useRef<Range | null>(null); // Foliate's exact current viewport anchor for TTS
  const [readFrontier, setReadFrontier] = useState<ReadFrontier | null>(null);
  const readReporterRef = useRef<ReadFrontierReporter | null>(null);
  const pagesReadRef = useRef<PagesRead | null>(null); // which pages Mothli may count as read
  const [mapped, setMapped] = useState(false); // the server keeps a read map for this book
  const mappedRef = useRef(false); // the same, for the page-turn handler
  const [readShare, setReadShare] = useState<Record<number, number>>({}); // by 0-based chapter index
  const [readOffer, setReadOffer] = useState<ReadOffer | null>(null);
  // A book with nothing read in it, opened here for the first time: ask once where the reader is.
  const [askStart, setAskStart] = useState(false);
  // The chapter counter as far as the reader's own word moved it ("I've read up to here", the
  // first-open question, the contents list). Chapters counted that way are not celebrated: the
  // "That's ... done!" and milestone notes are for reading. Infinity while such a word is on
  // its way, so a page report that lands first is quiet too.
  const toldThroughRef = useRef(-1);
  const lastSeenBookmark = useRef<number | null>(null);
  const bookIdNow = useRef(bookId);
  bookIdNow.current = bookId;
  // The Notebook shows a kept reply only while what it was written from still counts as read,
  // as the chat panel does: "I haven't read this" or "read it fresh" keeps it back (not deleted)
  // until those pages are read again, in this reading pass or a later one. Without the read map
  // nothing is known, and only the replies kept in this reading pass are shown, as before.
  const shownReplies = mapped
    ? keptReplies.filter((kept) => keptReplyShown(kept.reply, readShare)).map((kept) => kept.reply)
    : savedReplies;
  const keptBack = mapped ? keptReplies.length - shownReplies.length : 0;
  // Bumped as extraction catches up with chapters marked read, so the cast and recap refresh.
  const [memoryRefresh, setMemoryRefresh] = useState(0);
  const stopMemoryWatch = useRef<(() => void) | null>(null);
  useEffect(() => () => stopMemoryWatch.current?.(), [bookId]);
  // Bumped whenever the reader changes what counts as read by hand. The server shows or hides
  // earlier turns of the conversation by what is read, so the chat panel asks for it again.
  const [readVersion, setReadVersion] = useState(0);
  const refreshReadShare = useCallback(async () => {
    setReadVersion((version) => version + 1);
    try {
      const map = await api.readMap?.(bookId);
      if (map) setReadShare(Object.fromEntries(map.chapters.map((chapter) => [chapter.atom - 1, chapter.read])));
      // What counts as read decides which chapter titles the contents list may show.
      setManifest(await api.manifest(bookId));
    } catch {
      /* The contents list simply shows no read marks. */
    }
    try {
      // Saying chapters were read moves the chapter counter without a page turn: take the new
      // counter now, and refresh the cast and recap as those chapters are extracted.
      const fresh = await api.position(bookId);
      if (fresh.position_epoch === positionEpochRef.current) {
        toldThroughRef.current = fresh.bookmark;
        setPos((current) => (current ? { ...current, bookmark: fresh.bookmark,
                                          ingest_progress: fresh.ingest_progress } : current));
        stopMemoryWatch.current?.();
        stopMemoryWatch.current = watchMemory(bookId, fresh.bookmark, () => setMemoryRefresh((n) => n + 1));
      }
    } catch {
      /* The views catch up at the next page turn. */
    } finally {
      // Never left waiting: whatever the counter says now came from the reader's word.
      if (toldThroughRef.current === Infinity) toldThroughRef.current = lastSeenBookmark.current ?? -1;
    }
  }, [bookId]);
  /** Say chapters were read, by the read map's own route. The counter it moves is not celebrated. */
  const tellRead = useCallback(async (atoms: number[], source: "told" | "import" = "told") => {
    toldThroughRef.current = Infinity;
    try {
      await api.readChapters?.(bookId, atoms, true, source);
    } catch (error) {
      toldThroughRef.current = lastSeenBookmark.current ?? -1;
      throw error;
    }
  }, [bookId]);
  const markRead = useCallback(async (atom: number, read: boolean) => {
    // "I haven't read this": the conversation leaves the screen now, whether or not the chat
    // panel is open, and comes back from the server with only the turns it still shows.
    if (!read) askSessionRef.current?.hide();
    // Kept replies about this chapter leave the Notebook now too, not once the map is back.
    if (!read) setReadShare((shares) => (atom in shares ? { ...shares, [atom]: 0 } : shares));
    try {
      if (read) await tellRead([atom + 1]);
      else await api.readChapters?.(bookId, [atom + 1], read);
    } finally {
      await refreshReadShare();
    }
  }, [bookId, refreshReadShare, tellRead]);
  const answerOffer = useCallback(async (accept: boolean) => {
    const offer = readOffer;
    setReadOffer(null);
    if (!offer) return;
    try {
      // Declining is remembered on this device; the offer also ends once anything is read here.
      if (accept) await tellRead(offer.atoms, offer.kind === "skipped" ? "told" : "import");
      else if (offer.kind === "skipped") {
        // "I skipped them" is remembered for these chapters, so Mothli does not ask again.
        const key = `rc:skipped-declined:${bookId}`;
        const before: number[] = JSON.parse(localStorage.getItem(key) ?? "[]");
        localStorage.setItem(key, JSON.stringify([...new Set([...before, ...offer.atoms])]));
      } else localStorage.setItem(`rc:read-offer-declined:${bookId}`, "yes");
    } catch {
      /* Storage or the network failed; the reader can still use "I've read this" in contents. */
    }
    if (accept) await refreshReadShare();
  }, [bookId, readOffer, refreshReadShare, tellRead]);
  const readAnchorRef = useRef<((edge: "start" | "end") => ReturnType<typeof pageAnchor>) | null>(null);

  const prepareReadContext = useCallback(async () => {
    if (positionReportingPausedRef.current) throw new Error("Finish changing the reading pass first.");
    await reporterRef.current?.flushAndWait();
    const anchor = readAnchorRef.current?.("end");
    if (anchor) readReporterRef.current?.schedule(anchor);
    await readReporterRef.current?.flush();
    try {
      // The reader is asking about the page in front of them, so it counts as read now.
      await pagesReadRef.current?.confirmCurrent();
    } catch {
      /* The page could not be placed in the book; Mothli answers from what it already has. */
    }
    try {
      const point = await api.readFrontier(bookId);
      if (point && point.position_epoch !== positionEpochRef.current)
        throw new Error("Your reading pass changed. Reload before continuing.");
      return point;
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return null;
      throw error;
    }
  }, [bookId]);

  const report = useCallback(
    (cfi: string, offset: number, completedChapter: number) => {
      if (!positionReportingPausedRef.current) {
        reporterRef.current?.schedule(cfi, offset, completedChapter, positionEpochRef.current);
      }
    },
    [],
  );

  const changePreferences = useCallback(
    (next: ReaderPreferences) => {
      const normalized = normalizeReaderPreferences(next);
      preferencesRef.current = normalized;
      setPreferences(normalized);
      cacheReaderPreferences(bookId, normalized);
      if (viewRef.current)
      {
        applyReaderPreferences(viewRef.current.renderer, normalized);
        viewRef.current.renderer.setAttribute("max-column-count", "2"); // a two-page spread whenever there is room
      }
      preferenceSaverRef.current?.schedule(normalized);
    },
    [bookId],
  );

  const publishMarks = useCallback((next: ReaderMark[]) => {
    marksRef.current = next;
    setMarks(next);
  }, []);

  // un-inert the .reader-grid children SYNCHRONOUSLY inside a full-screen leaf's close handler, before
  // it unmounts, so the leaf's focus-restore lands on the (now focusable) opener not <body> (a11y
  // pass-2, WCAG 2.4.3). Execution order — not effect order — is the guarantee; a reactive effect
  // re-runs too late across the ReaderPage->leaf unmount boundary. Shared by the hero and the codex.
  const unInertGrid = useCallback(() => {
    const grid = gridRef.current;
    if (grid)
      for (const child of Array.from(grid.children))
        (child as HTMLElement).inert = false;
  }, []);

  // Returning readers can catch up without an automatic modal interrupting their book.
  const { welcomeBack, dismiss, forget } = useWelcomeBack(
    bookId,
    pos?.bookmark ?? null,
  );

  useEffect(() => {
    let dead = false;
    const owner = activeOfflineOwner();
    setReaderReady(false);
    setFinishCandidate(null);
    setFatal(null);
    setStuck(null);
    openingStageRef.current = "fetching";
    let openingError: string | null = null;
    const noteOpeningError = (event: ErrorEvent | PromiseRejectionEvent) => {
      const reason = "reason" in event ? event.reason : event.error ?? event.message;
      openingError = String(reason instanceof Error ? reason.message : reason ?? "").slice(0, 160) || null;
    };
    window.addEventListener("error", noteOpeningError);
    window.addEventListener("unhandledrejection", noteOpeningError);
    const stopWatching = () => {
      window.clearTimeout(openingWatch);
      window.removeEventListener("error", noteOpeningError);
      window.removeEventListener("unhandledrejection", noteOpeningError);
    };
    const openingWatch = window.setTimeout(() => {
      if (!dead) setStuck({ stage: openingStageRef.current, error: openingError });
    }, OPENING_PATIENCE_MS);
    setReadFrontier(null);
    readAnchorRef.current = null;
    let pageContextDisabled = false;
    const publishFrontier = (point: ReadFrontier | null) => {
      if (dead || !point || point.position_epoch !== positionEpochRef.current) return;
      setReadFrontier((previous) => !previous || previous.position_epoch !== point.position_epoch
        || point.atom > previous.atom || (point.atom === previous.atom && point.offset >= previous.offset)
        ? point : previous);
    };
    const readReporter = new ReadFrontierReporter(async (anchor) => {
      if (dead || pageContextDisabled || anchor.position_epoch !== positionEpochRef.current) return null;
      try {
        // The exact source endpoint deliberately rejects an anchor whose chapter has
        // not been admitted by /position yet. Its debounce is shorter than position's.
        await reporterRef.current?.flushAndWait();
        if (dead || anchor.position_epoch !== positionEpochRef.current) return null;
        const point = await api.readFrontier(bookId, anchor);
        publishFrontier(point);
        return point;
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) { pageContextDisabled = true; return null; }
        throw error;
      }
    });
    readReporterRef.current = readReporter;
    let mapOff = false;
    const pagesRead = new PagesRead(async (start, end, skimmed) => {
      // A page stayed on long enough to read is a reading day. Opening a book, turning pages
      // quickly, or saying chapters were read elsewhere is not.
      if (!dead && !skimmed) setStreak(recordReadingDay());
      if (dead || mapOff || !api.readPage || start.position_epoch !== positionEpochRef.current) return;
      try {
        const point = await api.readPage(bookId, start, end, skimmed);
        // The page now counts as read: its chapter is at least part read. The full map is asked
        // for only when the reader changes what is read by hand; this keeps a reply kept from
        // this page in the Notebook (and the contents list) without asking again per page.
        if (!dead && !skimmed && point && start.position_epoch === positionEpochRef.current) {
          setReadShare((shares) => {
            const touched = [start.atom - 1, end.atom - 1].filter((index) => index in shares && !(shares[index] > 0));
            return touched.length ? { ...shares, ...Object.fromEntries(touched.map((index) => [index, 0.0001])) } : shares;
          });
        }
        // Settled on a page with chapters gone past before it: ask once whether they were read.
        const skipped = point?.skipped;
        if (!dead && skipped) {
          let declined: number[] = [];
          try {
            declined = JSON.parse(localStorage.getItem(`rc:skipped-declined:${bookId}`) ?? "[]");
          } catch {
            /* no storage: ask */
          }
          const open = skipped.atoms.filter((atom) => !declined.includes(atom));
          if (open.length === skipped.atoms.length) {
            setReadOffer((current) => current ?? {
              kind: "skipped", sources: [], finished_on: null, chapter: null,
              atoms: skipped.atoms, chapters: skipped.chapters, skimmed: skipped.skimmed });
          }
        }
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) mapOff = true;
        else throw error;
      }
    });
    pagesReadRef.current = pagesRead;
    setMapped(false);
    mappedRef.current = false;
    setReadOffer(null);
    setAskStart(false);
    // Known before the book opens: with the map, landing where the reader left off is not a leap.
    const mapProbe = api.readMap?.(bookId)?.then(async (map) => {
      if (dead) return;
      mappedRef.current = true;
      setMapped(true);
      setReadShare(Object.fromEntries(map.chapters.map((chapter) => [chapter.atom - 1, chapter.read])));
      let declined = false;
      let asked = false;
      try {
        declined = localStorage.getItem(`rc:read-offer-declined:${bookId}`) === "yes";
        asked = localStorage.getItem(startingPlaceKey(bookId)) === "yes";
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
      if (offer) setReadOffer(offer);
      // Nothing read here yet and never asked: has the reader started this book elsewhere? Once
      // anything is read the map says so, on every device, and the question is not asked.
      else if (!asked && map.chapters.every((chapter) => !(chapter.read > 0))) setAskStart(true);
    }).catch(() => {});
    let disposeHistory = () => {};
    let disposeMotion = () => {};
    const download = new AbortController();
    let ownedView: FoliateView | null = null;
    let ownedBook: { destroy?: () => void } | null = null;
    let initializing = true;
    const releaseBook = () => {
      disposeHistory();
      disposeMotion();
      // A partially initialized paginator has no current document yet. Its destroy method may
      // reject that state; removal and EPUB object-URL cleanup must still happen.
      try {
        (ownedView as { close?: () => void } | null)?.close?.();
      } catch {
        /* teardown only */
      }
      ownedView?.remove();
      ownedView = null;
      ownedBook?.destroy?.();
      ownedBook = null;
    };
    const clientId = positionClientId();
    const preferenceSaver = new ReaderPreferenceSaver(
      async (pending) => {
        try {
          const { preference_version: _version, ...body } = pending;
          const saved = normalizeReaderPreferences(
            await api.putReaderPreferences(bookId, body),
          );
          if (!dead) {
            preferencesRef.current = saved;
            setPreferences(saved);
            cacheReaderPreferences(bookId, saved);
          }
        } catch (error) {
          // Local mode predates the hosted preference route; its constrained cache remains durable.
          if (error instanceof ApiError && error.status === 404) return;
          throw error;
        }
      },
      350,
      (status) => {
        if (!dead) setPreferenceStatus(status);
      },
    );
    preferenceSaverRef.current = preferenceSaver;
    const normalizePosition = (saved: Position | PutPosition): PutPosition => ({
      ...saved,
      bookmark: saved.bookmark,
      current_chapter:
        "current_chapter" in saved ? saved.current_chapter : saved.bookmark + 1,
      chapter_progress:
        "chapter_progress" in saved ? saved.chapter_progress : 0,
      position_epoch: saved.position_epoch,
    });
    type Delivered = "saved" | "kept" | "conflict" | "queued" | undefined;
    const putReport = async (
      cfi: string, offset: number, completedChapter: number, requestEpoch: number, again = true,
    ): Promise<Delivered> => {
        if (activeOfflineOwner() !== owner || requestEpoch !== positionEpochRef.current)
          return "conflict";
        const baseVersion = positionVersionRef.current;
        try {
          const p = await api.putPosition(
            bookId,
            cfi,
            offset,
            completedChapter,
            requestEpoch,
            baseVersion,
            clientId,
            nextPositionClientSequence(),
          );
          if (dead || activeOfflineOwner() !== owner || p.position_epoch !== positionEpochRef.current) return;
          positionVersionRef.current = p.position_version ?? baseVersion + 1;
          setPos((current) =>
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
          if (!p.queued && p.bookmark > manifestBmRef.current) {
            const fresh = await api.manifest(bookId);
            manifestBmRef.current = p.bookmark;
            if (!dead) setManifest(fresh);
            try {
              const freshMarks = hostedMarksRef.current
                ? (await api.readerMarks(bookId)).marks
                : visibleReaderMarks(localMarksRef.current, p.bookmark);
              if (!dead) publishMarks(freshMarks);
            } catch {
              if (!dead)
                setMarksStatus(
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
          if (error instanceof ApiError && error.status === 409) {
            if (dead || activeOfflineOwner() !== owner) return "conflict";
            const canonical = await api.position(bookId);
            if (!dead && activeOfflineOwner() === owner) {
              if (canonical.position_epoch !== requestEpoch) {
                reporter.cancel();
                // A stale renderer belongs to the old pass. Reopen from canonical position before
                // permitting a new epoch, rather than relabeling its queued old-page reports.
                setLoadAttempt((attempt) => attempt + 1);
              }
              positionEpochRef.current = canonical.position_epoch;
              positionVersionRef.current = canonical.position_version ?? 0;
              setPos(normalizePosition(canonical));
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
      (state) => {
        if (!dead) setSyncState(state);
      },
      (error) =>
        !(error instanceof ApiError) ||
        error.status === 429 ||
        error.status >= 500,
    );
    reporterRef.current = reporter;
    const retainPosition = (pending: Readonly<PendingPosition>) => {
      if (activeOfflineOwner() !== owner || pending.positionEpoch !== positionEpochRef.current) return;
      queuePosition(bookId, `/api/books/${bookId}/position`, {
        cfi: pending.cfi,
        offset: pending.offset,
        completed_chapter: pending.completedChapter,
        position_epoch: pending.positionEpoch,
        base_version: positionVersionRef.current,
        client_id: clientId,
        client_sequence: nextPositionClientSequence(),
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
    const reconcileOffline = (event: Event) => {
      const detail = (
        event as CustomEvent<{ bookId?: string; failed?: boolean }>
      ).detail;
      if (detail?.bookId !== bookId) return;
      void Promise.all([
        api.position(bookId),
        api.readerMarks(bookId),
        api.manifest(bookId),
      ])
        .then(([fresh, readerMarks, freshManifest]) => {
          if (dead || activeOfflineOwner() !== owner) return;
          if (fresh.position_epoch !== positionEpochRef.current) {
            reporter.cancel();
            setLoadAttempt((attempt) => attempt + 1);
          }
          positionEpochRef.current = fresh.position_epoch;
          positionVersionRef.current =
            fresh.position_version ?? positionVersionRef.current;
          setPos(normalizePosition(fresh));
          publishMarks(readerMarks.marks);
          manifestBmRef.current = fresh.bookmark;
          setManifest(freshManifest);
          setMarksStatus(
            detail.failed
              ? "an offline change could not be applied"
              : "offline changes synced",
          );
        })
        .catch(() => {});
    };
    window.addEventListener("pagehide", flush);
    window.addEventListener("online", retry);
    window.addEventListener("litlet:offline-sync", reconcileOffline);

    (async () => {
      try {
        const [
          loadedManifest,
          books,
          saved,
          remotePreferences,
          remoteMarks,
          [{ makeBook }, { Overlayer }],
          file,
        ] = await Promise.all([
          api.manifest(bookId),
          api.books(),
          api.position(bookId),
          api.readerPreferences(bookId).catch((error) => {
            if (error instanceof ApiError && error.status === 404)
              return preferencesRef.current;
            throw error;
          }),
          api.readerMarks(bookId).then(
            (value) => ({ status: "fulfilled" as const, value }),
            (reason: unknown) => ({ status: "rejected" as const, reason }),
          ),
          Promise.all([
            import("../vendor/foliate-js/view.js"),
            import("../vendor/foliate-js/overlayer.js"),
          ]),
          fetch(api.epubUrl(bookId), { signal: download.signal }).then(
            async (response) => {
              if (!response.ok)
                throw new ApiError(
                  "its pages didn’t arrive. Check your connection and try again.",
                  response.status,
                );
              return new File([await response.blob()], "book.epub", {
                type: "application/epub+zip",
              });
            },
          ),
        ]);
        if (dead) return;
        const m = {
          ...loadedManifest,
          atoms: loadedManifest.atoms.map((atom) =>
            typeof atom.href === "string" ? atom : { ...atom, href: "" },
          ),
        };
        // The book's own type and layout, in the app's light or dark (one choice for the whole app).
        const loadedPreferences = withAppTheme(normalizeReaderPreferences(remotePreferences));
        let loadedMarks: ReaderMark[];
        if (remoteMarks.status === "fulfilled") {
          loadedMarks = remoteMarks.value.marks;
          hostedMarksRef.current = true;
        } else {
          const error = remoteMarks.reason;
          if (error instanceof ApiError && error.status === 404) {
            hostedMarksRef.current = false;
            localMarksRef.current = readLocalReaderMarks(bookId);
            loadedMarks = visibleReaderMarks(
              localMarksRef.current,
              saved.bookmark,
            );
          } else {
            hostedMarksRef.current = true;
            loadedMarks = [];
            setMarksStatus("marks are temporarily unavailable");
          }
        }
        publishMarks(loadedMarks);
        preferencesRef.current = loadedPreferences;
        setPreferences(loadedPreferences);
        cacheReaderPreferences(bookId, loadedPreferences);
        setManifest(m);
        manifestBmRef.current = saved.bookmark;
        positionEpochRef.current = saved.position_epoch ?? 0;
        void api.readFrontier(bookId).then(publishFrontier).catch(() => {});
        positionVersionRef.current = saved.position_version ?? 0;
        setTitle(books.find((b) => b.book_id === bookId)?.title ?? bookId);
        // seed the companion with the SAVED position so a resumed session shows the memory
        // immediately (the ribbon/recap must not claim "nothing read" until the first page turn);
        // the guard seeds the same way: the reader stands in atom[bookmark] (0-based)
        setPos({
          bookmark: saved.bookmark,
          current_chapter: saved.bookmark + 1,
          chapter_progress: 0,
          position_epoch: saved.position_epoch ?? 0,
        });
        lastAtomRef.current = saved.bookmark;
        maxAtomRef.current = saved.bookmark;
        finishedRef.current = saved.bookmark;
        setCurrentAtom(saved.bookmark);

        openingStageRef.current = "unpacking";
        sourceFile.current = file;
        const book = await makeBook(file);
        ownedBook = book as { destroy?: () => void };
        if (dead) return;
        const view = document.createElement("foliate-view") as FoliateView;
        ownedView = view;
        holder.current?.replaceChildren(view);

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
        sectionAtomRef.current = sectionAtom;
        setToc(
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
          for (const mark of marksRef.current) {
            if (mark.kind === "highlight")
              void view.addAnnotation(annotationFor(mark));
          }
        });
        view.addEventListener("load", (event) => {
          const { doc, index } = (
            event as CustomEvent<{ doc: Document; index: number }>
          ).detail;
          doc.addEventListener("pointerdown", () => {
            if (!dead) reportReaderPagePress(view);
          }, true);
          const captureSelection = () => {
            if (dead) return;
            const selected = doc.getSelection();
            if (!selected || selected.rangeCount !== 1 || selected.isCollapsed) {
              setReaderSelection(null);
              return;
            }
            const atom = sectionAtom[index] ?? -1;
            if (atom < 0) return;
            const text = selected
              .toString()
              .replace(/\s+/g, " ")
              .trim()
              .slice(0, 2000);
            if (!text) return;
            const cfi = view.getCFI(index, selected.getRangeAt(0).cloneRange());
            setReaderSelection({
              anchor: {
                cfi,
                atom: atom + 1,
                quote: { exact: text, prefix: "", suffix: "" },
              },
              text,
            });
          };
          doc.addEventListener("pointerup", captureSelection);
          doc.addEventListener("keyup", (event) => {
            if (event.key === "Shift" || event.shiftKey) captureSelection();
          });
          doc.addEventListener("keydown", (event) => {
            if (dead) return;
            if (event.key === "Escape") reportReaderPagePress(view);
            shortcutRef.current(event);
          });
          for (const known of [...nameDocsRef.current.keys()])
            if (!known.defaultView) nameDocsRef.current.delete(known);
          nameDocsRef.current.set(doc, markNames(doc, nameMatcherRef.current));
          doc.addEventListener("click", (event) => {
            if (dead) return;
            const selected = doc.getSelection();
            if (selected && !selected.isCollapsed) return;
            const names = nameDocsRef.current.get(doc);
            if (!names) return;
            const hit = nameAtPoint(doc, names, event.clientX, event.clientY);
            const person = hit && castRef.current.find((item) => item.entity_id === hit.entityId);
            if (!hit || !person) return;
            event.preventDefault();
            const atom = atomAtRange(m.atoms, bookSections[index]?.id ?? "", hit.range, "start") ?? sectionAtom[index];
            const before = atom == null || atom < 0 ? null
              : pageAnchor(hit.range, atom, view.getCFI(index, hit.range), positionEpochRef.current);
            setReaderSelection(null);
            setNameCard({ person, before, anchor: rectInTopWindow(hit.range), calledAs: hit.range.toString().replace(/\s+/g, " ").trim() });
          });
        });

        let displayedCfi: string | undefined;
        view.addEventListener("relocate", (e) => {
          if (dead) return;
          pagesRead.leave(); // the page that was on screen is gone, however the reader left it
          setFinishCandidate(null);
          const d = (e as CustomEvent).detail as {
            cfi?: string;
            range?: Range;
            section?: { current: number };
            time?: { section?: number };
          };
          // On touchend the paginator snaps to its current page and can announce the very
          // same position again after the character card has opened.
          if (d.cfi !== displayedCfi) setNameCard(null);
          displayedCfi = d.cfi;
          const idx = d.section?.current;
          if (d.cfi == null || idx == null) return;
          let atom = d.range ? atomAtRange(m.atoms, bookSections[idx]?.id ?? "", d.range, "start")
            ?? sectionAtom[idx] ?? -1 : sectionAtom[idx] ?? -1;
          // A chapter that begins partway down a page shares that page with the last lines of the
          // one before. When that one is already finished, the page is where the next chapter
          // starts, however often it is laid out again or the book reopened (2026-11-20: "take
          // me to chapter 31" said "Chapter 30, about 11 minutes left"). It claims nothing new:
          // the chapters before it are finished already.
          const finished = finishedRef.current;
          if (d.range && atom >= 0 && atom < finished) {
            const end = atomAtRange(m.atoms, bookSections[idx]?.id ?? "", d.range, "end");
            if (end != null && end >= finished) atom = finished;
          }
          // Front/back matter, in a file of its own or ahead of chapter one in that chapter's file:
          // report nothing, never guess. It is not a place in the book, so the reader's place,
          // the page the book reopens on and "where you stopped" stay with the last chapter page.
          if (atom < 0) return;
          visibleRangeRef.current = d.range?.cloneRange() ?? null;
          const verdict = admitRelocation(
            atom,
            lastAtomRef.current,
            maxAtomRef.current,
            allowJumpRef.current,
            mappedRef.current,
          );
          if (!verdict.admit) return; // a far landing without explicit confirmation never reports
          if (verdict.spendToken) allowJumpRef.current = false;
          lastAtomRef.current = atom;
          maxAtomRef.current = Math.max(maxAtomRef.current, atom);
          setCurrentAtom(atom);
          setCurrentAnchor({ cfi: d.cfi, atom: atom + 1 });
          setMinutesLeft(typeof d.time?.section === "number" ? d.time.section : null);
          if (d.range) saveLastPassage(activeOfflineOwner(), bookId, d.range.toString());
          if (d.range) {
            const readRange = d.range.cloneRange();
            const cfi = d.cfi;
            readAnchorRef.current = (edge) => {
              if (positionReportingPausedRef.current || dead) return null;
              const exactAtom = atomAtRange(m.atoms, bookSections[idx]?.id ?? "", readRange, edge);
              // A page of a piece in no chapter (a cover, Project Gutenberg's own page) reports
              // nothing, like a page ahead of chapter one in that chapter's file (6ab).
              return exactAtom === null || exactAtom < 0 || chapterNumber(m.atoms, exactAtom) === null ? null
                : pageAnchor(readRange, exactAtom, cfi, positionEpochRef.current, edge);
            };
            const anchor = readAnchorRef.current("start");
            if (anchor) readReporter.schedule(anchor);
            const { page: shownPage, pages: shownPages } = view.renderer;
            pagesRead.show(anchor, readAnchorRef.current("end"),
              readRange.toString().split(/\s+/u).filter(Boolean).length,
              typeof shownPage === "number" && typeof shownPages === "number"
                ? { section: idx, page: shownPage, pages: shownPages } : null);
          }
          const r = view.renderer;
          const page = r.page ?? 1;
          const pages = r.pages ?? 1;
          const finalOffset = finalPageOffset(
            m.atoms,
            m.mode,
            atom,
            page,
            pages,
          );
          if (finalOffset !== null && !positionReportingPausedRef.current)
            setFinishCandidate({ cfi: d.cfi, offset: finalOffset });
          const offset = offsetForAtom(m.atoms, atom, page, pages);
          // Entering atom N proves only atoms 0..N-1 complete. Even the last visible page remains
          // inside its atom, so claiming atom+1 here could unlock spoilers before the next section.
          if (offset != null) report(d.cfi, offset, atom);
        });

        // in-book links (the front-matter ToC links EVERY chapter): a leap past the next chapter
        // must be a deliberate act, because the bookmark it would set cannot be lowered again
        view.addEventListener("link", (e) => {
          const le = e as CustomEvent<{ href: string }>;
          const exact = m.atoms.findIndex((candidate) => candidate.href === le.detail.href);
          const target = exact >= 0 ? exact : sectionAtom[sectionIndexOf(le.detail.href)] ?? -1;
          if (jumpsAhead(target, lastAtomRef.current, maxAtomRef.current)) {
            e.preventDefault();
            setPendingJump({ href: le.detail.href, chapter: target + 1 });
          }
        });

        openingStageRef.current = "opening";
        await view.open(book);
        if (dead) return;
        disposeMotion = bindReaderMotion(view.renderer);
        openingStageRef.current = "marks";
        for (const mark of marksRef.current) {
          if (mark.kind === "highlight")
            await view.addAnnotation(annotationFor(mark));
          if (dead) return;
        }
        const updateHistory = () =>
          setHistoryState({
            back: view.history.canGoBack,
            forward: view.history.canGoForward,
          });
        view.history.addEventListener("index-change", updateHistory);
        disposeHistory = () =>
          view.history.removeEventListener("index-change", updateHistory);
        // Set both iframe typography and paginator geometry before the first section is initialized,
        // so remote preferences never cause a visible post-render reflow on resume.
        applyReaderPreferences(view.renderer, loadedPreferences);
        view.renderer.setAttribute("max-column-count", "2"); // a two-page spread whenever there is room
        // The engine drops to one page whenever the book area is taller than wide, even on a big
        // window. Spread by width instead: two pages once there is room for two readable columns.
        const syncSpread = () => {
          const width = holder.current?.clientWidth ?? 0;
          view.renderer.setAttribute("max-column-count-portrait", width >= 900 ? "2" : "1");
        };
        syncSpread();
        const spreadObserver = typeof ResizeObserver === "function" ? new ResizeObserver(syncSpread) : null;
        if (holder.current) spreadObserver?.observe(holder.current);
        const disposeReaderMotion = disposeMotion;
        disposeMotion = () => {
          disposeReaderMotion();
          spreadObserver?.disconnect();
        };
        // Older imports may have a completed-chapter bookmark without a CFI. Resume at the next
        // unread atom only when the whole-spine map validates its file; never guess a spine index.
        // The map only decides whether to ask where the reader is up to; it never holds the book shut.
        openingStageRef.current = "map";
        await Promise.race([mapProbe, new Promise((resolve) => window.setTimeout(resolve, 5000))]);
        openingStageRef.current = "placing";
        const exactSpot = saved.cfi && !fromChapterStartRef.current ? saved.cfi : null;
        fromChapterStartRef.current = false;
        if (exactSpot) await view.init({ lastLocation: exactSpot });
        else {
          const atomIndex =
            Number.isSafeInteger(saved.bookmark) && saved.bookmark > 0
              ? Math.min(saved.bookmark, m.atoms.length - 1)
              : -1;
          const href = m.atoms[atomIndex]?.href;
          const externalHref = /^(?:[a-z][a-z\d+.-]*:|\/\/)/i;
          const section =
            href && !externalHref.test(href)
              ? sectionAtom.findIndex(
                  (mappedAtom) =>
                    mappedAtom >= 0 &&
                    (mappedAtom === atomIndex ||
                      (m.mode === "anchor-driven" &&
                        normalizeHref(m.atoms[mappedAtom].href) ===
                          normalizeHref(href))),
                )
              : -1;
          const sectionHref = bookSections[section]?.id;
          const fragment = href?.includes("#")
            ? href.slice(href.indexOf("#"))
            : "";
          const target =
            sectionHref && !externalHref.test(sectionHref)
              ? `${sectionHref.split("#")[0]}${fragment}`
              : 0;
          await view.goTo(target);
        }
        if (dead) return;
        viewRef.current = view;
        stopWatching();
        setStuck(null);
        setReaderReady(true);
        updateHistory();
      } catch (e) {
        stopWatching();
        download.abort();
        releaseBook();
        // Not on this reader's shelf (removed, or never theirs): the kind line, not the error.
        if (!dead && e instanceof ApiError && e.status === 404) setGone(true);
        else if (!dead) setFatal(e instanceof Error ? e.message : String(e));
      } finally {
        initializing = false;
        if (dead) releaseBook();
      }
    })();
    return () => {
      pagesRead.leave(); // closing the book: the page on screen counts if it was read
      if (pagesReadRef.current === pagesRead) pagesReadRef.current = null;
      dead = true;
      readReporter.dispose();
      if (readReporterRef.current === readReporter) readReporterRef.current = null;
      readAnchorRef.current = null;
      stopWatching();
      download.abort();
      window.removeEventListener("pagehide", flush);
      window.removeEventListener("online", retry);
      window.removeEventListener("litlet:offline-sync", reconcileOffline);
      // Persist before disposal, including a Finish book affirmation waiting behind a live PUT.
      // Replay follows that PUT's acknowledgment so the old request cannot overwrite a newer CFI.
      void reporter.drainAndDispose(retainPosition).then(() => {
        if (activeOfflineOwner() === owner) return flushOfflineMutations();
      }).catch(() => {});
      if (reporterRef.current === reporter) reporterRef.current = null;
      preferenceSaver.drainAndDispose();
      if (preferenceSaverRef.current === preferenceSaver) preferenceSaverRef.current = null;
      const closingView = ownedView;
      if (!initializing) releaseBook();
      if (viewRef.current === closingView) {
        viewRef.current = null; // the keyboard/page-nav handlers must never drive a dead book's view
        visibleRangeRef.current = null;
      }
    };
  }, [bookId, publishMarks, report, loadAttempt]);

  // while a full-screen leaf (hero or graph) is open, mark everything behind the scrim inert — so
  // aria-modal is honest: the background is neither tabbable nor exposed to AT (belt to the focus trap)
  const modalOpen =
    (compactShell && askOpen) || selectionAssist != null;
  // inert everything behind an open full-screen leaf (hero/graph). The close-time un-inert timing is
  // handled synchronously in each leaf's onClose (below) — a reactive effect re-runs too late for the
  // leaf's focus-restore (a11y pass-2, WCAG 2.4.3).
  useEffect(() => {
    const grid = gridRef.current;
    if (!grid) return;
    for (const child of Array.from(grid.children)) {
      if (!child.classList.contains("hero-scrim"))
        (child as HTMLElement).inert = child.classList.contains("mothli-panel") ? selectionAssist != null : modalOpen;
    }
  }, [modalOpen]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (scenePage || pendingJump || startOverOpen) return; // the confirm dialog owns the keyboard while open
      // don't hijack arrows when focus is in a control/region where arrows have their own meaning
      if (arrowPagingBlocked(e.target)) return;
      shortcutRef.current(e);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pendingJump, startOverOpen, scenePage]);

  const startNewPass = useCallback(async (fresh = false) => {
    if (startOverBusy) return;
    setStartOverBusy(true);
    setStartOverError(null);
    reporterRef.current?.cancel();
    try {
      const reset = fresh
        ? await api.resetPosition(bookId, positionEpochRef.current, true)
        : await api.resetPosition(bookId, positionEpochRef.current);
      askSessionRef.current?.abandon(); // a new reading pass: a reply in flight is never shown
      askSessionRef.current = null;
      setSourceReturn(null);
      setAskOpen(false);
      setInitialAction(null);
      positionEpochRef.current = reset.position_epoch;
      // "Read it fresh" empties the read map, "read again" keeps it: until the server says which,
      // nothing counts as read (replies kept earlier wait in the Notebook), then its map stands.
      setReadShare((shares) => Object.fromEntries(Object.keys(shares).map((index) => [index, 0])));
      void api.readMap?.(bookId)?.then((map) => {
        if (positionEpochRef.current === reset.position_epoch)
          setReadShare(Object.fromEntries(map.chapters.map((chapter) => [chapter.atom - 1, chapter.read])));
      }).catch(() => {});
      setReadFrontier(null);
      readAnchorRef.current = null;
      positionVersionRef.current =
        reset.position_version ?? positionVersionRef.current + 1;
      lastAtomRef.current = 0;
      maxAtomRef.current = 0;
      setCurrentAtom(0);
      setReaderSelection(null);
      manifestBmRef.current = 0;
      allowJumpRef.current = false;
      setPendingJump(null);
      toldThroughRef.current = -1;
      forget();
      forgetLastPassage(activeOfflineOwner(), bookId);
      setPos({
        bookmark: 0,
        current_chapter: 1,
        chapter_progress: 0,
        position_epoch: reset.position_epoch,
      });
      const followups = await Promise.allSettled([
        api.manifest(bookId).then(setManifest),
        hostedMarksRef.current
          ? api.readerMarks(bookId).then((value) => publishMarks(value.marks))
          : Promise.resolve(
              publishMarks(visibleReaderMarks(localMarksRef.current, 0)),
            ),
        viewRef.current?.goTo(0) ?? Promise.resolve(),
      ]);
      for (const result of followups) {
        if (result.status === "rejected")
          console.error("new-pass view refresh failed", result.reason);
      }
      positionReportingPausedRef.current = false;
      setSyncState("saved");
      setStartOverOpen(false);
    } catch (error) {
      setStartOverError(error instanceof Error ? error.message : String(error));
    } finally {
      setStartOverBusy(false);
    }
  }, [bookId, forget, publishMarks, startOverBusy]);

  const followJumpRead = async () => {
    // The reader's own word that everything before the chapter they are jumping to is read.
    if (!pendingJump) return;
    const before = Array.from({ length: pendingJump.chapter - 1 }, (_, index) => index + 1);
    try {
      if (before.length) await tellRead(before);
    } catch {
      /* The jump still happens; Mothli simply does not learn the earlier chapters. */
    }
    await followJump();
    if (before.length) void refreshReadShare();
  };

  // The first-open question's chapters: every piece that is one of the book's own chapters.
  const startingChapters: StartingChapter[] = manifest
    ? manifest.atoms.flatMap((_, index) => {
        const number = chapterNumber(manifest.atoms, index);
        return number == null ? [] : [{ index, number, before: chaptersFinished(manifest.atoms, index) }];
      })
    : [];
  const closeStartingPlace = () => {
    setAskStart(false);
    try {
      localStorage.setItem(startingPlaceKey(bookId), "yes");
    } catch {
      /* No storage: the question goes once anything is read. */
    }
  };
  const chooseStartingPlace = async (choice: StartingChapter) => {
    // The same word as "I've read up to here": every piece before the chosen chapter is read.
    const before = Array.from({ length: choice.index }, (_, index) => index + 1);
    if (before.length) await tellRead(before);
    // Every chapter before the chosen one is finished now: known before the page lands.
    finishedRef.current = Math.max(finishedRef.current, choice.index);
    closeStartingPlace();
    const view = viewRef.current;
    const tocHref = findTocHref(toc, choice.index);
    const section = sectionAtomRef.current.indexOf(choice.index);
    const target = tocHref ?? (section >= 0 ? section : null);
    if (view && target != null) {
      allowJumpRef.current = true;
      try {
        await view.goTo(target);
      } catch {
        /* The chapters are counted; the reader can open the chapter from the contents. */
      } finally {
        allowJumpRef.current = false;
      }
    }
    if (before.length) void refreshReadShare();
  };

  const followJump = async () => {
    if (!pendingJump || !viewRef.current) return;
    allowJumpRef.current = true;
    const { href } = pendingJump;
    setPendingJump(null);
    try {
      await viewRef.current.goTo(href);
    } finally {
      // the landing relocate is dispatched inside the goTo promise chain; anything still unspent
      // here is a leak (a failed goTo must not leave a token for an unrelated far drift)
      allowJumpRef.current = false;
    }
  };

  const navigateToToc = useCallback((item: ReaderTocItem) => {
    if (!item.href || !viewRef.current) return;
    const target = item.atom ?? -1;
    if (jumpsAhead(target, lastAtomRef.current, maxAtomRef.current)) {
      setPendingJump({ href: item.href, chapter: target + 1 });
      return;
    }
    void viewRef.current.goTo(item.href);
  }, []);

  const searchGeneration = useRef(0);
  const searchReadPages = useCallback(
    async (query: string): Promise<ReaderSearchResult[]> => {
      const view = viewRef.current;
      if (!view) return [];
      const generation = ++searchGeneration.current;
      const epoch = positionEpochRef.current;
      const current = () =>
        generation === searchGeneration.current &&
        viewRef.current === view &&
        positionEpochRef.current === epoch;
      const completed = pos?.bookmark ?? 0;
      const results: ReaderSearchResult[] = [];
      const seen = new Set<string>();
      const include = async (candidate: {
        cfi: string;
        excerpt: ReaderSearchExcerpt;
      }) => {
        const tocItem = await view.getTOCItemOf(candidate.cfi);
        if (!current()) return;
        const section = view.resolveNavigation(candidate.cfi)?.index ?? -1;
        const tocAtom = tocAtomForHref(toc, tocItem?.href);
        const atom =
          tocAtom ??
          (manifest?.mode === "anchor-driven"
            ? -1
            : (sectionAtomRef.current[section] ?? -1));
        if (
          atom >= 0 &&
          atom < completed &&
          results.length < 100 &&
          !seen.has(candidate.cfi)
        ) {
          seen.add(candidate.cfi);
          results.push({ ...candidate, atom });
        }
      };
      try {
        // Do not download, parse, and scan the unread spine just to discard its results. Shared-file
        // (anchor-driven) chapters still use the per-result frontier check below.
        for (let index = 0; index < sectionAtomRef.current.length; index += 1) {
          const atom = sectionAtomRef.current[index];
          if (atom < 0 || atom >= completed) continue;
          if (!current() || results.length >= 100) break;
          for await (const result of view.search({
            query,
            index,
            // The results list owns highlighting. Suppress raw engine annotations, including matches
            // in an unread fragment of an otherwise eligible shared-file chapter.
            draw: () =>
              document.createElementNS("http://www.w3.org/2000/svg", "g"),
          })) {
            if (!current()) break;
            if (typeof result === "string") continue;
            if (result.cfi && result.excerpt)
              await include(
                result as {
                  cfi: string;
                  excerpt: ReaderSearchExcerpt;
                },
              );
            for (const candidate of result.subitems ?? [])
              await include(candidate);
            if (results.length >= 100) break;
          }
        }
      } finally {
        // A superseded search must not clear the current request's engine bookkeeping.
        if (generation === searchGeneration.current) view.clearSearch();
      }
      return current() ? results : [];
    },
    [manifest?.mode, pos?.bookmark, toc],
  );

  const appendReaderMark = useCallback(
    (mark: ReaderMark) => {
      if (!hostedMarksRef.current) {
        localMarksRef.current = [...localMarksRef.current, mark];
        writeLocalReaderMarks(bookId, localMarksRef.current);
      }
      publishMarks([...marksRef.current, mark]);
    },
    [bookId, publishMarks],
  );

  const clearReaderSelection = useCallback(() => {
    viewRef.current?.deselect();
    setReaderSelection(null);
  }, []);

  const saveHighlight = useCallback(
    async (color: HighlightMark["color"]) => {
      if (!readerSelection) return;
      setMarksStatus("saving highlight…");
      try {
        const mark = hostedMarksRef.current
          ? await api.createHighlight(bookId, {
              anchor: readerSelection.anchor,
              color,
              selected_text: readerSelection.text,
            })
          : localHighlight(readerSelection.anchor, readerSelection.text, color);
        appendReaderMark(mark);
        await viewRef.current?.addAnnotation({
          value: mark.anchor.cfi,
          color: HIGHLIGHT_COLORS[mark.color],
        });
        clearReaderSelection();
        setMarksStatus(
          mark.pending ? "highlight queued for sync" : "highlight saved",
        );
      } catch {
        setMarksStatus("highlight could not be saved");
      }
    },
    [appendReaderMark, bookId, clearReaderSelection, readerSelection],
  );

  const saveAnnotation = useCallback(
    async (body: string) => {
      if (!readerSelection) return;
      setMarksStatus("saving note…");
      try {
        const mark = hostedMarksRef.current
          ? await api.createAnnotation(bookId, {
              anchor: readerSelection.anchor,
              body,
            })
          : localAnnotation(readerSelection.anchor, body);
        appendReaderMark(mark);
        clearReaderSelection();
        setMarksStatus(mark.pending ? "note queued for sync" : "note saved");
      } catch {
        setMarksStatus("note could not be saved");
      }
    },
    [appendReaderMark, bookId, clearReaderSelection, readerSelection],
  );

  const saveBookmark = useCallback(
    async (label: string) => {
      if (!currentAnchor) return;
      setMarksStatus("saving bookmark…");
      try {
        const mark = hostedMarksRef.current
          ? await api.createBookmark(bookId, {
              anchor: currentAnchor,
              ...(label ? { label } : {}),
            })
          : localBookmark(currentAnchor, label);
        appendReaderMark(mark);
        setMarksStatus(
          mark.pending ? "bookmark queued for sync" : "bookmark saved",
        );
      } catch {
        setMarksStatus("bookmark could not be saved");
      }
    },
    [appendReaderMark, bookId, currentAnchor],
  );

  const deleteReaderMark = useCallback(
    async (mark: ReaderMark) => {
      setMarksStatus(`deleting ${mark.kind}…`);
      try {
        if (hostedMarksRef.current) await api.deleteReaderMark(bookId, mark);
        else {
          localMarksRef.current = localMarksRef.current.filter(
            (item) => item.id !== mark.id,
          );
          writeLocalReaderMarks(bookId, localMarksRef.current);
        }
        publishMarks(marksRef.current.filter((item) => item.id !== mark.id));
        if (mark.kind === "highlight") {
          await viewRef.current?.deleteAnnotation({
            value: mark.anchor.cfi,
            color: HIGHLIGHT_COLORS[mark.color],
          });
        }
        setMarksStatus(`${mark.kind} deleted`);
      } catch {
        setMarksStatus(`${mark.kind} could not be deleted`);
      }
    },
    [bookId, publishMarks],
  );

  // The chapter on screen, by the page the reader is on (not the last position the server
  // answered, which lags a page turn behind). Nothing for a piece in no chapter: a cover, or
  // Project Gutenberg's own page, is not a chapter and has no chapter title to show.
  const chapterLabel =
    manifest && chapterNumber(manifest.atoms, currentAtom) != null
      ? manifest.atoms[currentAtom]?.title || ""
      : "";
  const unit = presentationFor(
    manifest?.book_profile?.book_type ?? "novel",
  ).unit;
  const completedTitle = (chapter: number) =>
    manifest?.atoms[chapter - 1]?.title?.trim() ||
    `${unit} ${(manifest && chapterNumber(manifest.atoms, chapter - 1)) ?? chapter}`;
  const throughLabel = pos && pos.bookmark > 0 ? completedTitle(pos.bookmark) : "";
  // The chapter the reader is in, as the footer counts it ("chapter 12"): where a question kept
  // for a reader who does not pay says they are. Nothing on a cover or the opening pages.
  const placeNumber = manifest ? chapterNumber(manifest.atoms, currentAtom) : null;
  const readerPlace = placeNumber != null ? `${unit} ${placeNumber}` : null;
  // Mothli's panel names chapters as the footer does: "Chapter 2", the book's own count.
  const chapterName = useCallback(
    (ordinal: number) => {
      const number = manifest ? chapterNumber(manifest.atoms, ordinal - 1) : null;
      return number == null ? null : `${unit[0]?.toUpperCase() ?? ""}${unit.slice(1)} ${number}`;
    },
    [manifest, unit],
  );

  // Journey: the streak so far on open (a day counts once a page is read, not for opening a
  // book), and Mothli's moments when a chapter is finished.
  useEffect(() => {
    if (readerReady) setStreak(readingStreak());
  }, [readerReady]);
  const pushNote = useCallback((note: CornerNote) => {
    setCornerNotes((current) => [note, ...current.filter((item) => item.id !== note.id)].slice(0, 3));
  }, []);
  const dismissNote = useCallback((id: string) => {
    setCornerNotes((current) => current.filter((item) => item.id !== id));
  }, []);

  useEffect(() => {
    if (pos) finishedRef.current = pos.bookmark;
  }, [pos]);
  useEffect(() => {
    const bookmark = pos?.bookmark;
    if (bookmark == null || !manifest) return;
    const previous = lastSeenBookmark.current;
    lastSeenBookmark.current = bookmark;
    // Chapters the reader said they had read are counted, not celebrated: a reader who has just
    // told Mothli they are halfway gets no "a quarter of the way through" (2026-11-20).
    if (bookmark <= toldThroughRef.current) return;
    // The last chapter read (a page turned past it, or "Finish book"): a reader who pays gets one
    // note from Mothli about the book, an ordinary reply asked once and shown in the corner.
    if (hosted && chat && mothliStanding()?.state === "paying" &&
        finishedTheBook(manifest.atoms, previous, bookmark)) {
      const forBook = bookId;
      void leaveBookEndNote(bookId, prepareReadContext, () => bookIdNow.current === forBook)
        .then((text) => {
          if (!text || bookIdNow.current !== forBook) return;
          // The note stands in for the last chapter's "Want to hear what I noticed?".
          setCornerNotes((current) => [
            { id: `book-end-${forBook}`, text, action: { label: "Talk about it", run: () => openConversation() } },
            ...current.filter((note) => !note.id.startsWith("chapter-")),
          ].slice(0, 3));
        });
    }
    // Only for a chapter: never for a cover or Project Gutenberg's own page (finishedNoteFor).
    const finished = finishedNoteFor(manifest.atoms, previous, bookmark, unit);
    // No chat on this server: no "Want to hear what I noticed?" that nothing could answer.
    if (!finished || !chat) return;
    const chapterTitle = finished.title;
    const noteId = `chapter-${bookmark}`;
    // Hosted mode has no chapter look-back route (ADR 0043): its chat is asked about the chapter,
    // as the reader would ask it, and no request is made that can only fail.
    const tellMe = {
      label: "Tell me",
      run: () =>
        openConversation(null, hosted ? {
          id: `ask-${bookmark}-${Date.now()}`,
          kind: "ask",
          prompt: `What did you notice in ${chapterTitle}?`,
        } : {
          id: `closeout-${bookmark}-${Date.now()}`,
          kind: "closeout",
          chapter: bookmark,
          label: `After ${chapterTitle}`,
        }),
    };
    // Milestones in the book's own chapters, as the footer counts them.
    const mark = crossedMilestone(chaptersFinished(manifest.atoms, previous ?? 0),
      chaptersFinished(manifest.atoms, bookmark), chapterCount(manifest.atoms));
    pushNote({
      id: noteId,
      text: `${mark ? `${milestoneLine(mark, title || "this book")} ` : ""}That’s ${chapterTitle} done!${NOTICED}`,
      action: tellMe,
    });
    // Mothli needs the plan: the note keeps its first part (see `shownNote`) and nothing is asked.
    if (mothliClosed()) return;
    Promise.resolve()
      .then(() => api.notes(bookId, bookmark))
      .then((notes) => {
        const chapter = notes?.chapters?.find((item) => item.revealed_at === bookmark);
        const fresh = unlockCast(bookId, (chapter?.new_characters ?? []).map((person) => person.entity_id));
        if (!fresh.length || !chapter) return;
        const people = chapter.new_characters.filter((person) => fresh.includes(person.entity_id));
        setCornerNotes((current) =>
          current.map((note) =>
            note.id === noteId
              ? {
                  ...note,
                  people,
                  text: `That’s ${chapterTitle} done! You met ${people.length === 1 ? "someone new" : `${people.length} new people`}.${NOTICED}`,
                }
              : note,
          ),
        );
      })
      .catch(() => {});
  }, [pos?.bookmark, manifest]);

  const openConversation = (
    action: "recap" | null = null,
    seed: CompanionSeed | null = null,
    tab: CompanionTab = "talk",
    personId: EntityId | null = null,
  ) => {
    setInitialAction(action);
    if (seed) setCompanionSeed(seed);
    setCompanionNav({ tab, personId, nonce: Date.now() });
    workspaceTriggerRef.current = document.activeElement as HTMLElement | null;
    setAskOpen(true);
    dismiss();
  };
  const closeWorkspace = () => {
    unInertGrid();
    setAskOpen(false);
    dismiss();
    workspaceTriggerRef.current?.focus();
  };
  const returnToConversation = () => {
    if (sourceReturn) void viewRef.current?.goTo(sourceReturn.cfi);
    setInitialAction(null);
    if (sourceReturn?.destination === "notebook") setNotebookOpenRequest((value) => value + 1);
    else setAskOpen(true);
    setSourceReturn(null);
  };

  const prefersDark =
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-color-scheme: dark)").matches
      : false;
  const isDark = preferences.theme === "night" || (preferences.theme === "system" && prefersDark);
  useEffect(() => {
    document.documentElement.dataset.theme = isDark ? "dark" : "light";
    try {
      localStorage.setItem("mothli.theme", isDark ? "dark" : "light");
    } catch {
      /* optional */
    }
  }, [isDark]);

  // Counted in the book's own chapters, as Mothli counts them (chapterPlace).
  const totalChapters = manifest ? chapterCount(manifest.atoms) : 0;
  const percent = totalChapters && manifest
    ? Math.round((Math.min(chaptersFinished(manifest.atoms, pos?.bookmark ?? 0), totalChapters) / totalChapters) * 100)
    : 0;
  // Ended (ADR 0045): the note after a chapter keeps its first part and drops Mothli's offer.
  const latestNote = shownNote(cornerNotes[0] ?? null, mothliEnded);
  // Reading shortcuts: arrows turn the page, "/" opens Mothli, "n" opens the Notebook.
  shortcutRef.current = (event) => {
    if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
    if (pendingJump || startOverOpen || modalOpen) return;
    if (event.key === "ArrowRight") viewRef.current?.next();
    else if (event.key === "ArrowLeft") viewRef.current?.prev();
    else if (event.key === "/" && pos && chat) {
      event.preventDefault();
      if (!askOpen) openConversation();
    } else if (event.key === "n" || event.key === "N") {
      event.preventDefault();
      setNotebookOpenTo("all");
      setNotebookOpenRequest((value) => value + 1);
    }
  };
  const readerBookmark = Math.max(pos?.bookmark ?? 0, readFrontier?.available_chapter ?? 0);
  useEffect(() => {
    // Without the chat there is no story memory to name anyone from (see `chat`). Mothli needing
    // the plan: no names are looked up, and none kept from before stay in the page.
    if (readerBookmark < 1 || !chat || mothliEnded) {
      setCast([]);
      return;
    }
    let live = true;
    Promise.resolve()
      .then(() => api.graph(bookId, readerBookmark))
      .then((graph) => {
        if (live && graph && graph.as_of_chapter <= readerBookmark) setCast(graph.characters ?? []);
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [bookId, readerBookmark, memoryRefresh, chat, mothliEnded]);
  useEffect(() => {
    castRef.current = cast;
    nameMatcherRef.current = buildNameMatcher(nameTapsOn ? cast : []);
    for (const doc of [...nameDocsRef.current.keys()]) {
      if (!doc.defaultView) nameDocsRef.current.delete(doc);
      else nameDocsRef.current.set(doc, markNames(doc, nameMatcherRef.current));
    }
  }, [cast, nameTapsOn]);

  const sceneScope = JSON.stringify([bookId, readingPass, currentAnchor?.cfi]);
  useEffect(() => { setScenePage(null); }, [sceneScope]);
  useEffect(() => {
    if (!scenePage) return;
    const pages = pagesReadRef.current;
    pages?.pause();
    return () => pages?.resume();
  }, [scenePage]);
  const sceneLookup: SceneLookup | undefined = currentAnchor && manifest && !mothliEnded ? {
    scope: JSON.stringify([sceneScope, readVersion]),
    find: async (person, signal, at) => {
      const before = at ?? readAnchorRef.current?.("start");
      const view = viewRef.current;
      if (!before || !view) throw new Error("Reading place unavailable");
      const { scene } = await api.lastScene(bookId, person, before, signal);
      if (!scene || signal.aborted) return null;
      const cfi = await sceneCFI(view, manifest.atoms, scene, signal);
      return { scene, label: chapterName(scene.atom) ?? "Earlier scene", cfi };
    },
    open: (result) => setScenePage({ result, scope: sceneScope }),
  } : undefined;

  if (gone)
    return (
      <div className="reader-grid mr" data-reader-theme={preferences.theme}>
        <main id="main" className="book-pane mr-main">
          <div className="reader-fatal mr-gone" role="alert">
            <Moth mood="sleepy" size={72} glow={false} />
            <h2>{BOOK_GONE_TITLE}</h2>
            <p>{BOOK_GONE_LINE}</p>
            <div className="reader-fatal-actions">
              <Button ref={goneBackRef} variant="primary" icon="arrowLeft" onClick={onBack}>
                Back to your shelf
              </Button>
            </div>
          </div>
        </main>
      </div>
    );

  return (
    <div
      className="reader-grid mr"
      ref={gridRef}
      data-reader-theme={preferences.theme}
      data-chat-open={askOpen || undefined}
      data-compact={compactShell || undefined}
      style={panelWidth ? ({ "--mothli-panel-width": `${panelWidth}px` } as CSSProperties) : undefined}
    >
      <a className="skip-link" href="#main">
        skip to the book
      </a>
      <main id="main" className="book-pane mr-main" tabIndex={-1}>
        <header className="running-head mr-top">
          <button className="plain reader-library mr-back" aria-label="Back to library" title="Back to your library" onClick={onBack}>
            <Icon name="arrowLeft" size={18} />
            <span>Library</span>
          </button>
          <div className="mr-title">
            <h1 className="title">{title || "Opening your book…"}</h1>
            <span className="chapter">{chapterLabel || " "}</span>
          </div>
          <div className="mr-tools reader-toolbar" role="group" aria-label="Reading tools">
            {streak > 0 && (
              // The same words as the shelf's ("3-day streak"); the number alone is what shows.
              <span className="mr-streak" title={streakName(streak)}>
                <svg width="13" height="15" viewBox="0 0 14 16" aria-hidden="true">
                  <path d="M7 1c1 3 5 4.5 5 9a5 5 0 0 1-10 0c0-2.4 1.4-3.4 2-5 .8 1.4 1.6 2 2.4 2C6.4 5 6.2 3 7 1Z" fill="currentColor" />
                </svg>
                <span className="sr-only">{streakName(streak)}</span>
                <span aria-hidden="true">{streak}</span>
              </span>
            )}
            <ReaderNavigation
              toc={toc}
              atoms={manifest?.atoms ?? []}
              currentAtom={currentAtom}
              canGoBack={historyState.back}
              canGoForward={historyState.forward}
              searchableChapters={pos?.bookmark ?? 0}
              onBack={() => viewRef.current?.history.back()}
              onForward={() => viewRef.current?.history.forward()}
              onNavigate={navigateToToc}
              onSearch={searchReadPages}
              onSearchNavigate={(result) => {
                void viewRef.current?.select(result.cfi);
              }}
              readShare={mapped ? readShare : undefined}
              onMarkRead={mapped ? (atom, read) => void markRead(atom, read) : undefined}
            />
            <ReaderMarks
              marks={marks}
              selection={readerSelection}
              currentAnchor={currentAnchor}
              exportUrl={
                hostedMarksRef.current
                  ? api.readerMarksExportUrl(bookId)
                  : `data:application/json;charset=utf-8,${encodeURIComponent(
                      JSON.stringify({
                        format: "litlet-reader-marks",
                        version: 1,
                        book_id: bookId,
                        as_of_chapter: pos?.bookmark ?? 0,
                        marks,
                      }),
                    )}`
              }
              bookFile={hosted ? { url: api.epubUrl(bookId), name: bookFileName(title) } : undefined}
              status={marksStatus}
              onAssist={passageHelp ? (action) => {
                if (readerSelection) setSelectionAssist({ action, selection: readerSelection });
              } : undefined}
              onHighlight={(color) => {
                void saveHighlight(color);
              }}
              onAnnotate={(body) => {
                void saveAnnotation(body);
              }}
              onBookmark={(label) => {
                void saveBookmark(label);
              }}
              onNavigate={(mark) => {
                void viewRef.current?.goTo(mark.anchor.cfi);
              }}
              onDelete={(mark) => {
                void deleteReaderMark(mark);
              }}
              openRequest={notebookOpenRequest}
              openTo={notebookOpenTo}
              chapterName={chapterName}
              onSourceJump={() => {
                if (currentAnchor) setSourceReturn({ cfi: currentAnchor.cfi, destination: "notebook" });
              }}
              savedReplies={shownReplies}
              keptBackReplies={keptBack}
              onTalkAboutSelection={passageHelp ? () => openConversation() : undefined}
              onNavigateReply={(reply) => {
                const citation = reply.citations[0];
                if (citation) void viewRef.current?.goTo(citation.cfi ?? citation.href);
              }}
              onDeleteReply={(id) => {
                try {
                  // Filed under the reading pass it was kept in, which may be an earlier one.
                  const pass = keptReplies.find((kept) => kept.reply.id === id)?.pass ?? String(readingPass);
                  saveReplies(keptReplies.filter((kept) => kept.pass === pass && kept.reply.id !== id)
                    .map((kept) => kept.reply), pass);
                  setMarksStatus("Deleted");
                } catch {
                  setMarksStatus("Couldn’t delete. Try again.");
                }
              }}
              onClearSelection={clearReaderSelection}
            />
            <details ref={settingsMenu} className="reader-settings-menu">
              <summary className="plain reader-tool mr-aa" aria-label="Reading settings" title="Text size, font and theme">
                <span aria-hidden="true">Aa</span>
                <span className="sr-only">Settings</span>
              </summary>
              <div className="reader-settings-body">
                <ReaderControls preferences={preferences} onChange={changePreferences} status={preferenceStatus} nameTaps={nameTapsOn} onNameTapsChange={chat ? changeNameTaps : undefined} />
                <ReaderTTS getView={() => viewRef.current} getVisibleRange={() => visibleRangeRef.current} inactive={modalOpen || startOverOpen} resetKey={bookId} />
                {pos && pos.bookmark > 0 && (
                  <button
                    className="plain reader-reset"
                    aria-label="Start over"
                    onClick={() => {
                      positionReportingPausedRef.current = true;
                      setStartOverError(null);
                      setStartOverOpen(true);
                    }}
                  >
                    <Icon name="refresh" size={16} />
                    <span>Start over</span>
                  </button>
                )}
              </div>
            </details>
            <button
              className="plain reader-tool mr-theme"
              aria-label={isDark ? "Switch to light mode" : "Switch to dark mode"}
              title={isDark ? "Light mode" : "Dark mode"}
              onClick={() => changePreferences({ ...preferences, theme: isDark ? "paper" : "night" })}
            >
              {isDark ? (
                <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
                  <circle cx="12" cy="12" r="4" />
                  <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
                </svg>
              ) : (
                <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z" />
                </svg>
              )}
            </button>
            <span className={`sync-state ${syncState}`} role="status" aria-live="polite">
              {syncState === "saving" || syncState === "pending"
                ? "Saving…"
                : syncState === "queued"
                  ? "Waiting to sync"
                  : syncState === "conflict"
                    ? "Newer progress kept"
                    : syncState === "error"
                      ? "Sync needs attention"
                      : "Saved"}
            </span>
          </div>
        </header>

        {sourceReturn && (
          <div className="mothli-source-return">
            <Button icon="arrowLeft" onClick={returnToConversation}>
              {sourceReturn.destination === "mothli" ? "Back to Mothli" : "Back to Notebook"}
            </Button>
          </div>
        )}
        <div className="book-view mr-book" ref={holder} role="region" aria-label="Book pages" />
        {!readerReady && !fatal && stuck && (
          <div className="reader-fatal mr-loading" role="alert">
            <Moth mood="sleepy" size={72} glow={false} />
            <h2>This one’s being stubborn.</h2>
            <p>I can’t get the pages to open just now. Let’s try again, from the start of your chapter.</p>
            <div className="reader-fatal-actions">
              <Button
                variant="primary"
                icon="refresh"
                onClick={() => {
                  fromChapterStartRef.current = stuck.stage === "placing";
                  setLoadAttempt((attempt) => attempt + 1);
                }}
              >
                Try again
              </Button>
              <Button onClick={onBack}>Back to library</Button>
            </div>
            <p className="reader-stuck-detail">
              Stopped while {OPENING_STAGES[stuck.stage]}{stuck.error ? ` (${stuck.error})` : ""}.
            </p>
          </div>
        )}
        {!readerReady && !fatal && !stuck && (
          <div className="reader-loading mr-loading" role="status">
            <Moth mood="thinking" size={72} glow={false} />
            <OpeningLine />
          </div>
        )}
        {fatal && (
          <div className="reader-fatal mr-loading" role="alert">
            <Moth mood="sleepy" size={72} glow={false} />
            <h2>A moment between chapters.</h2>
            <p>The book could not be opened: {fatal}</p>
            <div className="reader-fatal-actions">
              <Button variant="primary" icon="refresh" onClick={() => setLoadAttempt((attempt) => attempt + 1)}>
                Try again
              </Button>
              <Button onClick={onBack}>Back to library</Button>
            </div>
          </div>
        )}
        {readOffer && !pendingJump && !startOverOpen && (
          <ImportOffer offer={readOffer} onAccept={() => void answerOffer(true)} onDecline={() => void answerOffer(false)} />
        )}
        {askStart && readerReady && !readOffer && !pendingJump && !startOverOpen && startingChapters.length > 1 && (
          <StartingPlace chapters={startingChapters} unit={unit} onChoose={chooseStartingPlace} onStart={closeStartingPlace} />
        )}
        {pendingJump && (
          <JumpNote
            chapter={(manifest && chapterNumber(manifest.atoms, pendingJump.chapter - 1)) ?? pendingJump.chapter}
            readThrough={manifest ? chaptersFinished(manifest.atoms, pendingJump.chapter - 1) : undefined}
            onFollow={followJump}
            onFollowRead={mapped ? followJumpRead : undefined}
            onStay={() => setPendingJump(null)}
          />
        )}
        {startOverOpen && (
          <StartOverNote
            busy={startOverBusy}
            error={startOverError}
            onConfirm={() => void startNewPass()}
            onFresh={mapped ? () => void startNewPass(true) : undefined}
            onCancel={() => {
              positionReportingPausedRef.current = false;
              setStartOverError(null);
              setStartOverOpen(false);
            }}
          />
        )}

        <footer className="reader-footer mr-bottom">
          <button
            className="page-nav prev mr-turn"
            aria-label="Previous page"
            disabled={!readerReady || startOverOpen || !!pendingJump}
            onClick={() => viewRef.current?.prev()}
          >
            <Icon name="arrowLeft" size={20} />
          </button>
          <div className="mr-progress">
            <span>{manifest?.atoms.length ? chapterLine(manifest.atoms, currentAtom, pos?.bookmark ?? 0, unit) : "Preparing your pages"}</span>
            <div className="mr-bar" aria-hidden="true">
              <div style={{ width: `${percent}%` }} />
            </div>
            <span className="mr-percent">{percent}%</span>
            {readerReady && minutesLeftLabel(minutesLeft, unit) && (
              <span className="mr-time">{minutesLeftLabel(minutesLeft, unit)}</span>
            )}
          </div>
          {finishCandidate &&
            manifest &&
            readerReady &&
            !startOverOpen &&
            !pendingJump &&
            (pos?.bookmark ?? 0) < manifest.atoms.length && (
              <Button
                variant="primary"
                className="mr-finish"
                disabled={syncState === "saving"}
                onClick={() => {
                  if (positionReportingPausedRef.current) return;
                  reporterRef.current?.complete(finishCandidate.cfi, finishCandidate.offset, manifest.atoms.length, positionEpochRef.current);
                }}
              >
                Finish book
              </Button>
            )}
          <button
            className="page-nav next mr-turn mr-turn--next"
            aria-label="Next page"
            disabled={!readerReady || startOverOpen || !!pendingJump}
            onClick={() => viewRef.current?.next()}
          >
            <Icon name="arrowRight" size={20} />
          </button>
        </footer>

        {!askOpen && chat && (
          <MothCorner
            note={latestNote}
            disabled={!pos}
            welcome={
              welcomeBack && pos && (hosted ? mothliPaying : !mothliEnded) ? (
                <WelcomeBackCard
                  bookId={bookId}
                  bookmark={pos.bookmark}
                  awayMs={welcomeBack.awayMs}
                  hosted={hosted}
                  chapterTitle={chapterLabel || readerPlace || undefined}
                  onCatchUp={(recap) =>
                    recap
                      ? openConversation(null, {
                          id: `recap-${Date.now()}`,
                          kind: "recap",
                          label: "While you were away",
                          text: [recap.now, recap.recap].filter(Boolean).join("\n\n"),
                          asOfChapter: recap.as_of_chapter,
                        })
                      : openConversation("recap")
                  }
                  onPerson={(name) =>
                    openConversation(null, {
                      id: `ask-${Date.now()}`,
                      kind: "ask",
                      prompt: `Remind me who ${name} is.`,
                    })
                  }
                  onDismiss={() => {
                    dismiss();
                    gridRef.current?.querySelector<HTMLElement>("#main")?.focus();
                  }}
                />
              ) : undefined
            }
            onOpen={() => {
              if (latestNote) dismissNote(latestNote.id);
              openConversation();
            }}
            onDismiss={() => latestNote && dismissNote(latestNote.id)}
            onPerson={(id) => openConversation(null, null, "people", id)}
          />
        )}
      </main>
      {askOpen && chat && (
        <AskTheBook
          bookId={bookId}
          hosted={hosted}
          bookmark={readerBookmark}
          sceneLookup={sceneLookup}
          prepareReadContext={prepareReadContext}
          onChaptersRead={() => void refreshReadShare()}
          memoryRefresh={memoryRefresh}
          finishedChapters={pos?.bookmark}
          readVersion={readVersion}
          throughCurrentPage={readFrontier !== null}
          readingPass={readingPass}
          initialAction={initialAction}
          seed={companionSeed}
          navigate={companionNav}
          chapterLabel={throughLabel}
          bookTitle={title !== bookId ? title : ""}
          place={readerPlace}
          chapterName={chapterName}
          resize={compactShell ? undefined : { width: panelWidth, onWidth: setPanelWidth }}
          embedded
          compact={compactShell}
          selection={passageHelp ? readerSelection : null}
          onClearSelection={clearReaderSelection}
          sessionRef={askSessionRef}
          onOpenNotebook={() => {
            // On a phone Mothli is the whole screen: step back to the book, where the Notebook is.
            if (compactShell) closeWorkspace();
            setNotebookOpenTo("mothli");
            setNotebookOpenRequest((value) => value + 1);
          }}
          onSaveReply={(reply) => saveReplies([...savedReplies.filter((saved) => saved.id !== reply.id), { ...reply, createdAt: new Date().toISOString() }])}
          onNavigate={(citation) => {
            setInitialAction(null);
            setSourceReturn(currentAnchor ? { cfi: currentAnchor.cfi, destination: "mothli" } : null);
            closeWorkspace();
            void viewRef.current?.goTo(citation.cfi ?? citation.href);
          }}
          onClose={closeWorkspace}
        />
      )}
      {nameCard && (
        <NameCard
          bookId={bookId}
          bookmark={readerBookmark}
          sceneLookup={sceneLookup && { ...sceneLookup,
            scope: JSON.stringify([sceneLookup.scope, nameCard.before?.cfi]),
            find: (person, signal) => sceneLookup.find(person, signal, nameCard.before ?? undefined),
          }}
          person={nameCard.person}
          calledAs={nameCard.calledAs}
          anchor={nameCard.anchor}
          onAsk={(name) => {
            setNameCard(null);
            openConversation(null, { id: `ask-${Date.now()}`, kind: "ask", prompt: `Remind me who ${name} is.` });
          }}
          onMore={(id) => {
            setNameCard(null);
            openConversation(null, null, "people", id);
          }}
          onClose={closeNameCard}
        />
      )}
      {scenePage && scenePage.scope === sceneScope && sceneLookup && sourceFile.current && (
        <ScenePage result={scenePage.result} file={sourceFile.current} preferences={preferences}
          onBack={() => {
            setScenePage(null);
            setNameCard(null);
            if (compactShell && askOpen) closeWorkspace();
            requestAnimationFrame(() => gridRef.current?.querySelector<HTMLElement>("#main")?.focus());
          }} />
      )}
      {selectionAssist && (
        <SelectionAssistant
          bookId={bookId}
          action={selectionAssist.action}
          selection={selectionAssist.selection}
          onNavigate={(cfi) => {
            unInertGrid();
            setSelectionAssist(null);
            void viewRef.current?.select(cfi);
          }}
          onClose={() => {
            unInertGrid();
            setSelectionAssist(null);
          }}
        />
      )}
    </div>
  );
}

type OpeningStage = "fetching" | "unpacking" | "opening" | "marks" | "map" | "placing";
/** Where an open that never finished stopped, in words a screenshot can carry back. */
const OPENING_STAGES: Record<OpeningStage, string> = {
  fetching: "fetching the book",
  unpacking: "unpacking the book file",
  opening: "laying out the pages",
  marks: "putting back your highlights",
  map: "checking what you’ve read",
  placing: "finding your page",
};
const OPENING_PATIENCE_MS = 20_000;

const OPENING_LINES = ["Opening your book…", "Smoothing the pages flat…", "Finding your page…"];

/** While the book opens: what's happening, a line at a time (the first is what's announced). */
function OpeningLine() {
  const line = useCycle(OPENING_LINES, 1800);
  return <span key={line} className="mr-loading-line">{line}</span>;
}
