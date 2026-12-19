/** One series: its books in order, where the reader is, and what to remember. Everything past the
 * first look is folded away: this is a page to pass through on the way to the book. */
import { useEffect, useMemo, useState } from "react";
import { api, type Book } from "../api";
import { activeOfflineOwner } from "../pwa/offline";
import { BookCover, noteOpened, readRecent } from "../shelf/Shelf";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { Moth } from "../ui/Moth";
import { useMothliClosed } from "../ui/mothliStanding";
import { currentVolume, volumeName, type SeriesShelf } from "./model";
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
              number={at.number} reading={at.place?.state === "reading"} />}
          </>}
      </main>
      {editing && series && shelf && books && <SeriesEditor series={series} books={books} cover={cover}
        taken={new Set(shelf.series.flatMap((one) => one === series ? [] : one.books.map((book) => book.book_id)))}
        onSaved={(next) => { setShelf(next); setEditing(false); }} onDissolved={onDissolved} onClose={() => setEditing(false)} />}
    </div>
  );
}

/** What Mothli remembers of the volumes before the one the reader is at. */
function Remember({ bookId, title, number, reading }: { bookId: string; title: string; number: number | null; reading: boolean }) {
  const closed = useMothliClosed();
  const refresher = useRefresher(bookId, !closed);
  if (closed || !refresher?.books.length) return null;
  const before = `Before ${number == null ? title : volumeName(number)}`;
  // In the middle of a book, what came before it waits to be asked for.
  return reading ? <details className="refresher-older series-remember">
    <summary>{before}<Icon name="chevronDown" size={18} /></summary><RefresherBody refresher={refresher} />
  </details> : <section className="series-remember" aria-labelledby="series-remember">
    <h2 id="series-remember">{before}</h2>
    <RefresherBody refresher={refresher} />
  </section>;
}
