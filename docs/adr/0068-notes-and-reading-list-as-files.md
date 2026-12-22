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
`HOSTED_HISTORY_IMPORT` is off, one at a time for a reader and two in a process, spooled to disk.

- **Two lists, one row a book.** `with_shelf` says which shelf book an imported title is; that pair is one
  row with the status furthest along. That link leaves subtitles out, so here two titles that differ
  after theirs (volumes of a series) are not paired unless the reader or the free library linked them.
- **Status of a shelf book** is worked out, not stored: `read` by the shelf card's rule (every chapter
  behind the chapter counter), `reading` once any of it is read, else `to-read`. Starting a book over
  sets the counter back, and so the status.
- **Date Read of a book read in Mothli** is the last day (UTC) Mothli saw a page of it read. It can move
  after a re-read, and is blank when the chapters were only marked as read or the book is not finished.
  *Rejected:* a stored finish date, which needs a migration and would start empty.
- **Date Added** falls back to the day finished, then the day the title came to Mothli.
- **Shelves.** Set aside is `did-not-finish`, StoryGraph's word; a title with no status is on a shelf
  `unsorted`. Both are in `Bookshelves` too, as StoryGraph documents for shelves of one's own. Our own
  import reads them back as set aside and as no status. Not tried on Goodreads or StoryGraph.
- **Cells** of a title, author or review starting with `=` `+` `-` `@` TAB or CR get a leading `'`, as ADR
  0059 requires. It stays if the file is brought back in.

Mothli's own import still takes titles alike but for their subtitle as one book, so it folds volumes that
this file keeps apart.
