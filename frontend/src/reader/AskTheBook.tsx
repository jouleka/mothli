import { usePassageVisibility } from "./usePassageVisibility";
import { AnswerPassages } from "./AnswerPassages";
import type { SceneLookup } from "./LastScene";
import {
  type FormEvent,
  type MutableRefObject,
  type ReactNode,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { api, ApiError, type AskCitation, type EntityId, type ReadFrontier, type ReadSkipped } from "../api";
import {
  type AskExchange,
  type AskSession,
  type BookAsk,
  type BookChatPorts,
  cancelReply,
  clearConversation,
  dropStoredConversations,
  EXCHANGE_CAP,
  loadHistory as loadServerHistory,
  retainSession,
  sendKeptQuestion,
  sendQuestion,
} from "../companion/bookChat";
import { castOutOfBounds, closeoutOutOfBounds, exchangeShown, namesFromPoint } from "../companion/checks";
import { HISTORY_UNREACHABLE, readableAnswer } from "../companion/lines";
import { browserClock, browserIds, browserOwner, browserStorageKeys, browserStore } from "../companion/web";
import { Button } from "../ui/Button";
import { companionErrors, needsPlan } from "../ui/companionPause";
import { Icon } from "../ui/Icon";
import { Moth, type MothMood } from "../ui/Moth";
import { KEPT_SAID, KeptQuestion, MothliInvitation, TasteDoor, TasteEnd } from "../ui/MothliPlan";
import { dropKeptQuestion, keptQuestions, useKeptQuestion } from "../ui/keptQuestion";
import { mothliClosed, useAiConsentNeed, useMothliClosed, useMothliStanding, useTaste } from "../ui/mothliStanding";
import { type ChapterName, PeoplePanel, remindPrompt, StoryPanel } from "./StoryMemory";
import { activeOfflineOwner } from "../pwa/offline";
import { keepTabFocusInside } from "./focusTrap";
import type { ReaderSelection } from "./ReaderMarksPanel";
import { useCycle } from "../ui/useCycle";
import { CountAsRead } from "./CountAsRead";
import { randomUuid } from "./uuid";
import { untilNotesReady } from "./closeoutWait";
import { PanelResizeHandle } from "./PanelResize";
import "./mothli-conversation.css";
import "./companion.css";

export type SavedCompanionReply = {
  id: string;
  body: string;
  question: string;
  citations: AskCitation[];
  passageIds?: string[];
  asOfChapter: number;
};
/** A moment where Mothli speaks first. `recap` is already in hand; `closeout` is fetched on open. */
export type CompanionSeed =
  | { id: string; kind: "recap"; label: string; text: string; asOfChapter: number }
  | { id: string; kind: "closeout"; label: string; chapter: number }
  | { id: string; kind: "ask"; prompt: string };
export type CompanionTab = "talk" | "people" | "story";
// The session, its merge with the server's copy, sending and the checks are the companion core's
// (companion/bookChat.ts); this panel draws them.
export type { AskSession } from "../companion/bookChat";
const spokenSeeds = new Set<string>();
const KEEP_HINT_KEY = "mothli.keepHintSeen";
/** The book conversation's ports: the web's `api`, this browser's storage, clock and ids. */
const bookChatPorts: BookChatPorts = {
  api,
  store: browserStore,
  clock: browserClock,
  ids: browserIds,
  owner: browserOwner,
  closed: () => mothliClosed(),
  kept: keptQuestions,
  errors: companionErrors,
  // Before each new session, drop the whole conversations earlier versions kept in this browser.
  dropLegacyConversations: () => dropStoredConversations(browserStore, browserStorageKeys),
};
/** Where the thread opens: at the latest exchange. */
function latestTop(node: HTMLElement): number {
  return node.querySelector<HTMLElement>("[data-latest-exchange]")?.offsetTop ?? 0;
}

export function AskTheBook({
  bookId,
  bookmark,
  onNavigate,
  sceneLookup,
  onClose,
  sessionRef,
  embedded = false,
  compact = false,
  readingPass = 0,
  selection,
  onClearSelection,
  onSaveReply,
  onOpenNotebook,
  chapterName,
  resize,
  initialAction,
  prepareReadContext,
  onChaptersRead,
  onRemind,
  onCatchUp,
  memoryRefresh = 0,
  finishedChapters,
  readVersion = 0,
  throughCurrentPage = false,
  seed = null,
  chapterLabel = "",
  initialTab = "talk",
  navigate = null,
  hosted = false,
  bookTitle = "",
  place = null,
}: {
  bookId: string;
  /** Hosted mode: replies come only as a stream; there is no non-streamed reply to fall back on
   * (ADR 0043), so a reply that cannot stream is a failed reply, not a second request. */
  hosted?: boolean;
  bookmark: number;
  sceneLookup?: SceneLookup;
  onNavigate: (citation: AskCitation) => void;
  onClose: () => void;
  workspaceNavigation?: ReactNode;
  sessionRef?: MutableRefObject<AskSession | null>;
  embedded?: boolean;
  compact?: boolean;
  readingPass?: number | string;
  selection?: ReaderSelection | null;
  onClearSelection?: () => void;
  onSaveReply?: (reply: SavedCompanionReply) => void;
  /** Opens the Notebook on what was kept from Mothli: where a saved reply went. */
  onOpenNotebook?: () => void;
  /** The book's own chapter name for a piece ("Chapter 2"), as the footer counts them. */
  chapterName?: ChapterName;
  /** The side panel's width, when the reader may resize it (beside the book, not on a phone). */
  resize?: { width: number | null; onWidth: (width: number | null) => void };
  initialAction?: "recap" | null;
  prepareReadContext?: () => Promise<ReadFrontier | null>;
  /** The reader told Mothli, from a reply, that some chapters are read: refresh what shows it. */
  onChaptersRead?: () => void;
  /** In a sequel not begun yet, "Catch me up" is about the volumes before it. */
  onRemind?: () => void;
  onCatchUp?: () => void;
  /** Changes as more of the book is extracted, so the cast and story so far fetch again. */
  memoryRefresh?: number;
  /** The reader's chapter counter, for the cast and story so far to tell whether their notes are
   * still catching up with it. */
  finishedChapters?: number;
  /** Changes whenever the reader changes what counts as read other than by turning pages (a
   * chapter marked read or not read, an "I've read…" offer): the conversation is asked for again. */
  readVersion?: number;
  throughCurrentPage?: boolean;
  seed?: CompanionSeed | null;
  chapterLabel?: string;
  initialTab?: CompanionTab;
  navigate?: { tab: CompanionTab; personId: EntityId | null; connections?: boolean; nonce: number } | null;
  /** The book's title and the chapter the reader is in ("chapter 12", as the footer counts it),
   * for the invitation under a question kept for a reader who does not pay. */
  bookTitle?: string;
  place?: string | null;
}) {
  const localSessionRef = useRef<AskSession | null>(null);
  const retainedSession = sessionRef ?? localSessionRef;
  const owner = activeOfflineOwner();
  const pass = String(readingPass);
  // Advancing the read boundary never discards the discussion. Rewinding or resetting
  // creates a new in-memory session so late results cannot reveal a later boundary; the new
  // session shows nothing until the server's conversation has been loaded for it.
  const session = retainSession(retainedSession, { bookId, bookmark, owner, readingPass: pass }, bookChatPorts);
  const { question, exchanges, pendingQuestion, streaming, busy, error, history } =
    useSyncExternalStore(
      session.subscribe,
      session.getSnapshot,
      session.getSnapshot,
    );
  const rootRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const conversationRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef(document.activeElement as HTMLElement | null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  const titleId = useId();
  const [confirmClear, setConfirmClear] = useState(false);
  const [liveOffer, setLiveOffer] = useState<{ id: string; offers: ReadSkipped[] } | null>(null);
  const [saveError, setSaveError] = useState("");
  const [saved, setSaved] = useState<Set<string>>(new Set());
  // A first-time reader sees one quiet line under the latest reply saying what keeping does,
  // until they keep one or say they have it. Remembered in this browser only.
  const [keepHint, setKeepHint] = useState(() => {
    try {
      return localStorage.getItem(KEEP_HINT_KEY) == null;
    } catch {
      return false;
    }
  });
  const hideKeepHint = useCallback(() => {
    setKeepHint(false);
    try {
      localStorage.setItem(KEEP_HINT_KEY, "1");
    } catch {
      /* The hint simply comes back next time. */
    }
  }, []);
  const [peopleOpen, setPeopleOpen] = useState(false);
  const [people, setPeople] = useState<{ name: string; entity_id: EntityId }[]>(
    [],
  );
  const [peopleBusy, setPeopleBusy] = useState(false);
  const [peopleError, setPeopleError] = useState("");
  const thinkingLine = useCycle(BOOK_THINKING_LINES, 2600, busy);
  const [aiDisclosure, setAiDisclosure] = useState(() => {
    try {
      return localStorage.getItem("litlet.pip.introduced") !== "yes";
    } catch {
      return true;
    }
  });
  const [tab, setTab] = useState<CompanionTab>(initialTab);
  const [focusPerson, setFocusPerson] = useState<EntityId | null>(null);
  useEffect(() => setTab(initialTab), [initialTab]);
  useEffect(() => {
    if (!navigate) return;
    setTab(navigate.tab);
    setFocusPerson(navigate.personId);
  }, [navigate?.nonce]);
  // Where the reader stands with Mothli (ADR 0045, ADR 0046). Without the plan (new, or ended):
  // one invitation in place of each tab's content, and nothing of the conversation, the cast or
  // the notes is asked for or shown.
  const standing = useMothliStanding();
  const closed = useMothliClosed();
  // Waiting for the reader's OK about AI companies (ADR 0047): the consent step needs the panel's
  // height for what it says, so the shortcuts wait until the reader has agreed.
  const consentNeed = useAiConsentNeed();
  // The free taste running in this book (ADR 0066): the cast and "Story so far" open, up to this
  // chapter; the chat stays closed.
  const taste = useTaste(bookId);
  const through = typeof taste === "number" ? taste : null;
  const shut = closed && (tab === "talk" || through === null);
  const finished = through === null || finishedChapters === undefined ? finishedChapters : Math.min(finishedChapters, through);
  const wasClosed = useRef(shut);
  // A question asked without the plan is kept for this book on this device, and sent once the
  // reader joins (ui/keptQuestion.ts).
  const kept = useKeptQuestion({ book: bookId });
  const keptAtOpen = useRef(kept);
  const modal = !embedded || compact;
  const isCurrent = () =>
    retainedSession.current === session && activeOfflineOwner() === owner;

  // The question as it is sent now, and the conversation the server keeps (companion/bookChat.ts).
  const ask: BookAsk = {
    session,
    isCurrent,
    bookId,
    bookmark,
    hosted,
    selection,
    prepareReadContext,
    onOffers: (exchangeId, offers) => setLiveOffer(offers?.length ? { id: exchangeId, offers } : null),
    onShown: () => setPeopleOpen(false),
  };
  // The conversation shown is the server's: it hides a turn once the text it was written from
  // is no longer read, so no copy kept here may stand in for it. Returns whether it loaded.
  const loadHistory = (): Promise<boolean> => loadServerHistory(bookChatPorts, ask);
  // On open, for a new reading pass, whenever what counts as read was changed by hand, and when
  // the reader joins the plan (the conversation comes back).
  const active = usePassageVisibility();
  // On reopening the panel, even a retained "ready" session can predate a same-page
  // rewind. The history merge always replaces sourced exchanges with fresh rows.
  const [held] = useState(() => new WeakSet(exchanges.filter(e => e.answer.passages?.length)));
  const visibleExchanges = exchanges.filter(exchange => exchangeShown(exchange, bookmark) &&
    (!exchange.answer.passages?.length || (active && !held.has(exchange) && history === "ready")));
  useEffect(() => {
    if (active) void loadHistory();
    else if (session.getSnapshot().exchanges.some(e => e.answer.passages?.length)) session.hide();
  }, [session, readVersion, closed, active]);
  // Back from the invitation: the box takes focus if the invitation had it.
  useEffect(() => {
    const active = document.activeElement;
    if (wasClosed.current && !shut && (!active || active === document.body))
      (inputRef.current ?? rootRef.current?.querySelector<HTMLElement>(".lp-companion-tabs .is-active"))?.focus({ preventScroll: true });
    wasClosed.current = shut;
  }, [shut]);

  useEffect(() => {
    // Without the plan the invitation's words take focus, so they are read out.
    if (!mothliClosed()) inputRef.current?.focus({ preventScroll: true });
    const keydown = (event: KeyboardEvent) => {
      // Another modal sheet over this panel (the plan sheet) owns the keyboard while it is open.
      const active = document.activeElement;
      if (active && !rootRef.current?.contains(active) && active.closest("[aria-modal='true']")) return;
      if (
        event.key === "Escape" &&
        (modal || rootRef.current?.contains(document.activeElement))
      ) {
        event.preventDefault();
        event.stopPropagation();
        closeRef.current();
      } else if (modal) keepTabFocusInside(rootRef.current, event);
    };
    document.addEventListener("keydown", keydown);
    return () => {
      document.removeEventListener("keydown", keydown);
      if (triggerRef.current && document.contains(triggerRef.current))
        triggerRef.current.focus({ preventScroll: true });
    };
  }, [modal]);
  const restoreScroll = useRef(true);
  useEffect(() => {
    const node = conversationRef.current;
    if (!node) return;
    if (restoreScroll.current && !exchanges.some(e => held.has(e) && history === "ready")) {
      restoreScroll.current = false;
      if (session.scrollTop != null) {
        node.scrollTop = session.scrollTop;
        return;
      }
    }
    if (busy) node.scrollTop = node.scrollHeight;
    else node.scrollTop = latestTop(node);
  }, [visibleExchanges.length, busy, streaming]);
  useEffect(() => {
    setPeopleOpen(false);
    setPeople([]);
    setPeopleError("");
    setPeopleBusy(false);
    setSaveError("");
    setConfirmClear(false);
  }, [bookId, owner, pass, bookmark]);

  const send = (value?: string, bookScope = false) => sendQuestion(bookChatPorts, ask, value, bookScope);
  const openPeople = async () => {
    if (peopleBusy) return;
    let expectedBookmark=bookmark;
    const currentPeople = () => isCurrent() && session.bookmark === expectedBookmark;
    setPeopleOpen(true);
    setPeopleBusy(true);
    setPeopleError("");
    try {
      const graph = await api.graph(bookId, bookmark);
      if (!currentPeople() || castOutOfBounds(graph.as_of_chapter, bookmark)) return;
      if (graph.characters.length) {
        setPeople(graph.characters.map((person) => ({name:person.canonical_name, entity_id:person.entity_id})));
      } else if (prepareReadContext) {
        const point=await prepareReadContext();
        if (!isCurrent() || !point) return;
        expectedBookmark=Math.max(bookmark,point.available_chapter);
        if (!currentPeople()) return;
        const result=await api.visiblePeople(bookId,point);
        if(currentPeople() && namesFromPoint(result.read_frontier, point))
          setPeople(result.names.map((name,index)=>({name,entity_id:-(index+1)})));
      } else setPeople([]);
    } catch (reason) {
      // A 404: this server keeps no names for the book (hosted mode, for now). Mothli needing
      // the plan: the invitation, no line.
      if (currentPeople() && !needsPlan(reason))
        setPeopleError(companionErrors.peopleErrorLine(reason));
    } finally {
      if (currentPeople()) setPeopleBusy(false);
    }
  };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void send();
  };
  const initialActionRef = useRef(false);
  useEffect(() => {
    if (initialAction === "recap" && !initialActionRef.current) {
      initialActionRef.current = true;
      if (!session.getSnapshot().busy) void send("Catch me up");
    }
  }, [initialAction, session]);
  // On a phone Mothli is a sheet over the page, and it should feel like an app's own screen:
  // - the page behind can't move: the body is pinned, and a swipe anywhere that isn't the
  //   conversation (or another list that can still scroll that way) is held, so iOS never pans the
  //   page under the keyboard and the sheet never has to chase it;
  // - the sheet fills exactly what's visible above the keyboard, following it frame by frame while
  //   it slides, moved with a transform (no relayout) rather than a new top;
  // - the canvas behind Safari's floating bars takes the sheet's colour, so no strip of page shows.
  // The latest words stay in view as the sheet gets shorter.
  useEffect(() => {
    if (!compact) return;
    const root = rootRef.current;
    const html = document.documentElement;
    const body = document.body;
    const pageY = window.scrollY;
    const held = {
      htmlOverflow: html.style.overflow, htmlBackground: html.style.backgroundColor,
      bodyOverflow: body.style.overflow, bodyBackground: body.style.backgroundColor,
      bodyPosition: body.style.position, bodyTop: body.style.top, bodyWidth: body.style.width,
      overscroll: body.style.overscrollBehavior,
    };
    const surface = root ? getComputedStyle(root).backgroundColor : "";
    html.style.overflow = "hidden";
    body.style.overflow = "hidden";
    body.style.overscrollBehavior = "none";
    body.style.position = "fixed";
    body.style.top = `-${pageY}px`;
    body.style.width = "100%";
    if (surface) {
      html.style.backgroundColor = surface;
      body.style.backgroundColor = surface;
    }
    const themeColor = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
    const heldTheme = themeColor?.content;
    if (themeColor && surface) themeColor.content = surface;

    const viewport = window.visualViewport;
    let lastHeight = -1;
    let lastTop = -1;
    const fit = () => {
      if (!root || !viewport) return;
      const height = Math.round(viewport.height);
      const top = Math.round(Math.max(0, viewport.offsetTop));
      if (height === lastHeight && top === lastTop) return;
      const thread = conversationRef.current;
      const atEnd = thread ? thread.scrollHeight - thread.scrollTop - thread.clientHeight < 24 : false;
      root.style.setProperty("--mothli-viewport-height", `${height}px`);
      root.style.setProperty("--mothli-viewport-top", "0px");
      root.style.transform = top ? `translate3d(0, ${top}px, 0)` : "";
      if (thread && atEnd && height < lastHeight) thread.scrollTop = thread.scrollHeight;
      lastHeight = height;
      lastTop = top;
    };
    let frame = 0;
    let until = 0;
    const follow = () => {
      fit();
      frame = performance.now() < until ? requestAnimationFrame(follow) : 0;
    };
    const followFor = (ms: number) => {
      until = Math.max(until, performance.now() + ms);
      if (!frame) frame = requestAnimationFrame(follow);
    };
    const followKeyboard = () => followFor(900);
    const nextFrame = () => followFor(0);

    // A swipe is held unless something under the finger can still scroll that way.
    let lastX = 0;
    let lastY = 0;
    const canScroll = (from: EventTarget | null, dx: number, dy: number) => {
      for (let node = from instanceof Element ? from : null; node && node !== root?.parentElement; node = node.parentElement) {
        const style = getComputedStyle(node);
        if (Math.abs(dy) >= Math.abs(dx) && /(auto|scroll)/.test(style.overflowY) && node.scrollHeight > node.clientHeight + 1) {
          if (dy > 0 && node.scrollTop > 0) return true;
          if (dy < 0 && node.scrollTop + node.clientHeight < node.scrollHeight - 1) return true;
        }
        if (Math.abs(dx) > Math.abs(dy) && /(auto|scroll)/.test(style.overflowX) && node.scrollWidth > node.clientWidth + 1) {
          if (dx > 0 && node.scrollLeft > 0) return true;
          if (dx < 0 && node.scrollLeft + node.clientWidth < node.scrollWidth - 1) return true;
        }
      }
      return false;
    };
    const touchStart = (event: TouchEvent) => {
      lastX = event.touches[0]?.clientX ?? 0;
      lastY = event.touches[0]?.clientY ?? 0;
    };
    const touchMove = (event: TouchEvent) => {
      if (event.touches.length !== 1) return; // pinch-to-zoom stays the reader's
      const x = event.touches[0].clientX;
      const y = event.touches[0].clientY;
      const dx = x - lastX;
      const dy = y - lastY;
      lastX = x;
      lastY = y;
      if (!dx && !dy) return;
      if (!canScroll(event.target, dx, dy) && event.cancelable) event.preventDefault();
    };

    fit();
    viewport?.addEventListener("resize", followKeyboard);
    viewport?.addEventListener("scroll", nextFrame);
    document.addEventListener("focusin", followKeyboard);
    document.addEventListener("focusout", followKeyboard);
    document.addEventListener("touchstart", touchStart, { passive: true });
    document.addEventListener("touchmove", touchMove, { passive: false });
    return () => {
      cancelAnimationFrame(frame);
      viewport?.removeEventListener("resize", followKeyboard);
      viewport?.removeEventListener("scroll", nextFrame);
      document.removeEventListener("focusin", followKeyboard);
      document.removeEventListener("focusout", followKeyboard);
      document.removeEventListener("touchstart", touchStart);
      document.removeEventListener("touchmove", touchMove);
      if (root) root.style.transform = "";
      if (themeColor && heldTheme != null) themeColor.content = heldTheme;
      html.style.overflow = held.htmlOverflow;
      html.style.backgroundColor = held.htmlBackground;
      body.style.overflow = held.bodyOverflow;
      body.style.backgroundColor = held.bodyBackground;
      body.style.position = held.bodyPosition;
      body.style.top = held.bodyTop;
      body.style.width = held.bodyWidth;
      body.style.overscrollBehavior = held.overscroll;
      if (pageY) window.scrollTo(0, pageY);
    };
  }, [compact]);
  // Mothli speaks first: a recap already in hand, or a chapter closeout fetched once on open.
  useEffect(() => {
    // The panel unmounts when closed, so a ref would forget: reopening must not replay the
    // last seed (a second paid closeout, a repeated question, or a duplicated recap).
    if (!seed || spokenSeeds.has(seed.id)) return;
    spokenSeeds.add(seed.id);
    setTab("talk");
    if (seed.kind === "ask") {
      void send(seed.prompt, true);
      return;
    }
    if (seed.kind === "recap") {
      session.update({
        exchanges: [
          ...session.getSnapshot().exchanges,
          {
            id: seed.id,
            question: seed.label,
            fromMothli: true,
            at: Date.now(),
            answer: {
              as_of_chapter: Math.min(seed.asOfChapter, bookmark),
              insufficient_evidence: false,
              claims: [],
              citations: [],
              cost: null,
              answer_type: "recap" as const,
              recap: seed.text,
            },
          },
        ].slice(-EXCHANGE_CAP),
      });
      return;
    }
    if (session.getSnapshot().busy) return;
    const requestToken = session.getSnapshot().requestToken + 1;
    session.update({ busy: true, error: "", pendingQuestion: null, requestToken });
    session.lastSent = null; // Retry after this sends what is in the box, never an older shortcut
    const isCurrentRequest = () => isCurrent() && session.getSnapshot().requestToken === requestToken;
    // A server with no chapter closeout (hosted mode, where Mothli's notes go into the chat
    // instead): ask the chat about the chapter, as the reader would have.
    let askInstead = false;
    // Notes on a just-finished chapter are still being taken: wait for them quietly (closeoutWait).
    void untilNotesReady(() => api.chapterCloseout(bookId, seed.chapter), isCurrentRequest)
      .then((result) => {
        if (!isCurrentRequest()) return;
        if (closeoutOutOfBounds(result, bookmark))
          throw new Error("unverified");
        session.update({
          exchanges: [
            ...session.getSnapshot().exchanges,
            { id: randomUuid(), question: seed.label, answer: result, fromMothli: true, at: Date.now() },
          ].slice(-EXCHANGE_CAP),
        });
      })
      .catch((reason: unknown) => {
        if (!isCurrentRequest()) return;
        if (reason instanceof ApiError && reason.status === 404) {
          askInstead = true;
          return;
        }
        session.update({ error: companionErrors.closeoutErrorLine(reason) });
      })
      .finally(() => {
        if (!isCurrentRequest()) return;
        session.update({ busy: false });
        if (askInstead) void send(`What did you notice in ${seed.label.replace(/^After /, "")}?`, true);
      });
  }, [seed?.id]);
  // The reader is on the plan (they just joined, or joined elsewhere before opening this book) and
  // Mothli is open to them (their OK about AI companies too, ADR 0047): the question kept for them
  // is sent, once, exactly as if they had just asked it. It is taken
  // out of keeping in the same step, so nothing sends it again; removed, there is nothing to take.
  // Where the server told nothing, it waits.
  useEffect(() => {
    sendKeptQuestion(bookChatPorts, ask, standing?.state === "paying" && !closed);
  }, [standing?.state, session, closed]);

  const askAbout = (prompt: string) => {
    setTab("talk");
    onClearSelection?.();
    void send(prompt, true);
    inputRef.current?.focus({ preventScroll: true });
  };

  // Which stored turns may be shown is the server's decision, made from what is read now. The
  // replies kept only here are still held to the chapter the reader has reached.
  const mood: MothMood = busy ? "thinking" : error ? "sleepy" : !visibleExchanges.length ? "curious" : "idle";
  const starters = selection
    ? ["What’s going on here?", "Why does this matter?"]
    : bookmark > 0 && !onRemind
      ? ["What just happened?", "What have I missed?"]
      : [];
  const chips = visibleExchanges.length ? [] : starters;
  const promptButtons = chips.map((prompt) => (
    <button key={prompt} type="button" className="lp-chip" disabled={busy} onClick={() => void send(prompt)}>
      {prompt}
    </button>
  ));
  const spoilerLine = (
    <p className="lp-spoiler-line">
      <Icon name="shield" size={14} />
      {selection && !closed ? "Only this passage" : throughCurrentPage && !closed ? "Only up to this page. No spoilers." : "Only what you’ve read. No spoilers."}
    </p>
  );
  const keepable = (exchange: AskExchange) =>
    !exchange.answer.insufficient_evidence && exchange.answer.answer_type !== "conversation";
  const lastKeepable = visibleExchanges.reduce((last, exchange, index) => (keepable(exchange) ? index : last), -1);

  const tasteDone = through !== null && (finishedChapters ?? 0) >= through &&
    <TasteEnd chapter={chapterName?.(through) ?? null} />;

  const composer = (
    // Keyed, so the box stays the same box (and keeps focus) when the panel changes between
    // the conversation and the kept question.
    <form key="composer" className="mothli-composer lp-composer" onSubmit={submit}>
      <label htmlFor={`${titleId}-message`} className="sr-only">
        Message Mothli
      </label>
      <textarea
        id={`${titleId}-message`}
        ref={inputRef}
        rows={1}
        maxLength={500}
        placeholder={selection ? "Ask about this passage…" : "Ask Mothli anything…"}
        value={question}
        // read-only, not disabled, while Mothli answers: a disabled box drops focus, and on
        // a phone that closes the keyboard after every message and jolts the whole sheet
        readOnly={busy}
        aria-busy={busy || undefined}
        onChange={(event) => session.update({ question: event.currentTarget.value })}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            void send();
          }
        }}
      />
      <Button
        type="submit"
        variant="primary"
        aria-label="Send message"
        className="mothli-send lp-send"
        disabled={busy || question.trim().length < 2}
      >
        <Icon name="arrowRight" size={18} />
      </Button>
    </form>
  );

  return (
    <div
      className={`mothli-panel mothli-conversation lp-companion${embedded ? " mothli-conversation--embedded" : " mothli-conversation--standalone"}${compact ? " mothli-conversation--compact" : ""}`}
      role={modal ? "dialog" : "complementary"}
      aria-modal={modal || undefined}
      aria-labelledby={titleId}
      ref={rootRef}
      data-tab={tab}
    >
      {resize && embedded && !compact && <PanelResizeHandle width={resize.width} onWidth={resize.onWidth} />}
      <header className="lp-companion-head">
        <div className="lp-companion-id">
          <span className="lp-moth-ring"><Moth mood={mood} size={42} glow={false} /></span>
          <div>
            <h2 id={titleId} className="lp-voice">Mothli</h2>
            <span key={busy ? thinkingLine : "rest"} className="lp-companion-status">{busy ? thinkingLine : selection ? "Your selected passage" : place ? place.charAt(0).toUpperCase() + place.slice(1) : "Reading along"}</span>
          </div>
        </div>
        <div className="lp-companion-head-actions">
          {!closed && tab === "talk" && (
            <Button
              variant="ghost"
              className="mothli-menu"
              aria-label="Conversation options"
              title="Conversation options"
              onClick={() => setConfirmClear(!confirmClear)}
            >
              <Icon name="more" size={17} />
            </Button>
          )}
          <Button
            variant="ghost"
            className="mothli-close"
            aria-label="Back to reading"
            title="Back to reading"
            onClick={onClose}
          >
            <Icon name={compact ? "arrowLeft" : "close"} size={18} />
            {compact && <span>Read</span>}
          </Button>
        </div>
        <nav className="lp-companion-tabs" aria-label="Mothli views">
          {(
            [
              ["talk", "Chat", "chat"],
              ["people", "Cast", "people"],
              ["story", "Story so far", "book"],
            ] as const
          ).map(([key, label, icon]) => (
            <button
              key={key}
              type="button"
              aria-pressed={tab === key}
              className={tab === key ? "is-active" : undefined}
              onClick={() => {
                setTab(key);
                if (key !== "people") setFocusPerson(null);
              }}
            >
              <Icon name={icon} size={16} />{label}
            </button>
          ))}
        </nav>
      </header>
      {shut && tab !== "talk" ? (
        <div className="lp-companion-body">
          <MothliInvitation key={tab} why={standing?.why ?? null} scope={rootRef} bookId={bookId} at={bookmark} />
        </div>
      ) : shut ? (
        // Without the plan the chat keeps its box: a question asked is kept, as the reader's own,
        // with the invitation about their book under it.
        <>
          <div className="mothli-thread lp-thread" role="region" aria-label="Book conversation">
            {kept ? (
              <KeptQuestion
                key={kept}
                question={kept}
                why={standing?.why ?? null}
                book={{ title: bookTitle, place }}
                earlier={kept === keptAtOpen.current}
                scope={rootRef}
                onEdit={() => {
                  dropKeptQuestion({ book: bookId });
                  session.update({ question: kept });
                  inputRef.current?.focus();
                }}
                onRemove={() => {
                  dropKeptQuestion({ book: bookId });
                  inputRef.current?.focus();
                }}
              />
            ) : (
              <MothliInvitation key={tab} why={standing?.why ?? null} scope={rootRef} />
            )}
          </div>
          <div className="mothli-bottom lp-bottom">
            {!kept && !selection && !consentNeed && chips.length > 0 && (
              <div className="mothli-shortcuts lp-starters" aria-label="Conversation shortcuts">
                <TasteDoor bookId={bookId} at={bookmark} onOpen={() => setTab("people")} />
                {promptButtons}
              </div>
            )}
            <div key="status" className="mothli-status lp-status" role="status" aria-live="polite">
              {kept && <span className="sr-only">{KEPT_SAID}</span>}
            </div>
            {composer}
            {spoilerLine}
          </div>
        </>
      ) : tab === "people" ? (
        <div className="lp-companion-body">
          <PeoplePanel
            sceneLookup={sceneLookup}
            bookId={bookId}
            bookmark={bookmark}
            place={onRemind ? undefined : finished}
            refresh={memoryRefresh}
            key={navigate?.nonce}
            initialConnections={navigate?.connections && navigate.personId === focusPerson}
            focusId={focusPerson}
            chapterName={chapterName}
            onAsk={(name, type) => askAbout(remindPrompt(name, type))}
          />
          {tasteDone}
        </div>
      ) : tab === "story" ? (
        <div className="lp-companion-body">
          <StoryPanel
            sequel={!!sceneLookup?.earlier}
            bookId={bookId}
            bookmark={bookmark}
            place={onRemind ? undefined : finished}
            refresh={memoryRefresh}
            chapterName={chapterName}
            through={tasteDone ? chapterName?.(through!) ?? undefined : chapterLabel}
            onOpenPerson={(id) => {
              setFocusPerson(id);
              setTab("people");
            }}
            onAskChapter={(title) => askAbout(`What stood out in ${title}?`)}
          />
          {tasteDone}
        </div>
      ) : (
        <>
          <div
            className="mothli-thread lp-thread"
            ref={conversationRef}
            onScroll={(event) => {
              session.scrollTop = event.currentTarget.scrollTop;
            }}
            role="region"
            aria-label="Book conversation"
          >
            {confirmClear && (
              <div className="mothli-clear lp-clear">
                <span>Start a fresh chat? Replies you kept stay in your Notebook.</span>
                <Button
                  variant="ghost"
                  onClick={() => {
                    // Empty now, clear the server's record, then show what the server has.
                    void clearConversation(bookChatPorts, ask);
                    setConfirmClear(false);
                    setPeopleOpen(false);
                    inputRef.current?.focus();
                  }}
                >
                  Clear
                </Button>
                <Button variant="ghost" onClick={() => setConfirmClear(false)}>
                  Keep
                </Button>
              </div>
            )}
            {history === "failed" && (
              <div className="mothli-clear lp-clear" role="group" aria-label="Earlier conversation">
                <span>{HISTORY_UNREACHABLE}</span>
                <Button variant="ghost" onClick={() => void loadHistory()}>
                  Try again
                </Button>
              </div>
            )}
            {!visibleExchanges.length && !busy && history === "ready" && (
              <div className="lp-hello">
                {!selection && (
                  <>
                    <img className="lp-plate" alt="" src="/illustrations/moth.webp" />
                    <h3>{bookmark > 0 && !onRemind ? "Where were we?" : "Let’s read together"}</h3>
                  </>
                )}
                <p className="lp-voice lp-hello-line">
                  {selection
                    ? "Ooh, good pick. What do you want to know about it?"
                    : onRemind
                      ? "Hi! A new book for us. Want a reminder of the one before? Tap “Catch me up”."
                    : bookmark > 0
                      ? "Hi! I’ve been reading along with you. Want a reminder of what just happened?"
                      : "Hi! I’m Mothli. Ask me about a character, a clue or a passage as you read."}
                </p>
                {aiDisclosure && (
                  <p className="lp-hello-fine">
                    I’ll stick to the pages you’ve read.{" "}
                    <button
                      type="button"
                      aria-label="Dismiss introduction"
                      onClick={() => {
                        setAiDisclosure(false);
                        try {
                          localStorage.setItem("litlet.pip.introduced", "yes");
                        } catch {
                          /* Optional preference. */
                        }
                      }}
                    >
                      Got it
                    </button>
                  </p>
                )}
              </div>
            )}
            {visibleExchanges.map((exchange, index) => (
              <section
                className={`mothli-exchange lp-exchange${exchange.fromMothli ? " lp-exchange--mothli-first" : ""}`}
                aria-label={exchange.fromMothli ? exchange.question : exchange.question ? `Question ${index + 1}` : "Earlier reply"}
                data-latest-exchange={index === visibleExchanges.length - 1 || undefined}
                key={exchange.id}
              >
                {exchange.fromMothli ? (
                  <p className="lp-moment-label">{exchange.question}</p>
                ) : (
                  exchange.question && <p className="mothli-question lp-you">{exchange.question}</p>
                )}
                <div className="mothli-reply lp-reply">
                  <div className="lp-reply-body">
                    <p>{readableAnswer(exchange.answer)}</p>
                    {liveOffer?.id === exchange.id && (
                      <CountAsRead offers={liveOffer.offers} onCounted={onChaptersRead} />
                    )}
                    {keepable(exchange) && (
                      <div className="mothli-reply-actions lp-reply-actions">
                        {!!exchange.answer.passages?.length && <AnswerPassages passages={exchange.answer.passages}
                          body={readableAnswer(exchange.answer)} bookId={bookId} lookup={sceneLookup} />}
                        {exchange.answer.citations.length > 0 && (
                          <details className="mothli-sources lp-sources">
                            <summary>
                              <Icon name="book" size={14} />
                              Pages
                            </summary>
                            <div>
                              {exchange.answer.citations.map((citation) => (
                                <button
                                  key={citation.id}
                                  type="button"
                                  onClick={() => {
                                    if (isCurrent()) onNavigate(citation);
                                  }}
                                >
                                  <span>
                                    {citation.title || "Passage"}
                                    <Icon name="arrowRight" size={14} />
                                  </span>
                                  <q>{citation.excerpt}</q>
                                </button>
                              ))}
                            </div>
                          </details>
                        )}
                        {onSaveReply && (saved.has(exchange.id) ? (
                          <span className="lp-kept" role="status">
                            <Icon name="check" size={14} />
                            <span>Kept in your Notebook</span>
                            {onOpenNotebook && (
                              <button type="button" className="lp-kept-open" onClick={() => isCurrent() && onOpenNotebook()}>
                                Open Notebook
                              </button>
                            )}
                          </span>
                        ) : (
                          <Button
                            variant="ghost"
                            className="mothli-save lp-save"
                            icon="bookmark"
                            title="Keep this reply in your Notebook to read again later"
                            onClick={() => {
                              if (!isCurrent()) return;
                              try {
                                onSaveReply({
                                  id: exchange.id,
                                  body: readableAnswer(exchange.answer),
                                  question: exchange.question,
                                  citations: exchange.answer.citations,
                                  ...(exchange.answer.passages?.length ? { passageIds: exchange.answer.passages.map(p => p.id) } : {}),
                                  asOfChapter: exchange.answer.as_of_chapter,
                                });
                                setSaved(new Set([...saved, exchange.id]));
                                setSaveError("");
                                hideKeepHint();
                              } catch {
                                setSaveError("Couldn’t keep that reply. Try Keep in Notebook again.");
                              }
                            }}
                          >
                            Keep in Notebook
                          </Button>
                        ))}
                      </div>
                    )}
                    {onSaveReply && keepHint && !exchange.answer.passages?.length && !saved.has(exchange.id) && index === lastKeepable && (
                      <div className="lp-keep-hint">
                        <span>Like a reply? Keep it in your Notebook and find it there any time.</span>
                        <button type="button" onClick={hideKeepHint}>Got it</button>
                      </div>
                    )}
                  </div>
                </div>
              </section>
            ))}
            {busy && (
              <section className="mothli-exchange lp-exchange" aria-label="Sending message">
                {pendingQuestion && <p className="mothli-question lp-you">{pendingQuestion}</p>}
                {streaming && (
                  <div className="mothli-reply lp-reply" aria-live="polite">
                    <div className="lp-reply-body">
                      <p>{streaming}</p>
                    </div>
                  </div>
                )}
                <div className="lp-thinking">
                  <span className="lp-thinking-dots" aria-hidden="true">
                    <i />
                    <i />
                    <i />
                  </span>
                  <button
                    className="mothli-cancel"
                    type="button"
                    onClick={() => cancelReply(session)}
                  >
                    Cancel
                  </button>
                </div>
              </section>
            )}
            {peopleOpen && (
              <div className="mothli-people lp-people-pick">
                <div>
                  <span className="lp-voice">Who was it?</span>
                  <button type="button" aria-label="Close people" onClick={() => setPeopleOpen(false)}>
                    <Icon name="close" size={15} />
                  </button>
                </div>
                {peopleBusy ? (
                  <span>Finding names…</span>
                ) : peopleError ? (
                  <button type="button" onClick={() => void openPeople()}>
                    {peopleError}
                  </button>
                ) : people.length ? (
                  <div className="lp-people-grid">
                    {people.slice(0, 24).map((person) => (
                      <Button
                        key={person.entity_id}
                        variant="ghost"
                        disabled={busy}
                        onClick={() => {
                          onClearSelection?.();
                          void send(`Remind me who ${person.name} is.`, true);
                          setPeopleOpen(false);
                          inputRef.current?.focus();
                        }}
                      >
                        <span className="mothli-person-monogram" aria-hidden="true">
                          {person.name.trim().charAt(0)}
                        </span>
                        {person.name}
                      </Button>
                    ))}
                    {people.length > 24 && (
                      <button
                        type="button"
                        className="lp-see-all"
                        onClick={() => {
                          setPeopleOpen(false);
                          setTab("people");
                        }}
                      >
                        See all {people.length} in Cast
                      </button>
                    )}
                  </div>
                ) : (
                  <p>No names yet. Select a name in your book.</p>
                )}
              </div>
            )}
          </div>
          <div className="mothli-bottom lp-bottom">
            <div className="mothli-shortcuts lp-starters" aria-label="Conversation shortcuts">
              <Button variant="ghost" icon="book" className="lp-chip lp-chip--lamp" disabled={busy || !!selection}
                onClick={() => (onRemind ?? onCatchUp ?? (() => void send("Catch me up")))()}>
                Catch me up
              </Button>
              <Button variant="ghost" icon="search" className="lp-chip" disabled={busy} onClick={() => void openPeople()}>
                Who was that?
              </Button>
              {promptButtons}
            </div>
            {selection && (
              <div className="mothli-selection lp-selection">
                <q>{selection.text}</q>
                {onClearSelection && (
                  <button type="button" aria-label="Remove passage context" disabled={busy} onClick={onClearSelection}>
                    <Icon name="close" size={14} />
                  </button>
                )}
              </div>
            )}
            <div key="status" className="mothli-status lp-status" role="status" aria-live="polite">
              {saveError ||
                (busy ? (
                  <span className="sr-only">Mothli is checking your pages.</span>
                ) : (
                  error && (
                    <>
                      <span>{error}</span>
                      {companionErrors.retryOffered(error) && (
                        <button type="button" onClick={() => void send(session.lastSent ?? undefined)}>
                          Retry
                        </button>
                      )}
                    </>
                  )
                ))}
            </div>
            {composer}
            {spoilerLine}
          </div>
        </>
      )}
    </div>
  );
}

/** What Mothli is up to while a reply in the book is on its way. */
const BOOK_THINKING_LINES = [
  "Thinking it over…",
  "Flipping back a few pages…",
  "Checking what we’ve read so far…",
  "Got it. Writing it down…",
];
