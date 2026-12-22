/** The words of "Reading history" (ADR 0059 part 10), shared by the web and the apps: where a
 * reader may be coming from and what to fetch there, the names of statuses and sources, and the
 * lines the import shows. Plain ES2022 with no imports: no React, no DOM, no CSS, so the mobile
 * apps can load it unchanged (`words.test.ts` keeps it so). */

export type ReadStatus = "read" | "reading" | "want" | "abandoned";

/** How many highlights a title's sheet asks for at a time, on the web and in the apps (ADR 0059
 * addendum). */
export const MARKS_PAGE = 50;

/** A 404 while the history is open: the server has switched reading history off (W4). */
export const SWITCHED_OFF_LINE = "Reading history is switched off for now.";
/** A title forgotten (here or elsewhere) while its sheet was open. */
export const TITLE_GONE_LINE = "This title is no longer in your reading history.";
/** The next page of a title's highlights did not come. */
export const MORE_MARKS_FAILED_LINE = "Couldn’t load more highlights. Try again.";

/** The reader's history and shelf as one file (ADR 0068). */
export const TAKE_LIST_LABEL = "Take my list with me";
export const TAKE_LIST_WHAT =
  "The books here and on your shelf, in one file that Goodreads and StoryGraph can import.";

/** The entry's label, on the shelf and in the apps. */
export const ENTRY_LABEL = "Reading history";

export const STATUS_NAMES: Record<ReadStatus, string> = { read: "Read", reading: "Reading", want: "Want to read", abandoned: "Set aside" };

/** What the server calls each app a file came from (ADR 0059 part 2), and local's databases. */
export const SOURCE_NAMES: Record<string, string> = {
  goodreads: "Goodreads",
  storygraph: "StoryGraph",
  kindle: "Kindle",
  libby: "Libby",
  readwise: "Readwise",
  koreader: "KOReader",
  calibre: "Calibre",
  other: "Spreadsheet",
  kobo: "Kobo",
  apple: "Apple Books",
};

/** A source's name for the reader; an id this list does not know is shown as it came. */
export function sourceName(id: string): string {
  return Object.prototype.hasOwnProperty.call(SOURCE_NAMES, id) ? SOURCE_NAMES[id] : id;
}

export type Way = { title?: string; steps: string[] };
export type Source = { id: string; name: string; brings: string; tone: string; ways: Way[]; note?: string };
/** A source as written once for both modes: `hosted` replaces what differs on mothli.com, and
 * `localOnly` keeps it off mothli.com altogether. */
type SourceWords = Source & { localOnly?: true; hosted?: { ways: Way[]; note?: string } };

const SOURCE_WORDS: SourceWords[] = [
  {
    id: "goodreads",
    name: "Goodreads",
    brings: "Your list, ratings, reviews",
    tone: "oxblood",
    ways: [
      {
        steps: [
          "Open goodreads.com in a browser. The phone app can’t do this.",
          "Go to My Books, then Tools, then “Import and export”.",
          "Choose “Export Library” and wait for the link to appear.",
          "Bring the file it gives you: goodreads_library_export.csv.",
        ],
      },
    ],
  },
  {
    id: "kindle",
    name: "Kindle",
    brings: "Highlights and notes",
    tone: "navy",
    ways: [
      {
        title: "On a Kindle e-reader",
        steps: [
          "Plug the Kindle into a computer with its cable.",
          "Open the Kindle drive, then the “documents” folder.",
          "Bring the file called “My Clippings.txt”. It holds every highlight and note made on that device.",
        ],
      },
      {
        title: "In the Kindle app on a phone or tablet",
        steps: [
          "Open a book and tap its Notebook (the page icon).",
          "Choose Share or Export, and email it to yourself.",
          "Bring the .html file from that email. It is one file per book.",
        ],
      },
    ],
    note: "Most Kindle books are copy-protected and stay in Kindle. One that Amazon lets you download without protection can be dropped here like any other book.",
  },
  {
    id: "kobo",
    name: "Kobo",
    brings: "Library, progress, highlights",
    tone: "forest",
    localOnly: true,
    ways: [
      {
        steps: [
          "Plug the Kobo into a computer.",
          "Turn on “show hidden files”, then open the folder called “.kobo” on the Kobo drive.",
          "Bring the file “KoboReader.sqlite”. It holds your library, what you finished, and everything you marked.",
        ],
      },
    ],
  },
  {
    id: "apple",
    name: "Apple Books",
    brings: "Library, progress, highlights",
    tone: "slate",
    localOnly: true,
    ways: [
      {
        title: "On a Mac",
        steps: [
          "In Finder choose Go, then “Go to Folder”.",
          "Paste ~/Library/Containers/com.apple.iBooksX/Data/Documents",
          "Bring two files together: the .sqlite file inside “BKLibrary” and the .sqlite file inside “AEAnnotation”.",
        ],
      },
    ],
    note: "Apple gives no way to do this from an iPhone or iPad. Books you added to Apple Books yourself can be dragged out of it and dropped here.",
  },
  {
    id: "storygraph",
    name: "StoryGraph",
    brings: "Your list, ratings, reviews",
    tone: "plum",
    ways: [
      {
        steps: [
          "On StoryGraph open Manage Account.",
          "Choose “Export StoryGraph Library”.",
          "A link to the file arrives by email. Bring that file.",
        ],
      },
    ],
  },
  {
    id: "readwise",
    name: "Readwise",
    brings: "Every highlight, in one go",
    tone: "ochre",
    ways: [
      {
        steps: [
          "Open readwise.io/access_token and copy your access token.",
          "Paste it in the box below. It is used once and not kept.",
        ],
      },
    ],
    note: "Prefer a file? On Readwise choose Export, then CSV, and drop it here instead.",
    hosted: {
      ways: [
        {
          steps: [
            "Open readwise.io/export in a browser. A phone’s browser works too.",
            "Choose CSV, at the bottom of the page. The file saves straight away.",
            "Bring that file.",
          ],
        },
      ],
    },
  },
  {
    id: "libby",
    name: "Libby",
    brings: "Highlights and loans",
    tone: "forest",
    ways: [
      {
        steps: [
          "For everything you borrowed: open your Timeline, choose Actions, then “Export Timeline”.",
          "For one book: open its Reading Journey, choose Actions, then “Export Reading Data”.",
          "Pick “Spreadsheet” (or “Data”, if Libby offers it), and bring the file.",
        ],
      },
    ],
  },
  {
    id: "other",
    name: "Somewhere else",
    brings: "KOReader, Calibre, your own list",
    tone: "slate",
    ways: [
      {
        title: "KOReader",
        steps: ["In a book open the top menu, the tools tab, then “Export highlights”.", "Export as JSON and bring that file."],
      },
      {
        title: "Calibre, Hardcover, BookWyrm, LibraryThing, or a list you keep",
        steps: [
          "Export or save your books as a CSV file.",
          "Any spreadsheet works if it has a column for the title and one for the author. Shelves, ratings and dates are read when they are there.",
        ],
      },
    ],
    note: "Google Play Books isn’t possible yet: it keeps your notes as Google Docs, which we can’t read reliably so far.",
  },
];

/** Where a reader may be coming from, and exactly what to fetch there. Hosted (mothli.com) has no
 * Kobo or Apple Books databases and no Readwise token: Readwise comes as its CSV. */
export function sourcesFor(hosted: boolean): Source[] {
  return SOURCE_WORDS.filter((source) => !(hosted && source.localOnly)).map(({ localOnly: _local, hosted: there, ...source }) =>
    hosted && there ? { ...source, ways: there.ways, note: there.note } : source,
  );
}

/** Hosted: what Mothli does with what a reader brings, beneath the import (R3 §5.3). */
export const HOSTED_PRIVACY_LINE =
  "Mothli reads your file, keeps your list, ratings, reviews, highlights and notes, and doesn’t keep the file. When you talk with Mothli on your home page, it sees each book’s title and author, whether and when you finished it, and your rating; never your reviews, highlights or notes. A reading list can say a lot about you: only you see yours, and you can forget any of it here.";
/** Local: the reader's own server reads the files. */
export const LOCAL_PRIVACY_LINE = "Your files are read by your own Mothli and go nowhere else.";

/** A file larger than the server reads at once (ADR 0059 part 6, `file_too_large`), as
 * `MESSAGES` in backend/app/history_files.py words it (words.test.ts compares the two). Without a
 * limit (a refusal from in front of the server, which names none) it says no number. */
export function tooLargeLine(maxBytes?: number): string {
  if (!maxBytes) return "This file is larger than Mothli can read at once, so nothing was brought in.";
  const megabytes = Math.max(1, Math.floor(maxBytes / (1024 * 1024)));
  return `This file is larger than Mothli can read at once (${megabytes} MB), so nothing was brought in.`;
}
/** A Kobo or Apple Books database brought where only exports are read (`database`), as
 * backend/app/history_files.py's `MESSAGES` words it. */
export const DATABASE_LINE =
  "Kobo and Apple Books databases can’t be brought in here. Readwise can bring your Apple Books highlights: export them from Readwise as CSV and bring that file.";
/** An export waiting for the import: nothing is read before it. */
export const EXPORT_WAITING_LINE = "Read when you import.";
/** The import stopped between files, or the connection dropped. */
export const STOPPED_LINE = "The import stopped part-way. What was brought in so far is kept; you can run it again safely.";

export const FORGET_ONE_QUESTION =
  "Remove this title and its highlights from your history? Conversations you’ve already had with Mothli aren’t changed.";
export const FORGET_ALL_QUESTION =
  "Remove everything you imported? Your Mothli books and notes are not touched, and conversations you’ve already had with Mothli aren’t changed.";

export const count = (n: number) => n.toLocaleString("en");
export const plural = (n: number, one: string, many = `${one}s`) => `${count(n)} ${n === 1 ? one : many}`;

/** "a, b and c". */
function listed(items: string[]): string {
  return items.length > 1 ? `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}` : (items[0] ?? "");
}

/** One uploaded file's line: the app it came from and what it held, e.g. "Goodreads: 2 books".
 * A file that held nothing never gets here: the server refuses it (`nothing_found`). */
export function foundLine(source: string, found: { books: number; highlights: number }): string {
  const held = [found.books ? plural(found.books, "book") : null, found.highlights ? plural(found.highlights, "highlight") : null]
    .filter((part): part is string => part !== null);
  return `${sourceName(source)}: ${held.join(" and ")}`;
}

export type Outcome = { books: number; updated: number; highlights: number; skipped: number; shelved?: number; free: number };

/** What an import did, in one sentence or a few. */
export function outcomeSentence(outcome: Outcome): string {
  const said: string[] = [];
  if (outcome.shelved) said.push(`Put ${plural(outcome.shelved, "book")} on your shelf.`);
  if (outcome.books || outcome.highlights) {
    const brought = [
      outcome.books ? plural(outcome.books, "new book") : null,
      outcome.highlights ? plural(outcome.highlights, "new highlight") : null,
    ].filter((part): part is string => part !== null);
    said.push(`Brought in ${brought.join(" and ")}.`);
  } else if (!outcome.shelved) said.push("Everything in those files was already here.");
  if (outcome.updated > 0) said.push(`Filled in details for ${plural(outcome.updated, "book")} you already had.`);
  if (outcome.free > 0) said.push(`${plural(outcome.free, "book")} on your list ${outcome.free === 1 ? "is" : "are"} free to read here.`);
  if (outcome.skipped > 0) said.push(`${plural(outcome.skipped, "item")} could not be kept.`);
  return said.join(" ");
}

/** What the import button says it will bring: "2 files and 1 book for your shelf". */
export function importLabel(files: number, databases: number, books: number): string {
  return listed(
    [
      files ? plural(files, "file") : null,
      databases ? plural(databases, "reader database") : null,
      books ? `${plural(books, "book")} for your shelf` : null,
    ].filter((part): part is string => part !== null),
  );
}
