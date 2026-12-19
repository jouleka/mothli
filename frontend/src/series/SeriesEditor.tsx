/** Putting books together, and changing a series later: its name, which books, in which order. */
import { useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, type Book } from "../api";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { nextNumber, renumbered, reordered, suggestedName, type Series, type SeriesShelf } from "./model";
import { Sheet } from "./Sheet";

type Row = { book_id: string; number: number | null };
const STALE = "This series changed somewhere else. Close this and open it again.";
const FAILED = "I couldn’t save that just now. Check your connection and try again.";

export function SeriesEditor({ series, start, books, taken, cover, onSaved, onDissolved, onClose }: {
  /** The series being changed; without one, a new series begins from `start`. */
  series?: Series; start?: { name?: string; books: Row[] };
  books: Book[]; taken: ReadonlySet<string>; cover: (book: Book) => React.ReactNode;
  onSaved: (shelf: SeriesShelf) => void; onDissolved?: () => void; onClose: () => void;
}) {
  const [rows, setRows] = useState<Row[]>(() => (series?.books ?? start?.books ?? []).map(({ book_id, number }) => ({ book_id, number })));
  const [named, setNamed] = useState<string | null>(series?.name ?? start?.name ?? null);
  const [find, setFind] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [said, say] = useState("");
  const [parting, setParting] = useState(false);
  const known = useMemo(() => new Map(books.map((book) => [book.book_id, book])), [books]);
  const titles = rows.flatMap((row) => known.get(row.book_id)?.title ?? []);
  const name = named ?? suggestedName(titles);
  const authors = new Set(rows.flatMap((row) => known.get(row.book_id)?.author ?? []));
  const needle = find.trim().toLocaleLowerCase();
  const others = books.filter((book) => !rows.some((row) => row.book_id === book.book_id) && !taken.has(book.book_id)
    && (!needle || `${book.title} ${book.author ?? ""}`.toLocaleLowerCase().includes(needle)))
    // The same author first: where a sequel most likely is.
    .sort((a, b) => Number(authors.has(b.author ?? "")) - Number(authors.has(a.author ?? "")));
  const move = (from: number, to: number) => {
    if (to < 0 || to >= rows.length) return;
    setRows(reordered(rows, from, to));
    say(`${known.get(rows[from].book_id)?.title} is now ${to + 1} of ${rows.length}.`);
  };
  // The button that was pressed goes away with its row or cover. The keyboard goes on from the
  // book just added, or from what took the place of the one taken out.
  const form = useRef<HTMLFormElement>(null);
  const goOn = useRef<number | null>(null);
  useEffect(() => {
    if (goOn.current === null) return;
    form.current?.querySelectorAll<HTMLElement>(".series-rows select, .series-pick button")[goOn.current]?.focus();
    goOn.current = null;
  }, [rows]);
  const add = (book: Book, byKey: boolean) => {
    setRows([...rows, { book_id: book.book_id, number: nextNumber(rows) }]);
    setFind("");
    say(`${book.title} is now ${rows.length + 1} of ${rows.length + 1}.`);
    // Picked with a finger or the mouse, the book only has to be in sight.
    if (byKey) goOn.current = rows.length;
    else requestAnimationFrame(() => form.current?.querySelector(".series-rows li:last-child")?.scrollIntoView?.({ block: "nearest" }));
  };
  const takeOut = (index: number) => {
    setRows(rows.filter((_, at) => at !== index));
    goOn.current = index;
  };
  const save = async () => {
    setBusy(true);
    setProblem("");
    try {
      onSaved(await api.saveSeries(series?.series_id ?? null, { name: name.trim(), books: rows, revision: series?.revision ?? 0 }));
    } catch (error) {
      setProblem(error instanceof ApiError && error.status === 409 ? STALE : FAILED);
      setBusy(false);
    }
  };
  const dissolve = async () => {
    setBusy(true);
    try {
      await api.dissolveSeries(series!.series_id);
      onDissolved?.();
    } catch {
      setProblem(FAILED);
      setBusy(false);
    }
  };
  const highest = Math.max(rows.length + 1, ...rows.map((row) => row.number ?? 0)) + 2;

  return (
    <Sheet title={series ? "Change this series" : "Keep books together"} busy={busy} onClose={onClose} className="series-editor">
      <form ref={form} onSubmit={(event) => { event.preventDefault(); void save(); }}>
        {rows.length > 0 && <>
          <label className="series-field">
            <span>Name</span>
            <input value={name} placeholder="Give it a name" maxLength={120} onChange={(event) => setNamed(event.currentTarget.value)} />
          </label>
          <p className="series-field-name">In reading order</p>
          <ol className="series-rows">
            {rows.map((row, index) => {
              const book = known.get(row.book_id);
              if (!book) return null;
              return (
                <li key={row.book_id}>
                  <span className="series-row-cover">{cover(book)}</span>
                  <span className="series-row-text">
                    <strong>{book.title}</strong>
                    <select aria-label={`Which book is ${book.title}?`} value={row.number ?? ""}
                      onChange={(event) => {
                        const next = renumbered(rows, index, event.currentTarget.value === "" ? null : Number(event.currentTarget.value));
                        setRows(next);
                        const to = next.findIndex((other) => other.book_id === row.book_id);
                        if (to !== index) { goOn.current = to; say(`${book.title} is now ${to + 1} of ${rows.length}.`); }
                      }}>
                      {Array.from({ length: highest }, (_, n) => n + 1).map((n) => <option key={n} value={n}>Book {n}</option>)}
                      <option value={0}>Prequel (Book 0)</option>
                      <option value="">Side story</option>
                    </select>
                  </span>
                  <span className="series-row-tools">
                    <button type="button" aria-label={`Move ${book.title} earlier`} aria-disabled={!index} onClick={() => move(index, index - 1)}><Icon name="chevronUp" size={17} /></button>
                    <button type="button" aria-label={`Move ${book.title} later`} aria-disabled={index === rows.length - 1} onClick={() => move(index, index + 1)}><Icon name="chevronDown" size={17} /></button>
                    <button type="button" aria-label={`Take ${book.title} out`} onClick={() => takeOut(index)}><Icon name="close" size={16} /></button>
                  </span>
                </li>
              );
            })}
          </ol>
          <span className="sr-only" role="status">{said}</span>
        </>}
        <p className="series-field-name">{rows.length ? "Add another book" : "Which books belong together? Pick the first one."}</p>
        {others.length > 6 || needle ? (
          <label className="ml-search series-find">
            <Icon name="search" size={16} /><span className="sr-only">Find a book on your shelf</span>
            <input type="search" placeholder="Find a book on your shelf" value={find} onChange={(event) => setFind(event.currentTarget.value)} />
          </label>
        ) : null}
        {others.length ? (
          <ul className="series-pick">
            {others.slice(0, 24).map((book) => (
              <li key={book.book_id}>
                <button type="button" title={book.title} onClick={(event) => add(book, event.detail === 0)}>
                  {cover(book)}<span>{book.title}</span>
                </button>
              </li>
            ))}
          </ul>
        ) : <p className="series-quiet">{needle ? "No book by that name." : "Every other book on your shelf already belongs somewhere."}</p>}
        {problem && <p className="fl-error" role="alert">{problem}</p>}
        <div className="series-actions">
          <Button variant="primary" type="submit" disabled={busy || !name.trim() || rows.length < (series ? 1 : 2)} aria-busy={busy || undefined}>
            {series ? "Save" : "Keep them together"}
          </Button>
          <Button variant="ghost" disabled={busy} onClick={onClose}>Cancel</Button>
          {series && onDissolved && (parting
            ? <span className="series-part">Your books stay on your shelf. <button type="button" disabled={busy} onClick={() => void dissolve()}>Take the series apart</button></span>
            : <button type="button" className="series-part-open" onClick={() => setParting(true)}>Take this series apart…</button>)}
        </div>
      </form>
    </Sheet>
  );
}
