# ADR 0068 — The Notebook as Markdown and the reading list as a CSV

Proposed for review, 22 December 2026. Extends [ADR 0059](0059-history-import-in-hosted-mode.md).
Both are free for every reader, use no model, and hold only the signed-in reader's own data.

## The Notebook as Markdown

Made in the browser by one pure function, `companion/notebookMarkdown.ts`, from the marks and chapter
names the Notebook already shows, so it can reveal nothing the page does not. *Rejected:* a format on
the marks route. Local mode keeps its marks only in the browser, so that would be a second
implementation. The apps can call the same function and hand the text to their share sheet.

Title, author, a heading for each chapter, then in reading order each highlight as a quote with its
notes under it and the day. A note on words that are not highlighted quotes them itself. Plain
CommonMark with no front matter: Obsidian documents any `.md` file as importable, and Notion warns that
nonstandard Markdown may not import cleanly. Everything a reader or a book wrote is escaped. Bookmarks
and saved replies are not in it; the JSON file, unchanged, still has the bookmarks.

## The reading list as a CSV

`GET /api/history/export`, in both modes, in the 24 columns of Goodreads' own export. Hosted: 404 while
`HOSTED_HISTORY_IMPORT` is off, 403 on probation as the account's copy is (ADR 0052), one at a time for
a reader and two in a process, spooled to disk.

- **Two lists, one row a book.** The export joins no two different titles by a guess and loses none; when
  unsure it writes two rows. It repeats what the history already says, so also where the importer had
  taken titles alike but for their subtitle as one. An imported title and a shelf book are one row only
  when the reader linked them, or when their whole titles, brackets and subtitle included, and whole
  authors are equal but for case, accents and punctuation (`+` and `#` count: C is not C++). The reader's
  links go first, and every title linked to a shelf book is paired with it; by name a shelf book is used
  once. So two books with the same whole title and author are one row. Two copies on the shelf are one row
  by the same name, or by the same free-library number. Without an author nothing is paired by name. The
  pair takes the status furthest along. *Rejected:* the page's own pairing (`with_shelf`), and the
  free-library number of an imported title. Both are guesses that leave the subtitle out: "Essays of
  Michel de Montaigne — Volume 01" is given the number of the complete Essays. So one book under two names
  is two rows until the reader links them. The commonest case is Goodreads' own titles, which carry the
  series: "The Eye of the World (The Wheel of Time, #1)". Co-authors, "Austen, Jane" for "Jane Austen",
  and a missing subtitle do the same. What Goodreads or StoryGraph does with two rows for one book has not
  been tried.
- **Order.** Imported titles come before books only on the shelf: of two titles alike but for their
  subtitle our own import keeps the first, and the imported one has the reader's rating and review.
- **Status of a shelf book** is worked out, not stored: `read` by the shelf card's rule (every chapter
  behind the chapter counter), `reading` once any of it is read, else `to-read`. Starting a book over
  sets the counter back, and so the status.
- **Date Read of a book read in Mothli** is the last day (UTC) Mothli saw a page of it read. It can move
  after a re-read, and is blank when the chapters were only marked as read or the book is not finished.
  *Rejected:* a stored finish date, which needs a migration and would start empty.
- **Date Added** falls back to the day finished, then the day the title came to Mothli.
- **Shelves.** Set aside is `did-not-finish`, a shelf Goodreads has had of its own since March 2026; a
  title with no status is on a shelf `unsorted`. Both are in `Bookshelves` too, as StoryGraph documents
  for shelves of one's own. Our own import reads them back as set aside and as no status. Not tried on
  Goodreads or StoryGraph.
- **Read Count** is 1 for a book read or being read, as in Goodreads' own files.
- **Author** is blank where Mothli knows none. StoryGraph requires one, so it may refuse that row.
- **Cells** of a title, author or review starting with `=` `+` `-` `@` TAB or CR get a leading `'`, as ADR
  0059 requires. It stays if the file is brought back in.

Mothli's own import still takes titles alike but for their subtitle as one book, so it folds volumes that
this file keeps apart. Hosted, it takes at most 25,000 rows and 8 MiB: a larger file cannot be brought back.
