/** How a free-library book page and the library's index are drawn (model.ts): the guides' own
 * frame (GuidePage.tsx), a hero with the book's cover and the way in, the who's who, Project
 * Gutenberg's summary, Mothli in the margin, and more books to read. Drawn once at build time into
 * plain HTML (guides/render.tsx).
 *
 * The who's who is written out whole, one closed section a chapter, so a reader without
 * JavaScript (and a search engine) opens only what they have read. public/site-library.js turns
 * the same markup into a picker: "I've read up to: Chapter III" shows everyone met by then, and
 * nothing from after it. */
import { characterLinks } from "../guides/Characters";
import { Frame, Out } from "../guides/GuidePage";
import { MothliMark } from "../../ui/MothliMark";
import {
  LIBRARY_PATH, UNITS, bookPath, coverPath, firstAuthor, readHref, unitsOf, type Book, type CastSection,
  type Person,
} from "./model";
import { summaryLine } from "./shelves";
import { BookShelves, Byline, LibraryShelves } from "./ShelfPages";
// Build-time pages load their styles through public/static.css.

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
      height={COVER.height} {...(eager && !decorative ? { fetchpriority: "high" } : {})} loading={eager ? "eager" : "lazy"} decoding="async" />
  );
}

/** An engraved halo behind the first edition, shared by books and shelves. */
function Bookplate() {
  return (
    <svg className="lb-plate" aria-hidden="true" viewBox="0 0 400 300" fill="none" focusable="false">
      <circle cx="200" cy="150" r="138" fill="var(--m-gold)" opacity=".18" />
      <circle cx="200" cy="150" r="145" stroke="currentColor" strokeDasharray="1 6" strokeWidth="2" opacity=".55" />
      <path d="M35 124c65-132 280-106 314-36s-113 192-234 169S1 101 95 54" stroke="currentColor" opacity=".38"/>
      <path d="M51 60q2 19 16 20-14 2-16 22-2-20-16-22 14-1 16-20m302 124q2 21 18 23-16 1-18 23-2-22-18-23 16-2 18-23M306 8q1 13 10 14-9 1-10 14-1-13-10-14 9-1 10-14" fill="currentColor"/>
      <path d="M74 46v17m-8-9h16m254 173v15m-7-7h14" stroke="currentColor" strokeWidth="2" strokeLinecap="round"/>
    </svg>
  );
}

/** The three featured books are genuine links. The first book sits in front. */
export function FeaturedBooks({ books }: { books: Book[] }) {
  const featured = books.slice(0, 3);
  if (!featured.length) return null;
  return (
    <div className="lb-fanned" data-size={featured.length}>
      <Bookplate />
      {featured.map((book) => (
        <a key={book.slug} href={bookPath(book)} aria-label={book.short} className="lb-binding">
          <Cover book={book} decorative eager />
        </a>
      ))}
    </div>
  );
}

/** A book as a card: its cover, title and author, linking to its page. */
export function BookCard({ book, meta = true }: { book: Book; meta?: boolean }) {
  const time = shortTime(book.minutes);
  return (
    <a className="lb-card" href={bookPath(book)}>
      <span className="lb-card-cover lb-binding"><Cover book={book} decorative /></span>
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
      {id === "read" && <a href="#whos-who" className="lb-skip">Find a character <span aria-hidden="true">↓</span></a>}
    </div>
  );
}

const plural = (count: number, one: string, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;

/** One person in the who's who: their name, what else they're called, and the book's line. */
function PersonCard({ person }: { person: Person }) {
  return (
    <li className="lb-person" data-updates={person.updates?.toLowerCase()}
      data-names={[person.name, ...person.also, ...(person.earlierNames ?? [])].join("|").toLowerCase()}>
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
  const minutes = section.words ? Math.max(1, Math.round(section.words / 250)) : 0;
  const hasUpdates = section.people.some(person => person.updates);
  return (
    <details className="lb-chapter" id={`chapter-${section.chapter}`} data-index={index} data-label={section.label}
      data-mentions={section.mentions?.join("|").toLowerCase()}>
      <summary>
        <h3 className="lb-chapter-name">{single || !section.people.length ? section.label : `Met by the end of ${section.label}`}</h3>
        <span className="lb-chapter-count">{!section.people.length ? "Reading notes" : plural(section.people.length, single || hasUpdates ? "person" : "new person", single || hasUpdates ? "people" : "new people")}</span>
      </summary>
      {section.recap ? (
        <details className="lb-recap" data-nosnippet="">
          <summary>Recap and discussion · {section.label}</summary>
          <p>{section.recap}</p>
          <p className="lb-discuss"><strong>For your book club</strong>{section.question}</p>
        </details>
      ) : section.words ? (
        <details className="lb-recap" data-nosnippet="">
          <summary>{section.passages?.length ? "Revisit the text" : "Reading time"} · {section.label}</summary>
          <p className="lb-duration">{section.words.toLocaleString("en-US")} words · About {minutes} min to read</p>
          {!!section.passages?.length && (
            <blockquote className="lb-extracts" aria-label={`Selected lines from ${section.label}`}>
              {section.passages.map((line, i) => <p key={i}>{line}</p>)}
            </blockquote>
          )}
        </details>
      ) : null}
      {section.people.length > 0 && <ul className="lb-people">
        {section.people.map((person) => <PersonCard key={person.name} person={person} />)}
      </ul>}
    </details>
  );
}

/** What the page is for, in one sentence, for a novel, a play or a dialogue. */
function promise(book: Book): string {
  const units = unitsOf(book);
  const one = UNITS[units].one;
  if (book.readingQuestion) {
    if (book.cast.length === 1) return "Finished reading? Open the cast and revisit lines from the text, or take a question to your book club.";
    if (book.cast.every(section => section.recap)) {
      return `Choose your last finished ${book.pg === 1661 ? "story" : one} for a cast list, a short recap and a question for your book club.`;
    }
    return book.cast.some(section => section.recap)
      ? "Choose a section you’ve finished for names and passages. Selected sections also have a recap and a book club question."
      : "Choose where you stopped to find a name or revisit a few lines from the text. Later sections stay hidden.";
  }
  if (!one || book.cast.length < 2) {
    return book.kind === "play"
      ? "Forgot who someone is? Here is everyone in the play, in the order they first speak."
      : `Forgot who someone is? Here is everyone you meet in the ${book.kind ?? "book"}, with a line from the text.`;
  }
  const finished = book.kind === "play" ? `the last ${one} you’ve read or seen` : `the last ${one} you finished`;
  return `Pick ${finished} to see everyone you’ve met so far, with a line from the book. Later names stay hidden.`;
}

/** Where the names come from, kept short. */
function smallPrint(book: Book): string {
  if (book.readingQuestion) {
    return "Passages are selected automatically from the Project Gutenberg edition below. Names may include places or passing references. Reading times assume 250 words a minute.";
  }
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
  const guarded = Boolean(book.readingQuestion);
  return (
    <section className="lb-cast" aria-labelledby="whos-who" data-cast={book.slug} data-unit={one}
      data-single={single ? "" : undefined} data-guarded={guarded ? "" : undefined}>
      <div className="lb-cast-head">
        <h2 id="whos-who" tabIndex={-1}>Who’s who{book.readingQuestion && (book.cast.some(s => s.recap) ? " and recaps" : " and passages")} <span className="gd-sr">in {book.short}, {UNITS[units].by}</span></h2>
      </div>

      {single && guarded && (
        <button className="lb-button" type="button" data-open-cast hidden>Show the cast and reading notes</button>
      )}
      {!single && (
        <div className="lb-picker" data-picker hidden>
          <div className="lb-picker-row">
            <button type="button" className="lb-step" data-step="-1" aria-label={`Previous ${one}`}>
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M14.5 6 8.5 12l6 6" /></svg>
            </button>
            <label className="lb-upto">
              <span className="lb-upto-label">{book.kind === "play" ? "I’ve read or seen up to" : "I’ve read up to"}</span>
              <select data-upto>
                {guarded && <option value="-1">Choose a section</option>}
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
        <details className="lb-fallback" data-chapters>
          <summary>Open {single ? "the cast and reading notes" : "the section list"}</summary>
          <div className="lb-chapters">
            {book.cast.map((section, index) => <Chapter key={section.chapter} section={section} index={index} single={single} />)}
          </div>
        </details>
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
  const person = book.cast.find(section => section.people.length)?.people[0];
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
          {person.role ?? <>You met {person.name} in {person.from_label}. I only know {book.short} up to your bookmark, so ask away.</>}
        </span>
      </figcaption>
    </figure>
  );
}

/** Prefer the same writer, then shared subjects and genres. Use the catalogue order
 * as the tie-breaker. Never print subject headings here, as they may reveal the ending. */
export function nextBooks(book: Book, books: Book[], count = 6): Book[] {
  const subjects = new Set(book.subjects);
  const genres = new Set(book.genres.filter(genre => genre !== "Classics"));
  const author = firstAuthor(book);
  return books.filter(other => other.slug !== book.slug).map(other => ({
    other,
    writer: author !== "an unknown author" && firstAuthor(other) === author,
    matches: (other.subjects ?? []).filter(subject => subjects.has(subject)).length
      + other.genres.filter(genre => genres.has(genre)).length,
    lengthGap: book.minutes && other.minutes ? Math.abs(book.minutes - other.minutes) : Infinity,
  })).sort((a, b) => Number(b.writer) - Number(a.writer) || b.matches - a.matches || a.lengthGap - b.lengthGap)
    .slice(0, count).map(item => item.other);
}

export function BookPage({ book, books }: { book: Book; books: Book[] }) {
  const units = unitsOf(book);
  const time = readingTime(book.minutes);
  const sample = book.cast.find(section => section.people.length);
  const facts = [
    time && `${time.replace(/^about /, "")} to read`,
    !book.kind && plural(book.chapters, book.cast.every(s => s.label.startsWith("Chapter ")) ? "chapter" : "section"),
    book.kind === "play" && !book.genres.includes("Plays") && "Play",
    book.kind === "dialogue" && "Dialogue",
    ...book.genres.filter((genre) => genre !== "Classics").slice(0, 2),
    "Public domain",
  ].filter(Boolean) as string[];
  return (
    <Frame crumbs={crumbsOfBook(book)}>
      <article className="pp-article gd-article lb-book lb-wide">
        <header className="lb-hero">
          <div className="lb-edition">
            <Bookplate />
            <div className="lb-hero-cover lb-binding"><Cover book={book} eager /></div>
          </div>
          <div className="lb-hero-words">
            <h1 className="lb-title">
              <span className="lb-title-book">{book.short}</span>
              <span className="gd-sr">: </span>
              <span className="lb-title-what">characters, {UNITS[units].by}</span>
            </h1>
            <Byline book={book} />
          </div>
          <div className="lb-hero-detail">
            <ul className="lb-facts" aria-label="About this book">
              {facts.map((fact) => <li key={fact}>{fact}</li>)}
            </ul>
            <p className="lb-promise">{promise(book)}</p>
            {book.note && <p className="lb-smallprint">{book.note[0]} <a href={book.note[2]}>{book.note[1]}</a></p>}
            <ReadFree book={book} id="read">Read free in Mothli</ReadFree>
          </div>
        </header>

        <Cast book={book} />
        {characterLinks(book.pg).length > 0 && <section className="lb-about">
          <h2>Character guides</h2>
          {characterLinks(book.pg).map(({ name, path }) => <p key={path}><a href={path}>{name}</a></p>)}
        </section>}

        <section className="lb-about" aria-labelledby="about">
          <h2 id="about">About the book</h2>
          {book.title !== book.short && <p className="lb-full-title">{book.title}</p>}
          {book.readingQuestion && <div className="lb-question">
            <h3>A question for your book club</h3>
            <p>{book.readingQuestion}</p>
            <button type="button" className="gd-action" data-card={book.short} data-book={book.author}
              data-prompt={book.readingQuestion} hidden>Save question card</button>
          </div>}
          {book.readingQuestion ? (
            <details className="lb-recap" data-nosnippet="">
              <summary>Read the Project Gutenberg overview</summary>
              <p>{book.blurb}</p>
            </details>
          ) : <p>{book.blurb}</p>}
          <p className="lb-smallprint">
            <a href="/guides/spoiler-free-book-recaps">More free recaps and discussion questions</a>
          </p>
          <p className="lb-smallprint">
            Summary and text from Project Gutenberg. In the public domain in the United States (
            <Out href={`https://www.gutenberg.org/ebooks/${book.pg}`}>Project Gutenberg #{book.pg}</Out>
            ); elsewhere, check your own country’s rules.
          </p>
        </section>

        <section className="lb-ask" aria-labelledby="ask">
          <div className="lb-ask-words">
            <h2 id="ask">Ask about anyone as you read</h2>
            <p>
              Tap a name while you read. Ask what they did last time, or how they know someone else. Mothli answers using the story up to your bookmark.
            </p>
            <p className="lb-smallprint">
              Reading is free, and so is a first look at Mothli’s who’s who in one book. Asking Mothli requires a subscription. More on{" "}
              <a href="/guides/character-list-without-spoilers">keeping track of characters without spoilers</a>.
            </p>
            <ReadFree book={book} id="read-again">{`Read ${book.short} free`}</ReadFree>
          </div>
          {book.readingQuestion && sample ? (
            <details className="lb-recap" data-nosnippet="">
              <summary>Sample question · {sample.label}</summary>
              <MarginNote book={book} />
            </details>
          ) : <MarginNote book={book} />}
        </section>

        <nav className="lb-more" aria-labelledby="more-classics">
          <h2 id="more-classics">What to read next</h2>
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
        <header className="lb-index-top">
          <div className="lb-index-hero">
            <p className="lb-kicker">The free library · {books.length} books</p>
            <h1>Free classics, <em>chapter by chapter.</em></h1>
            <p className="lb-index-lede">
              Read a classic free, look up a character or find a question for your book club. Choose where you stopped to keep later chapters hidden.
            </p>
          </div>
          <FeaturedBooks books={books} />
        </header>
        <LibraryShelves />
        <p><a href="/library/reading-plans">Browse 791 more classics with printable reading plans</a> or <a href="/guides/free-book-finder">find a book by genre</a>.</p>
        <div className="lb-finder" data-finder hidden>
          <div className="lb-search-row">
            <label className="lb-find lb-find--big">
              <span className="gd-sr">Find a book or an author</span>
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><circle cx="11" cy="11" r="6.5" /><path d="m16 16 4.5 4.5" /></svg>
              <input type="search" placeholder="Book or author" autoComplete="off" spellCheck={false} data-find />
            </label>
            <button type="button" className="lb-pick" title="Surprise me" data-pick>
              <svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false">
                <g transform="rotate(-15 12 12)">
                  <rect x="3" y="3" width="18" height="18" rx="4" stroke="currentColor" strokeWidth="1.7" />
                  <g fill="currentColor">
                    <circle cx="8" cy="8" r="1.45" /><circle cx="12" cy="12" r="1.45"/><circle cx="16" cy="16" r="1.45"/>
                  </g>
                </g>
              </svg>
              Surprise me
            </button>
          </div>
          <div className="lb-filters" role="group" aria-label="Show">
            <button type="button" data-filter="all" aria-pressed="true">All</button>
            <button type="button" data-filter="short" aria-pressed="false">Under 3 hours</button>
            <button type="button" data-filter="recaps" aria-pressed="false">Full recaps</button>
            <button type="button" data-filter="novel" aria-pressed="false">Novels and stories</button>
            <button type="button" data-filter="play" aria-pressed="false">Plays and dialogues</button>
          </div>
        </div>
        <div className="lb-result">
          <h2 className="lb-grid-heading" data-heading>Most read first</h2>
          <p className="lb-count" data-shown aria-live="polite">{books.length} books</p>
        </div>
        <div className="lb-pick-result" data-recommendation hidden>
          <p className="gd-sr" aria-live="polite" data-picked-title />
          <div data-picked-book />
          <button type="button" data-dismiss aria-label="Dismiss book suggestion">×</button>
        </div>
        <ul className="lb-grid" data-books>
          {books.map((book) => (
            <li key={book.slug} data-q={`${book.short} ${book.title} ${book.author}`.toLowerCase()} data-kind={kindOf(book)}
              data-recaps={book.cast.every(s => s.recap) ? "" : undefined} data-minutes={book.minutes ?? ""} data-preview={book.readingQuestion ?? summaryLine(book)}>
              <BookCard book={book} />
            </li>
          ))}
        </ul>
        <div className="lb-empty" data-empty hidden>
          <p>No match here. Try a shorter title or a different spelling.</p>
          <button type="button" className="lb-further" data-reset>Show all books</button>
        </div>
        <p className="lb-index-more">
          These are the most-read public-domain books from Project Gutenberg. Mothli’s full library has tens of thousands more. Learn about{" "}
          <a href="/guides/free-classic-books-online">reading free classics in Mothli</a>.
        </p>
      </article>
    </Frame>
  );
}
