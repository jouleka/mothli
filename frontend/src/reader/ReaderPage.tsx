/** The split-pane reader (LIT-13): foliate-view on the book leaf, the companion on the bound-in
 * leaf. Position flows relocate -> conservative offset (offset.ts) -> jump guard (guard.ts) ->
 * debounced PUT /position (reporter.ts); the companion re-renders from the CLAMPED server responses
 * only. Spoiler discipline: sections map to atoms ONCE against the whole spine, far jumps (the real
 * Karamazov ToC links every chapter) never auto-report — the bookmark is a permanent ratchet — and
 * the pending report is FLUSHED, not dropped, when the reader leaves. */
import { type CSSProperties, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  type HighlightMark,
  type Manifest,
  type PutPosition,
  type ReaderMark,
  type ReaderMarkAnchor,
  type ReadFrontier,
  type ReadOffer,
  type SelectionAction,
} from "../api";
import { storedPanelWidth } from "./PanelResize";
import { AskTheBook, type AskSession, type CompanionSeed, type CompanionTab } from "./AskTheBook";
import { ReturnNote, ReturnSheet } from "./ReturnNote";
import type { ReturnMoment } from "../companion/reminder";
import { MothCorner, WelcomeBackCard, type CornerNote } from "./MothMoments";
import { crossedMilestone, milestoneLine, readingStreak, recordReadingDay, streakName, unlockCast } from "../journey/journey";
import { useCycle } from "../ui/useCycle";
import { Moth } from "../ui/Moth";
import { aiConsentNeed } from "../ui/aiConsent";
import { mothliClosed, mothliStanding, useMothliClosed, useMothliStanding, useTaste } from "../ui/mothliStanding";
import { firstNotes, namesOnPage, noteFirst, useFirstNotes } from "../ui/firstSession";
import { DOUBLE_CLICK_A_WORD, HOLD_A_WORD, TASTE_DOOR, tasteAsk } from "../companion/lines";
import { mayOfferTaste, tasteNote } from "../companion/standing";
import { canLookUp } from "./dictionary";
import { finishedTheBook, leaveBookEndNote } from "./bookEndNote";
import "./reader.css";
import "./panels.css";
import { keptPasses, keptReplyShown, readSavedReplies, writeSavedReplies, type SavedCompanionReply } from "./companionNotes";
import { arrowPagingBlocked } from "./guard";
import { JumpNote } from "./JumpNote";
import { watchMemory } from "./memoryCatchUp";
import { ImportOffer } from "./ImportOffer";
import { ReaderControls } from "./ReaderControls";
import { ReaderTTS } from "./ReaderTTS";
import { ReaderNavigation } from "./BookNavigation";
import { ReaderMarks, type ReaderSelection } from "./ReaderMarksPanel";
import { notebookFile } from "./NotebookExport";
import { SelectionAssistant } from "./SelectionAssistant";
import { SelectionLookup } from "./SelectionLookup";
import type { ReaderTocItem } from "./readerNavigation";
import {
  readCachedReaderPreferences,
  type PreferenceSaveStatus,
  type ReaderPreferences,
  withAppTheme,
} from "./readerPreferences";
import type { PositionSyncState } from "./reporter";
import type { pageAnchor } from "./readFrontier";
import { chapterCount, chapterLine, chapterNumber, chaptersFinished, finishedNoteFor, searchableThrough, startingPlaces } from "./chapterPlace";
import { StartOverNote } from "./StartOverNote";
import { StartingPlace, type StartingChapter } from "./StartingPlace";
import { useWelcomeBack } from "./welcomeBack";
import { useCompactReaderShell } from "./mobileShell";
import { sceneCFI } from "./characterScene";
import type { LocatedScene, SceneLookup, SceneTrail } from "./LastScene";
import { remindPrompt } from "./StoryMemory";
import { usePassageVisibility } from "./usePassageVisibility";
import { ScenePage, sceneAnchor } from "./ScenePage";
import { useEarlier } from "../series/Earlier";
import { worthOffering } from "../series/model";
import { noteRefresherAnswered, RefresherOffer, refresherAnswered, RefresherSheet, useRefresher } from "../series/Refresher";
import type { Arrival } from "../ui/firstSession";
import { NameCard } from "./NameCard";
import { minutesLeftLabel } from "./lastPassage";
import type { TapRect } from "./nameTaps";
import type { CharacterScene, EntityId, GraphNode, ReadAnchor } from "../api";
import { Icon } from "../ui/Icon";
import { Button } from "../ui/Button";
import { presentationFor } from "./bookProfile";
import {
  activeOfflineOwner,
  BOOK_GONE_EVENT,
  BOOK_REMOVED_KEY,
  forgetBookOnDevice,
} from "../pwa/offline";
import { createReaderCore, startingPlaceKey, type OpeningStage, type ReaderCore, type ReaderUi } from "./core";
import { webReaderPorts } from "./core/web";

/** Said when the book is not on the reader's shelf: removed (here, in another tab, or on another
 * device), or a link to a book that was never theirs. Both modes. */
export const BOOK_GONE_TITLE = "I can’t find this book on your shelf.";
export const BOOK_GONE_LINE =
  "It may have been removed, here or on another device. Your other books are waiting for you.";

/** The name a saved book file gets: its title, as a file name every system accepts. */
export function bookFileName(title: string): string {
  const name = title.replace(/[\\/:*?"<>|\u0000-\u001f]+/g, " ").replace(/\s+/g, " ").trim();
  return `${name.slice(0, 80).trim() || "book"}.epub`;
}

/** Mothli's offer at the end of the note after a chapter. */
const NOTICED = " Want to hear what I noticed?";
/** How many chapters the free taste shows (the server's own `TASTE_CHAPTERS`, ADR 0066). */
const TASTE_CHAPTERS = 3;
/** How long a finished chapter's note waits for the server's word on the free taste. */
const TASTE_WAIT_MS = 2000;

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
  arrive,
}: {
  bookId: string;
  onBack: () => void;
  /** How the shelf opened this book, when not simply where the reader left it. */
  arrive?: Arrival;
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
  // The free taste running in this book (ADR 0066): the last chapter it shows, else null.
  const taste = useTaste(bookId);
  const tasteThrough = typeof taste === "number" ? taste : null;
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
  const [sourceReturn, setSourceReturn] = useState<{cfi:string; destination:"mothli"|"notebook"} | null>(null);
  const [notebookOpenRequest, setNotebookOpenRequest] = useState(0);
  // Which part of the Notebook a request opens on: Mothli's kept replies, after keeping one.
  const [notebookOpenTo, setNotebookOpenTo] = useState<"all" | "mothli" | "resume">("all");
  // The width the reader gave Mothli's side panel, in this browser (null: its usual size).
  const [panelWidth, setPanelWidth] = useState<number | null>(storedPanelWidth);
  // How many things cover the book's page just now: the map, a page of another volume.
  const [covers, setCovers] = useState(0);
  const exploring = covers > 0;
  const setExploring = useCallback((active: boolean) => setCovers((count) => count + (active ? 1 : -1)), []);
  const [askOpen, setAskOpen] = useState(false);
  const [initialAction, setInitialAction] = useState<"recap" | null>(null);
  const [companionSeed, setCompanionSeed] = useState<CompanionSeed | null>(null);
  const [companionNav, setCompanionNav] = useState<{ tab: CompanionTab; personId: EntityId | null; connections?: boolean; nonce: number } | null>(null);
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
  const savedReplies = useMemo(() => keptReplies.filter((kept) => kept.pass === String(readingPass))
    .map((kept) => kept.reply), [keptReplies, readingPass]);
  const hasPriorPassages = useMemo(() => keptReplies.some(({ pass, reply }) =>
    pass !== String(readingPass) && !!reply.passageIds), [keptReplies, readingPass]);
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
  const prefersDark =
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-color-scheme: dark)").matches
      : false;
  const [preferences, setPreferences] = useState<ReaderPreferences>(() =>
    withAppTheme(readCachedReaderPreferences(bookId, undefined, prefersDark ? "night" : "paper")),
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
  // Tap a name in the text: the cast known up to the reader's frontier, and where it appears on
  // each loaded page. Kept outside the EPUB DOM so positions and highlights are untouched.
  const [cast, setCast] = useState<GraphNode[]>([]);
  const sourceFile = useRef<File | null>(null);
  // Opened from a list: the list, for "Earlier" and "Later", and the row to return focus to.
  const [scenePage, setScenePage] = useState<{ result: LocatedScene; scope: string; trail?: SceneTrail; opener?: Element | null } | null>(null);
  const [nameCard, setNameCard] = useState<{ person: GraphNode; anchor: TapRect; calledAs: string; before: ReturnType<typeof pageAnchor> } | null>(null);
  const closeNameCard = useCallback(() => setNameCard(null), []);
  // The reader engine's own estimate of reading time left in this chapter, in minutes.
  const [minutesLeft, setMinutesLeft] = useState<number | null>(null);
  // Keys pressed while focus is inside the book page arrive here, since the page is an iframe.
  const shortcutRef = useRef<(event: KeyboardEvent) => void>(() => {});
  // A per-device choice, like the theme: some readers want the page completely plain.
  const [nameTapsOn, setNameTapsOn] = useState(namesOnPage);
  const changeNameTaps = (on: boolean) => {
    setNameTapsOn(on);
    if (!on) setNameCard(null);
    try {
      localStorage.setItem("mothli.nameTaps", on ? "on" : "off");
    } catch {
      /* optional preference */
    }
  };
  const [readFrontier, setReadFrontier] = useState<ReadFrontier | null>(null);
  const [mapped, setMapped] = useState(false); // the server keeps a read map for this book
  const [readShare, setReadShare] = useState<Record<number, number>>({}); // by 0-based chapter index
  const [readOffer, setReadOffer] = useState<ReadOffer | null>(null);
  // A book with nothing read in it, opened here for the first time: ask once where the reader is.
  const [askStart, setAskStart] = useState(false);
  const bookIdNow = useRef(bookId);
  bookIdNow.current = bookId;
  /** This book is still open. */
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);
  // The Notebook shows a kept reply only while what it was written from still counts as read,
  // as the chat panel does: "I haven't read this" or "read it fresh" keeps it back (not deleted)
  // until those pages are read again, in this reading pass or a later one. Without the read map
  // nothing is known, and only the replies kept in this reading pass are shown, as before.
  const shownReplies = useMemo(() => mapped
    ? keptReplies.filter((kept) => (!kept.reply.passageIds || kept.pass === String(readingPass)) && keptReplyShown(kept.reply, readShare))
      .map(({ pass, reply }) => ({ ...reply, filedPass: pass }))
    : savedReplies, [mapped, keptReplies, readingPass, readShare, savedReplies]);
  const keptBack = mapped ? keptReplies.length - shownReplies.length : 0;
  // Bumped as extraction catches up with chapters marked read, so the cast and recap refresh.
  const [memoryRefresh, setMemoryRefresh] = useState(0);
  const stopMemoryWatch = useRef<(() => void) | null>(null);
  useEffect(() => () => stopMemoryWatch.current?.(), [bookId]);
  // Bumped whenever the reader changes what counts as read by hand. The server shows or hides
  // earlier turns of the conversation by what is read, so the chat panel asks for it again.
  const [readVersion, setReadVersion] = useState(0);
  // The reader core (reader/core, reader-webview.md 4.3): the book page's engine and the reading
  // session, one pair per book (core/README.md, "Lifecycle"); the app also keys this page by book
  // (main.tsx). It reaches this screen only through these setters and refs, which never change.
  const coreRef = useRef<ReaderCore | null>(null);
  if (coreRef.current?.session.bookId !== bookId) {
    const ui: ReaderUi = {
      setReaderReady, setFatal, setGone, setStuck,
      keepSourceFile: (file) => { sourceFile.current = file as File; },
      setTitle, setManifest, setPos, setReadFrontier, setSyncState, setPreferences, setPreferenceStatus,
      setMarks, setMarksStatus, setToc, setCurrentAtom, setCurrentAnchor, setMinutesLeft, setFinishCandidate,
      setHistoryState, setPendingJump, setSelection: setReaderSelection, setMapped, setReadShare,
      setReadOffer, setAskStart,
      setNameCard: (card) => {
        setNameCard(card);
        if (card) noteFirst("done:name");
      },
      reopen: () => setLoadAttempt((attempt) => attempt + 1),
      readingDay: () => setStreak(recordReadingDay()),
      readChanged: () => setReadVersion((version) => version + 1),
      watchMemory: (book, bookmark) => {
        stopMemoryWatch.current?.();
        stopMemoryWatch.current = watchMemory(book, bookmark, () => setMemoryRefresh((n) => n + 1));
      },
      hideConversation: () => askSessionRef.current?.hide(),
      pageKey: (event) => shortcutRef.current(event),
    };
    coreRef.current = createReaderCore(webReaderPorts(ui), bookId, preferences, () => holder.current);
  }
  const { session, engine } = coreRef.current;
  const readingState = session.state;
  const refreshReadShare = useCallback(() => session.refreshReadShare(), [session]);
  /** Say chapters were read, by the read map's own route. The counter it moves is not celebrated. */
  const tellRead = useCallback(
    (atoms: number[], source: "told" | "import" = "told") => session.tellRead(atoms, source),
    [session],
  );
  const markRead = useCallback((atom: number, read: boolean) => session.markRead(atom, read), [session]);
  const answerOffer = useCallback(async (accept: boolean) => {
    const offer = readOffer;
    setReadOffer(null);
    if (!offer) return;
    await session.answerOffer(offer, accept);
  }, [readOffer, session]);
  /** The barrier before a question (reader-webview.md 3.5): the companion's `prepareReadContext`. */
  const prepareReadContext = useCallback(() => session.prepareReadContext(), [session]);

  const changePreferences = useCallback(
    (next: ReaderPreferences) => session.changePreferences(next),
    [session],
  );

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
  const [offerAnswered, setOfferAnswered] = useState(() => refresherAnswered(bookId));
  const [reminding, setReminding] = useState<"story" | "people" | null>(null);
  const { welcomeBack, dismiss, forget } = useWelcomeBack(
    bookId,
    pos?.bookmark ?? null,
    undefined, readingState.openingGap, readingState.openingGap === undefined ? undefined : pos?.position_epoch,
  );
  const [returning, setReturning] = useState<{
    scope: string; moment: ReturnMoment; place: Parameters<typeof api.reminder>[1];
  } | null>(null);
  const [reminderLimit, setReminderLimit] = useState<number | null>(null);

  // Chosen as a first book to begin now: that answers "Already partway through?".
  useEffect(() => {
    if (arrive === "start") closeStartingPlace();
  }, [arrive]);
  // Open the book (and close it again): `ReaderSession.open`. Hosted mode is read when the book
  // opens, as before.
  useEffect(() => session.open(hosted), [session, loadAttempt]);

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
    try {
      await session.startNewPass(fresh, {
        onReset: () => {
          askSessionRef.current?.abandon(); // a new reading pass: a reply in flight is never shown
          askSessionRef.current = null;
          setSourceReturn(null);
          setAskOpen(false);
          setInitialAction(null);
        },
        forgetWelcomeBack: forget,
        onStarted: () => setStartOverOpen(false),
      });
    } catch (error) {
      setStartOverError(error instanceof Error ? error.message : String(error));
    } finally {
      setStartOverBusy(false);
    }
  }, [forget, session, startOverBusy]);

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
  const startingChapters = useMemo(() => askStart && manifest ? startingPlaces(manifest.atoms) : [],
    [askStart, manifest]);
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
    readingState.finished = Math.max(readingState.finished, choice.index);
    closeStartingPlace();
    await engine.goToChapter(choice.index, toc);
    if (before.length) void refreshReadShare();
  };

  const followJump = () => engine.followJump(pendingJump);

  const navigateToToc = useCallback((item: ReaderTocItem) => engine.navigateToToc(item), [engine]);

  const searchMapKnown = session.searchMapKnown;
  const searchableChapters = useMemo(() => searchMapKnown
    ? searchableThrough(pos?.bookmark ?? 0, mapped ? readShare : undefined) : 0,
    [pos?.bookmark, mapped, readShare, searchMapKnown]);
  const refreshSearchMap = useCallback(() => void session.refreshSearchMap(), [session]);
  const searchReadPages = useCallback(
    (query: string) => engine.search(query, searchableChapters, toc, manifest?.mode),
    [engine, manifest?.mode, searchableChapters, toc],
  );

  const clearReaderSelection = useCallback(() => session.clearSelection(), [session]);

  const saveLine = async (save: () => Promise<void>) => {
    const before = readingState.marks.length;
    await save();
    if (readingState.marks.length > before) noteFirst("done:line");
  };
  const saveHighlight = (color: HighlightMark["color"]) => saveLine(() => session.saveHighlight(readerSelection, color));
  const saveAnnotation = (body: string) => saveLine(() => session.saveAnnotation(readerSelection, body));

  const saveBookmark = useCallback(
    (label: string) => session.saveBookmark(currentAnchor, label),
    [currentAnchor, session],
  );

  const deleteReaderMark = useCallback(
    (mark: ReaderMark) => session.deleteMark(mark),
    [session],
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
    if (pos) readingState.finished = pos.bookmark;
  }, [pos]);
  useEffect(() => {
    const bookmark = pos?.bookmark;
    if (bookmark == null || !manifest) return;
    const previous = readingState.lastSeenBookmark;
    readingState.lastSeenBookmark = bookmark;
    // Chapters the reader said they had read are counted, not celebrated: a reader who has just
    // told Mothli they are halfway gets no "a quarter of the way through" (2026-11-20).
    if (bookmark <= readingState.toldThrough) return;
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
    const done: CornerNote = {
      id: noteId,
      text: `${mark ? `${milestoneLine(mark, title || "this book")} ` : ""}That’s ${chapterTitle} done!${NOTICED}`,
      action: tellMe,
    };
    // Once in a book, at the end of one of the free taste's chapters, while the server says it can
    // be had here (ADR 0069): who's who, in place of the usual note. Asked only of a reader who has
    // not chosen a book yet; the choice itself is made in the cast, never here. The server answers
    // nobody who has not answered the notice about AI companies (403): they are offered it all the
    // same. No answer at all, and the notice could not be shown either.
    const offered = () => mayOfferTaste(mothliStanding(), aiConsentNeed(), bookId) &&
      !firstNotes().has(tasteNote(aiConsentNeed(), bookId));
    if (offered() && chaptersFinished(manifest.atoms, bookmark) <= TASTE_CHAPTERS) {
      const asked = api.taste(bookId).then((found) => found.status === "open" && !found.book_id,
        (reason: { status?: number }) => reason.status === 403 && aiConsentNeed() === "asked");
      const late = new Promise<boolean>((resolve) => window.setTimeout(resolve, TASTE_WAIT_MS, false));
      void Promise.race([asked, late]).then((open) => {
        // Another chapter was finished while the server thought: the note is that one's.
        if (!here.current || readingState.lastSeenBookmark !== bookmark) return;
        // Asked, or a book chosen, meanwhile.
        if (!open || !offered()) return pushNote(done);
        noteFirst(tasteNote(aiConsentNeed(), bookId));
        pushNote({ id: noteId, text: tasteAsk(chapterTitle), action: { label: TASTE_DOOR, run: () => {
          dismissNote(noteId);
          openConversation(null, null, "people");
        } } });
      });
      return;
    }
    pushNote(done);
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

  const doneReminding = () => {
    noteRefresherAnswered(bookId);
    setOfferAnswered(true);
  };
  const openConversation = (
    action: "recap" | null = null,
    seed: CompanionSeed | null = null,
    tab: CompanionTab = "talk",
    personId: EntityId | null = null,
    connections = false,
  ) => {
    setInitialAction(action);
    if (seed) setCompanionSeed(seed);
    setCompanionNav({ tab, personId, connections, nonce: Date.now() });
    workspaceTriggerRef.current = document.activeElement as HTMLElement | null;
    setAskOpen(true);
    dismiss();
  };
  const opened = readerReady && !!pos;
  const castShown = useRef(false);
  useEffect(() => {
    if (arrive !== "cast" || !opened || !chat || castShown.current) return;
    castShown.current = true;
    openConversation(null, null, "people");
  }, [arrive, opened, chat]);
  const closeWorkspace = () => {
    unInertGrid();
    setAskOpen(false);
    setReminderLimit(null);
    dismiss();
    workspaceTriggerRef.current?.focus();
  };
  const returnToConversation = () => {
    if (sourceReturn) void engine.goTo(sourceReturn.cfi);
    setInitialAction(null);
    if (sourceReturn?.destination === "notebook") {
      setNotebookOpenTo("resume");
      setNotebookOpenRequest((value) => value + 1);
    } else setAskOpen(true);
    setSourceReturn(null);
  };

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
    if (pendingJump || startOverOpen || modalOpen || returning || reminding) return;
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") dismiss();
    if (event.key === "ArrowRight") engine.next();
    else if (event.key === "ArrowLeft") engine.prev();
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
    if (readerBookmark < 1 || !chat || (mothliEnded && tasteThrough === null)) {
      setCast([]);
      return;
    }
    let live = true;
    // Every kind that can be named: people, places, groups and things (an older server: people).
    Promise.resolve()
      .then(() => api.entities(bookId, readerBookmark))
      .then((found) => {
        if (live && found && found.as_of_chapter <= readerBookmark)
          setCast(found.entities.filter((entry) => entry.first_seen <= readerBookmark).map((entry) => ({
            entity_id: entry.entity_id, canonical_name: entry.name, type: entry.type,
            revealed_at: entry.first_seen, aliases: entry.aliases })));
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [bookId, readerBookmark, memoryRefresh, chat, mothliEnded, tasteThrough]);
  useEffect(() => {
    engine.setNames(cast, nameTapsOn);
  }, [cast, nameTapsOn, engine]);

  // The web's engine answers at once (`AnchorSource`).
  const pageAnchorNow = (edge: "start" | "end") => {
    const asked = session.anchors?.(edge);
    return asked instanceof Promise ? undefined : asked;
  };
  const visible = usePassageVisibility();
  const sceneScope = JSON.stringify([bookId, offlineOwner, readingPass, currentAnchor?.cfi, readVersion, visible]);
  useEffect(() => { setScenePage(null); }, [sceneScope]);
  useEffect(() => {
    if (!scenePage && !exploring && !returning) return;
    const pages = session.pagesRead;
    pages?.pause();
    return () => pages?.resume();
  }, [scenePage, exploring, session, returning]);
  // Everything is asked from the page the reader is on; nothing past it is shown, whatever comes.
  const readPlace = (at?: ReadAnchor) => {
    const before = at ?? pageAnchorNow("start");
    if (!before || !engine.view) throw new Error("Reading place unavailable");
    return before;
  };
  const listed = <C extends { atom: number }>(chapters: C[], before: ReadAnchor) => chapters
    .filter((chapter) => chapter.atom <= before.atom)
    .map((chapter) => ({ ...chapter, label: chapterName(chapter.atom) ?? "Earlier scene" }));
  const locateScene = async (scene: CharacterScene, signal: AbortSignal): Promise<LocatedScene> => {
    const view = engine.view;
    if (!view || !manifest) throw new Error("Reading place unavailable");
    return { scene, label: chapterName(scene.atom) ?? "Earlier scene", cfi: await sceneCFI(view, manifest.atoms, sceneAnchor(scene), signal) };
  };
  // The volumes before this one, when it is in a series: a reader who pays has them in every card.
  const remembers = chat && !mothliEnded && (!hosted || mothliPaying);
  // Within the free taste's chapters only: past them it could not say where the reader left off.
  const canReturn = (remembers || (chat && tasteThrough !== null && currentAtom < tasteThrough)) &&
    readingState.openingGap !== undefined;
  const returnScope = JSON.stringify([sceneScope, currentAtom, canReturn, pos?.bookmark]);
  useEffect(() => {
    const clear = () => setReturning(null);
    window.addEventListener("offline", clear);
    window.addEventListener("pagehide", clear);
    return () => {
      window.removeEventListener("offline", clear);
      window.removeEventListener("pagehide", clear);
    };
  }, []);
  // Invalidate on a new page, pass, read map, entitlement or owner. The open receipt
  // is rendered only for its exact scope, including before effect cleanup.
  useEffect(() => {
    setReturning(previous => previous?.scope === returnScope ? previous : null);
  }, [returnScope]);
  const catchUp = (moment: ReturnMoment) => {
    if (!canReturn || !readerReady || !pos) return;
    // A question can confirm the visible page. A reminder must never do that.
    const place = pageAnchorNow("start") ?? {
      position_epoch: readingPass, bookmark: Math.min(currentAtom, pos.bookmark),
    };
    if (askOpen) closeWorkspace();
    dismiss();
    setReturning({ scope: returnScope, moment, place });
  };
  const resume = () => {
    dismiss();
    setReturning(null);
    requestAnimationFrame(() => gridRef.current?.querySelector<HTMLElement>("#main")?.focus());
  };
  const earlier = useEarlier(bookId, JSON.stringify([offlineOwner, readingPass, readerBookmark, memoryRefresh, readVersion, askOpen]),
    remembers && pos != null);
  // None of the book's own chapters finished: a cover and a title page are behind at once.
  const unbegun = !!manifest && !!pos && chaptersFinished(manifest.atoms, pos.bookmark) === 0;
  const sequelUnopened = !!earlier && unbegun && readingState.openingGap == null && remembers;
  const refresher = useRefresher(bookId, sequelUnopened);
  const reminder = refresher && sequelUnopened && worthOffering(refresher) ? refresher : null;
  const offering = !!reminder && !offerAnswered;
  // Nobody is "back in" a sequel they have not begun: the reminder is its welcome, once.
  const welcomed = unbegun && readingState.openingGap == null && (earlier === null || refresher === null || !!reminder);
  // One question at a time: a sequel's reminder first, and "Start reading" there answers both.
  const askPlace = askStart && earlier !== null && (refresher !== null || offerAnswered) && !offering;
  const sceneLookup: SceneLookup | undefined = currentAnchor && manifest && !mothliEnded ? {
    scope: JSON.stringify([sceneScope, readVersion, offlineOwner]),
    navigationScope: JSON.stringify([replyScope, currentAnchor.atom]),
    exploring: setExploring,
    earlier: earlier ?? undefined,
    onRevoked: () => {
      askSessionRef.current?.hide();
      void refreshReadShare();
    },
    atlas: async (signal, bookmark, edit) => api.atlas(bookId, readPlace(), signal, bookmark, edit),
    find: async (person, signal, at) => {
      const before = readPlace(at);
      const { scene } = await api.lastScene(bookId, person, before, signal);
      if (!scene || signal.aborted) return null;
      return locateScene(scene, signal);
    },
    history: async (person, signal, opts) => {
      const before = readPlace();
      const found = await api.encounters(bookId, person, { anchor: before, ...opts }, signal);
      return { chapters: listed(found.chapters, before), next: found.next,
        first: found.first && found.first.atom <= before.atom ? found.first : null };
    },
    mentions: async (query, signal, opts) => {
      const before = readPlace();
      const found = await api.mentions(bookId, { anchor: before, query, ...opts }, signal);
      return { chapters: listed(found.chapters, before), next: found.next, matched: found.matched };
    },
    locate: locateScene,
    open: (result, trail) => setScenePage({ result, scope: sceneScope, trail, opener: (trail || result.fromAnswer) ? document.activeElement : null }),
  } : undefined;

  // On a new reader's first pages, in the footer's place, until they have looked something up or
  // finished a chapter (ADR 0069): how to see what a word means, on pages where one can be picked
  // (front matter the book's pieces leave out has no anchor, and its words cannot be; a cover has none).
  const first = useFirstNotes();
  const untold = first.has("began") && !first.has("done:word") && !first.has("chapter");
  const begun = !!manifest && !!pos && !unbegun;
  useEffect(() => {
    if (untold && begun) noteFirst("chapter");
  }, [untold, begun]);
  const [answers, setAnswers] = useState(false);
  useEffect(() => {
    if (!untold || !manifest) return;
    let live = true;
    void canLookUp(manifest.content_language).then((can) => live && setAnswers(can));
    return () => {
      live = false;
    };
  }, [untold, manifest]);
  const askingPlace = askPlace && startingChapters.length > 1;
  const words = !!currentAnchor && (manifest?.atoms[currentAtom]?.char_len ?? 0) > 1;
  const hint = untold && answers && words && unbegun && readerReady && !askingPlace && !readOffer && !pendingJump && !startOverOpen;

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
              searchableChapters={searchableChapters}
              searchUnavailable={!searchMapKnown}
              onSearchOpen={searchableChapters < (pos?.bookmark ?? 0) ? refreshSearchMap : undefined}
              searchScope={JSON.stringify([replyScope, readVersion])}
              onBack={() => engine.view?.history.back()}
              onForward={() => engine.view?.history.forward()}
              onNavigate={navigateToToc}
              onSearch={searchReadPages}
              onSearchNavigate={(result) => {
                void engine.select(result.cfi);
              }}
              readShare={mapped ? readShare : undefined}
              onMarkRead={mapped ? (atom, read) => void markRead(atom, read) : undefined}
            />
            <ReaderMarks
              marks={marks}
              selection={readerSelection}
              lookup={readerSelection && manifest && <SelectionLookup key={readerSelection.text} text={readerSelection.text}
                language={manifest.content_language} cast={cast}
                onName={(person, calledAs, anchor) => {
                  clearReaderSelection();
                  setNameCard({ person, calledAs, anchor, before: null });
                }} />}
              currentAnchor={currentAnchor}
              exportUrl={
                readingState.hostedMarks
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
              getMarkdown={() => notebookFile(bookId, bookFileName(title),
                { title, chapters: manifest?.atoms ?? [], marks })}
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
                void engine.goTo(mark.anchor.cfi);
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
              sourceBook={bookId}
              sceneLookup={sceneLookup}
              keptBackReplies={keptBack}
              hasPriorPassages={hasPriorPassages}
              onTalkAboutSelection={passageHelp ? () => openConversation() : undefined}
              onNavigateReply={(reply) => {
                const citation = reply.citations[0];
                if (citation) void engine.goTo(citation.cfi ?? citation.href);
              }}
              onDeleteReply={(id, filedPass) => {
                try {
                  // Filed under the reading pass it was kept in, which may be an earlier one.
                  const pass = filedPass ?? String(readingPass);
                  saveReplies(keptReplies.filter((kept) => kept.pass === pass && kept.reply.id !== id)
                    .map((kept) => kept.reply), pass);
                  setMarksStatus("Deleted");
                } catch {
                  setMarksStatus("Couldn’t delete. Try again.");
                }
              }}
              onClearSelection={clearReaderSelection}
            />
            <ReaderTTS getView={() => engine.view} getVisibleRange={() => engine.visibleRange} inactive={modalOpen || startOverOpen} stopForRecap={!!returning || !!reminding} resetKey={bookId} />
            <ReaderControls
              preferences={preferences}
              onChange={changePreferences}
              status={preferenceStatus}
              nameTaps={nameTapsOn}
              onNameTapsChange={chat ? changeNameTaps : undefined}
              onStartOver={pos && pos.bookmark > 0 ? () => {
                readingState.paused = true;
                setStartOverError(null);
                setStartOverOpen(true);
              } : undefined}
            />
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
                  readingState.fromChapterStart = stuck.stage === "placing";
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
        {askingPlace && readerReady && !readOffer && !pendingJump && !startOverOpen && (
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
              readingState.paused = false;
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
            onClick={() => { dismiss(); engine.prev(); }}
          >
            <Icon name="arrowLeft" size={20} />
          </button>
          {hint ? <p className="mr-hint m-hand">
            <Moth size={24} glow={false} still />
            {window.matchMedia?.("(pointer: fine)").matches ? DOUBLE_CLICK_A_WORD : HOLD_A_WORD}
          </p> : <div className="mr-progress">
            <span>{manifest?.atoms.length ? chapterLine(manifest.atoms, currentAtom, pos?.bookmark ?? 0, unit) : "Preparing your pages"}</span>
            <div className="mr-bar" aria-hidden="true">
              <div style={{ width: `${percent}%` }} />
            </div>
            <span className="mr-percent">{percent}%</span>
            {readerReady && minutesLeftLabel(minutesLeft, unit) && (
              <span className="mr-time">{minutesLeftLabel(minutesLeft, unit)}</span>
            )}
          </div>}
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
                onClick={() => session.finishBook(finishCandidate, manifest.atoms.length)}
              >
                Finish book
              </Button>
            )}
          <button
            className="page-nav next mr-turn mr-turn--next"
            aria-label="Next page"
            disabled={!readerReady || startOverOpen || !!pendingJump}
            onClick={() => { dismiss(); engine.next(); }}
          >
            <Icon name="arrowRight" size={20} />
          </button>
        </footer>

        {!askOpen && chat && (
          <MothCorner
            note={latestNote}
            disabled={!pos}
            welcome={
              welcomeBack && pos && !welcomed && canReturn && readerReady && manifest &&
              (pos.bookmark > 0 || readingState.openingGap != null) &&
              !finishedTheBook(manifest.atoms, 0, pos.bookmark) && !askingPlace && !readOffer ? (
                <ReturnNote moment={welcomeBack.moment} chapter={chapterLabel || readerPlace || ""}
                  open={() => catchUp(welcomeBack.moment)} dismiss={resume} />
              ) : welcomeBack && pos && !welcomed && remembers && !canReturn ? (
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
              ) : reminder && offering ? (
                <RefresherOffer
                  refresher={reminder}
                  onOpen={setReminding}
                  onDismiss={doneReminding}
                  onStart={() => {
                    doneReminding();
                    closeStartingPlace();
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
      {returning && returning.scope === returnScope && canReturn && visible && (
        <ReturnSheet bookId={bookId} title={title} place={returning.place} moment={returning.moment}
          sequel={!!earlier} close={resume} person={(id, through) => {
            setReturning(null);
            setReminderLimit(through);
            openConversation(null, null, "people", id);
          }} history={through => {
            setReturning(null);
            setReminderLimit(through);
            openConversation(null, null, "story");
          }} />
      )}
      {askOpen && chat && (
        <AskTheBook
          bookId={bookId}
          hosted={hosted}
          bookmark={Math.min(reminderLimit ?? readerBookmark, readerBookmark)}
          sceneLookup={sceneLookup}
          prepareReadContext={prepareReadContext}
          onChaptersRead={() => void refreshReadShare()}
          memoryRefresh={memoryRefresh}
          onCatchUp={canReturn && readerReady ? () => catchUp("quick") : undefined}
          onRemind={reminder ? () => setReminding("story") : undefined}
          finishedChapters={reminderLimit ?? pos?.bookmark}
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
            void engine.goTo(citation.cfi ?? citation.href);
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
          chapterName={chapterName}
          calledAs={nameCard.calledAs}
          anchor={nameCard.anchor}
          onAsk={(name) => {
            setNameCard(null);
            openConversation(null, { id: `ask-${Date.now()}`, kind: "ask", prompt: remindPrompt(name, nameCard.person.type) });
          }}
          onConnections={(id) => {
            setNameCard(null);
            openConversation(null, null, "people", id, true);
          }}
          onMore={(id) => {
            setNameCard(null);
            openConversation(null, null, "people", id);
          }}
          onClose={closeNameCard}
        />
      )}
      {scenePage && scenePage.scope === sceneScope && sceneLookup && sourceFile.current && (
        <ScenePage key={`${scenePage.result.label}|${scenePage.result.cfi}`}
          result={scenePage.result} file={sourceFile.current} preferences={preferences}
          trail={scenePage.trail} locate={sceneLookup.locate}
          onBack={() => {
            setScenePage(null);
            setNameCard(null);
            const closing = compactShell && askOpen && !scenePage.result.fromAnswer;
            if (closing) closeWorkspace();
            // A row of a list gets focus back while its list is still on screen.
            const row = !closing && scenePage.opener instanceof HTMLElement && scenePage.opener.isConnected ? scenePage.opener : null;
            requestAnimationFrame(() => (row ?? gridRef.current?.querySelector<HTMLElement>("#main"))?.focus());
          }} />
      )}
      {reminding && refresher && (
        <RefresherSheet refresher={refresher} at={reminding} {...(offering ? {} : { title: "Before this book", done: "Done" })} onClose={() => {
          setReminding(null);
          // Asked for from the conversation, it goes back there.
          if (!offering) return;
          doneReminding();
          closeStartingPlace();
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
            void engine.select(cfi);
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

/** Where an open that never finished stopped, in words a screenshot can carry back. */
const OPENING_STAGES: Record<OpeningStage, string> = {
  fetching: "fetching the book",
  unpacking: "unpacking the book file",
  opening: "laying out the pages",
  marks: "putting back your highlights",
  map: "checking what you’ve read",
  placing: "finding your page",
};

const OPENING_LINES = ["Opening your book…", "Smoothing the pages flat…", "Finding your page…"];

/** While the book opens: what's happening, a line at a time (the first is what's announced). */
function OpeningLine() {
  const line = useCycle(OPENING_LINES, 1800);
  return <span key={line} className="mr-loading-line">{line}</span>;
}
