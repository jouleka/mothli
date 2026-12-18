/** One series: its books in order, where the reader is, and what to remember. Everything past the
 * first look is folded away: this is a page to pass through on the way to the book. */
import { useEffect, useMemo, useState } from "react";
import { api, type Book } from "../api";
import { activeOfflineOwner } from "../pwa/offline";
import { PersonAvatar } from "../reader/StoryMemory";
import { BookCover, noteOpened, readRecent } from "../shelf/Shelf";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { Moth } from "../ui/Moth";
import { useMothliClosed } from "../ui/mothliStanding";
import { currentVolume, volumeName, type Earlier, type SeriesShelf } from "./model";
import { RefresherBody, useRefresher } from "./Refresher";
import { SeriesEditor } from "./SeriesEditor";
import { SeriesThread } from "./SeriesThread";

export function SeriesPage({ seriesId, onBack, onDissolved = onBack, onOpen }: { seriesId: string; onBack: () => void; onDissolved?: () => void; onOpen: (id: string) => void }) {
  const owner = activeOfflineOwner();
  const [recent] = useState(() => readRecent(owner));
  const [books, setBooks] = useState<Book[] | null>(null);
  const [shelf, setShelf] = useState<SeriesShelf | null>(null);
  const [failed, setFailed] = useState(false);
  const [editing, setEditing] = useState(false);
  const [attempt, again] = useState(0);
  useEffect(() => {
    let live = true;
    setFailed(false);
    Promise.all([api.series(), api.books()]).then(([series, all]) => {
      if (live) { setShelf(series); setBooks(all); }
    }, () => live && setFailed(true));
    return () => { live = false; };
  }, [attempt]);
  const known = useMemo(() => new Map((books ?? []).map((book) => [book.book_id, book])), [books]);
  const series = shelf?.series.find((one) => one.series_id === seriesId);
  // Read to the end: the last book, with all that came before it.
  const now = series && currentVolume(series, recent);
  const at = now ?? series?.books.at(-1);
  const started = series?.books.some((book) => book.place?.state !== "new");
  const open = (id: string) => { noteOpened(owner, id); onOpen(id); };
  const cover = (book: Book) => <BookCover book={book} />;

  return (
    <div className="mothli-library ml-room series-page">
      <header className="ml-top">
        <button type="button" className="series-back" onClick={onBack}><Icon name="arrowLeft" size={18} /> Your books</button>
        {series && <Button variant="ghost" onClick={() => setEditing(true)}>Change this series</Button>}
      </header>
      <main id="main" className="ml-main" tabIndex={-1}>
        {failed ? <div className="notice notice--error ml-notice" role="alert"><Icon name="info" />
            <span>I couldn’t open this series just now.</span><Button variant="ghost" icon="refresh" onClick={() => again(attempt + 1)}>Try again</Button></div>
          : !shelf || !books ? <p className="series-quiet" role="status">Finding your place…</p>
          : !series || !at ? <div className="ml-empty"><Moth size={52} /><div><h1>These books aren’t kept together any more.</h1>
            <Button onClick={onBack}>Back to your books</Button></div></div>
          : <>
            <section className="series-title">
              <div>
                <h1>{series.name}</h1>
                <p>{!now ? "You’ve read every book here." : now.place?.state === "reading"
                  ? `${volumeName(now.number)}, chapter ${now.place.chapter} of ${now.place.chapters}`
                  : started ? `${known.get(now.book_id)?.title} is next.` : "Ready when you are."}</p>
              </div>
              <Button variant="primary" className="ml-spread-cta" onClick={() => open(at.book_id)}>
                {!now ? `Open ${volumeName(at.number)}` : now.place?.state === "reading" ? "Continue reading" : `Start ${volumeName(now.number)}`}
                <Icon name="arrowRight" size={18} />
              </Button>
            </section>
            <SeriesThread series={series} books={known} recent={recent} whole cover={cover} onBook={open} />
            {series.books[0] !== at && <Remember key={`${at.book_id}:${series.revision}`} bookId={at.book_id} title={known.get(at.book_id)?.title ?? ""}
              number={at.number} titles={known} />}
          </>}
      </main>
      {editing && series && shelf && books && <SeriesEditor series={series} books={books} cover={cover}
        taken={new Set(shelf.series.flatMap((one) => one === series ? [] : one.books.map((book) => book.book_id)))}
        onSaved={(next) => { setShelf(next); setEditing(false); }} onDissolved={onDissolved} onClose={() => setEditing(false)} />}
    </div>
  );
}

/** What Mothli remembers of the volumes before the one the reader is at. */
function Remember({ bookId, title, number, titles }: { bookId: string; title: string; number: number | null; titles: Map<string, Book> }) {
  const closed = useMothliClosed();
  const refresher = useRefresher(bookId, !closed);
  const [earlier, setEarlier] = useState<Earlier | null>(null);
  useEffect(() => {
    if (closed) return;
    const controller = new AbortController();
    api.earlier(bookId, controller.signal).then(setEarlier, () => {});
    return () => controller.abort();
  }, [bookId, closed]);
  if (closed || !refresher?.books.length) return null;
  const known = (earlier?.people ?? []).flatMap((person) => {
    const match = person.type === "character" && person.earlier.filter((one) => one.how === "name" || one.how === "reader").at(-1);
    return match ? [{ ...person, match }] : [];
  });
  return <>
    <section className="series-remember" aria-labelledby="series-remember">
      <h2 id="series-remember">Before {number == null ? title : volumeName(number)}</h2>
      <RefresherBody refresher={refresher} />
    </section>
    {known.length > 0 && <section className="series-remember" aria-labelledby="series-faces">
      <h2 id="series-faces">Faces you’ve met again</h2>
      <ul className="refresher-people">{known.slice(0, 12).map((person) => <li key={person.entity_id}>
        <PersonAvatar id={person.entity_id} name={person.name} size={38} />
        <div><strong>{person.name}</strong>{(person.match.note ?? person.match.met?.text) && <p>{person.match.note ?? person.match.met?.text}</p>}
          <small>From {titles.get(person.match.book_id)?.title}</small></div></li>)}</ul>
    </section>}
  </>;
}
