/** How a free-library book page and the library's index are drawn (model.ts): the guides' own
 * frame (GuidePage.tsx), a hero with the book's cover and the way in, the who's who, Project
 * Gutenberg's summary, Mothli in the margin, and more books to read. Drawn once at build time into
 * plain HTML (guides/render.tsx).
 *
 * The who's who is written out whole, one closed section a chapter, so a reader without
 * JavaScript (and a search engine) opens only what they have read. public/site-library.js turns
 * the same markup into a picker: "I've read up to: Chapter III" shows everyone met by then, and
 * nothing from after it. */
import { Frame, Out } from "../guides/GuidePage";
import { MothliMark } from "../../ui/MothliMark";
import {
  LIBRARY_PATH, LIBRARY_TITLE, UNITS, bookPath, coverPath, firstAuthor, readHref, unitsOf, type Book, type CastSection,
  type Person,
} from "./model";
import { BookShelves, Byline, LibraryShelves } from "./ShelfPages";
// Their styles (library.css) ship in the app's own stylesheet, imported by PublicPage.tsx, as the
// guides' do.

const COVER = { width: 240, height: 360 };

export function crumbsOfBook(book: Book) {
  return [
    { name: "Mothli", path: "/" },
    { name: "Free classics", path: LIBRARY_PATH },
    { name: book.short, path: bookPath(book) },
  ];
}

export function readingTime(minutes: number | null): string | null {
  if (!minutes) return null;
  if (minutes < 50) return `about ${Math.max(5, Math.round(minutes / 5) * 5)} minutes`;
  const hours = Math.round(minutes / 30) / 2;
  return `about ${hours === 1 ? "an hour" : `${hours} hours`}`;
}

/** "6 h", "45 min": the reading time on a small card. */
export function shortTime(minutes: number | null): string | null {
  if (!minutes) return null;
  if (minutes < 50) return `${Math.max(5, Math.round(minutes / 5) * 5)} min`;
  return `${Math.round(minutes / 30) / 2} h`;
}

/** One of five cloth colours for a book with no cover, the same every build. */
export function toneOf(book: Book): number {
  let hash = 0;
  for (const char of book.slug) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  return hash % 5;
}

/** The book's cover, or a plain cloth one with its title when Project Gutenberg has none. */
export function Cover({ book, eager = false, decorative = false }: { book: Book; eager?: boolean; decorative?: boolean }) {
  if (!book.cover) {
    return (
      <span className="lb-cloth" data-tone={toneOf(book)} aria-hidden="true">
        <span className="lb-cloth-rule" />
        <span className="lb-cloth-title">{book.short}</span>
        <span className="lb-cloth-author">{firstAuthor(book)}</span>
      </span>
    );
  }
  return (
    <img className="lb-cover" src={coverPath(book)} alt={decorative ? "" : `Cover of ${book.short}`} width={COVER.width}
      height={COVER.height} loading={eager ? "eager" : "lazy"} decoding="async" />
  );
}

/** A book as a card: its cover, title and author, linking to its page. */
export function BookCard({ book, meta = true }: { book: Book; meta?: boolean }) {
  const time = shortTime(book.minutes);
  return (
    <a className="lb-card" href={bookPath(book)}>
      <span className="lb-card-cover"><Cover book={book} decorative /></span>
      <span className="lb-card-title">{book.short}</span>
      <span className="lb-card-author">{firstAuthor(book)}</span>
      {meta && time && <span className="lb-card-meta">{book.kind ? `${book.kind === "play" ? "Play" : "Dialogue"} · ` : ""}{time}</span>}
    </a>
  );
}

function ReadFree({ book, children, id }: { book: Book; children: string; id?: string }) {
  return (
    <div className="lb-cta" id={id}>
      <a className="lb-button" href={readHref(book)}>{children}</a>
      <p className="lb-cta-note">Free to read, always, in your browser on any phone, tablet or computer.</p>
    </div>
  );
}

const plural = (count: number, one: string, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;

/** One person in the who's who: their name, what else they're called, and the book's line. */
function PersonCard({ person }: { person: Person }) {
  return (
    <li className="lb-person" data-names={[person.name, ...person.also].join("|").toLowerCase()}>
      <h4 className="lb-person-name">{person.name}</h4>
      {person.role && <p className="lb-person-role">{person.role}</p>}
      {person.also.length > 0 && <p className="lb-person-also">Also called {person.also.join(", ")}</p>}
      <blockquote className="lb-line">
        <p>{person.line}</p>
        <footer>{person.spoken ? `First words, ${person.from_label}` : person.from_label}</footer>
      </blockquote>
    </li>
  );
}

function Chapter({ section, index, single }: { section: CastSection; index: number; single: boolean }) {
  return (
    <details className="lb-chapter" id={`chapter-${section.chapter}`} data-index={index} data-label={section.label}>
      <summary>
        <h3 className="lb-chapter-name">{single ? `Everyone in ${section.label}` : `Met by the end of ${section.label}`}</h3>
        <span className="lb-chapter-count">{plural(section.people.length, single ? "person" : "new person", single ? "people" : "new people")}</span>
      </summary>
      <ul className="lb-people">
        {section.people.map((person) => <PersonCard key={person.name} person={person} />)}
      </ul>
    </details>
  );
}

/** What the page is for, in one sentence, for a novel, a play or a dialogue. */
function promise(book: Book): string {
  const units = unitsOf(book);
  const one = UNITS[units].one;
  if (!one || book.cast.length < 2) {
    return book.kind === "play"
      ? "Forgot who someone is? Here is everyone in the play, in the order they first speak."
      : `Forgot who someone is? Here is everyone you meet in the ${book.kind ?? "book"}, with a line from the text.`;
  }
  const finished = book.kind === "play" ? `the last ${one} you’ve read or seen` : `the last ${one} you finished`;
  return `Forgot who someone is? Pick ${finished}, and you’ll only see people you’ve already met. No spoilers.`;
}

/** Where the names come from, kept short. */
function smallPrint(book: Book): string {
  if (book.kind === "play") {
    return unitsOf(book) === "play"
      ? "Names and descriptions are the play’s own, from its list of characters and the names over each speech, in the play’s order."
      : "Names and descriptions are the play’s own, from its list of characters and the names over each speech; acts and scenes are numbered as the play numbers them.";
  }
  if (book.kind === "dialogue") return "The people are the dialogue’s own list of persons; the lines are from its text.";
  return "Names and lines come straight from the book’s text, so the odd minor name or place may slip in. Chapters are named as the book names them, or counted from the first.";
}

/** The who's who: every section written out, closed; site-library.js makes it a picker. */
function Cast({ book }: { book: Book }) {
  const units = unitsOf(book);
  const one = UNITS[units].one ?? "part";
  const single = book.cast.length < 2;
  const first = book.cast[0];
  return (
    <section className="lb-cast" aria-labelledby="whos-who" data-cast={book.slug} data-unit={one}
      data-single={single ? "" : undefined}>
      <div className="lb-cast-head">
        <h2 id="whos-who">Who’s who in {book.short}, {UNITS[units].by}</h2>
        <p className="lb-cast-how" data-static>
          {single
            ? "Open the list to see everyone, with a line from the text."
            : `Open the last ${one} you’ve finished, and the ones before it: each lists only the people met by its end, so nothing comes from later.`}
        </p>
      </div>

      {!single && (
        <div className="lb-picker" data-picker hidden>
          <div className="lb-picker-row">
            <button type="button" className="lb-step" data-step="-1" aria-label={`Previous ${one}`}>
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M14.5 6 8.5 12l6 6" /></svg>
            </button>
            <label className="lb-upto">
              <span className="lb-upto-label">{book.kind === "play" ? "I’ve read or seen up to" : "I’ve read up to"}</span>
              <select data-upto>
                {book.cast.map((section, index) => <option key={section.chapter} value={index}>{section.label}</option>)}
              </select>
              <svg className="lb-upto-caret" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="m7 10 5 5 5-5" /></svg>
            </label>
            <button type="button" className="lb-step" data-step="1" aria-label={`Next ${one}`}>
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="m9.5 6 6 6-6 6" /></svg>
            </button>
          </div>
          <div className="lb-progress" aria-hidden="true"><span data-progress /></div>
        </div>
      )}

      <div className="lb-tools" data-tools hidden>
        <p className="lb-count" data-count aria-live="polite">{plural(first.people.length, "person", "people")}</p>
        <label className="lb-find">
          <span className="gd-sr">Find a name</span>
          <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><circle cx="11" cy="11" r="6.5" /><path d="m16 16 4.5 4.5" /></svg>
          <input type="search" placeholder="Find a name" autoComplete="off" spellCheck={false} data-find />
        </label>
      </div>

      <div data-nosnippet="">
        <div className="lb-view" data-view hidden />
        <div className="lb-chapters" data-chapters>
          {book.cast.map((section, index) => <Chapter key={section.chapter} section={section} index={index} single={single} />)}
        </div>
      </div>

      {!single && (
        <div className="lb-locked" data-locked hidden>
          <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <rect x="5" y="10.5" width="14" height="10" rx="2.5" /><path d="M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5" />
          </svg>
          <div>
            <p className="lb-locked-title" data-locked-title>Everything after this is hidden, so nothing is spoiled.</p>
            <p className="lb-locked-note">People you haven’t met yet stay out of sight until you say you’ve read further.</p>
            <button type="button" className="lb-further" data-further>Read further</button>
          </div>
        </div>
      )}

      <p className="lb-smallprint">{smallPrint(book)}</p>
    </section>
  );
}

/** Mothli's margin note beside a line from the book's first section: what asking looks like. */
function MarginNote({ book }: { book: Book }) {
  const person = book.cast[0]?.people[0];
  if (!person) return null;
  const named = [person.name, ...person.also].find((name) => person.line.includes(name));
  const at = named ? person.line.indexOf(named) : -1;
  return (
    <figure className="lb-note" aria-label="What asking Mothli looks like">
      <blockquote className="lb-note-page">
        <p>
          {at < 0 ? person.line : (
            <>{person.line.slice(0, at)}<mark>{named}</mark>{person.line.slice(at + named!.length)}</>
          )}
        </p>
      </blockquote>
      <figcaption className="lb-note-margin">
        <MothliMark size={34} />
        <span className="lb-note-ask">Who’s {person.name} again?</span>
        <span className="lb-note-answer">
          You met {person.name} in {person.from_label}. I only know {book.short} up to your bookmark, so ask away.
        </span>
      </figcaption>
    </figure>
  );
}

/** Other pages to read next: the same author's books first, then the most read. */
export function nextBooks(book: Book, books: Book[], count = 6): Book[] {
  const others = books.filter((other) => other.slug !== book.slug);
  const same = others.filter((other) => firstAuthor(other) === firstAuthor(book));
  const rest = others.filter((other) => !same.includes(other));
  return [...same, ...rest].slice(0, count);
}

export function BookPage({ book, books }: { book: Book; books: Book[] }) {
  const units = unitsOf(book);
  const time = readingTime(book.minutes);
  const facts = [
    time && `${time.replace(/^about /, "")} to read`,
    !book.kind && plural(book.chapters, "chapter"),
    book.kind === "play" && !book.genres.includes("Plays") && "Play",
    book.kind === "dialogue" && "Dialogue",
    ...book.genres.filter((genre) => genre !== "Classics").slice(0, 2),
    "Public domain",
  ].filter(Boolean) as string[];
  return (
    <Frame crumbs={crumbsOfBook(book)}>
      <article className="pp-article gd-article lb-book lb-wide">
        <header className="lb-hero">
          <div className="lb-hero-cover"><Cover book={book} eager /></div>
          <div className="lb-hero-words">
            <h1 className="lb-title">
              <span className="lb-title-book">{book.short}</span>
              <span className="gd-sr">: </span>
              <span className="lb-title-what">characters, {UNITS[units].by}</span>
            </h1>
            <Byline book={book} />
            {book.title !== book.short && <p className="lb-full-title">{book.title}</p>}
            <ul className="lb-facts" aria-label="About this book">
              {facts.map((fact) => <li key={fact}>{fact}</li>)}
            </ul>
            <p className="lb-promise">{promise(book)}</p>
            <ReadFree book={book} id="read">Read free in Mothli</ReadFree>
          </div>
        </header>

        <Cast book={book} />

        <section className="lb-about" aria-labelledby="about">
          <h2 id="about">About the book</h2>
          <p>{book.blurb}</p>
          <p className="lb-smallprint">
            Project Gutenberg’s summary, read by us to be sure it gives nothing away. In the public domain in the United States (
            <Out href={`https://www.gutenberg.org/ebooks/${book.pg}`}>Project Gutenberg #{book.pg}</Out>
            ); elsewhere, check your own country’s rules.
          </p>
        </section>

        <section className="lb-ask" aria-labelledby="ask">
          <div className="lb-ask-words">
            <h2 id="ask">Ask about anyone as you read</h2>
            <p>
              In Mothli you can tap a name or ask “who is this?” beside the page. Mothli, the companion, keeps notes on the book chapter by chapter and only sees the ones up to your bookmark, so it can remind you who someone is and what they’ve done so far, and nothing more.
            </p>
            <p className="lb-smallprint">
              Reading is free; the companion is Mothli’s plan. More on{" "}
              <a href="/guides/character-list-without-spoilers">keeping track of characters without spoilers</a>.
            </p>
            <ReadFree book={book} id="read-again">{`Read ${book.short} free`}</ReadFree>
          </div>
          <MarginNote book={book} />
        </section>

        <nav className="lb-more" aria-labelledby="more-classics">
          <h2 id="more-classics">More free classics</h2>
          <ul className="lb-shelf-row">
            {nextBooks(book, books).map((other) => <li key={other.slug}><BookCard book={other} /></li>)}
          </ul>
          <div className="lb-more-links">
            <BookShelves book={book} />
            <p><a href={LIBRARY_PATH}>All {books.length} free classics with a who’s who</a></p>
          </div>
        </nav>

        <div className="lb-dock" data-dock hidden>
          <a className="lb-button" href={readHref(book)}>
            Read free<span className="gd-sr"> ({book.short})</span>
          </a>
          <span className="lb-dock-title">{book.short}</span>
        </div>
      </article>
    </Frame>
  );
}

/** What the index's filter reads off each book. */
const kindOf = (book: Book) => book.kind ?? "novel";

export function LibraryPage({ books }: { books: Book[] }) {
  return (
    <Frame crumbs={[{ name: "Mothli", path: "/" }, { name: "Free classics", path: LIBRARY_PATH }]}>
      <article className="pp-article gd-article lb-index lb-wide">
        <div className="lb-index-top">
        <header className="lb-index-hero">
          <p className="lb-kicker">Free classics · {books.length} books</p>
          <h1>{LIBRARY_TITLE}</h1>
          <p className="lb-index-lede">
            The most-read public-domain books in Mothli’s free library, each free to read in your browser, with a who’s who you open one chapter at a time, so you meet no one before the book introduces them.
          </p>
          <p className="lb-index-more">
            The whole library holds tens of thousands of books from Project Gutenberg; these are the ones readers reach for most. More on{" "}
            <a href="/guides/free-classic-books-online">reading free classics in Mothli</a>.
          </p>
        </header>
        <div className="lb-fanned" aria-hidden="true">
          {books.filter((book) => book.cover).slice(0, 4).map((book) => <span key={book.slug}><Cover book={book} decorative /></span>)}
        </div>
        </div>
        <LibraryShelves />
        <div className="lb-finder" data-finder hidden>
          <label className="lb-find lb-find--big">
            <span className="gd-sr">Find a book or an author</span>
            <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><circle cx="11" cy="11" r="6.5" /><path d="m16 16 4.5 4.5" /></svg>
            <input type="search" placeholder="Find a book or an author" autoComplete="off" spellCheck={false} data-find />
          </label>
          <div className="lb-filters" role="group" aria-label="Show">
            <button type="button" data-filter="all" aria-pressed="true">All</button>
            <button type="button" data-filter="short" aria-pressed="false">Under 3 hours</button>
            <button type="button" data-filter="novel" aria-pressed="false">Novels and stories</button>
            <button type="button" data-filter="play" aria-pressed="false">Plays and dialogues</button>
          </div>
          <p className="lb-count" data-shown aria-live="polite">{books.length} books</p>
        </div>
        <ul className="lb-grid" data-books>
          {books.map((book) => (
            <li key={book.slug} data-q={`${book.short} ${book.title} ${book.author}`.toLowerCase()} data-kind={kindOf(book)}
              data-minutes={book.minutes ?? ""}>
              <BookCard book={book} />
            </li>
          ))}
        </ul>
        <p className="lb-empty" data-empty hidden>No book here matches that. The whole free library in Mothli holds tens of thousands more.</p>
      </article>
    </Frame>
  );
}
