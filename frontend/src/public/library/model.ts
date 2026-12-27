/** The free library's book pages (`/library/<slug>`): one plain page for each of the most-read
 * public-domain books, with how to read it free in Mothli and a who's who by chapter. Written out
 * at build time with the guides (guides/render.tsx) and served as they are by the proxy
 * (deploy/Caddyfile, `@content`). The optional picker enhances the same HTML.
 *
 * Their data is in classics/, one JSON file a book, made by backend/scripts/build_book_pages.py from
 * the free library's catalogue and each book's own text: only books whose Project Gutenberg summary
 * the owner judged spoiler-free (backend/app/classics_reviewed.tsv), and only public-domain books.
 *
 * The rule every cast section keeps, checked here at build time: **nothing in a chapter's section
 * comes from after that chapter.** Each person's line is from their section's chapter or earlier,
 * and the sections run in chapter order. */

import { readingQuestions } from "./readingQuestions";
import { applyReview } from "./editorial";

export type Person = {
  /** The name they go by in the chapters so far. */
  name: string;
  /** Other names the text has used for them by then. */
  also: string[];
  /** A line from the book that names them, from this chapter or before it. */
  line: string;
  /** The chapter the line is from, by its place in the edition's text (1 is the first part). */
  from: number;
  from_label: string;
  /** A short introduction, from the cast list or checked against this chapter. */
  role?: string;
  /** Replace this earlier card only after reaching the new section. */
  updates?: string;
  earlierNames?: string[];
  /** In a play: the line is the first words they speak, in the scene they are listed under. */
  spoken?: boolean;
};

export type CastSection = {
  /** The chapter by whose end these people have been met, by its place in the edition's text. */
  chapter: number;
  /** What the book calls it ("Chapter XII", "Letter 4"), or "Chapter 12" counted from its first chapter. */
  label: string;
  people: Person[];
  /** Exact extracts selected from this edition section alone, in order. */
  passages?: string[];
  words?: number;
  /** Earlier cards whose names turn up again here. */
  mentions?: string[];
  recap?: string;
  question?: string;
};

export type Book = {
  slug: string;
  /** Search description for an editorially reviewed guide. */
  intro?: string;
  /** A line under the page's promise, such as how this edition counts its chapters, and a link. */
  note?: [text: string, link: string, href: string];
  readingQuestion?: string;
  /** Its place by Project Gutenberg downloads among the pages (1 is the most read). */
  rank: number;
  /** When the data was last changed, YYYY-MM-DD. */
  built: string;
  /** Project Gutenberg's ebook number, also the free library's id for it. */
  pg: number;
  title: string;
  /** The title without its subtitle: "Frankenstein". */
  short: string;
  author: string;
  /** Project Gutenberg's summary, read by hand as spoiler-free. */
  blurb: string;
  genres: string[];
  minutes: number | null;
  chapters: number;
  /** Whether a cover is at /book-covers/<pg>.webp. */
  cover: boolean;
  cast: CastSection[];
  /** From Project Gutenberg's catalogue record (absent when the book has none): its authors, not
   * translators or editors, with their years; its subject headings, Library of Congress class
   * letters and bookshelves. What the author and collection pages are built from (shelves.ts). */
  authors?: { name: string; born: number | null; died: number | null; gutenberg: number | null }[];
  subjects?: string[];
  loc_class?: string[];
  shelves?: string[];
  /** "play" or "dialogue"; a novel or stories when absent. */
  kind?: "play" | "dialogue";
  /** What the who's who is grouped by when not chapters: a play's scenes or acts, a dialogue's books
   * or parts, or "play" for a play with no acts or scenes of its own (one list, in order of speaking). */
  units?: Units;
};

export type Units = "chapter" | "stave" | "scene" | "act" | "play" | "book" | "part";

/** How each grouping is said: in headings and descriptions ("act by act and scene by scene"), in
 * search titles ("by Act and Scene"), and for one of its sections ("scene"). */
export const UNITS: Record<Units, { by: string; title: string; one: string | null }> = {
  chapter: { by: "chapter by chapter", title: " by Chapter", one: "chapter" },
  stave: { by: "stave by stave", title: " by Stave", one: "stave" },
  scene: { by: "act by act and scene by scene", title: " by Act and Scene", one: "scene" },
  act: { by: "act by act", title: " by Act", one: "act" },
  book: { by: "book by book", title: " by Book", one: "book" },
  part: { by: "part by part", title: "", one: "part" },
  play: { by: "in the order they first speak", title: "", one: null },
};

export const unitsOf = (book: Book): Units => book.units ?? "chapter";

export const LIBRARY_PATH = "/library";
export const LIBRARY_TITLE = "Characters of the classics, chapter by chapter";
export const SLUG_PATTERN = /^[a-z0-9]+(-[a-z0-9]+)*$/;

const files = import.meta.glob<Book>("./classics/*.json", { eager: true, import: "default" });

/** Every book page, most read first. */
export const BOOKS: Book[] = Object.values(files).map(book =>
  applyReview({ ...book, readingQuestion: readingQuestions[book.pg] })
).sort((a, b) => a.rank - b.rank || a.slug.localeCompare(b.slug));

export const bookPath = (book: Book) => `${LIBRARY_PATH}/${book.slug}`;
export const coverPath = (book: Book) => `/book-covers/${book.pg}.webp`;

/** The free library in the app, opened on this book: a visitor who isn't signed in signs in first
 * and comes back to it (shelf/SignIn.tsx keeps the address). */
export const readHref = (book: Pick<Book, "short">) =>
  `/?${new URLSearchParams({ library: "1", q: book.short.split(/\s+/).slice(0, 8).join(" ") }).toString()}`;

/** "Jane Austen" from "Jane Austen, Ann Radcliffe": the first author, for short lines. */
export const firstAuthor = (book: Book) => book.author.split(",")[0].trim() || "an unknown author";

/** The search result's description, kept under 160 characters: the characters first (what people
 * search for), then reading it free. */
export function bookDescription(book: Book): string {
  if (book.pg === 64317) return "Catch up on any of Gatsby’s 9 chapters. Pick the last one you finished for a free summary, character list and discussion question without later spoilers.";
  if (book.intro) return book.intro;
  const by = UNITS[unitsOf(book)].by;
  const noun = book.kind ?? "book";
  for (const text of [
    ...(book.readingQuestion ? [
      `${book.short} characters, ${by}. Revisit passages, find names and try a book club question. Read free in Mothli.`,
      `${book.short} characters, ${by}. Look up names and passages without reading ahead. Read free in Mothli.`,
    ] : []),
    `${book.short} characters, ${by}, with no spoilers: who’s who in ${firstAuthor(book)}’s ${noun} as far as you’ve read. Read it free in Mothli.`,
    `${book.short} characters, ${by}, with no spoilers: who’s who as far as you’ve read. Read it free in Mothli.`,
    `${book.short} characters, ${by}, with no spoilers. Read it free in Mothli.`,
  ]) if (text.length <= 160) return text;
  return `${book.short.slice(0, 80).replace(/\s+\S*$/, "")}…: characters ${by}, no spoilers. Read it free in Mothli.`;
}

/** The title in search results (before " · Mothli"), within about 60 characters. */
export function bookSearchTitle(book: Book): string {
  if (book.pg === 64317) return "The Great Gatsby Chapter Summaries & Characters";
  if (book.cast.length && book.cast.every(s => s.recap)) {
    if (book.cast.length === 1) return book.short + " Characters and Story Recap";
    const unit = book.units === "scene" ? "Scene" : book.kind === "play" ? "Act" : book.units === "stave" ? "Stave" : book.pg === 1661 ? "Story" : "Chapter";
    for (const title of [`${book.short} Characters and ${unit} Recaps`, `${book.short} ${unit} Recaps`]) {
      if (title.length <= 60) return title;
    }
  }
  const by = UNITS[unitsOf(book)].title;
  for (const title of [
    `${book.short} Characters: Who’s Who${by} (No Spoilers)`,
    `${book.short} Characters: Who’s Who${by}`,
    `${book.short} Characters${by}`,
    `${book.short} Characters`,
  ]) if (title.length <= 60) return title;
  return book.short.length <= 60 ? book.short : `${book.short.slice(0, 57).replace(/\s+\S*$/, "")}…`;
}

// The titles that name who someone is (backend/app/book_cast.py `conflicting` reads them the same way).
const MEN = new Set("mr mister sir lord monsieur m count prince king duke baron master father uncle brother signor herr squire".split(" "));
const WOMEN = new Set("mrs miss ms lady madame mme madam mademoiselle mlle countess princess queen duchess baroness mistress aunt sister dame frau granny".split(" "));
const SOCIAL: Record<string, string> = {
  mr: "mr", mister: "mr", m: "mr", monsieur: "mr", signor: "mr", herr: "mr",
  mrs: "mrs", madame: "mrs", mme: "mrs", madam: "mrs", frau: "mrs",
  miss: "miss", mademoiselle: "miss", mlle: "miss", ms: "miss",
  master: "master", lady: "lady", lord: "lord", sir: "sir", dame: "dame",
};
const TITLES = new Set([...MEN, ...WOMEN, ...Object.keys(SOCIAL), "dr", "doctor", "captain", "capt", "colonel", "col", "major",
  "general", "lieutenant", "sergeant", "inspector", "professor", "prof", "reverend", "rev", "judge", "cousin"]);
const kindOf = (title: string) => SOCIAL[title] ?? title;
const sexOf = (title: string) => (MEN.has(title) ? "m" : WOMEN.has(title) ? "f" : "");
const socialKinds = new Set(Object.values(SOCIAL));

function titlesAgree(a: string, b: string): boolean {
  if (!a || !b) return true;
  if (sexOf(a) && sexOf(b) && sexOf(a) !== sexOf(b)) return false;
  return kindOf(a) === kindOf(b) || !(socialKinds.has(kindOf(a)) && socialKinds.has(kindOf(b)));
}

/** Why the names given for one person ("Also called") can't be one person's: two people's titles
 * ("Bob Cratchit" and "Mrs. Cratchit", "Madame Defarge" and "Monsieur Defarge"), two given names,
 * or a titled surname beside a full name the text never gives with that title. "" when they can. */
export function conflictingNames(forms: string[]): string {
  const parsed = forms.map((form) => {
    const words = form.split(/\s+/);
    const head = words[0].toLowerCase().replace(/\.$/, "");
    const title = words.length > 1 && TITLES.has(head) ? head : "";
    return { form, title, words: title ? words.slice(1) : words };
  });
  for (const [index, a] of parsed.entries()) {
    for (const b of parsed.slice(index + 1)) {
      if (!titlesAgree(a.title, b.title)) return `${a.form} and ${b.form} have titles of two people`;
      if (a.words.length > 1 && b.words.length > 1 && a.words.at(-1) === b.words.at(-1) && a.words[0] !== b.words[0]) {
        return `${a.form} and ${b.form} have two given names`;
      }
    }
  }
  for (const a of parsed) {
    if (a.title || a.words.length !== 1) continue;
    const women = parsed.filter((b) => b.title && ["mrs", "miss"].includes(kindOf(b.title)) && b.words.join(" ") === a.words[0]);
    const fuller = parsed.filter((b) => b.words.length > 1 && b.words.at(-1) === a.words[0]);
    if (women.length && !fuller.length) return `${a.form} and ${women[0].form}: a surname alone is not a Mrs. or a Miss`;
  }
  for (const a of parsed) {
    if (!a.title || a.words.length !== 1 || !socialKinds.has(kindOf(a.title))) continue;
    const fuller = parsed.filter((b) => b.words.length > 1 && b.words.at(-1) === a.words[0]);
    if (fuller.length && !fuller.some((b) => b.title && kindOf(b.title) === kindOf(a.title))) {
      return `${a.form} and ${fuller[0].form}: the text never gives the title and the full name together`;
    }
  }
  return "";
}

/** The checks a bad book file fails at build time: a bad or repeated address, a section out of
 * order, or a line from after the chapter it is shown under. */
export function checkBooks(books: Book[] = BOOKS): void {
  const seen = new Set<string>();
  for (const book of books) {
    if (!SLUG_PATTERN.test(book.slug)) throw new Error(`bad book address ${book.slug}`);
    if (seen.has(book.slug)) throw new Error(`two books at ${book.slug}`);
    seen.add(book.slug);
    if (!Number.isInteger(book.pg) || book.pg < 1) throw new Error(`${book.slug}: bad catalogue number`);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(book.built)) throw new Error(`${book.slug}: built is not YYYY-MM-DD`);
    if (!book.title || !book.short || !book.blurb) throw new Error(`${book.slug}: no title or summary`);
    let last = 0;
    for (const section of book.cast) {
      if (section.chapter <= last) throw new Error(`${book.slug}: sections out of order at ${section.label}`);
      last = section.chapter;
      for (const person of section.people) {
        if (person.from > section.chapter) {
          throw new Error(`${book.slug}: ${person.name}'s line is from after ${section.label}`);
        }
        if (person.spoken) {
          // A play's first words are from the scene the person is listed under, never a later one.
          if (person.from !== section.chapter) throw new Error(`${book.slug}: ${person.name}'s first words aren't from ${section.label}`);
        } else if (![person.name, person.name.replace(/^The /, "the "), ...person.also].some((name) => person.line.includes(name))) {
          throw new Error(`${book.slug}: ${person.name}'s line doesn't name them`);
        }
        const conflict = conflictingNames([person.name, ...person.also]);
        if (conflict) throw new Error(`${book.slug}: ${person.name} is given another person's name: ${conflict}`);
        if (person.role && person.role.length > 110) throw new Error(`${book.slug}: ${person.name}'s description is too long`);
      }
    }
  }
}
