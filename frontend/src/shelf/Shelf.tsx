import { addToShelf } from "../library/addToShelf";
import { classicArt, ownedArt } from "../library/coverArt";
import { FIRST_BOOKS, thingsToTry, type Deed } from "../companion/firstSession";
import { FIRST_BOOKS_LINE, FIRST_BOOKS_TITLE } from "../companion/lines";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api, type Book, type ClassicsCatalog } from "../api";
import { readingStreak, recentDays, streakName } from "../journey/journey";
import { InstallApp } from "../pwa/InstallApp";
import {
  activeOfflineOwner,
  cacheBookForOffline,
  savedBookIds,
  offersChat,
  offersHistory,
  type OfflineSession,
} from "../pwa/offline";
import { AiStatus } from "../ui/AiStatus";
import { useMoreRows } from "../ui/useMoreRows";
import { Button } from "../ui/Button";
import { Errand } from "../ui/Errand";
import { Icon } from "../ui/Icon";
import { Moth } from "../ui/Moth";
import { MothliIcon, MothliMark } from "../ui/MothliMark";
import { BOOK_ACCEPT, BOOK_FORMATS, bookFileKind, prepareBookUpload, unsupportedBookMessage } from "../import/bookFiles";
import { readLastPassage, sinceLabel } from "../reader/lastPassage";
import { shelfJourney } from "../reader/chapterPlace";
import { keptQuestion, useKeptQuestion } from "../ui/keptQuestion";
import { useAiConsentNeed, useMothliClosed, useMothliStanding } from "../ui/mothliStanding";
import { namesOnPage, noteFirst, useFirstNotes } from "../ui/firstSession";
import type { Arrival } from "../ui/firstSession";
import { FirstBookInvitation, firstBookInvitationSeen, noteFirstBookInvitationSeen } from "./FirstBookInvitation";
import { Account } from "./Account";
import { keptWithoutPlanNote, takeKeptWithoutPlan } from "./SignIn";
import { RemoveBook } from "./RemoveBook";
import { HomeChat } from "./HomeChat";
import { inAFewWords, slots, volumeName, withAdded, type Series, type SeriesShelf, type SeriesSuggestion } from "../series/model";
import { SeriesEditor } from "../series/SeriesEditor";
import { SeriesThread } from "../series/SeriesThread";
import { ThingsToTry } from "./ThingsToTry";
import "./shelf-redesign.css";

const recentKey = (owner: string) => `litlet.library-recent:${owner}`;
export function readRecent(owner: string): string[] {
  try {
    const value: unknown = JSON.parse(
      localStorage.getItem(recentKey(owner)) ?? "[]",
    );
    return Array.isArray(value)
      ? value.filter((id): id is string => typeof id === "string").slice(0, 20)
      : [];
  } catch {
    return [];
  }
}

const withRows = (series: Series | undefined, books: Series["books"]) => series && { ...series, books };

/** The book just opened goes first. */
export function noteOpened(owner: string, id: string): string[] {
  const next = [id, ...readRecent(owner).filter((value) => value !== id)].slice(0, 20);
  try {
    localStorage.setItem(recentKey(owner), JSON.stringify(next));
  } catch {
    /* Optional convenience state. */
  }
  return next;
}

/* Cloth bindings. Each book keeps the same cloth between visits. */
const coverTones = ["oxblood", "forest", "navy", "ochre", "plum", "slate"];
function toneOf(book: Book) {
  return coverTones[
    Array.from(book.title).reduce((sum, char) => sum + char.charCodeAt(0), 0) %
      coverTones.length
  ];
}

type CoverProps = { book: Book; className?: string; art?: string; fallback?: string; eager?: boolean };

/** Keep the cloth in place while artwork loads. A new source gets a fresh load/error state. */
export function BookCover({ book, art, fallback, ...props }: CoverProps) {
  const classic = /^gutenberg:([1-9][0-9]*)$/.exec(book.source ?? "")?.[1];
  const primary = art ?? (classic ? classicArt(classic) : ownedArt(book.book_id));
  const second = fallback ?? (classic ? ownedArt(book.book_id) : undefined);
  return <CoverPicture key={JSON.stringify([primary, second])} book={book} art={primary} fallback={second} {...props} />;
}

function CoverPicture({ book, className = "", art, fallback, eager }: CoverProps) {
  const [source, setSource] = useState(art);
  const [shown, setShown] = useState(false);
  return (
    <span className={`book-cover cover-${toneOf(book)} ${className}`}
      data-art={source ? (shown ? "shown" : "loading") : "none"} aria-hidden="true">
      <span className="cover-title">{book.title}</span>
      <span className="cover-author">{(book.author || "").split(/\s+/).pop() || "Your collection"}</span>
      {source && <img key={source} className="cover-art" src={source} alt=""
        loading={eager ? "eager" : "lazy"} decoding="async" draggable={false}
        onLoad={() => setShown(true)} onError={() => {
          setShown(false);
          setSource(source === art && fallback !== art ? fallback : undefined);
        }} />}
    </span>
  );
}

/** Mouse movement tilts the binding. Touch, keyboard and reduced-motion users can open it directly. */
function OnTheDesk({ book, onOpen }: { book: Book; onOpen: (id: string) => void }) {
  const follow = (event: React.PointerEvent<HTMLDivElement>) => {
    if (event.pointerType !== "mouse" || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    const desk = event.currentTarget;
    const box = desk.getBoundingClientRect();
    desk.style.setProperty("--desk-x", String((event.clientX - box.left) / box.width - .5));
    desk.style.setProperty("--desk-y", String((event.clientY - box.top) / box.height - .5));
  };
  return (
    <div className="ml-desk" onPointerMove={follow}
      onPointerLeave={({ currentTarget }) => {
        currentTarget.style.removeProperty("--desk-x");
        currentTarget.style.removeProperty("--desk-y");
      }}>
      <svg aria-hidden="true" className="ml-orbit" viewBox="0 0 300 300" fill="none">
        <circle cx="150" cy="150" r="125" fill="var(--m-gold)" opacity=".18" />
        <g stroke="currentColor" strokeWidth=".8" opacity=".65">
          <circle cx="150" cy="150" r="131" />
          <circle cx="150" cy="150" r="137" strokeDasharray="1 5" strokeLinecap="round" />
          <path d="M41 54Q54 42 68 33M233 267Q263 246 281 209" />
        </g>
        <g fill="currentColor">
          <path d="M30 62q0 17 12 17-12 0-12 17 0-17-12-17 12 0 12-17M15 98l3 6 5 2-5 2-3 6-2-6-5-2 5-2zM266 222q0 15 10 15-10 0-10 15 0-15-10-15 10 0 10-15" />
        </g>
      </svg>
      <button type="button" className="ml-standing" aria-label="Open featured book"
        aria-describedby="ml-feature-title" onClick={() => onOpen(book.book_id)}>
        <BookCover book={book} eager />
      </button>
      <span className="ml-desk-moth"><MothliMark size={50} /></span>
    </div>
  );
}

function StreakStrip() {
  const [days] = useState(() => recentDays());
  const [streak] = useState(() => readingStreak());
  const readCount = days.filter((day) => day.read).length;
  return (
    <section className="ml-streak" aria-labelledby="ml-streak-title">
      <ol className="ml-streak-days" aria-hidden="true">
        {days.map((day) => (
          <li
            key={day.key}
            className={`${day.read ? "is-read" : ""} ${day.today ? "is-today" : ""}`}
          >
            <span className="ml-streak-dot" />
            <span className="ml-streak-label">{day.label}</span>
          </li>
        ))}
      </ol>
      <p className="ml-streak-line">
        <strong id="ml-streak-title">
          {streak > 0 ? streakName(streak) : "Last 7 days"}
        </strong>
        <span>
          {readCount
            ? `You read on ${readCount} of the last 7 days.`
            : "Read a few pages today and I’ll start counting."}
        </span>
      </p>
    </section>
  );
}

type Journey = { id: string; done: number; total: number; place?: number };

export function Shelf({
  onOpen,
  onBrowse,
  onHistory,
  onSeries,
  left,
  session,
}: {
  /** How the shelf was left for a series: how far down, and a word on what became of it. */
  left?: { top?: number; said?: string };
  /** Opens a series' own page. */
  onSeries?: (id: string) => void;
  /** Opens the reading history brought in from other apps; the link is not shown without it. */
  onHistory?: () => void;
  onOpen: (id: string, arrive?: Arrival) => void;
  /** Opens the free library; the tile is not shown without it. */
  onBrowse?: () => void;
  session?: OfflineSession | null;
}) {
  const owner = activeOfflineOwner();
  // A hosted server without Mothli's chat: no home chat, and no line inviting a question.
  const chat = offersChat(session);
  // A reader without the plan (new, or ended): the home chat shows its invitation, and nothing
  // else on the shelf offers them a chat they cannot have (ADR 0045 section 6, ADR 0046).
  const mothliEnded = useMothliClosed();
  const offersTalk = chat && !mothliEnded;
  // "Keep my plan" on the waiting screen kept the account but not the plan: said once, here.
  const [keptNote] = useState(keptWithoutPlanNote);
  useEffect(() => {
    if (keptNote) takeKeptWithoutPlan();
  }, [keptNote]);
  const [books, setBooks] = useState<Book[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [showUtilities, setShowUtilities] = useState(false);
  const [showGuide, setShowGuide] = useState(false);
  const [dark, setDark] = useState(() => document.documentElement.dataset.theme === "dark");
  const toggleTheme = () => {
    const next = !dark;
    setDark(next);
    document.documentElement.dataset.theme = next ? "dark" : "light";
    try {
      localStorage.setItem("mothli.theme", next ? "dark" : "light");
    } catch {
      /* optional */
    }
  };
  const [offlineBusy, setOfflineBusy] = useState<string | null>(null);
  const [offlineState, setOfflineState] = useState(() => ({
    owner,
    ids: new Set<string>(),
  }));
  const offlineIds =
    offlineState.owner === owner ? offlineState.ids : new Set<string>();
  const [offlineStatus, setOfflineStatus] = useState(left?.said ?? "");
  const [toastIcon, setToastIcon] = useState<"download" | "check">(left?.said ? "check" : "download");
  // The book whose "Remove" was pressed: the second step asks before anything goes.
  const [removing, setRemoving] = useState<Book | null>(null);
  const removeOpener = useRef<HTMLElement | null>(null);
  const collectionTitle = useRef<HTMLHeadingElement>(null);
  const [showAccount, setShowAccount] = useState(false);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<"all" | "recent" | "offline">("all");
  const [sort, setSort] = useState("added");
  const [layout, setLayout] = useState<"grid" | "list">("grid");
  const [dragging, setDragging] = useState(false);
  const [journey, setJourney] = useState<Journey | null>(null);
  /** The language of the book on the open spread, once its first page of facts is here. */
  const [spoken, setSpoken] = useState<{ id: string; language?: string } | null>(null);
  // The free library: offered only when the server has a catalogue to offer. Undefined until it
  // has answered.
  const [classics, setClassics] = useState<ClassicsCatalog | null>();
  const [recentState, setRecent] = useState(() => ({
    owner,
    ids: readRecent(owner),
  }));
  const recent =
    recentState.owner === owner ? recentState.ids : readRecent(owner);
  const fileInput = useRef<HTMLInputElement>(null);
  const utilities = useRef<HTMLDivElement>(null);
  const utilitiesToggle = useRef<HTMLButtonElement>(null);
  const dragDepth = useRef(0);
  const importLock = useRef(false);
  const mounted = useRef(true);
  const msg = (error: unknown) =>
    error instanceof Error ? error.message : String(error);
  // Books seen on the shelf so far: one that appears after the first look has just been added
  // (an upload, the free library, or one of Mothli's suggestions) and lands with a little drop.
  // Mothli's notes write themselves in pencil the first time the shelf is seen in a visit.
  const [pencil] = useState(() => (seenThisVisit(SHELF_WRITTEN) ? "" : " ml-note-text--writing"));
  useEffect(() => noteSeenThisVisit(SHELF_WRITTEN), []);
  const seen = useRef<Set<string> | null>(null);
  const [arriving, setArriving] = useState<ReadonlySet<string>>(() => new Set());
  const refresh = useCallback(async () => {
    setErr(null);
    try {
      const result = await api.books();
      if (!mounted.current) return;
      const before = seen.current;
      seen.current = new Set(result.map((book) => book.book_id));
      const landed = before ? result.filter((book) => !before.has(book.book_id)).map((book) => book.book_id) : [];
      if (landed.length) {
        setArriving(new Set(landed));
        window.setTimeout(() => mounted.current && setArriving(new Set()), 3200);
      }
      setBooks(result);
    } catch (error) {
      if (mounted.current) setErr(msg(error));
    }
  }, []);
  // Books that belong together: asked again whenever the shelf is. An older server, or no answer,
  // leaves the shelf as it always was.
  const [shelf, setShelf] = useState<SeriesShelf | null>(null);
  const [gathering, setGathering] = useState<SeriesSuggestion | "new" | null>(null);
  const [joining, setJoining] = useState(false);
  useEffect(() => {
    if (!books?.length) return;
    let live = true;
    Promise.resolve().then(() => api.series()).then((found) => { if (live && found?.series) setShelf(found); }, () => {});
    return () => { live = false; };
  }, [books]);
  const loadClassics = useCallback(async () => {
    try {
      const catalog = await Promise.resolve().then(() => api.classics({ limit: 1 }));
      if (mounted.current) setClassics(catalog?.enabled && catalog.books.length ? catalog : null);
    } catch {
      /* no catalogue on this server: the shelf simply doesn't offer one */
      if (mounted.current) setClassics(null);
    }
  }, []);
  useEffect(() => {
    mounted.current = true;
    void refresh();
    void loadClassics();
    return () => {
      mounted.current = false;
    };
  }, [refresh, loadClassics]);
  useEffect(() => {
    let dead = false;
    if (!books || !("caches" in globalThis)) return;
    void savedBookIds(books.map((book) => book.book_id), owner).then((ids) => {
      if (!dead) setOfflineState({ owner, ids });
    });
    return () => {
      dead = true;
    };
  }, [books, owner]);
  useEffect(() => {
    if (!showUtilities) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setShowUtilities(false);
        utilitiesToggle.current?.focus();
      }
    };
    const closeOutside = (event: PointerEvent) => {
      if (event.target instanceof Node && !utilities.current?.contains(event.target) && !utilitiesToggle.current?.contains(event.target)) {
        setShowUtilities(false);
      }
    };
    document.addEventListener("keydown", closeOnEscape);
    document.addEventListener("pointerdown", closeOutside);
    return () => {
      document.removeEventListener("keydown", closeOnEscape);
      document.removeEventListener("pointerdown", closeOutside);
    };
  }, [showUtilities]);
  useEffect(() => {
    if (showGuide) document.getElementById("companion-guide")?.scrollIntoView?.({ block: "nearest" });
  }, [showGuide]);

  const featured = books?.find((book) => book.book_id === recent[0]);
  const spotlight = featured ?? books?.[0];
  const spotlightId = spotlight?.book_id;
  // A new reader's first book on the shelf: Mothli's one invitation about it, shown once (noted as
  // seen the moment it shows). Never to a reader who has or had the plan, never where the server
  // has no chat, never over a question the reader asked anyway and is kept for them, and never
  // beside the free taste, which gives for nothing what the card says comes with the plan.
  const standing = useMothliStanding();
  const standingState = standing?.state;
  const tasting = !!standing?.taste;
  const homeKept = useKeptQuestion("home");
  const [invited, setInvited] = useState<Book | null>(null);
  useEffect(() => {
    if (invited || !chat || standingState !== "new" || tasting || !books?.length || homeKept) return;
    if (firstBookInvitationSeen() || books.some((book) => keptQuestion({ book: book.book_id }))) return;
    noteFirstBookInvitationSeen();
    setInvited(books.find((book) => arriving.has(book.book_id)) ?? spotlight ?? books[0]);
  }, [invited, chat, standingState, tasting, books, homeKept, arriving, spotlight]);
  const showInvitation = invited && standingState === "new" && !tasting && !homeKept;
  const readOn = () => {
    // The card held focus: carry on where the reader reads.
    window.setTimeout(() =>
      (document.querySelector<HTMLElement>(".ml-spread-cta") ?? document.getElementById("library-main"))?.focus());
  };
  const endInvitation = () => {
    setInvited(null);
    readOn();
  };
  /* Chapter path for the continue card: fetched lazily, and silently absent when unavailable. */
  useEffect(() => {
    if (!spotlightId) return;
    let dead = false;
    const opened = Promise.resolve()
      .then(() => api.manifest(spotlightId))
      .catch(() => null);
    void opened.then((manifest) => !dead && setSpoken({ id: spotlightId, language: manifest?.content_language }));
    void Promise.all([
      Promise.resolve().then(() => api.position(spotlightId)),
      opened,
    ])
      .then(([position, manifest]) => {
        const bookmark = Math.max(0, Math.floor(Number(position.bookmark) || 0));
        const placeAtom = Math.max(0, Math.floor(Number(position.place_chapter) || 0));
        // In the book's own chapters, as the reader's footer and Mothli count them (chapterPlace).
        if (manifest?.atoms?.length) {
          const counted = shelfJourney(manifest.atoms, bookmark, placeAtom);
          if (!dead && counted.total) setJourney({ id: spotlightId, ...counted });
          return;
        }
        const total = position.atoms || 0;
        if (dead || !total) return;
        setJourney({ id: spotlightId, done: Math.min(total, bookmark), total, place: Math.min(total, placeAtom) });
      })
      .catch(() => {});
    return () => {
      dead = true;
    };
  }, [spotlightId]);

  const onFile = async (file: File | undefined) => {
    if (!file || importLock.current) return;
    const unsupported = unsupportedBookMessage(bookFileKind(file));
    if (unsupported) {
      setErr(unsupported);
      return;
    }
    importLock.current = true;
    setBusy(true);
    setErr(null);
    try {
      // The server only takes EPUB, so other formats are converted here first (see import/).
      await api.importBook(await prepareBookUpload(file));
      await refresh();
    } catch (error) {
      if (mounted.current) setErr(msg(error));
    } finally {
      importLock.current = false;
      if (mounted.current) setBusy(false);
    }
  };
  const saveOffline = async (book: Book) => {
    if (offlineBusy) return;
    setOfflineBusy(book.book_id);
    setToastIcon("download");
    setOfflineStatus(`Saving ${book.title} for offline reading…`);
    try {
      await cacheBookForOffline(book.book_id);
      setOfflineState((current) => ({
        owner,
        ids: new Set([
          ...(current.owner === owner ? current.ids : []),
          book.book_id,
        ]),
      }));
      setOfflineStatus(`${book.title} is ready for offline reading.`);
    } catch (error) {
      setOfflineStatus(msg(error));
    } finally {
      setOfflineBusy(null);
    }
  };
  const openBook = (id: string, ...arrive: [Arrival?]) => {
    setRecent({ owner, ids: noteOpened(owner, id) });
    onOpen(id, ...arrive);
  };
  // One of the three books on an empty shelf: added as the library adds it, then opened.
  const [starting, setStarting] = useState<string | null>(null);
  const startReading = async (classic: string, title: string) => {
    if (importLock.current) return;
    importLock.current = true;
    setStarting(title);
    setErr(null);
    try {
      const id = await addToShelf(classic);
      if (mounted.current) openBook(id, "start");
    } catch (error) {
      if (mounted.current) setErr(msg(error));
    } finally {
      importLock.current = false;
      if (mounted.current) setStarting(null);
    }
  };
  // Things to try (ADR 0069): the cast to look at is the free taste's own book, once it is chosen.
  const notes = useFirstNotes();
  const consentMissing = !!useAiConsentNeed();
  const castBook = books?.find((book) => book.book_id === (standing?.taste?.book_id ?? spotlightId));
  const toTry = spoken && spoken.id === spotlightId ? thingsToTry(notes, {
    language: spoken.language, chat: chat && !!castBook, standing: session === undefined ? undefined : standing, consentMissing,
    names: namesOnPage(), history: !!onHistory && offersHistory(session),
  }) : [];
  const tryOut = (deed: Deed) => {
    if (deed === "list") onHistory?.();
    else if (deed === "cast" && castBook) openBook(castBook.book_id, "cast");
    else if (deed === "name" && castBook) openBook(castBook.book_id);
    else if (spotlight) openBook(spotlight.book_id);
  };
  const needle = query.trim().toLocaleLowerCase();
  const filtered = useMemo(() => {
    const all = books ?? [];
    if (filter === "all" && !needle && sort === "added") return all;
    const matches = all.filter(book =>
      (filter !== "offline" || offlineIds.has(book.book_id)) &&
      (filter !== "recent" || recent.includes(book.book_id)) &&
      (!needle || `${book.title} ${book.author ?? ""}`.toLocaleLowerCase().includes(needle)));
    if (sort === "title") return matches.sort((a, b) => a.title.localeCompare(b.title));
    if (sort === "author") return matches.sort((a, b) => (a.author ?? "").localeCompare(b.author ?? ""));
    if (filter === "recent") matches.sort((a, b) => recent.indexOf(a.book_id) - recent.indexOf(b.book_id));
    return matches;
  }, [books, filter, needle, offlineIds, recent, sort]);
  const browsingAll = filter === "all" && !query;
  const bookOf = useMemo(() => new Map((books ?? []).map((book) => [book.book_id, book])), [books]);
  const seriesOf = useMemo(() => new Map((shelf?.series ?? []).flatMap((one) =>
    one.books.flatMap((member) => bookOf.has(member.book_id) ? [[member.book_id, one] as const] : []))), [shelf, bookOf]);
  // In the shelf's own order each series stands whole, on a shelf of its own above the single books.
  // Searching or sorting shows the books one by one, as always, each saying which book of what it is.
  const together = browsingAll && sort === "added";
  const threads = together ? [...new Set(filtered.flatMap((book) => seriesOf.get(book.book_id) ?? []))] : [];
  // Once, when the shelf is whole again: its books and its threads are there to scroll to.
  const top = useRef(left?.top);
  const root = useRef<HTMLDivElement>(null);
  const whole = books != null && shelf != null;
  useLayoutEffect(() => {
    if (!whole || top.current == null) return;
    // The last of the page is still to come: its room is kept, so that it can be scrolled to already.
    if (root.current) root.current.style.minHeight = `${top.current + window.innerHeight}px`;
    window.scrollTo(0, top.current);
    top.current = undefined;
  }, [whole]);
  const single = together ? filtered.filter((book) => !seriesOf.has(book.book_id)) : filtered;
  const rows = useMoreRows(JSON.stringify([owner, filter, sort, layout, needle]), single.length, "books", true);
  const visibleBooks = single.slice(0, rows.limit);
  const seriesLine = (book: Book) => {
    const series = seriesOf.get(book.book_id);
    const member = series?.books.find((one) => one.book_id === book.book_id);
    return series && member ? `${volumeName(member.number)} of ${series.name}` : null;
  };
  const suggestion = together ? shelf?.suggestions.find((one) => one.books.every((member) => bookOf.has(member.book_id))) : undefined;
  const joined = (one: SeriesSuggestion) =>
    withAdded(shelf?.series.find((series) => series.series_id === one.series_id)?.books ?? [], one.books);
  const keepTogether = async (one: SeriesSuggestion) => {
    setJoining(true);
    try {
      setShelf(await api.saveSeries(one.series_id, { name: one.name, books: joined(one),
        revision: shelf?.series.find((series) => series.series_id === one.series_id)?.revision ?? 0 }));
      setToastIcon("check");
      setOfflineStatus(`${one.name} is together on your shelf.`);
    } catch (error) {
      setErr(msg(error));
    }
    setJoining(false);
  };
  const notTogether = async (one: SeriesSuggestion) => {
    setShelf((current) => current && { ...current, suggestions: current.suggestions.filter((other) => other !== one) });
    await api.notTogether(one.books.map((member) => member.book_id)).catch(() => {});
  };
  const libraryEmpty = books !== null && books.length === 0;
  // On an empty shelf the free library's place is kept, unseen, until the server has said whether
  // it has one, so that nothing below it jumps.
  const firstBooks = classics !== null && !!onBrowse;
  const unseen = classics ? undefined : { visibility: "hidden" } as const;
  useEffect(() => {
    if (libraryEmpty) noteFirst("began");
  }, [libraryEmpty]);
  const spotJourney = journey && journey.id === spotlightId ? journey : null;
  const resuming = !!featured || (spotJourney?.done ?? 0) > 0 || (spotJourney?.place ?? 0) > 0;
  const addLabel = busy ? "adding a book" : "add a book";

  const offlineButton = (book: Book) => (
    <button
      className={`ml-offline ${offlineIds.has(book.book_id) ? "is-saved" : ""}`}
      disabled={!!offlineBusy}
      aria-label={
        offlineIds.has(book.book_id)
          ? "refresh offline copy"
          : "save for offline reading"
      }
      aria-describedby={`book-${book.book_id}-title`}
      title={offlineIds.has(book.book_id) ? "Saved offline. Refresh the copy" : "Save offline"}
      onClick={() => {
        void saveOffline(book);
      }}
    >
      <Icon
        name={offlineIds.has(book.book_id) ? "check" : "download"}
        size={14}
      />
      <span className="ml-offline-text">
        {offlineBusy === book.book_id
          ? "Saving…"
          : offlineIds.has(book.book_id)
            ? "Saved offline"
            : "Save offline"}
      </span>
    </button>
  );
  // Quiet, under the offline button: it only opens the second step, which asks first.
  const removeButton = (book: Book) => (
    <button
      type="button"
      className="ml-offline ml-remove"
      aria-label="Remove from your shelf"
      aria-describedby={`book-${book.book_id}-title`}
      aria-haspopup="dialog"
      title="Remove from your shelf"
      onClick={(event) => {
        removeOpener.current = event.currentTarget;
        setRemoving(book);
      }}
    >
      Remove
    </button>
  );
  const afterRemoval = (book: Book) => {
    setRemoving(null);
    setBooks((current) => current?.filter((item) => item.book_id !== book.book_id) ?? current);
    setRecent((current) => ({ owner, ids: current.ids.filter((id) => id !== book.book_id) }));
    setOfflineState((current) => ({
      owner,
      ids: new Set([...current.ids].filter((id) => id !== book.book_id)),
    }));
    setToastIcon("check");
    setOfflineStatus(`${book.title} is off your shelf.`);
    // Its button is gone with it: focus the list it was in.
    window.setTimeout(() => {
      const heading = collectionTitle.current;
      if (heading?.closest("[hidden]")) document.querySelector<HTMLButtonElement>(".ml-first .ml-spread-cta")?.focus();
      else heading?.focus();
    });
    void refresh();
  };
  const bookName = (book: Book) =>
    book.author ? `${book.title}, ${book.author}` : book.title;
  const bookRow = (book: Book, state: string, lit: boolean) => (
    <article className={`ml-row${arriving.has(book.book_id) ? " is-arriving" : ""}`}>
      <button
        className="ml-row-open"
        aria-label={[bookName(book), seriesOf.has(book.book_id) && state].filter(Boolean).join(", ")}
        onClick={() => openBook(book.book_id)}
      >
        <BookCover book={book} className="ml-row-cover" />
        <span className="ml-row-text">
          <span className="ml-row-title" id={`book-${book.book_id}-title`}>{book.title}</span>
          <span className="ml-row-author">{[book.author || "Unknown author", !together && seriesLine(book)].filter(Boolean).join(" · ")}</span>
        </span>
        <span className={`ml-row-state ${lit ? "is-recent" : ""}`}>{state}</span>
      </button>
      {offlineButton(book)}
      {removeButton(book)}
    </article>
  );
  const bookCard = (book: Book) => (
    <article
      className={`ml-book ${book.book_id === recent[0] ? "is-current" : ""}${arriving.has(book.book_id) ? " is-arriving" : ""}`}
      key={book.book_id}
    >
      <button
        className="ml-book-open"
        aria-label={bookName(book)}
        title={bookName(book)}
        onClick={() => openBook(book.book_id)}
      >
        <BookCover book={book} />
      </button>
      <span className="ml-caption" id={`book-${book.book_id}-title`}>{book.title}</span>
      {book.author && <span className="ml-credit">{book.author}</span>}
      {seriesLine(book) && <span className="ml-credit ml-credit--series">{seriesLine(book)}</span>}
      <div className="ml-book-actions">
        {offlineButton(book)}
        {removeButton(book)}
      </div>
    </article>
  );

  // The lines the reader was last on, saved on this device while they read. No server, no model.
  const stopped = spotlight && resuming ? readLastPassage(owner, spotlight.book_id) : null;
  const progressLine = spotJourney
    ? spotJourney.done >= spotJourney.total
      ? `Finished, all ${spotJourney.total} chapters`
      : spotJourney.done === 0
        ? spotJourney.place
          ? `In chapter ${spotJourney.place} of ${spotJourney.total}`
          : resuming
            ? `Your bookmark · ${spotJourney.total} chapters`
            : `Ready to begin, ${spotJourney.total} chapters ahead`
        : `Chapter ${spotJourney.done + 1} of ${spotJourney.total}`
    : null;

  return (
    <div ref={root}
      className={`mothli-library ml-room ${dragging ? "is-dragging" : ""}`}
      onDragEnter={(event) => {
        if (!event.dataTransfer.types.includes("Files")) return;
        event.preventDefault();
        dragDepth.current++;
        setDragging(true);
      }}
      onDragOver={(event) => {
        if (event.dataTransfer.types.includes("Files")) event.preventDefault();
      }}
      onDragLeave={(event) => {
        event.preventDefault();
        if (--dragDepth.current <= 0) {
          dragDepth.current = 0;
          setDragging(false);
        }
      }}
      onDrop={(event) => {
        event.preventDefault();
        dragDepth.current = 0;
        setDragging(false);
        void onFile(event.dataTransfer.files[0]);
      }}
    >
      <a className="skip-link" href="#library-main">
        Skip to your library
      </a>

      <header className="ml-top">
        <a className="ml-brand" href="/" aria-label="Mothli home">
          <MothliIcon />
          <span>Mothli</span>
        </a>
        <h1 className="sr-only">Your library</h1>
        {classics && onBrowse && !libraryEmpty && (
          <button type="button" className="ml-explore" onClick={onBrowse}>
            <Icon name="library" size={17} /> Free library
          </button>
        )}
        <div className="ml-top-tools">
          {/* Local always; hosted only when the server says so (ADR 0059). The label is
              history/words.ts's ENTRY_LABEL, written out here: importing that module would bring
              all of it into the shelf's chunk. Shelf.test.tsx checks the two agree. */}
          {onHistory && offersHistory(session) && (
            <button className="ml-guide-toggle" onClick={onHistory}>
              Reading history
            </button>
          )}
          <button
            className="ml-guide-toggle"
            aria-expanded={showGuide}
            aria-controls="companion-guide"
            onClick={() => setShowGuide((value) => !value)}
          >
            Meet Mothli
          </button>
          <button
            className="ml-theme-toggle"
            aria-label={dark ? "Switch to light mode" : "Switch to dark mode"}
            title={dark ? "Day paper" : "Night paper"}
            onClick={toggleTheme}
          >
            {dark ? (
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
                <circle cx="12" cy="12" r="4" />
                <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
              </svg>
            ) : (
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z" />
              </svg>
            )}
          </button>
          <button
            ref={utilitiesToggle}
            className="ml-settings-toggle"
            aria-label="Library settings and account"
            aria-expanded={showUtilities}
            aria-controls="library-utilities"
            onClick={() => setShowUtilities((current) => !current)}
          >
            <Icon name={showUtilities ? "close" : "settings"} size={18} />
          </button>
        </div>
        <section
          className="ml-guide"
          id="companion-guide"
          hidden={!showGuide}
          aria-label="Meet Mothli"
        >
          <div className="ml-guide-head">
            <h2>Meet Mothli</h2>
            <button
              className="ml-guide-close"
              aria-label="Close companion introduction"
              onClick={() => {
                setShowGuide(false);
                document.querySelector<HTMLButtonElement>('[aria-controls="companion-guide"]')?.focus();
              }}
            >
              <Icon name="close" size={16} />
            </button>
          </div>
          <p className="m-hand">Hi, I’m Mothli. I read along with you, and I only know the pages you’ve already read.</p>
          <ul>
            <li><strong>Read</strong> your book, at your pace.</li>
            {!mothliEnded && <li><strong>Ask me</strong> “wait, who was that?”</li>}
            <li><strong>Keep</strong> the good bits in your notebook.</li>
          </ul>
        </section>
        <div className="ml-utilities" ref={utilities} id="library-utilities" hidden={!showUtilities}>
          <strong className="ml-utilities-title">Your reading space</strong>
          <InstallApp />
          {session?.user && <span className="account-name">{session.user.display_name}</span>}
          {session?.user && <Button variant="ghost" icon="people" onClick={() => { utilitiesToggle.current?.focus(); setShowUtilities(false); setShowAccount(true); }}>Your account</Button>}
          {/* ADR 0059: the phone's way in, where the header's "Reading history" is hidden;
              shelf-redesign.css shows it only at 720 px and narrower. Last, so the reader's
              name stays with "Your account". */}
          {onHistory && offersHistory(session) && (
            <Button variant="ghost" icon="book" className="ml-history-entry" onClick={() => { setShowUtilities(false); onHistory(); }}>
              Reading history
            </Button>
          )}
        </div>
      </header>

      <main id="library-main" className="ml-main" tabIndex={-1}>
        {keptNote && (
          <p className="notice ml-notice" role="status">
            <Icon name="info" />
            <span>{keptNote}</span>
          </p>
        )}
        {err && (
          <div className="notice notice--error ml-notice" role="alert">
            <Icon name="info" />
            <span>{err}</span>
            {books === null && (
              <Button
                variant="ghost"
                icon="refresh"
                onClick={() => {
                  void refresh();
                }}
              >
                Try again
              </Button>
            )}
          </div>
        )}

        {/* The open book: the left page is the book you are in, the right page is Mothli's margin. */}
        {spotlight && browsingAll && (
          <section
            className="ml-spread"
            aria-label={featured ? "Recently opened book" : "Your next read"}
          >
            <OnTheDesk book={spotlight} onOpen={openBook} />
            <div className="ml-page ml-page--left">
              <p className="m-kicker">{resuming ? "Continue reading" : "Your next read"}</p>
              <h2 className="ml-spread-title" id="ml-feature-title" title={spotlight.title}>{spotlight.title}</h2>
              <p className="ml-spread-author">{spotlight.author || "From your collection"}</p>
              <div className="ml-spread-foot">
                {spotJourney && progressLine && (
                  <div className="ml-progress">
                    <span className="ml-progress-bar" aria-hidden="true">
                      <span style={{ width: `${Math.round((spotJourney.done / spotJourney.total) * 100)}%` }} />
                    </span>
                    <p className="ml-progress-where">{progressLine}</p>
                  </div>
                )}
                <Button
                  variant="primary"
                  className="ml-spread-cta"
                  onClick={() => openBook(spotlight.book_id)}
                >
                  {resuming ? "Continue reading" : "Start reading"}<Icon name="arrowRight" size={18} />
                </Button>
                <button className="ml-jump" type="button" onClick={() => {
                  collectionTitle.current?.focus({ preventScroll: true });
                  collectionTitle.current?.scrollIntoView?.({ block: "start" });
                }}>Your books ↓</button>
              </div>
            </div>
            <div className="ml-page ml-page--right ml-diary">
              <div className="ml-diary-top">
                <span>Reading journal</span>
                <img width="76" height="76" src="/illustrations/tea-390.avif" alt="" />
              </div>
              {stopped ? (
                <>
                  <p className="ml-stopped">{stopped.text}</p>
                  <div className="ml-note">
                    <Moth size={44} />
                    <div className={`m-hand ml-note-text${pencil}`}>
                      <p>You stopped here, {sinceLabel(stopped.at)}.</p>
                    </div>
                  </div>
                </>
              ) : (
                <div className="ml-note">
                  <Moth size={44} />
                  <div className={`m-hand ml-note-text${pencil}`}>
                    <p>{resuming ? "I remember where you stopped." : "This one is ready when you are."}</p>
                    {offersTalk && <p>Ask me about a name or a scene and I’ll answer from the pages you’ve read.</p>}
                  </div>
                </div>
              )}
              <StreakStrip />
            </div>
          </section>
        )}

        {libraryEmpty && browsingAll && (
          <section className="ml-spread ml-first" aria-label="Add your first book">
            <div className="ml-page ml-page--left">
              <p className="m-kicker">Chapter one</p>
              <h2 className="ml-spread-title">Make yourself at home.</h2>
              <p className="ml-spread-lede" style={firstBooks ? unseen : undefined}>{firstBooks ? FIRST_BOOKS_LINE : "Add your first book and I’ll read along."}</p>
              {firstBooks && (
                <div className="ml-picks" style={unseen} role="group" aria-labelledby="ml-picks-title">
                  <p className="m-kicker" id="ml-picks-title">{FIRST_BOOKS_TITLE}</p>
                  <ul>
                    {FIRST_BOOKS.map(({ id, title, author }) => (
                      <li key={id}>
                        <button type="button" aria-disabled={busy || !!starting} data-starting={starting === title || undefined}
                          aria-label={`Start reading ${title}, ${author}`} onClick={() => void startReading(id, title)}>
                          <BookCover book={{ book_id: id, title, author, source: `gutenberg:${id}` }} eager />
                          <span aria-hidden="true">{title}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                  {starting && <Errand kind="library" title={starting} />}
                </div>
              )}
              <div className="ml-spread-foot">
                <Button
                  variant="primary"
                  className="ml-spread-cta"
                  aria-label={addLabel}
                  aria-busy={busy}
                  disabled={busy || !!starting}
                  onClick={() => fileInput.current?.click()}
                >
                  {busy ? "Adding your book…" : "Add a book"}
                </Button>
                <p className="ml-progress-where">or drop a book file anywhere</p>
                {firstBooks && (
                  <button type="button" className="ml-classics-link" style={unseen} onClick={onBrowse}>
                    Nothing to hand? Browse the free library
                  </button>
                )}
              </div>
            </div>
            <div className="ml-page ml-page--right">
              <img className="ml-first-art" src="/illustrations/austen-798.avif" width="798" height="532" alt="" />
              <div className="ml-note ml-note--stacked">
                <Moth size={64} />
                <div className={`m-hand ml-note-text ml-note-text--large${pencil}`}>
                  <p>Hi, I’m Mothli. I read along with you, one page at a time.</p>
                  <p>I only ever know the pages you’ve read, so I can’t spoil anything.</p>
                  {offersTalk && <p>Ask me “wait, who was that?” whenever you like. I’ll write back in the margin.</p>}
                </div>
              </div>
            </div>
          </section>
        )}

        {showInvitation && <FirstBookInvitation book={invited} onDone={endInvitation} />}
        {browsingAll && !showInvitation && toTry.length > 0 && (
          <ThingsToTry rows={toTry} onTry={tryOut} onHide={() => {
            noteFirst("hidden");
            readOn();
          }} />
        )}

        {chat && "homeConversation" in api && <HomeChat shelfEmpty={libraryEmpty} invitedElsewhere={!!showInvitation} onShelfChanged={() => void refresh()} />}

        <section className="ml-collection" aria-labelledby="collection-title" hidden={libraryEmpty && browsingAll}>
          <div className="ml-collection-head">
            <h2 id="collection-title" ref={collectionTitle} tabIndex={-1}>
              {filter === "recent"
                ? "Recently opened"
                : filter === "offline"
                  ? "Available offline"
                  : "Your books"}
              <span className="ml-count">{books ? filtered.length : ""}</span>
            </h2>
            {(books?.length ?? 0) > rows.batch && (
              <Button className="ml-add-top" variant="ghost" icon="plus" aria-label={addLabel} aria-busy={busy} disabled={busy}
                onClick={() => fileInput.current?.click()}>{busy ? "Adding…" : "Add a book"}</Button>
            )}
            <nav className="ml-filters" aria-label="Your books">
              <button
                aria-label="All books"
                aria-current={filter === "all" ? "page" : undefined}
                onClick={() => setFilter("all")}
              >
                All
              </button>
              <button
                aria-label="Recently opened"
                aria-current={filter === "recent" ? "page" : undefined}
                onClick={() => setFilter("recent")}
              >
                Recent
              </button>
              <button
                aria-label="Available offline"
                aria-current={filter === "offline" ? "page" : undefined}
                onClick={() => setFilter("offline")}
              >
                Offline
              </button>
            </nav>
          </div>
          <div className="ml-toolbar">
            <label className="ml-search">
              <Icon name="search" size={16} />
              <span className="sr-only">Search your library</span>
              <input
                type="search"
                placeholder="Search books or authors"
                value={query}
                onChange={(event) => setQuery(event.currentTarget.value)}
              />
            </label>
            <label className="ml-sort">
              <span className="sr-only">Sort books</span>
              <select
                value={sort}
                onChange={(event) => setSort(event.currentTarget.value)}
              >
                <option value="added">Library order</option>
                <option value="title">Title A–Z</option>
                <option value="author">Author A–Z</option>
              </select>
              <Icon name="chevronDown" size={14} />
            </label>
            {shelf && onSeries && (books?.length ?? 0) > 1 && (
              <button type="button" className="series-gather" onClick={() => setGathering("new")}>Keep books together</button>
            )}
            <div className="ml-view" role="group" aria-label="Library layout">
              <button
                aria-label="Grid view"
                title="Shelf"
                aria-pressed={layout === "grid"}
                onClick={() => setLayout("grid")}
              >
                <Icon name="library" size={17} />
              </button>
              <button
                aria-label="List view"
                title="List"
                aria-pressed={layout === "list"}
                onClick={() => setLayout("list")}
              >
                <Icon name="list" size={17} />
              </button>
            </div>
          </div>

          {suggestion && onSeries && (
            <section className="series-ask" aria-label="Books that may belong together">
              <span className="series-ask-covers" aria-hidden="true">
                {joined(suggestion).slice(0, 4).map((member) => bookOf.has(member.book_id) &&
                  <BookCover key={member.book_id} book={bookOf.get(member.book_id)!} />)}
              </span>
              <div>
                <p className="m-hand">{suggestion.series_id ? `This one looks like part of ${suggestion.name}.` : "These books appear to belong together."}</p>
                <p className="series-ask-order">{!suggestion.series_id && <i>{suggestion.name}: </i>}{inAFewWords((suggestion.series_id ? suggestion.books : joined(suggestion)).map((member) =>
                  `${member.number == null ? "" : `${member.number}. `}${bookOf.get(member.book_id)!.title}`))}</p>
                <div>
                  <Button variant="primary" disabled={joining} onClick={() => void keepTogether(suggestion)}>Keep them together</Button>
                  <Button variant="ghost" disabled={joining} onClick={() => setGathering(suggestion)}>Change something</Button>
                  <Button variant="ghost" disabled={joining} onClick={() => void notTogether(suggestion)}>No, they’re separate</Button>
                </div>
              </div>
            </section>
          )}
          {books === null && !err ? (
            <div
              className="ml-shelves ml-shelves--loading"
              aria-label="Loading your library"
              aria-busy="true"
            >
              {[0, 1, 2, 3].map((item) => (
                <span className="ml-cover-ghost" key={item} />
              ))}
            </div>
          ) : books === null ? null : (
            <>
              {!filtered.length && !(browsingAll && libraryEmpty) && (
                <div className="ml-empty">
                  <Moth size={52} />
                  <div>
                    <h3>
                      {query
                        ? "No books found"
                        : filter === "offline"
                          ? "Take your stories with you."
                          : "Your next read is waiting."}
                    </h3>
                    <p>
                      {query
                        ? "Try a different title or author."
                        : filter === "offline"
                          ? "Choose Save offline on a book to read wherever you go."
                          : "Open a book and it will be easy to find here."}
                    </p>
                    {!browsingAll && (
                      <Button
                        onClick={() => {
                          setQuery("");
                          setFilter("all");
                        }}
                      >
                        Show all books
                      </Button>
                    )}
                  </div>
                </div>
              )}
              {filtered.length > 0 &&
                (layout === "grid" ? (<>
                  {threads.length > 0 && <div className="ml-shelves ml-shelves--sewn">
                    {threads.map((series) => (
                      <SeriesThread key={series.series_id} series={series} books={bookOf} recent={recent} heading
                        cover={(book) => <BookCover book={book} />} onBook={openBook} onSeries={() => onSeries?.(series.series_id)}
                        actions={(book) => <>{offlineButton(book)}{removeButton(book)}</>} />
                    ))}
                  </div>}
                  <div className="ml-shelves">
                    {visibleBooks.map(bookCard)}
                    {(books?.length ?? 0) <= rows.batch && browsingAll && (
                      <div className="ml-book ml-book--add">
                        <button
                          className="ml-book-add"
                          aria-label={addLabel}
                          aria-busy={busy}
                          disabled={busy}
                          onClick={() => fileInput.current?.click()}
                        >
                          <Icon name="plus" size={24} />
                          <span className="ml-book-add-title">{busy ? "Adding…" : "Add a book"}</span>
                          <span className="ml-book-add-hint">Drop a book file here</span>
                        </button>
                      </div>
                    )}
                    {!rows.more && browsingAll && classics && onBrowse && (
                      <div className="ml-book ml-book--add">
                        <button className="ml-book-add ml-book-classics" onClick={onBrowse}>
                          <img width="84" height="84" alt="" loading="lazy" src="/illustrations/guides.webp" />
                          <span className="ml-book-add-title">Browse the library</span>
                          <span className="ml-book-add-hint">{classics.total.toLocaleString("en")} free books to choose from</span>
                        </button>
                      </div>
                    )}
                  </div>
                </>) : (
                  <ul className="ml-list">
                    {threads.map((item) => (
                      <li key={item.series_id} className="ml-list-series">
                        <button type="button" className="ml-list-series-name" onClick={() => onSeries?.(item.series_id)}>
                          {item.name}<span aria-hidden="true"> ›</span>
                        </button>
                        <ul>
                          {slots(item, recent).map((slot) => {
                            const book = slot.kind === "book" && bookOf.get(slot.volume.book_id);
                            return book
                              ? <li key={book.book_id} data-mark={slot.mark}>{bookRow(book, `${slot.label} · ${slot.words}`, slot.mark === "here")}</li>
                              : slot.kind === "gap" && <li key={slot.key} data-mark="gap" className="ml-list-gap">{slot.label} {slot.label.startsWith("Books") ? "aren’t" : "isn’t"} on your shelf</li>;
                          })}
                        </ul>
                      </li>
                    ))}
                    {visibleBooks.map((item) => (
                      <li key={item.book_id}>{bookRow(item, recent.includes(item.book_id) ? "Recently opened" : "Ready to read", recent.includes(item.book_id))}</li>
                    ))}
                    {(books?.length ?? 0) <= rows.batch && browsingAll && (
                      <li>
                        <button
                          className="ml-row-add"
                          aria-label={addLabel}
                          aria-busy={busy}
                          disabled={busy}
                          onClick={() => fileInput.current?.click()}
                        >
                          <Icon name="plus" size={16} />
                          {busy ? "Adding your book…" : "Add a book"}
                        </button>
                      </li>
                    )}
                    {!rows.more && browsingAll && classics && onBrowse && (
                      <li>
                        <button className="ml-row-add" onClick={onBrowse}>
                          <Icon name="book" size={16} />
                          Browse the library
                        </button>
                      </li>
                    )}
                  </ul>
                ))}
              {rows.more}
            </>
          )}
        </section>

        <footer className="ml-footer">
          <p className="ml-footer-line">Read a little. Remember a lot.</p>
          <div className="ml-footer-meta">
            <span className="ml-safe"><Icon name="shield" size={14} /> Spoiler safe</span>
            <span>Your own books, kept in your own collection</span>
          </div>
          <AiStatus compact />
        </footer>
      </main>

      {gathering && books && (
        <SeriesEditor
          series={gathering === "new" || !gathering.series_id ? undefined
            : withRows(shelf?.series.find((one) => one.series_id === gathering.series_id), joined(gathering))}
          start={gathering === "new" ? undefined : { name: gathering.name, books: joined(gathering) }}
          books={books}
          taken={new Set([...seriesOf.keys()].filter((id) => gathering === "new" || seriesOf.get(id)?.series_id !== gathering.series_id))}
          cover={(book) => <BookCover book={book} />}
          onSaved={(next) => {
            const made = next.series.find((one) => !shelf?.series.some((was) => was.series_id === one.series_id));
            if (made) setToastIcon("check");
            if (made) setOfflineStatus(`${made.name} is together on your shelf.`);
            setShelf(next);
            setGathering(null);
          }}
          onClose={() => setGathering(null)}
        />
      )}
      {removing && (
        <RemoveBook
          book={removing}
          hosted={session !== undefined}
          onRemoved={() => afterRemoval(removing)}
          onClose={() => {
            setRemoving(null);
            // After the sheet has gone and the page behind is no longer inert.
            window.setTimeout(() => removeOpener.current?.focus());
          }}
        />
      )}
      {showAccount && session?.user && (
        <Account
          session={session}
          onClose={() => {
            setShowAccount(false);
            // After the sheet has gone and the page behind is no longer inert.
            window.setTimeout(() => utilitiesToggle.current?.focus());
          }}
        />
      )}
      {offlineStatus && (
        <div className="library-toast ml-toast" aria-live="polite">
          <Icon name={toastIcon} size={17} />
          {offlineStatus}
          <button
            className="plain"
            aria-label="Dismiss message"
            onClick={() => setOfflineStatus("")}
          >
            <Icon name="close" size={17} />
          </button>
        </div>
      )}
      <div role="status" className="sr-only">
        {busy ? "adding a book…" : ""}
      </div>
      {busy && <Errand kind="upload" className="errand-card" announce={false} />}
      {dragging && (
        <div className="import-drop-overlay ml-drop" aria-hidden="true">
          <Moth size={72} />
          <h2>Drop your next read here.</h2>
          <p>{BOOK_FORMATS}, without copy protection</p>
        </div>
      )}
      <input
        ref={fileInput}
        type="file"
        accept={BOOK_ACCEPT}
        aria-label="import a book file"
        hidden
        onChange={(event) => {
          const file = event.currentTarget.files?.[0];
          event.currentTarget.value = "";
          void onFile(file);
        }}
      />
    </div>
  );
}

const SHELF_WRITTEN = "mothli.shelf-written";

/** Whether `key` was noted earlier in this tab's visit (kept for the visit only). */
function seenThisVisit(key: string): boolean {
  try {
    return sessionStorage.getItem(key) !== null;
  } catch {
    return true;
  }
}

function noteSeenThisVisit(key: string): void {
  try {
    sessionStorage.setItem(key, "1");
  } catch {
    /* optional: the notes just write themselves again next time */
  }
}
