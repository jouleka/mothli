/** Your reading history: what a reader has read, means to read and marked in other reading apps,
 * brought in from the files those apps let them export. A title here is a record, not a book; when
 * the free library has the book, it can be added from here. */
import { createContext, useContext, Fragment, useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type Book, type HistoryDetail, type HistoryEntry, type HistoryMark, type HistoryPage } from "../api";
import { BOOK_ACCEPT, BOOK_FORMATS, bookFileKind, prepareBookUpload, unsupportedBookMessage } from "../import/bookFiles";
import { classicArt, ownedArt } from "../library/coverArt";
import { keepTabFocusInside } from "../reader/focusTrap";
import { BookCover } from "../shelf/Shelf";
import { TakeACopy } from "../shelf/TakeACopy";
import { Button } from "../ui/Button";
import { noteFirst } from "../ui/firstSession";
import { Icon } from "../ui/Icon";
import { Moth } from "../ui/Moth";
import { MothliIcon } from "../ui/MothliMark";
import {
  count,
  DATABASE_LINE,
  EXPORT_WAITING_LINE,
  FORGET_ALL_QUESTION,
  FORGET_ONE_QUESTION,
  foundLine,
  HOSTED_PRIVACY_LINE,
  importLabel,
  LOCAL_PRIVACY_LINE,
  MARKS_PAGE,
  MORE_MARKS_FAILED_LINE,
  outcomeSentence,
  plural,
  sourceName,
  sourcesFor,
  STATUS_NAMES,
  STOPPED_LINE,
  SWITCHED_OFF_LINE,
  TAKE_LIST_LABEL,
  TAKE_LIST_WHAT,
  TITLE_GONE_LINE,
  tooLargeLine,
  type Outcome,
  type ReadStatus,
} from "./words";
import "../library/free-library.css";
import "./reading-history.css";

const MAX_DATABASE_BYTES = 500 * 1024 * 1024;
const PAGE = 60;
const TYPING_DELAY_MS = 160;

type View = "" | ReadStatus | "highlights" | "free";

function longDate(day: string | null) {
  if (!day) return null;
  const at = new Date(`${day.slice(0, 10)}T12:00:00`);
  return Number.isNaN(at.getTime()) ? null : at.toLocaleDateString("en", { day: "numeric", month: "short", year: "numeric" });
}

/** The first bytes of a file, to tell a database from an export without reading all of it. */
function readHead(file: File): Promise<Uint8Array> {
  const head = file.slice(0, 16);
  if (typeof head.arrayBuffer === "function") return head.arrayBuffer().then((buffer) => new Uint8Array(buffer));
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(new Uint8Array(reader.result as ArrayBuffer));
    reader.onerror = () => reject(reader.error);
    reader.readAsArrayBuffer(head);
  });
}

/** A Kobo or Apple Books database file: it starts with SQLite's signature. */
function isDatabase(head: Uint8Array): boolean {
  const magic = "SQLite format 3\u0000";
  return head.length >= 16 && [...magic].every((ch, index) => head[index] === ch.charCodeAt(0));
}

/** A refusal about the file itself (too large, compressed on the way, or not an export Mothli
 * reads): the next file can still go. Anything else stops the import. Any 413 is about the file,
 * even one from in front of the server that carries no code. */
const refusedFile = (error: unknown): error is ApiError =>
  error instanceof ApiError && (error.status === 413 || (error.code !== null && [415, 422].includes(error.status)));

const starsLabel = (rating: number) => `${rating} out of 5 stars`;

function Stars({ rating }: { rating: number }) {
  const whole = Math.round(rating);
  return (
    <span className="rh-stars" role="img" aria-label={starsLabel(rating)}>
      {"★".repeat(whole)}
      <i aria-hidden="true">{"★".repeat(5 - whole)}</i>
    </span>
  );
}

/** What a card shows, as one sentence for a screen reader: the visible parts with commas between,
 * which reading the card's text straight through would run together. The cover stays hidden. */
function cardLabel(entry: HistoryEntry): string {
  return [
    entry.title,
    entry.author,
    entry.status ? `${STATUS_NAMES[entry.status]}${entry.finished_on ? ` ${longDate(entry.finished_on) ?? ""}` : ""}`.trim() : null,
    entry.rating ? starsLabel(entry.rating) : null,
    entry.highlights > 0 ? plural(entry.highlights, "highlight") : null,
    entry.book_id ? "On your shelf" : entry.classic_id ? "Free to read here" : null,
  ]
    .filter(Boolean)
    .join(", ");
}

const LookupEditions = createContext(false);

function Thumb({ entry }: { entry: HistoryEntry }) {
  const book: Book = { book_id: entry.book_id ?? `history-${entry.id}`, title: entry.title, author: entry.author };
  const isbn = entry.isbn?.replace(/-/g, "").toUpperCase();
  const allowLookup = useContext(LookupEditions);
  const edition = allowLookup && isbn && /^(?:[0-9]{9}[0-9X]|[0-9]{13})$/.test(isbn)
    ? `/api/history/covers/isbn/${isbn}` : undefined;
  const classic = entry.classic_id ? classicArt(entry.classic_id) : undefined;
  return (
    <span className="fl-cover">
      <BookCover book={book} art={entry.book_id ? ownedArt(entry.book_id) : classic ?? edition ?? ""}
        fallback={entry.book_id ? classic ?? edition : classic ? edition : undefined} />
    </span>
  );
}

/** A file the reader chose: an export waiting to be read (`file`), a local database, a book for the
 * shelf, or, once tried, what came of it (`found`, or the `problem` that kept it out). */
type Chosen = { name: string; file?: File; database?: File; book?: File; found?: string; problem?: string };
type Progress = { done: number; total: number };
/** After an import: books that went on the shelf and databases that were read leave the list (the
 * outcome counts them); every export keeps its line, and what is left can be tried again. */
const stillListed = (list: Chosen[]) => list.filter((item) => item.found || item.problem || item.file || item.database || item.book);

function Importer({
  hosted,
  maxUploadBytes,
  onImported,
  onClose,
}: {
  hosted: boolean;
  maxUploadBytes?: number;
  onImported: () => Promise<number>;
  onClose?: () => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [from, setFrom] = useState<string | null>(null);
  const [chosen, setChosen] = useState<Chosen[]>([]);
  const [over, setOver] = useState(false);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const exports = chosen.filter((item) => item.file);
  const databases = chosen.flatMap((item) => (item.database ? [item.database] : []));
  const bookFiles = chosen.filter((item) => item.book);
  const [token, setToken] = useState("");
  const [asking, setAsking] = useState(false);
  const sources = sourcesFor(hosted);

  const choose = async (files: FileList | File[] | null) => {
    const list = Array.from(files ?? []);
    if (!list.length) return;
    setOutcome(null);
    setProblem(null);
    const read = await Promise.all(
      list.map(async (file): Promise<Chosen> => {
        try {
          if (isDatabase(await readHead(file))) {
            // ADR 0059: mothli.com reads exports only, never an app's database
            if (hosted) return { name: file.name, problem: DATABASE_LINE };
            return file.size > MAX_DATABASE_BYTES
              ? { name: file.name, problem: "This database is too large to bring in." }
              : { name: file.name, database: file };
          }
          // a book among the exports goes on the shelf: people switching apps bring both at once
          const kind = bookFileKind(file);
          if (kind !== "unknown") {
            const unsupported = unsupportedBookMessage(kind);
            return unsupported ? { name: file.name, problem: unsupported } : { name: file.name, book: file };
          }
          // hosted says what it reads at once; local's own server answers for itself
          if (hosted && maxUploadBytes && file.size > maxUploadBytes) return { name: file.name, problem: tooLargeLine(maxUploadBytes) };
          return { name: file.name, file };
        } catch {
          return { name: file.name, problem: "We couldn’t read this file." };
        }
      }),
    );
    setChosen(read);
  };

  const bringIn = async () => {
    const total = exports.length + databases.length + bookFiles.length;
    const after = [...chosen];
    const sum = { books: 0, updated: 0, highlights: 0, skipped: 0 };
    let done = 0;
    let brought = false;
    setProblem(null);
    setOutcome(null);
    setProgress({ done, total });
    try {
      // one file after another, each read on the server; each says what it held or why not
      for (const [index, item] of chosen.entries()) {
        if (!item.file) continue;
        try {
          const result = await api.uploadHistory(item.file);
          after[index] = { name: item.name, found: foundLine(result.source, result.found) };
          sum.books += result.books_added;
          sum.updated += result.books_updated;
          sum.highlights += result.highlights_added;
          sum.skipped += result.skipped;
          brought = true;
        } catch (error) {
          if (!refusedFile(error)) throw error;
          // a 413 with no code of Mothli's came from in front of the server: its body is no line for a reader
          const line = error.status === 413 && error.code === null ? tooLargeLine(maxUploadBytes) : error.message;
          after[index] = { name: item.name, problem: line };
        }
        done += 1;
        setChosen([...after]);
        setProgress({ done, total });
      }
      if (databases.length) {
        const result = await api.importHistoryDatabases(databases);
        sum.books += result.books_added;
        sum.updated += result.books_updated;
        sum.highlights += result.highlights_added;
        sum.skipped += result.skipped;
        brought = true;
        for (const [index, item] of chosen.entries()) {
          if (item.database) after[index] = { name: item.name };
        }
        done += databases.length;
        setProgress({ done, total });
      }
      let shelved = 0;
      for (const [index, item] of chosen.entries()) {
        if (!item.book) continue;
        try {
          await api.importBook(await prepareBookUpload(item.book));
          shelved += 1;
          after[index] = { name: item.name };
        } catch (error) {
          const said = error instanceof Error ? error.message : "";
          if (/already imported/i.test(said)) {
            shelved += 1;
            after[index] = { name: item.name };
          } else after[index] = { name: item.name, problem: said || "We couldn’t add this book." };
        }
        done += 1;
        setProgress({ done, total });
      }
      if (brought) noteFirst("done:list");
      const free = await onImported();
      if (brought || shelved) setOutcome({ ...sum, shelved, free });
      setChosen(stillListed(after));
    } catch (error) {
      setChosen(stillListed(after));
      // a database the server could not read says why; a refusal with the server's own line says
      // it; anything else is a dropped connection
      const said =
        error instanceof Error && databases.length && /Kobo|Apple Books|database/.test(error.message)
          ? error.message
          : error instanceof ApiError && error.code !== null
            ? error.message
            : null;
      setProblem(said ?? STOPPED_LINE);
      await onImported().catch(() => 0);
    } finally {
      setProgress(null);
    }
  };

  const fromReadwise = async () => {
    setAsking(true);
    setProblem(null);
    setOutcome(null);
    try {
      const result = await api.importReadwise(token.trim());
      setToken("");
      noteFirst("done:list");
      const free = await onImported();
      setOutcome({ books: result.books_added, updated: result.books_updated, highlights: result.highlights_added, skipped: result.skipped, free });
    } catch (error) {
      setProblem(error instanceof Error && /Readwise/.test(error.message) ? error.message : "Couldn’t bring your Readwise highlights. Try again.");
    } finally {
      setAsking(false);
    }
  };

  const source = sources.find((item) => item.id === from) ?? null;
  // local brings Readwise with a token; mothli.com takes its CSV like any other export
  const readwiseToken = !hosted && from === "readwise";

  return (
    <section className="rh-desk" aria-labelledby="rh-desk-title">
      <header className="rh-desk-head">
        <div>
          <h2 id="rh-desk-title">Where have you been reading?</h2>
          <p>Pick one and I’ll show you what to fetch. Already have your files? Drop them below and I’ll work out what each one is.</p>
        </div>
        {onClose && (
          <button className="fl-sheet-close rh-desk-close" aria-label="Close import" onClick={onClose}>
            <Icon name="close" size={18} />
          </button>
        )}
      </header>

      <ul className="rh-sources" aria-label="Reading apps">
        {sources.map((item) => (
          <li key={item.id}>
            <button
              type="button"
              className="rh-source"
              data-tone={item.tone}
              aria-pressed={from === item.id}
              onClick={() => setFrom(from === item.id ? null : item.id)}
            >
              <span className="rh-spine" aria-hidden="true">
                {item.name[0]}
              </span>
              <span className="rh-source-name">{item.name}</span>
              <span className="rh-source-brings">{item.brings}</span>
            </button>
          </li>
        ))}
      </ul>

      {source && (
        <div className="rh-how" role="region" aria-label={`How to bring your ${source.name} history`}>
          {source.ways.map((way, index) => (
            <div className="rh-way" key={way.title ?? index}>
              {way.title && <h3>{way.title}</h3>}
              <ol>
                {way.steps.map((step) => (
                  <li key={step}>{step}</li>
                ))}
              </ol>
            </div>
          ))}
          {source.note && <p className="rh-how-note">{source.note}</p>}
        </div>
      )}

      {readwiseToken && (
        <form
          className="rh-readwise"
          onSubmit={(event) => {
            event.preventDefault();
            if (token.trim() && !asking) void fromReadwise();
          }}
        >
          <label htmlFor="rh-readwise-token">Your Readwise access token</label>
          <div>
            <input
              id="rh-readwise-token"
              type="password"
              autoComplete="off"
              spellCheck={false}
              placeholder="Paste it here"
              value={token}
              maxLength={120}
              onChange={(event) => setToken(event.currentTarget.value)}
            />
            <Button type="submit" variant="primary" aria-busy={asking} disabled={asking || token.trim().length < 20}>
              {asking ? "Bringing your highlights…" : "Bring from Readwise"}
            </Button>
          </div>
        </form>
      )}

      <div
        className="rh-drop"
        data-over={over}
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(event) => {
          event.preventDefault();
          setOver(false);
          void choose(event.dataTransfer.files);
        }}
      >
        <Moth size={44} mood={progress || asking ? "thinking" : "idle"} />
        <p className="rh-drop-title">
          {source && !readwiseToken ? `Drop your ${source.name === "Somewhere else" ? "" : `${source.name} `}file here` : "Drop your files here"}
        </p>
        <p className="rh-drop-hint">Exports from any reading app, and any books you have as files. Several at once is fine.</p>
        <Button variant="primary" disabled={progress !== null} onClick={() => input.current?.click()}>
          Choose files
        </Button>
        <input
          ref={input}
          className="sr-only"
          type="file"
          multiple
          accept={`.csv,.tsv,.txt,.json,.html,.htm,${hosted ? "" : ".sqlite,.sqlite3,.db,"}text/csv,text/tab-separated-values,text/plain,application/json,text/html,${BOOK_ACCEPT}`}
          aria-label="Choose export files"
          onChange={(event) => {
            void choose(event.currentTarget.files);
            event.currentTarget.value = "";
          }}
        />
      </div>

      {chosen.length > 0 && (
        <ul className="rh-files" aria-label="Chosen files">
          {chosen.map((item, index) => (
            <li key={`${item.name}-${index}`} data-bad={item.problem !== undefined}>
              <strong>{item.name}</strong>
              <span>
                {item.problem ??
                  item.found ??
                  (item.book
                    ? "A book. It goes on your shelf when you import."
                    : item.database
                      ? "A Kobo or Apple Books database. It is read when you import."
                      : EXPORT_WAITING_LINE)}
              </span>
            </li>
          ))}
        </ul>
      )}

      {(exports.length > 0 || databases.length > 0 || bookFiles.length > 0) && (
        <div className="rh-go">
          <Button variant="primary" aria-busy={progress !== null} disabled={progress !== null} onClick={() => void bringIn()}>
            {progress
              ? `Importing… ${count(progress.done)} of ${count(progress.total)}`
              : `Import ${importLabel(exports.length, databases.length, bookFiles.length)}`}
          </Button>
          {progress && <progress value={progress.done} max={Math.max(progress.total, 1)} aria-label="Import progress" />}
        </div>
      )}

      {problem && (
        <p className="fl-error" role="alert">
          {problem}
        </p>
      )}
      {outcome && (
        <p className="rh-outcome" role="status">
          <Moth size={40} />
          <span className="m-hand">{outcomeSentence(outcome)}</span>
        </p>
      )}

      <p className="rh-honest">
        This brings your list, ratings, reviews, highlights and notes, and any book files you have without copy
        protection ({BOOK_FORMATS}). Books bought in Kindle, Apple Books and similar stores are usually copy-protected,
        and those files can’t be opened here or anywhere else but their own app. {hosted ? HOSTED_PRIVACY_LINE : LOCAL_PRIVACY_LINE}
      </p>
    </section>
  );
}

/** A 404 from a history route. Hosted answers "Not Found" for every one of them once reading
 * history is switched off (ADR 0059 part 7); "unknown title" means this title is gone. */
const switchedOff = (error: unknown) => error instanceof ApiError && error.status === 404 && error.message !== "unknown title";
const titleGone = (error: unknown) => error instanceof ApiError && error.status === 404 && error.message === "unknown title";

function EntrySheet({
  entry,
  hosted,
  onOpen,
  onAdded,
  onRemoved,
  onSwitchedOff,
  onClose,
}: {
  entry: HistoryEntry;
  hosted: boolean;
  onOpen: (bookId: string) => void;
  onAdded: (entry: HistoryEntry) => void;
  onRemoved: (entry: HistoryEntry) => void;
  onSwitchedOff: () => void;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [detail, setDetail] = useState<HistoryDetail | null>(null);
  // the title's highlights, a page at a time (ADR 0059 addendum): what came so far, and the cursor
  // to the next page (null: no more)
  const [marks, setMarks] = useState<HistoryMark[]>([]);
  const [next, setNext] = useState<string | null>(null);
  const [paging, setPaging] = useState(false);
  const asking = useRef(false);
  // a failed page is asked again only by a press of "Show more", never by the watcher below
  const failed = useRef(false);
  const more = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLOListElement>(null);
  // where focus goes when "Show more" leaves with focus on it: a mark's id, or null for the list
  const landing = useRef<string | null | undefined>(undefined);
  const [adding, setAdding] = useState(false);
  const [sure, setSure] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  // a page's problem is said under the list, where the reader pressed or scrolled, not at the top
  const [pageProblem, setPageProblem] = useState<string | null>(null);
  // the title is gone or the history switched off: nothing is left to add or remove
  const [gone, setGone] = useState(false);

  // a 404 says why, in one line, instead of closing on the reader without a word (W4)
  const refused = (error: unknown, otherwise: string, say: (line: string) => void = setProblem) => {
    setNext(null);
    if (hosted && switchedOff(error)) {
      say(SWITCHED_OFF_LINE);
      setGone(true);
      onSwitchedOff();
    } else if (titleGone(error)) {
      say(TITLE_GONE_LINE);
      setGone(true);
    } else say(otherwise);
  };

  useEffect(() => {
    ref.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") return onClose();
      // a highlight or the list holds focus after "Show more" went: Tab goes on from there while
      // the sheet has a stop that way, and wraps inside it otherwise
      const at = document.activeElement;
      const way = event.shiftKey ? Node.DOCUMENT_POSITION_PRECEDING : Node.DOCUMENT_POSITION_FOLLOWING;
      const onward =
        event.key === "Tab" &&
        at instanceof HTMLElement &&
        at !== ref.current &&
        ref.current?.contains(at) &&
        at.tabIndex < 0 &&
        Array.from(ref.current.querySelectorAll<HTMLElement>("button, input, a[href]")).some(
          (stop) => stop.tabIndex >= 0 && !stop.matches(":disabled") && Boolean(at.compareDocumentPosition(stop) & way),
        );
      if (!onward) keepTabFocusInside(ref.current, event);
    };
    document.addEventListener("keydown", onKey);
    const scroll = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = scroll;
    };
  }, [onClose]);

  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  useEffect(() => {
    let stale = false;
    api
      .historyEntry(entry.id, MARKS_PAGE)
      .then((found) => {
        if (stale) return;
        setDetail(found);
        setMarks(found.marks);
        // an older server answers every mark and no cursor: nothing more to ask for
        setNext(found.marks_next ?? null);
      })
      .catch((error: unknown) => {
        if (!stale) refused(error, "Couldn’t load this book’s details.");
      });
    return () => {
      stale = true;
    };
  }, [entry.id]);

  // the next page: one request at a time, appended by id so a mark never shows twice; a page that
  // arrives after the sheet closed is dropped
  const loadMore = useCallback(() => {
    if (!next || asking.current) return;
    asking.current = true;
    setPaging(true);
    setPageProblem(null);
    // the button goes once nothing is left to ask for; focus must not fall out of the dialog with it
    const leaving = () => {
      if (document.activeElement === more.current) landing.current = null;
    };
    api
      .historyMarks(entry.id, next, MARKS_PAGE)
      .then((page) => {
        if (!alive.current) return;
        failed.current = false;
        const seen = new Set(marks.map((mark) => mark.id));
        if (!page.next) {
          leaving();
          if (landing.current === null) landing.current = page.marks.find((mark) => !seen.has(mark.id))?.id ?? null;
        }
        setMarks((shown) => {
          const had = new Set(shown.map((mark) => mark.id));
          return [...shown, ...page.marks.filter((mark) => !had.has(mark.id))];
        });
        setNext(page.next);
      })
      .catch((error: unknown) => {
        if (!alive.current) return;
        failed.current = true;
        if (error instanceof ApiError && error.status === 404) {
          leaving();
          refused(error, MORE_MARKS_FAILED_LINE, setPageProblem);
        } else setPageProblem(MORE_MARKS_FAILED_LINE);
      })
      .finally(() => {
        asking.current = false;
        if (alive.current) setPaging(false);
      });
  }, [entry.id, next, marks]);

  useEffect(() => {
    if (landing.current === undefined || next) return;
    const id = landing.current;
    landing.current = undefined;
    const mark = id === null ? undefined : Array.from(list.current?.children ?? []).find((item) => (item as HTMLElement).dataset.mark === id);
    ((mark as HTMLElement | undefined) ?? list.current ?? ref.current)?.focus();
  }, [next, marks]);

  // the title went (or the history switched off) while focus was on "Add…" or "Remove…", which
  // are gone with it: focus goes to the highlights, or the sheet, never out of the dialog
  useEffect(() => {
    if (gone && !ref.current?.contains(document.activeElement)) (list.current ?? ref.current)?.focus();
  }, [gone]);

  // as the reader nears the end of the highlights, the next page comes without a press; "Show
  // more" stays for keyboards and browsers without IntersectionObserver
  useEffect(() => {
    const button = more.current;
    if (!button || !next || paging || typeof IntersectionObserver === "undefined") return;
    const watch = new IntersectionObserver((seen) => {
      // a real observer reports on observe(): after a failure that would ask again without end
      if (!failed.current && seen.some((item) => item.isIntersecting)) loadMore();
    }, { root: ref.current, rootMargin: "0px 0px 600px 0px" });
    watch.observe(button);
    return () => watch.disconnect();
  }, [next, paging, loadMore]);

  const add = async () => {
    if (!entry.classic_id) return;
    setAdding(true);
    setProblem(null);
    try {
      const added = await api.addClassic(entry.classic_id);
      onAdded({ ...entry, book_id: added.book_id });
    } catch (error) {
      setProblem(error instanceof Error && error.message ? error.message : "Couldn’t add this book. Try again.");
    } finally {
      setAdding(false);
    }
  };

  const copy = useRef<HTMLInputElement>(null);
  const addOwn = async (file: File | undefined) => {
    if (!file) return;
    const unsupported = unsupportedBookMessage(bookFileKind(file));
    if (unsupported) {
      setProblem(unsupported);
      return;
    }
    setAdding(true);
    setProblem(null);
    try {
      let bookId: string;
      try {
        bookId = (await api.importBook(await prepareBookUpload(file))).book_id;
      } catch (error) {
        // the very file is on the shelf already: it only needs tying to this title
        const already = error instanceof Error ? error.message.match(/already imported as '([^']+)'/) : null;
        if (!already) throw error;
        bookId = already[1];
      }
      // the answer is the list's entry: it updates the card, never the sheet's detail
      const answer = await api.setHistoryBook(entry.id, bookId).catch(() => null);
      onAdded({ ...entry, ...answer, book_id: answer?.book_id ?? bookId });
    } catch (error) {
      setProblem(error instanceof Error && error.message ? error.message : "Couldn’t add this book. Try again.");
    } finally {
      setAdding(false);
    }
  };

  const facts = [
    entry.status ? STATUS_NAMES[entry.status] : null,
    longDate(entry.finished_on),
    entry.sources.map(sourceName).join(", "),
  ].filter(Boolean);

  return (
    <div className="fl-scrim" onPointerDown={(event) => event.target === event.currentTarget && onClose()}>
      <div ref={ref} className="fl-sheet rh-sheet" role="dialog" aria-modal="true" aria-labelledby="rh-sheet-title" tabIndex={-1}>
        <button className="fl-sheet-close" aria-label="Close" onClick={onClose}>
          <Icon name="close" size={18} />
        </button>
        <div className="fl-sheet-cover">
          <Thumb entry={entry} />
        </div>
        <div className="fl-sheet-body">
          <h2 id="rh-sheet-title">{entry.title}</h2>
          {entry.author && <p className="fl-sheet-author">{entry.author}</p>}
          {facts.length > 0 && <p className="fl-sheet-facts">{facts.join(" · ")}</p>}
          {entry.rating && (
            <p className="rh-sheet-rating">
              <Stars rating={entry.rating} />
            </p>
          )}
          {(entry.book_id || !gone) && (
          <div className="fl-sheet-actions rh-sheet-actions">
            {entry.book_id ? (
              <Button variant="primary" onClick={() => onOpen(entry.book_id!)}>
                {entry.status === "read" ? "Read it again" : "Start reading"}
              </Button>
            ) : entry.classic_id ? (
              <Button variant="primary" aria-busy={adding} disabled={adding} onClick={() => void add()}>
                {adding ? "Adding to your books…" : "Add it free"}
              </Button>
            ) : (
              <>
                <Button variant="primary" aria-busy={adding} disabled={adding} onClick={() => copy.current?.click()}>
                  {adding ? "Adding your copy…" : "Add my copy"}
                </Button>
                <input
                  ref={copy}
                  className="sr-only"
                  type="file"
                  accept={BOOK_ACCEPT}
                  aria-label={`Choose your copy of ${entry.title}`}
                  onChange={(event) => {
                    void addOwn(event.currentTarget.files?.[0]);
                    event.currentTarget.value = "";
                  }}
                />
                <p className="rh-none">
                  We don’t have this book to give you, but you can read your own. Choose the file ({BOOK_FORMATS}),
                  wherever you got it. Only copy-protected files can’t be opened.
                </p>
              </>
            )}
          </div>
          )}
          {problem && (
            <p className="fl-error" role="alert">
              {problem}
            </p>
          )}
          {detail?.review && (
            <section className="rh-part" aria-label="Your review">
              <h3>Your review</h3>
              <p className="rh-review">{detail.review}</p>
            </section>
          )}
          {detail && marks.length > 0 && (
            <section className="rh-part" aria-label="Your highlights and notes">
              {/* the count from when the title opened; pages carry none (ADR 0059 addendum) */}
              <h3>Your highlights and notes · {count(detail.marks_next !== undefined ? detail.highlights : detail.marks.length)}</h3>
              <ol ref={list} className="rh-marks" tabIndex={-1}>
                {marks.map((mark) => (
                  <li key={mark.id} data-mark={mark.id} tabIndex={-1}>
                    {mark.text && <blockquote>{mark.text}</blockquote>}
                    {mark.note && <p className="m-hand rh-note">{mark.note}</p>}
                    <p className="rh-mark-where">
                      {[mark.location, longDate(mark.made_at), sourceName(mark.source)]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                  </li>
                ))}
              </ol>
              {pageProblem && (
                <p className="fl-error" role="alert">
                  {pageProblem}
                </p>
              )}
              {next && (
                <div className="fl-more">
                  {/* aria-disabled, not disabled: a disabled button drops focus out of the dialog */}
                  <Button
                    ref={more}
                    aria-busy={paging}
                    aria-disabled={paging}
                    onClick={() => {
                      failed.current = false;
                      loadMore();
                    }}
                  >
                    Show more
                  </Button>
                </div>
              )}
            </section>
          )}
          {!gone && (
          <div className="rh-remove">
            {sure ? (
              <>
                <span>{FORGET_ONE_QUESTION}</span>
                <Button
                  variant="danger"
                  onClick={() => {
                    void api
                      .forgetHistory(entry.id)
                      .then(() => onRemoved(entry))
                      .catch(() => setProblem("Couldn’t remove it. Try again."));
                  }}
                >
                  Yes, remove
                </Button>
                <Button onClick={() => setSure(false)}>Keep it</Button>
              </>
            ) : (
              <button type="button" className="fl-link" onClick={() => setSure(true)}>
                Remove from my history
              </button>
            )}
          </div>
          )}
        </div>
      </div>
    </div>
  );
}

export function ReadingHistory({
  onBack,
  onOpen,
  hosted = false,
  maxUploadBytes,
}: {
  onBack: () => void;
  onOpen: (bookId: string) => void;
  /** mothli.com (ADR 0059): exports only, no databases, no Readwise token, no Open Library covers. */
  hosted?: boolean;
  /** Hosted: the largest file the server reads at once, from the session. */
  maxUploadBytes?: number;
}) {
  const [lookupEditions, setLookupEditions] = useState(false);
  const [page, setPage] = useState<HistoryPage | null>(null);
  const [view, setView] = useState<View>("");
  const [query, setQuery] = useState("");
  const [failed, setFailed] = useState(false);
  const [picked, setPicked] = useState<HistoryEntry | null>(null);
  const pickedFrom = useRef<HTMLElement | null>(null);
  const [forgetting, setForgetting] = useState(false);
  const typed = useRef(query);
  const [turn, setTurn] = useState(0);
  const [desk, setDesk] = useState(false);
  const [glimpse, setGlimpse] = useState<{ text: string; entry_id: string; title: string; author: string } | null>(null);
  // hosted: the server switched reading history off while this screen was open (W4)
  const [off, setOff] = useState(false);
  const back = useRef<HTMLButtonElement>(null);
  // what had focus went with the screen's content: start again from the way back (F-N3)
  const sheetOpen = picked !== null;
  useEffect(() => {
    if (off && !sheetOpen) back.current?.focus();
  }, [off, sheetOpen]);

  // something of the reader's own to greet them with; asked for once, and again after an import
  useEffect(() => {
    let stale = false;
    api
      .historyGlimpse()
      .then((found) => {
        if (!stale) setGlimpse(found.mark);
      })
      .catch(() => {});
    return () => {
      stale = true;
    };
  }, [turn]);

  const needle = query.trim();
  const search = useCallback(
    (offset = 0) =>
      api
        .history({
          status: view === "highlights" || view === "free" ? "" : view,
          only: view === "highlights" || view === "free" ? view : "",
          q: needle,
          offset,
          limit: PAGE,
        })
        .catch((error: unknown) => {
          // Hosted: every history route answers 404 once it is switched off (ADR 0059 part 7)
          if (hosted && switchedOff(error)) setOff(true);
          throw error;
        }),
    [view, needle, hosted],
  );

  useEffect(() => {
    let stale = false;
    const wasTyping = typed.current !== needle;
    typed.current = needle;
    const timer = window.setTimeout(
      () => {
        search()
          .then((loaded) => {
            if (stale) return;
            setFailed(false);
            setPage(loaded);
          })
          .catch(() => {
            if (!stale) setFailed(true);
          });
      },
      wasTyping ? TYPING_DELAY_MS : 0,
    );
    return () => {
      stale = true;
      window.clearTimeout(timer);
    };
  }, [search, needle, turn]);

  const reload = useCallback(async () => {
    const loaded = await search();
    // the desk stays open after an import, so what came across is still there to read
    setDesk(true);
    setPage(loaded);
    void api
      .historyGlimpse()
      .then((found) => setGlimpse(found.mark))
      .catch(() => {});
    return loaded.free;
  }, [search]);

  const more = () => {
    if (!page) return;
    void search(page.entries.length)
      .then((next) => setPage((prev) => (prev ? { ...next, entries: [...prev.entries, ...next.entries] } : next)))
      .catch(() => setFailed(true));
  };

  const pick = (entry: HistoryEntry) => {
    pickedFrom.current = document.activeElement as HTMLElement | null;
    setPicked(entry);
  };
  const closeSheet = useCallback(() => {
    setPicked(null);
    pickedFrom.current?.focus();
  }, []);

  const empty = page !== null && page.books === 0;
  // With nothing brought in, there is still a list to take when there are books on the shelf.
  const [shelved, setShelved] = useState(false);
  useEffect(() => {
    if (empty) void api.books().then((books) => setShelved(books.length > 0)).catch(() => {});
  }, [empty]);
  const takeList = (
    <TakeACopy
      label={TAKE_LIST_LABEL}
      what={TAKE_LIST_WHAT}
      get={() => api.exportLibrary().catch((error: unknown) => {
        if (hosted && switchedOff(error)) setOff(true);
        throw error;
      })}
    />
  );
  const views: { id: View; label: string; n: number }[] = page
    ? [
        { id: "", label: "All", n: page.books },
        { id: "read", label: STATUS_NAMES.read, n: page.by_status.read },
        { id: "reading", label: STATUS_NAMES.reading, n: page.by_status.reading },
        { id: "want", label: STATUS_NAMES.want, n: page.by_status.want },
        { id: "abandoned", label: STATUS_NAMES.abandoned, n: page.by_status.abandoned },
        { id: "highlights", label: "With highlights", n: page.with_highlights },
        { id: "free", label: "Free to read here", n: page.free },
      ]
    : [];

  const tally: { n: number; label: string; view: View }[] = page
    ? [
        { n: page.by_status.read, label: page.by_status.read === 1 ? "book read" : "books read", view: "read" as View },
        { n: page.by_status.reading, label: "on the go", view: "reading" as View },
        { n: page.by_status.want, label: "to read", view: "want" as View },
        { n: page.highlights, label: page.highlights === 1 ? "passage marked" : "passages marked", view: "highlights" as View },
        { n: page.free, label: "free to read here", view: "free" as View },
      ].filter((item) => item.n > 0)
    : [];
  const showGlimpse = () => {
    if (!glimpse) return;
    pickedFrom.current = document.activeElement as HTMLElement | null;
    void api
      .historyEntry(glimpse.entry_id, MARKS_PAGE)
      .then(setPicked)
      .catch((error: unknown) => {
        if (hosted && switchedOff(error)) setOff(true);
      });
  };

  return (
    <div className="mothli-library fl rh">
      <a className="skip-link" href="#rh-main">
        Skip to your reading history
      </a>
      <header className="ml-top">
        <a
          className="ml-brand"
          href="/"
          aria-label="Mothli home"
          onClick={(event) => {
            event.preventDefault();
            onBack();
          }}
        >
          <MothliIcon />
          <span>Mothli</span>
        </a>
        <button type="button" className="fl-back" onClick={onBack}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="m15 5-7 7 7 7" />
          </svg>
          Your books
        </button>
      </header>

      <LookupEditions.Provider value={lookupEditions}>
      <main id="rh-main">
        {off ? (
          // W4: said in one line, with the way back, rather than leaving without a word
          <>
            <h1 className="sr-only">Your reading history</h1>
            {/* while a sheet is open it says the line itself; the screen says it once the sheet closes,
                and the way back, which takes focus then, is described by it */}
            <div className="fl-error fl-error--page" role={sheetOpen ? undefined : "alert"}>
              <span id="rh-off-line">{SWITCHED_OFF_LINE}</span>
              <Button ref={back} aria-describedby="rh-off-line" onClick={onBack}>
                Back to your books
              </Button>
            </div>
          </>
        ) : (
          <>
        <section className="ml-spread rh-spread" aria-label="Your reading history at a glance">
          <div className="ml-page ml-page--left">
            <p className="m-kicker">From your other reading apps</p>
            <h1 className="ml-spread-title">Your reading history</h1>
            {page && !empty ? (
              <>
                <ul className="rh-tally" aria-label="At a glance">
                  {tally.map((item) => (
                    <li key={item.label}>
                      <button type="button" onClick={() => setView(item.view)} aria-label={`${count(item.n)} ${item.label}`}>
                        <strong>{count(item.n)}</strong>
                        <span>{item.label}</span>
                      </button>
                    </li>
                  ))}
                </ul>
                <div className="ml-spread-foot">
                  <Button variant="primary" className="ml-spread-cta" aria-expanded={desk} onClick={() => setDesk((value) => !value)}>
                    {desk ? "Done importing" : "Bring more in"}
                  </Button>
                  {takeList}
                </div>
              </>
            ) : (
              <p className="ml-spread-lede">
                Whatever you read, rated and underlined in another app can come with you: your list, your stars, your
                highlights, and any books you have as files.
              </p>
            )}
            {empty && shelved && takeList}
          </div>
          <div className="ml-page ml-page--right">
            {glimpse && page && !empty ? (
              <figure className="rh-glimpse">
                <figcaption className="ml-note">
                  <Moth size={40} />
                  <span className="m-hand">Something you once underlined</span>
                </figcaption>
                <blockquote>{glimpse.text}</blockquote>
                <button type="button" className="fl-link" onClick={showGlimpse}>
                  {glimpse.title}
                  {glimpse.author ? `, ${glimpse.author}` : ""}
                </button>
              </figure>
            ) : (
              <div className="ml-note ml-note--stacked">
                <img className="rh-plate" alt="" width="627" height="627" src="/illustrations/tea.webp" />
                <Moth size={64} />
                <div className="m-hand ml-note-text ml-note-text--large">
                  {page && !empty ? (
                    <>
                      <p>
                        {plural(page.books, "book")} and {plural(page.highlights, "highlight")} so far.
                      </p>
                      <p>I’ll keep them safe.</p>
                    </>
                  ) : (
                    <>
                      <p>Tell me where you’ve been reading.</p>
                      <p>I’ll show you what to bring, and keep it all safe.</p>
                    </>
                  )}
                </div>
              </div>
            )}
          </div>
        </section>

        {page !== null && (empty || desk) && (
          <Importer hosted={hosted} maxUploadBytes={maxUploadBytes} onImported={reload} onClose={empty ? undefined : () => setDesk(false)} />
        )}

        {failed && (
          <div className="fl-error fl-error--page" role="alert">
            <span>Couldn’t reach your reading history just now.</span>
            <Button onClick={() => setTurn((value) => value + 1)}>Try again</Button>
          </div>
        )}

        {page && !empty && (
          <section className="rh-list" aria-labelledby="rh-list-title">
            <h2 id="rh-list-title" className="sr-only">
              Your books
            </h2>
            <div className="rh-tools">
              <ul className="rh-views" aria-label="Show">
                {views
                  .filter((item) => item.id === "" || item.n > 0)
                  .map((item) => (
                    <li key={item.id || "all"}>
                      <button type="button" className="fl-chip" aria-pressed={view === item.id} onClick={() => setView(item.id)}>
                        {item.label} <span className="rh-n">{count(item.n)}</span>
                      </button>
                    </li>
                  ))}
              </ul>
              <label className="fl-search rh-search">
                <Icon name="search" size={18} />
                <span className="sr-only">Search your reading history</span>
                <input
                  type="search"
                  placeholder="Find a title or author"
                  value={query}
                  maxLength={120}
                  onChange={(event) => setQuery(event.currentTarget.value)}
                />
              </label>
            </div>

            {/* Hosted asks Open Library for nothing: no reader's ISBNs go to another company. */}
            {!hosted && (lookupEditions || page.entries.some((entry) => entry.isbn)) && (
              <label className="rh-cover-lookup">
                <input type="checkbox" checked={lookupEditions} onChange={(event) => setLookupEditions(event.target.checked)} />
                Look up missing covers by ISBN with Open Library
              </label>
            )}
            <ul className="fl-grid rh-grid" aria-label="Books in your history">
              {page.entries.map((entry, index) => {
                // a finished book sits under the year it was finished, like the pages of a reading journal
                const year = view === "read" ? (entry.finished_on?.slice(0, 4) ?? "") : null;
                const before = index > 0 ? (page.entries[index - 1].finished_on?.slice(0, 4) ?? "") : null;
                return (
                  <Fragment key={entry.id}>
                    {year !== null && year !== before && (
                      <li className="rh-year">
                        <h3>{year || "Sometime before"}</h3>
                      </li>
                    )}
                    <li>
                      <button
                        type="button"
                        className="fl-card rh-card"
                        onClick={() => pick(entry)}
                        aria-label={cardLabel(entry)}
                      >
                        <Thumb entry={entry} />
                        <span className="fl-card-title">{entry.title}</span>
                        {entry.author && <span className="fl-card-author">{entry.author}</span>}
                        <span className="rh-card-facts">
                          {entry.status && (
                            <span>
                              {STATUS_NAMES[entry.status]}
                              {entry.finished_on ? ` ${longDate(entry.finished_on)}` : ""}
                            </span>
                          )}
                          {entry.rating ? <Stars rating={entry.rating} /> : null}
                          {entry.highlights > 0 && <span>{plural(entry.highlights, "highlight")}</span>}
                        </span>
                        {entry.book_id ? (
                          <span className="rh-tag rh-tag--shelf">
                            <Icon name="check" size={12} /> On your shelf
                          </span>
                        ) : entry.classic_id ? (
                          <span className="rh-tag rh-tag--free">Free to read here</span>
                        ) : null}
                      </button>
                    </li>
                  </Fragment>
                );
              })}
            </ul>
            {page.entries.length === 0 && <p className="rh-nothing">Nothing here matches.</p>}
            {page.entries.length < page.matches && (
              <div className="fl-more">
                <Button onClick={more}>Show more</Button>
              </div>
            )}

            <div className="rh-forget">
              {forgetting ? (
                <>
                  <span>{FORGET_ALL_QUESTION}</span>
                  <Button
                    variant="danger"
                    onClick={() => {
                      void api
                        .forgetHistory()
                        .then(() => {
                          setForgetting(false);
                          setDesk(false);
                          setView("");
                          setQuery("");
                          setTurn((value) => value + 1);
                        })
                        .catch(() => setFailed(true));
                    }}
                  >
                    Yes, remove it all
                  </Button>
                  <Button onClick={() => setForgetting(false)}>Keep it</Button>
                </>
              ) : (
                <button type="button" className="fl-link" onClick={() => setForgetting(true)}>
                  Remove everything I imported
                </button>
              )}
            </div>
          </section>
        )}
          </>
        )}
      </main>

      {picked && (
        <EntrySheet
          key={picked.id}
          entry={picked}
          onOpen={onOpen}
          hosted={hosted}
          onSwitchedOff={() => setOff(true)}
          onAdded={(shelved) => {
            setPicked(shelved);
            setPage((prev) => (prev ? { ...prev, entries: prev.entries.map((item) => (item.id === shelved.id ? shelved : item)) } : prev));
          }}
          onRemoved={() => {
            closeSheet();
            setTurn((value) => value + 1);
          }}
          onClose={closeSheet}
        />
      )}
      </LookupEditions.Provider>
    </div>
  );
}
