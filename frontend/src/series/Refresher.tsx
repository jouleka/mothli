/** "Previously in the series": what to remember before a sequel. All of it comes from the notes on
 * the chapters read of the volumes before, as they already stand: nothing is written for it, and
 * the book about to be opened has no say in what is picked. */
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { PersonAvatar } from "../reader/StoryMemory";
import { Icon } from "../ui/Icon";
import { Moth } from "../ui/Moth";
import { coverage, lastTime, silences, tieWords, volumeName, worthOffering, type Refresher, type RefresherBook } from "./model";
import { Sheet } from "./Sheet";

const offeredKey = (bookId: string) => `mothli.refresher:${bookId}`;
/** Offered once per book: after any answer it waits under "Story so far" and on the series' page. */
export function refresherAnswered(bookId: string) {
  try { return localStorage.getItem(offeredKey(bookId)) != null; } catch { return true; }
}
export function noteRefresherAnswered(bookId: string) {
  try { localStorage.setItem(offeredKey(bookId), "yes"); } catch { /* asked again another time */ }
}

/** Undefined when there is none, null until the answer. */
export function useRefresher(bookId: string, wanted: boolean) {
  const [state, setState] = useState<{ bookId: string; refresher?: Refresher } | null>(null);
  useEffect(() => {
    if (!wanted) return;
    const controller = new AbortController();
    // None of this stands in the way of reading: without it the book simply opens.
    Promise.resolve().then(() => api.refresher(bookId, controller.signal))
      .then((refresher) => { if (!controller.signal.aborted) setState({ bookId, refresher }); },
        () => { if (!controller.signal.aborted) setState({ bookId }); });
    return () => controller.abort();
  }, [bookId, wanted]);
  return !wanted ? undefined : state?.bookId === bookId ? state.refresher : null;
}

/** Mothli's offer when a sequel is opened for the first time. */
export function RefresherOffer({ refresher, onOpen, onStart, onDismiss }: {
  refresher: Refresher; onOpen: (at: "story" | "people") => void; onStart: () => void; onDismiss: () => void;
}) {
  const last = refresher.books.filter((book) => book.last.length).at(-1);
  if (!last) return null;
  return (
    <section className="mc-bubble welcome-back series-offer" aria-label="Before you begin">
      <button type="button" className="mc-close" aria-label="Dismiss this reminder" onClick={onDismiss}><Icon name="close" size={14} /></button>
      <p>{lastTime(last)}<i>{last.title}</i>. A little reminder before we begin?</p>
      <div className="mc-actions">
        <button type="button" className="mc-primary" onClick={() => onOpen("story")}>Catch me up</button>
        {last.people.length > 0 && <button type="button" className="mc-quiet" onClick={() => onOpen("people")}>Remind me who’s who</button>}
        <button type="button" className="mc-quiet" onClick={onStart}>Start reading</button>
      </div>
    </section>
  );
}

export function RefresherSheet({ refresher, at = "story", onClose, title = "Before we begin", done = "Start reading" }: {
  refresher: Refresher; at?: "story" | "people"; onClose: () => void; title?: string; done?: string;
}) {
  return (
    <Sheet title={title} onClose={onClose} className="refresher-sheet">
      <RefresherBody refresher={refresher} at={at} />
      <div className="series-actions"><button type="button" className="ui-button ui-button--primary" onClick={onClose}>{done}</button></div>
    </Sheet>
  );
}

/** The volume just before first, the ones before it folded away under it. */
export function RefresherBody({ refresher, at }: { refresher: Refresher; at?: "story" | "people" }) {
  const told = [...refresher.books].reverse();
  const first = told.find((book) => book.last.length);
  const silent = silences(refresher.books.filter((book) => !book.last.length));
  const older = told.filter((book) => book !== first && book.last.length);
  return (
    <div className="refresher">
      {first && <Remembered key={first.book_id} book={first} at={at} />}
      {silent.map((line) => <p key={line} className="series-quiet">{line}</p>)}
      {older.map((book) => (
        <details key={book.book_id} className="refresher-older">
          <summary>{volumeName(book.number)} · {book.title}<Icon name="chevronDown" size={16} /></summary>
          <Remembered book={book} />
        </details>
      ))}
    </div>
  );
}

function Remembered({ book, at }: { book: RefresherBook; at?: "story" | "people" }) {
  const people = useRef<HTMLHeadingElement>(null);
  const [whole, setWhole] = useState(false);
  useEffect(() => {
    if (at !== "people") return;
    // The sheet focuses its title on mount. Move on to the requested section after that,
    // and keep it below the sticky title if the book fonts change the preceding text's height.
    const heading = people.current;
    if (!heading) return;
    const frame = requestAnimationFrame(() => {
      heading.focus({ preventScroll: true });
      heading.scrollIntoView?.({ block: "start" });
      void document.fonts?.ready.then(() => {
        if (document.activeElement === heading) heading.scrollIntoView?.({ block: "start" });
      });
    });
    return () => cancelAnimationFrame(frame);
  }, [at]);
  const said = coverage(book);
  const finished = book.state === "finished" && book.remembered === book.chapters;
  return (
    <section className="refresher-book" aria-label={book.title}>
      <p className="refresher-from">{volumeName(book.number)} · <i>{book.title}</i></p>
      {said && <p className="series-quiet refresher-coverage">{said}</p>}
      {book.last.length > 0 && <>
        <div className="refresher-head"><h3>{finished ? "How it ended" : "Where things stood"}</h3>
          <ReadAloud text={book.last.map((part) => part.text).join(" ")} /></div>
        {book.last.map((part) => <p className="refresher-text" key={part.chapter}>{part.text}</p>)}
      </>}
      {book.people.length > 0 && <>
        <h3 ref={people} tabIndex={-1}>Who’s who</h3>
        <ul className="refresher-people">
          {book.people.map((person) => (
            <li key={person.entity_id}>
              <PersonAvatar id={person.entity_id} name={person.name} size={38} />
              <div><strong>{person.name}</strong>
                {person.reminder ? <p>{person.reminder}</p> : <>
                  {person.ties.length > 0 && <p>{person.ties.map((tie) => tieWords(tie, person.name)).join(" · ")}</p>}
                  {person.note && <p className="refresher-last">{person.note}</p>}
                  {person.met && <p>{person.met.text}</p>}
                </>}</div>
            </li>
          ))}
        </ul>
      </>}
      {book.story.length > book.last.length && <>
        <button type="button" className="series-link" aria-expanded={whole} onClick={() => setWhole(!whole)}>
          {whole ? "Just the short version" : "Chapter by chapter"}
        </button>
        {whole && <ol className="refresher-story">
          {book.story.map((part) => <li key={part.chapter}><span>{part.chapter}</span><p>{part.text}</p></li>)}
        </ol>}
      </>}
    </section>
  );
}

/** The device's own voice, where it has one. Stops with the page. */
function ReadAloud({ text }: { text: string }) {
  const [on, setOn] = useState(false);
  const voice = globalThis.speechSynthesis;
  useEffect(() => () => { if (on) voice?.cancel(); }, [on, voice]);
  if (!voice || typeof SpeechSynthesisUtterance === "undefined") return null;
  return <button type="button" className="series-link refresher-aloud" aria-pressed={on} onClick={() => {
    voice.cancel();
    if (on) return setOn(false);
    const speech = new SpeechSynthesisUtterance(text);
    speech.onend = speech.onerror = () => setOn(false);
    voice.speak(speech);
    setOn(true);
  }}><Icon name="headphones" size={15} />{on ? "Stop" : "Read it to me"}</button>;
}

/** The way back to the reminder while reading: under "Story so far". */
export function RefresherDoor({ bookId }: { bookId: string }) {
  const refresher = useRefresher(bookId, true);
  const [open, setOpen] = useState(false);
  if (!refresher || !worthOffering(refresher)) return null;
  return <>
    <button type="button" className="series-door" onClick={() => setOpen(true)}>
      <Moth mood="curious" size={30} glow={false} /><span><strong>Before this book</strong>
        <small>What to remember from {refresher.books.filter((book) => book.last.length).at(-1)!.title}</small></span>
      <Icon name="arrowRight" size={17} />
    </button>
    {open && <RefresherSheet refresher={refresher} title="Before this book" done="Done" onClose={() => setOpen(false)} />}
  </>;
}
