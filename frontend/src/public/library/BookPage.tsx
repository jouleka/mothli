/** How a free-library book page and the library's index are drawn (model.ts): the guides' own
 * frame (GuidePage.tsx), the book with its cover and the way in, Project Gutenberg's summary, and
 * the who's who, one closed section a chapter so a reader opens only what they have read. Drawn
 * once at build time into plain HTML (guides/render.tsx); nothing here runs in the browser. */
import { Frame, Out } from "../guides/GuidePage";
import {
  LIBRARY_PATH, LIBRARY_TITLE, UNITS, bookPath, coverPath, firstAuthor, readHref, unitsOf, type Book, type CastSection,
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

/** The book's cover, or a plain cloth one with its title when Project Gutenberg has none. */
export function Cover({ book, eager = false, decorative = false }: { book: Book; eager?: boolean; decorative?: boolean }) {
  if (!book.cover) {
    return (
      <span className="lb-cloth" aria-hidden="true">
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

function ReadFree({ book, children }: { book: Book; children: string }) {
  return (
    <p className="gd-cta lb-cta">
      <a className="ui-button ui-button--primary ml-spread-cta" href={readHref(book)}>{children}</a>
      <span className="pp-quiet">
        Free to read, always. Sign in and it’s on your shelf with one tap, with your place, highlights and notes kept on every device.
      </span>
    </p>
  );
}

function peopleCount(section: CastSection): string {
  const count = section.people.length;
  return count === 1 ? "1 new name" : `${count} new names`;
}

function Chapter({ book, section }: { book: Book; section: CastSection }) {
  return (
    <details className="lb-chapter" id={`chapter-${section.chapter}`}>
      <summary>
        <span className="lb-chapter-name">By the end of {section.label}</span>
        <span className="pp-quiet">{peopleCount(section)}</span>
      </summary>
      <ul className="lb-people">
        {section.people.map((person) => (
          <li key={person.name}>
            <h3>{person.name}</h3>
            {person.role && <p className="lb-also">{person.role}</p>}
            {person.also.length > 0 && <p className="lb-also">Also called {person.also.join(", ")}</p>}
            <blockquote className="lb-line">
              <p>{person.line}</p>
              <footer className="pp-quiet">{book.short}, {person.spoken ? "first words, " : ""}{person.from_label}</footer>
            </blockquote>
          </li>
        ))}
      </ul>
    </details>
  );
}

/** How to read the who's who, and where its names and lines come from, for a novel, a play or a
 * dialogue. */
function CastNote({ book }: { book: Book }) {
  const units = unitsOf(book);
  if (book.kind === "play") {
    return (
      <>
        <p>
          {units === "play"
            ? "This play has no acts or scenes of its own, so its people are listed in the order they first speak, each with the first words they say."
            : `Open the last ${UNITS[units].one} you’ve finished. Under it are the people who have spoken by its end, each with the first words they say and, where the play gives one, its own short description of them. Nothing under ${units === "scene" ? "a scene" : "an act"} comes from a later one, so open only what you’ve read or seen.`}
        </p>
        <p className="pp-quiet">
          Names and descriptions are the play’s own, from its list of characters and the names over each speech; {units === "play" ? "the order is the play’s." : "acts and scenes are numbered as the play numbers them."}
        </p>
      </>
    );
  }
  if (book.kind === "dialogue") {
    return (
      <>
        <p>
          Open the last {UNITS[units].one} you’ve finished. Under it are the people of the dialogue first named in it, with the dialogue’s own description of them and a line that names them. Nothing under {units === "book" ? "a book" : "a part"} comes from a later one.
        </p>
        <p className="pp-quiet">The people are the dialogue’s own list of persons; the lines are from its text.</p>
      </>
    );
  }
  return (
    <>
      <p>
        Open the last {UNITS[units].one} you’ve finished. Under it are the people you have met by its end, each with a line from the book that names them. Nothing under a {UNITS[units].one} comes from later in the book, so open only the {UNITS[units].one}s you’ve read.
      </p>
      <p className="pp-quiet">
        Names and lines are the book’s own, found in its text; a few minor names or places may slip in. The sections follow the book’s own divisions, named and numbered as the book does (Chapter XII, Letter 4, Stave Two), or counted from its first chapter where its headings carry no number.
      </p>
    </>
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
  const one = UNITS[unitsOf(book)].one;
  const time = readingTime(book.minutes);
  const facts = [
    "Public domain",
    time && `${time} to read`,
    !book.kind && `${book.chapters} ${book.chapters === 1 ? "chapter" : "chapters"}`,
    book.genres.slice(0, 2).join(", "),
  ].filter(Boolean).join(" · ");
  return (
    <Frame crumbs={crumbsOfBook(book)}>
      <article className="pp-article gd-article lb-book">
        <header className="lb-head">
          <Cover book={book} eager />
          <div className="lb-head-words">
            <h1>{book.short}: characters, {UNITS[unitsOf(book)].by}</h1>
            <Byline book={book} />
            {book.title !== book.short && <p className="pp-quiet lb-full-title">{book.title}</p>}
            <p className="pp-quiet">{facts}</p>
          </div>
        </header>
        <p className="pp-lede">
          Who’s who in <em>{book.short}</em>, {one ? `one ${one} at a time` : "in the order they first speak"}, so you meet no one before the {book.kind ?? "book"} introduces them. And the whole {book.kind ?? "book"}, free to read in your browser with Mothli, on your phone, tablet or computer.
        </p>
        <ReadFree book={book}>Read free in Mothli</ReadFree>

        <section className="pp-section" aria-labelledby="about">
          <h2 id="about">About the book</h2>
          <p>{book.blurb}</p>
          <p className="pp-quiet">
            Project Gutenberg’s summary, read by us to be sure it gives nothing away. The book is in the public domain in the United States (
            <Out href={`https://www.gutenberg.org/ebooks/${book.pg}`}>Project Gutenberg #{book.pg}</Out>
            ); if you live elsewhere, check your own country’s rules.
          </p>
        </section>

        <section className="pp-section lb-cast" aria-labelledby="whos-who">
          <h2 id="whos-who">Who’s who in {book.short}, {UNITS[unitsOf(book)].by}</h2>
          <CastNote book={book} />
          <div data-nosnippet="">
            {book.cast.map((section) => <Chapter key={section.chapter} book={book} section={section} />)}
          </div>
        </section>

        <section className="pp-section" aria-labelledby="ask">
          <h2 id="ask">Ask about anyone as you read</h2>
          <p>
            In Mothli you can tap a name or ask “who is this?” beside the page. Mothli, the companion, keeps notes on the book chapter by chapter and is only given the ones up to your bookmark, so it can remind you who someone is and what they’ve done so far, and nothing more. Reading is free; the companion is Mothli’s plan. More on{" "}
            <a href="/guides/character-list-without-spoilers">keeping track of characters without spoilers</a>.
          </p>
        </section>

        <ReadFree book={book}>{`Read ${book.short} free`}</ReadFree>

        <nav className="gd-related" aria-labelledby="more-classics">
          <h2 id="more-classics">More free classics</h2>
          <ul>
            {nextBooks(book, books).map((other) => (
              <li key={other.slug}><a href={bookPath(other)}>{other.short}</a>, {firstAuthor(other)}</li>
            ))}
          </ul>
          <BookShelves book={book} />
          <p><a href={LIBRARY_PATH}>All {books.length} free classics with a who’s who</a></p>
        </nav>
      </article>
    </Frame>
  );
}

export function LibraryPage({ books }: { books: Book[] }) {
  return (
    <Frame crumbs={[{ name: "Mothli", path: "/" }, { name: "Free classics", path: LIBRARY_PATH }]}>
      <article className="pp-article gd-article lb-index">
        <h1>{LIBRARY_TITLE}</h1>
        <p className="pp-lede">
          The most-read public-domain books in Mothli’s free library, each free to read in your browser, with a who’s who you can open one chapter at a time, so you meet no one before the book introduces them.
        </p>
        <p>
          The whole library holds tens of thousands of books from Project Gutenberg; these are the ones readers reach for most. More on{" "}
          <a href="/guides/free-classic-books-online">reading free classics in Mothli</a>.
        </p>
        <LibraryShelves />
        <ul className="lb-grid">
          {books.map((book) => (
            <li key={book.slug}>
              <a href={bookPath(book)}>
                <Cover book={book} decorative />
                <span className="lb-grid-title">{book.short}</span>
                <span className="pp-quiet">{firstAuthor(book)}</span>
              </a>
            </li>
          ))}
        </ul>
      </article>
    </Frame>
  );
}
