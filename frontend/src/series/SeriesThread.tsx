/** Books that belong together, sewn on one thread: solid through what is read, the reader's ribbon
 * where they are, dotted through what is ahead. On the shelf and on the series' own page. */
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { Book } from "../api";
import { slots, slotsNearby, type Series, type Slot } from "./model";

export function SeriesThread({ series, books, recent, cover, onBook, actions, heading, whole = false, onSeries, className = "" }: {
  series: Series; books: Map<string, Book>; recent: readonly string[];
  cover: (book: Book) => ReactNode; onBook: (id: string) => void; actions?: (book: Book) => ReactNode;
  /** The shelf names the series above it and leads to its page; that page has its own title. */
  heading?: boolean; onSeries?: () => void; whole?: boolean; className?: string;
}) {
  const all = slots(series, recent);
  // On the shelf a long series keeps to one row of it, two where a row holds only two.
  const section = useRef<HTMLElement>(null);
  const [size, setSize] = useState(6);
  useLayoutEffect(() => {
    const shelf = section.current?.parentElement;
    if (whole || !shelf || typeof ResizeObserver === "undefined") return;
    const measure = () => {
      const columns = getComputedStyle(shelf).gridTemplateColumns.split(" ").length;
      setSize(columns < 2 ? 6 : columns === 2 ? 4 : columns);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(shelf);
    return () => observer.disconnect();
  }, [whole]);
  const shown = whole ? all : slotsNearby(all, size);
  const title = `series-${series.series_id}`;
  return (
    <section ref={section} className={`thread ${shown.length > 3 ? "thread--long" : shown.length === 2 ? "thread--two" : ""} ${className}`} aria-labelledby={heading ? title : undefined}
      aria-label={heading ? undefined : "The books, in order"}
      style={{ "--n": shown.length } as React.CSSProperties}>
      {heading && (
        <div className="thread-name">
          <h3 id={title}><button type="button" onClick={onSeries}>{series.name}<span aria-hidden="true"> ›</span></button></h3>
          {shown.length < all.length && <button type="button" className="thread-all" onClick={onSeries}>All {series.books.length} books</button>}
        </div>
      )}
      <ol>
        {shown.map((slot) => slot.kind === "gap"
          ? <li className="vol vol--gap ml-book" key={slot.key}>
              <span className="vol-ghost" aria-hidden="true"><i>{slot.label.replace(/^Books? /, "")}</i></span>
              <Ribbon slot={slot} />
              <span className="vol-words">{slot.label} {slot.label.startsWith("Books") ? "aren’t" : "isn’t"} on your shelf</span>
            </li>
          : <Volume key={slot.volume.book_id} slot={slot} book={books.get(slot.volume.book_id)} cover={cover} onBook={onBook} actions={actions} />)}
      </ol>
    </section>
  );
}

function Volume({ slot, book, cover, onBook, actions }: {
  slot: Extract<Slot, { kind: "book" }>; book?: Book; cover: (book: Book) => ReactNode;
  onBook: (id: string) => void; actions?: (book: Book) => ReactNode;
}) {
  if (!book) return null;
  const name = [book.title, slot.label, slot.words].join(", ");
  return (
    <li className="vol ml-book">
      <button className="ml-book-open" aria-label={name} title={book.title} onClick={() => onBook(book.book_id)}>{cover(book)}</button>
      <Ribbon slot={slot} />
      <span className="ml-caption" id={`book-${book.book_id}-title`}>{book.title}</span>
      <span className={`vol-words ${slot.mark === "here" ? "is-here" : ""}`}><span>{slot.label}</span><i> · </i><span>{slot.words}</span></span>
      {actions && <div className="ml-book-actions">{actions(book)}</div>}
    </li>
  );
}

function Ribbon({ slot }: { slot: Slot }) {
  const place = slot.kind === "book" ? slot.volume.place : undefined;
  const here = slot.kind === "book" && slot.mark === "here" && place;
  const part = here ? Math.max(8, Math.min(88, Math.round((place.chapter / Math.max(1, place.chapters)) * 100))) : 0;
  return <span className={`ribbon is-${slot.kind === "gap" ? "gap" : slot.mark}`} aria-hidden="true"
    style={here ? { "--pc": part } as React.CSSProperties : undefined}><i /><b /></span>;
}
