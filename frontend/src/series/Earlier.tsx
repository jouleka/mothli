/** Somebody met before, in an earlier volume: the note in their card, and their story there. */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type EntityId } from "../api";
import { Icon } from "../ui/Icon";
import { coverage, volumeName, type Earlier, type EarlierBook, type EarlierMatch, type HistoryBook, quoted, tieWith, timeline } from "./model";
import { useVolumePage } from "./volumePage";
import type { CharacterScene } from "../api";

export type EarlierVolumes = {
  bookId: string;
  of: (id: EntityId) => EarlierMatch[];
  book: (id: string) => EarlierBook | undefined;
  decide: (id: EntityId, match: EarlierMatch, same: boolean | null) => Promise<void>;
};

/** Who here was met in the volumes before this one. `version` changes as more is read, and with the
 * reader's account. Undefined outside a series, for an older server, and while offline; null until
 * the first answer. */
export function useEarlier(bookId: string, version: string, wanted: boolean): EarlierVolumes | undefined | null {
  const [found, setFound] = useState<{ bookId: string; version: string; data: Earlier | null } | null>(null);
  const [asked, ask] = useState(0);
  const alone = useRef("");               // asked once: this book is in no series
  useEffect(() => {
    if (!wanted) { alone.current = ""; return setFound(null); }
    if (alone.current === bookId) return;
    const controller = new AbortController();
    Promise.resolve().then(() => api.earlier(bookId, controller.signal)).then((data) => {
      if (controller.signal.aborted) return;
      if (data && !data.series) alone.current = bookId;
      setFound({ bookId, version, data: data?.series ? data : null });
    }, () => { if (!controller.signal.aborted) setFound({ bookId, version, data: null }); });
    return () => controller.abort();
  }, [bookId, version, wanted, asked]);
  const data = wanted && found?.bookId === bookId && found.version === version ? found.data : null;
  const decide = useCallback(async (id: EntityId, match: EarlierMatch, same: boolean | null) => {
    await api.samePerson(bookId, id, match, same);
    ask((n) => n + 1);
  }, [bookId]);
  if (!data) return wanted && (found?.bookId !== bookId || (found.data && found.version !== version)) ? null : undefined;
  return { bookId, decide, book: (id) => data.books.find((book) => book.book_id === id),
    of: (id) => data.people.find((person) => String(person.entity_id) === String(id))?.earlier ?? [] };
}

/** Somebody the reader met in an earlier volume: here they are back, not met. */
export const isBack = (earlier: EarlierVolumes | undefined, id: EntityId) =>
  !!earlier?.of(id).some((match) => match.how === "name" || match.how === "reader");

const where = (book: EarlierBook | undefined) => book ? volumeName(book.number) : "an earlier book";

/** The line in a card. A sure match is told; one that only may be is asked. */
export function EarlierNote({ id, earlier, full = false, exploring }: {
  id: EntityId; earlier?: EarlierVolumes;
  /** Told while another volume's page covers the one being read. */
  exploring?: (active: boolean) => void;
  /** The cast page shows every volume and what happened there; a tapped name's card, the last one. */
  full?: boolean;
}) {
  const matches = earlier?.of(id) ?? [];
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState(false);
  const region = useRef<HTMLElement>(null);
  if (!earlier || !matches.length) return null;
  const decide = async (match: EarlierMatch, same: boolean | null) => {
    setBusy(true);
    setProblem(false);
    try {
      await earlier.decide(id, match, same);
      region.current?.focus();
    } catch { setProblem(true); }
    setBusy(false);
  };
  const sure = matches.filter((match) => match.how === "name" || match.how === "reader");
  const maybe = matches.filter((match) => match.how === "likely").at(-1);
  const apart = full ? matches.filter((match) => match.how === "apart") : [];
  const told = full ? sure : sure.slice(-1);
  if (!told.length && !maybe && !apart.length) return null;
  return (
    <section className={`earlier ${full ? "earlier--full" : ""}`} aria-label="Previously in the series" ref={region} tabIndex={-1}>
      {told.map((match) => {
        const book = earlier.book(match.book_id);
        return <div className="earlier-told" key={match.book_id}>
          <h4>Previously, in {where(book)}</h4>
          <p>{match.met ? `Chapter ${match.met.chapter}. ${match.met.text}` : match.note ? null : `You met them in ${book?.title}.`}</p>
          {match.note && <p className="refresher-last">{match.note}</p>}
        </div>;
      })}
      {maybe && <div className="earlier-ask">
        <p>Is this {maybe.name.replace(/^(?:the )?/i, "the ")} from {where(earlier.book(maybe.book_id))}?</p>
        <button type="button" disabled={busy} onClick={() => void decide(maybe, true)}>Yes, same one</button>
        <button type="button" disabled={busy} onClick={() => void decide(maybe, false)}>No</button>
      </div>}
      {full && maybe && <EarlierHistory key={`check-${maybe.book_id}`} id={id} earlier={earlier}
        exploring={exploring} candidate={maybe} label={`Look back at ${where(earlier.book(maybe.book_id))} first`} />}
      {full && sure.length > 0 && <EarlierHistory key={sure.map((match) => match.book_id).join()} id={id} earlier={earlier} exploring={exploring} told={sure.flatMap((match) => match.met?.text ?? [])}
        onApart={(match) => void decide(match, match.how === "reader" ? null : false)} />}
      {apart.map((match) => <p className="series-quiet" key={match.book_id}>
        You said this isn’t the {match.name} from {where(earlier.book(match.book_id))}.{" "}
        <button type="button" className="series-link" disabled={busy} onClick={() => void decide(match, null)}>Change that</button></p>)}
      {problem && <p role="alert" className="series-quiet">I couldn’t keep that just now. Try again.</p>}
    </section>
  );
}

/** What was known of somebody (or of two people, `together`) in the earlier volumes: unfolded when
 * asked for, every line with the book and chapter it comes from. */
export function EarlierHistory({ id, together = null, earlier, label = "What happened there", told = [], exploring, candidate, onApart }: {
  id: EntityId; together?: EntityId | null; earlier: EarlierVolumes; label?: string;
  /** Events said already, just above. */
  told?: string[];
  exploring?: (active: boolean) => void;
  candidate?: EarlierMatch;
  onApart?: (match: HistoryBook) => void;
}) {
  const [books, setBooks] = useState<HistoryBook[] | null>(null);
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState("");
  const request = useRef<AbortController | undefined>(undefined);
  const { open: show, page } = useVolumePage("Back", exploring);
  useEffect(() => () => request.current?.abort(), []);
  const ask = () => {
    request.current?.abort();
    const controller = request.current = new AbortController();
    return { signal: controller.signal, load: () => api.personHistory(earlier.bookId, id, together, controller.signal) };
  };
  const unfold = async () => {
    if (open) return setOpen(false);
    setOpen(true);
    setBooks(null);
    setStatus("Looking back…");
    const { signal, load } = ask();
    try {
      const found = await load();
      if (signal.aborted) return;
      // A possible namesake can be inspected separately, never as part of a confirmed history.
      const visible = found.books.filter((book) => candidate
        ? book.book_id === candidate.book_id && book.entity_id === candidate.entity_id && book.how === "likely"
        : book.how === "name" || book.how === "reader");
      setBooks(visible);
      setStatus(visible.length ? "" : "Nothing I can show you from the pages you’ve read there.");
    } catch {
      if (!signal.aborted) { setBooks(null); setStatus("I couldn’t look back just now. Try again."); }
    }
  };
  const openScene = async (book: HistoryBook, scene: HistoryBook["scenes"][number]) => {
    setStatus("Opening the page…");
    const { signal, load } = ask();
    try {
      // Checked again at the moment it is opened: the page may no longer count as read, or the book
      // may have left the series since the list was drawn.
      const now = (await load()).books.find((other) => other.book_id === book.book_id && other.entity_id === book.entity_id && other.how === book.how);
      const same = now?.scenes.find((other) => other.atom === scene.atom && other.quote === scene.quote);
      if (signal.aborted) return;
      if (!same) throw new ApiError("gone", 404);
      await show(book.book_id, same as CharacterScene, sceneLabel(book, scene.chapter), signal);
      if (!signal.aborted) setStatus("");
    } catch (error) {
      if (!signal.aborted) setStatus(error instanceof ApiError ? "That page isn’t available any more." : "I couldn’t open that page. Try again.");
    }
  };
  return (
    <div className="earlier-history">
      <button type="button" className="series-link" aria-expanded={open} onClick={() => void unfold()}>{label}<Icon name={open ? "chevronUp" : "chevronDown"} size={15} /></button>
      {open && books?.map((book) => (
        <section key={book.book_id} aria-label={book.title}>
          <h5>{volumeName(book.number)} · <i>{book.title}</i></h5>
          {coverage(book) && <p className="series-quiet">{coverage(book)}</p>}
          {timeline(book, told).length > 0 && <ol>
            {timeline(book, told).map((line, at) => <li key={at}>
              {line.when && <small>{line.when}</small>}
              <p>{line.tie ? <><em>{line.tie.label}</em>{together == null && tieWith(line.tie)}{line.text && <span>{line.text}</span>}</> : line.text}</p></li>)}
          </ol>}
          {together != null && !book.ties.length && <p className="series-quiet">I have nothing noted between them there, only pages that name them both.</p>}
          {book.scenes.map((scene, at) => <button type="button" className="earlier-scene" key={`${scene.atom}-${at}`} onClick={() => void openScene(book, scene)}>
            <small>{together != null ? "Named together" : book.scenes.length < 2 ? "Seen" : at ? "Last seen" : "First met"}{scene.chapter ? ` · Chapter ${scene.chapter}` : ""}</small>
            <q>{quoted(scene.quote, scene.name)}</q><span>Open the page <Icon name="arrowRight" size={14} /></span>
          </button>)}
          {onApart && <button type="button" className="series-link earlier-apart" onClick={() => onApart(book)}>
            {book.how === "reader" ? "Undo my match" : `Not the same ${book.name}?`}</button>}
        </section>
      ))}
      {open && status && <p className="series-quiet" role="status">{status}</p>}
      {page}
    </div>
  );
}

const sceneLabel = (book: EarlierBook, chapter: number | null) => [book.title, chapter && `Chapter ${chapter}`].filter(Boolean).join(" · ");
