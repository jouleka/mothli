/** How the free library's author and collection pages are drawn (shelves.ts), and the small parts
 * they add to the book pages and the library's index: a book's byline linked to its author, and
 * where else to look. The book pages' own frame and covers (BookPage.tsx), drawn once at build time
 * into plain HTML (guides/render.tsx); nothing here runs in the browser. */
import { EDITIONS, planPath } from "./editions";
import { startingPoints } from "./startingPoints";
import { Frame, Out } from "../guides/GuidePage";
import { Cover, FeaturedBooks, readingTime } from "./BookPage";
import { LIBRARY_PATH, UNITS, bookPath, readHref, unitsOf, type Book } from "./model";
import {
  AUTHORS, AUTHORS_PATH, AUTHORS_TITLE, COLLECTIONS, COLLECTIONS_PATH, COLLECTIONS_TITLE, authorPath, authorsOfBook,
  authorsWithPages, collectionPath, collectionsOfBook, countWords, joinAnd, lifeYears, summaryLine, surname,
  type Author, type BuiltCollection,
} from "./shelves";
// Build-time pages load their styles through public/static.css.

const LIBRARY_CRUMB = { name: "Free classics", path: LIBRARY_PATH };
const HOME_CRUMB = { name: "Mothli", path: "/" };

export const crumbsOfAuthor = (author: Author) => [
  HOME_CRUMB, LIBRARY_CRUMB, { name: "Authors", path: AUTHORS_PATH }, { name: author.name, path: authorPath(author) },
];
export const crumbsOfCollection = (collection: BuiltCollection) => [
  HOME_CRUMB, LIBRARY_CRUMB, { name: "Collections", path: COLLECTIONS_PATH }, { name: collection.title, path: collectionPath(collection) },
];
export const AUTHORS_CRUMBS = [HOME_CRUMB, LIBRARY_CRUMB, { name: "Authors", path: AUTHORS_PATH }];
export const COLLECTIONS_CRUMBS = [HOME_CRUMB, LIBRARY_CRUMB, { name: "Collections", path: COLLECTIONS_PATH }];

/** A book's authors, each linked to their page when they have one, with their years. */
function AuthorNames({ book, authors, withYears = false }: { book: Book; authors: Author[]; withYears?: boolean }) {
  const found = authorsOfBook(book, authors);
  if (!found.length) return <>{book.author || "an unknown author"}</>;
  return (
    <>
      {found.map(({ author, path }, index) => {
        const years = withYears ? lifeYears(author) : null;
        return (
          <span key={author.slug}>
            {index > 0 && (index === found.length - 1 ? " and " : ", ")}
            {path ? <a href={path}>{author.name}</a> : author.name}
            {years && <span className="pp-quiet"> ({years})</span>}
          </span>
        );
      })}
    </>
  );
}

/** The book page's byline: "by Jane Austen (1775–1817)", linked to the author's page. */
export function Byline({ book, authors = AUTHORS }: { book: Book; authors?: Author[] }) {
  return <p className="lb-author">by <AuthorNames book={book} authors={authors} withYears /></p>;
}

/** On a book page, under "More free classics": the author's other books and the lists it is in. */
export function BookShelves({ book, authors = AUTHORS, collections = COLLECTIONS }: {
  book: Book; authors?: Author[]; collections?: BuiltCollection[];
}) {
  const withPages = authorsOfBook(book, authors).filter((found) => found.path);
  const lists = collectionsOfBook(book, collections);
  return (
    <>
      {withPages.map(({ author, path }) => (
        <p key={author.slug}>
          <a href={path!}>{author.books.length === 2 ? "Both" : `All ${countWords(author.books.length)}`} books by {author.name}</a>
        </p>
      ))}
      {lists.length > 0 && (
        <p>
          In {lists.length === 1 ? "the collection" : "the collections"}{" "}
          {lists.map((collection, index) => (
            <span key={collection.slug}>
              {index > 0 && (index === lists.length - 1 ? " and " : ", ")}
              <a href={collectionPath(collection)}>{collection.title}</a>
            </span>
          ))}
          .
        </p>
      )}
    </>
  );
}

/** On the library's index: the collections and the authors, before the grid of books. */
export function LibraryShelves({ authors = AUTHORS, collections = COLLECTIONS }: { authors?: Author[]; collections?: BuiltCollection[] }) {
  const most = authorsWithPages(authors).slice(0, 10);
  return (
    <nav className="lb-browse" aria-label="Browse free classics">
      {collections.length > 0 && (
        <details id="collections">
          <summary>Collections</summary>
          <ul className="lb-browse-links">
            <li><a href={COLLECTIONS_PATH}>All collections</a></li>
            {collections.map((collection) => (
              <li key={collection.slug}>
                <a href={collectionPath(collection)}>{collection.title} <span className="lb-chip-count">{collection.books.length}</span></a>
              </li>
            ))}
          </ul>
        </details>
      )}
      <details id="authors">
        <summary>Authors</summary>
        <ul className="lb-browse-links">
          <li><a href={AUTHORS_PATH}>All {authors.length} authors A to Z</a></li>
          {most.map((author) => <li key={author.slug}><a href={authorPath(author)}>{author.name}</a></li>)}
        </ul>
      </details>
    </nav>
  );
}

/** One book in a list: its cover, title, author, length and a line from its summary (or all of it). */
function BookEntry({ book, authors, whole = false, showAuthor = true }: {
  book: Book; authors: Author[]; whole?: boolean; showAuthor?: boolean;
}) {
  const time = readingTime(book.minutes);
  const facts = [time && `${time} to read`, !book.kind && `${book.chapters} chapters`].filter(Boolean).join(" · ");
  return (
    <li className="lb-entry">
      <a className="lb-entry-cover lb-binding" href={bookPath(book)} tabIndex={-1} aria-hidden="true"><Cover book={book} decorative /></a>
      <div className="lb-entry-words">
        <h2><a href={bookPath(book)}>{book.short}</a></h2>
        {showAuthor && <p className="lb-entry-by">by <AuthorNames book={book} authors={authors} /></p>}
        {facts && <p className="lb-entry-facts">{facts}</p>}
        <p className="lb-entry-summary">{whole ? book.blurb : summaryLine(book)}</p>
        <p className="lb-entry-links">
          <a className="lb-entry-whos" href={bookPath(book)}>Who’s who{UNITS[unitsOf(book)].title.toLowerCase()}</a>
          <a className="lb-entry-read" href={readHref(book)}>Read it free<span className="gd-sr"> ({book.short})</span></a>
        </p>
      </div>
    </li>
  );
}

const ReadNote = () => (
  <p className="lb-smallprint">
    Every book here is in the public domain in the United States and free to read in Mothli, in your browser on any phone, tablet or computer. Summaries are Project Gutenberg’s, read by us to be sure they give nothing away.
  </p>
);

/** Authors whose lives overlapped this one's, those with pages of their own, nearest first. */
export function contemporaries(author: Author, authors: Author[], count = 8): Author[] {
  if (author.born === null || author.died === null) return [];
  const { born, died } = author;
  return authorsWithPages(authors)
    .filter((other) => other !== author && other.born !== null && other.died !== null && other.born <= died && other.died >= born)
    .sort((a, b) => Math.abs(a.born! - born) - Math.abs(b.born! - born) || a.name.localeCompare(b.name))
    .slice(0, count);
}

/** What the catalogue files an author's books under, most common first ("Classics" says nothing). */
function genresOf(author: Author): string[] {
  const counts = new Map<string, number>();
  for (const book of author.books) for (const genre of book.genres) if (genre !== "Classics") counts.set(genre, (counts.get(genre) ?? 0) + 1);
  return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, 3).map(([genre]) => genre.toLowerCase());
}

function StartingPoints({ shelf }: { shelf: Author | BuiltCollection }) {
  const guide = startingPoints[shelf.slug];
  if (!guide) return null;
  return (
    <section className="lb-picks" aria-labelledby="where-to-start">
      <h2 id="where-to-start">{guide.heading}</h2>
      <ul>
        {guide.picks.map(([pg, mood, reason]) => {
          const book = shelf.books.find(candidate => candidate.pg === pg);
          if (!book) throw new Error(shelf.slug + ": missing recommendation " + pg);
          return (
            <li key={pg}>
              <strong>{mood}</strong>
              <a href={bookPath(book)}>{book.short}</a>
              <p>{reason}</p>
              <span>{readingTime(book.minutes)}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export function AuthorPage({ author, authors = AUTHORS, collections = COLLECTIONS }: {
  author: Author; authors?: Author[]; collections?: BuiltCollection[];
}) {
  const years = lifeYears(author);
  const hours = Math.round(author.books.reduce((sum, book) => sum + (book.minutes ?? 0), 0) / 60);
  const genres = genresOf(author);
  const lists = collections.filter((collection) => collection.books.some((book) => author.books.includes(book)));
  const near = contemporaries(author, authors);
  const count = author.books.length;
  return (
    <Frame crumbs={crumbsOfAuthor(author)}>
      <article className="pp-article gd-article lb-shelf lb-wide">
        <header className="lb-index-top">
          <div className="lb-index-hero">
            <p className="lb-kicker">Author{years ? ` · ${years}` : ""}</p>
            <h1>Books by <em>{author.name}</em></h1>
            <p className="lb-index-lede">
              Read {countWords(count)} books by {author.name} for free, each with a character guide that follows your bookmark.
            </p>
          </div>
          <FeaturedBooks books={author.books} />
        </header>
        <StartingPoints shelf={author} />
        <p className="lb-index-more">
          {hours > 0 && <>Together they come to about {hours} hours of reading. </>}
          {genres.length > 0 && <>Project Gutenberg’s catalogue files them under {joinAnd(genres)}. </>}
          They are listed most read first.
          {author.gutenberg && (
            <> Project Gutenberg lists everything it holds by {author.name} on its <Out href={`https://www.gutenberg.org/ebooks/author/${author.gutenberg}`}>page for the author</Out>, and you can search Mothli’s free library for any of it.</>
          )}
        </p>
        <ol className="lb-entries">
          {author.books.map((book) => <BookEntry key={book.slug} book={book} authors={authors} whole showAuthor={false} />)}
        </ol>
        <ReadNote />
        {EDITIONS.some(book => book.author === author.name) && <section className="lb-index-part">
          <h2>More by {author.name}</h2>
          <p>Use these editions for reading time estimates and printable book club plans.</p>
          <ul>{EDITIONS.filter(book => book.author === author.name).map(book =>
            <li key={book.pg}><a href={planPath(book)}>{book.title}</a></li>)}</ul>
        </section>}
        {lists.length > 0 && (
          <section className="lb-index-part" aria-labelledby="in-collections">
            <h2 id="in-collections">In the collections</h2>
            <ul>
              {lists.map((collection) => {
                const theirs = collection.books.filter((book) => author.books.includes(book));
                return (
                  <li key={collection.slug}>
                    <a href={collectionPath(collection)}>{collection.title}</a>: {joinAnd(theirs.map((book) => book.short))}
                  </li>
                );
              })}
            </ul>
          </section>
        )}
        <nav className="lb-more" aria-labelledby="more-authors">
          <h2 id="more-authors">{near.length ? `Authors alive in ${surname(author.name)}’s lifetime` : "More authors"}</h2>
          <ul className="lb-name-list">
            {(near.length ? near : authorsWithPages(authors).filter((other) => other !== author).slice(0, 8)).map((other) => (
              <li key={other.slug}>
                <a href={authorPath(other)}>{other.name}</a>
                {lifeYears(other) && <span className="pp-quiet"> ({lifeYears(other)})</span>}
              </li>
            ))}
          </ul>
          <p><a href={AUTHORS_PATH}>All {authors.length} authors A to Z</a> · <a href={LIBRARY_PATH}>All free classics</a></p>
        </nav>
      </article>
    </Frame>
  );
}

/** The index letter an author is filed under: their surname's first letter, without accents. */
const letterOf = (author: Author) => surname(author.name).normalize("NFKD").charAt(0).toUpperCase();

export function AuthorsPage({ authors = AUTHORS }: { authors?: Author[] }) {
  const sorted = [...authors].sort((a, b) => surname(a.name).localeCompare(surname(b.name)) || a.name.localeCompare(b.name));
  const letters = [...new Set(sorted.map(letterOf))];
  const withPages = authorsWithPages(authors).length;
  return (
    <Frame crumbs={AUTHORS_CRUMBS}>
      <article className="pp-article gd-article lb-shelf lb-wide">
        <header className="lb-index-hero">
        <p className="lb-kicker">Free classics · {authors.length} authors</p>
        <h1>{AUTHORS_TITLE}</h1>
        <p className="lb-index-lede">
          Browse the free library by surname. Every book comes with a character guide you can open as you read.
        </p>
        <p className="lb-index-more">
          {withPages} authors have their own shelves. For the rest, the link opens their one book. Dates come from Project Gutenberg.
        </p>
        </header>
        <nav aria-label="Authors by letter">
          <ul className="lb-letters">
            {letters.map((letter) => <li key={letter}><a href={`#letter-${letter}`}>{letter}</a></li>)}
          </ul>
        </nav>
        {letters.map((letter) => (
          <section key={letter} className="lb-letter" aria-labelledby={`letter-${letter}`}>
            <h2 id={`letter-${letter}`}>{letter}</h2>
            <ul className="lb-authors">
              {sorted.filter((author) => letterOf(author) === letter).map((author) => {
                const years = lifeYears(author);
                return (
                  <li key={author.slug}>
                    {author.books.length >= 2 ? (
                      <><a className="lb-authors-name" href={authorPath(author)}>{author.name}</a>{years && <span className="pp-quiet"> ({years})</span>}, {countWords(author.books.length)} books</>
                    ) : (
                      <><span className="lb-authors-name">{author.name}</span>{years && <span className="pp-quiet"> ({years})</span>}: <a href={bookPath(author.books[0])}>{author.books[0].short}</a></>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        ))}
        <nav className="lb-more" aria-labelledby="more">
          <h2 id="more">More free classics</h2>
          <p className="lb-more-links"><a href={COLLECTIONS_PATH}>{COLLECTIONS_TITLE}</a> · <a href={LIBRARY_PATH}>Every book, most read first</a></p>
        </nav>
      </article>
    </Frame>
  );
}

export function CollectionPage({ collection, authors = AUTHORS, collections = COLLECTIONS }: {
  collection: BuiltCollection; authors?: Author[]; collections?: BuiltCollection[];
}) {
  const others = collections.filter((other) => other.slug !== collection.slug);
  return (
    <Frame crumbs={crumbsOfCollection(collection)}>
      <article className="pp-article gd-article lb-shelf lb-wide">
        <header className="lb-index-top">
          <div className="lb-index-hero">
            <p className="lb-kicker">Collection · {collection.books.length} books</p>
            <h1>{collection.title}</h1>
            <p className="lb-index-lede">{collection.intro}</p>
          </div>
          <FeaturedBooks books={collection.books} />
        </header>
        <StartingPoints shelf={collection} />
        <p className="lb-index-more">
          {collection.basis} Each book is free to read in Mothli and comes with a character guide.
          {!collection.order && " Most read first."}
        </p>
        <ol className="lb-entries">
          {collection.books.map((book) => <BookEntry key={book.slug} book={book} authors={authors} />)}
        </ol>
        <ReadNote />
        <nav className="lb-more" aria-labelledby="more-collections">
          <h2 id="more-collections">More collections</h2>
          <ul className="lb-chips">
            {others.map((other) => (
              <li key={other.slug}><a href={collectionPath(other)}>{other.title} <span className="lb-chip-count">{other.books.length}</span></a></li>
            ))}
          </ul>
          <p className="lb-more-links"><a href={AUTHORS_PATH}>{AUTHORS_TITLE}</a> · <a href={LIBRARY_PATH}>Every free classic</a></p>
        </nav>
      </article>
    </Frame>
  );
}

export function CollectionsPage({ collections = COLLECTIONS }: { collections?: BuiltCollection[] }) {
  return (
    <Frame crumbs={COLLECTIONS_CRUMBS}>
      <article className="pp-article gd-article lb-shelf lb-wide">
        <header className="lb-index-hero">
        <p className="lb-kicker">Free classics · {collections.length} collections</p>
        <h1>{COLLECTIONS_TITLE}</h1>
        <p className="lb-index-lede">
          Looking for a short read, a mystery or a play? Explore the free library by subject and length. Each book comes with a character guide.
        </p>
        </header>
        <ul className="lb-collections">
          {collections.map((collection) => (
            <li key={collection.slug}>
              <span className="lb-fan" aria-hidden="true">
                {collection.books.slice(0, 3).map((book) => <span key={book.slug}><Cover book={book} decorative /></span>)}
              </span>
              <div className="lb-collection-words">
              <h2><a href={collectionPath(collection)}>{collection.title}</a></h2>
              <p>{collection.intro}</p>
              <p className="lb-entry-facts">
                {collection.books.length} books, including {joinAnd(collection.books.slice(0, 3).map((book) => book.short))}
              </p>
              </div>
            </li>
          ))}
        </ul>
        <nav className="lb-more" aria-labelledby="more">
          <h2 id="more">More free classics</h2>
          <p className="lb-more-links"><a href={AUTHORS_PATH}>{AUTHORS_TITLE}</a> · <a href={LIBRARY_PATH}>Every book, most read first</a></p>
        </nav>
      </article>
    </Frame>
  );
}
