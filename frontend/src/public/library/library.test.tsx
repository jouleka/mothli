/** The free library's book pages as written out at build time (guides/render.tsx): each book a
 * plain page of its own with its own title, description, absolute address and Book data; nothing
 * that runs; a who's who that never shows a chapter's people before it is opened and never says
 * anything from after the chapter it is listed under; and every page in the sitemap. */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import { axeAA } from "../../test-a11y";
import { GUIDES, guideFiles, libraryFiles, llmsText, sitemap } from "../guides/render";
import { SECTION_PATHS } from "../guides/model";
import { PAGE_PATHS } from "../pages";
import { markup } from "../prerender";
import { BookPage, LibraryPage, nextBooks } from "./BookPage";
import { CollectionPage } from "./ShelfPages";
import { BOOKS, LIBRARY_PATH, bookDescription, bookPath, bookSearchTitle, checkBooks, conflictingNames, readHref, type Book } from "./model";
import { AUTHORS_PATH, COLLECTIONS, COLLECTIONS_PATH, authorPath, authorsWithPages, collectionPath } from "./shelves";

import { EDITIONS, PLANS, planPath } from "../library/editions";

const SHELL = `<!doctype html>
<html lang="en">
  <head>
    <meta name="description" content="A quiet space for your books." />
    <title>Mothli</title>
    <script type="module" crossorigin src="/assets/index-abc.js"></script>
    <link rel="stylesheet" crossorigin href="/assets/index-abc.css">
  </head>
  <body>
    <div id="root"></div>
  </body>
</html>`;

/** A book made up for the tests: two sections, a person in each, no cover. */
const BOOK: Book = {
  slug: "the-test-of-time",
  rank: 1,
  built: "2026-11-30",
  pg: 99999,
  title: "The Test of Time; or, A Long Afternoon",
  short: "The Test of Time",
  author: "Ada Example, Bea Example",
  blurb: "A summary that gives nothing away.",
  genres: ["Romance"],
  minutes: 300,
  chapters: 10,
  cover: false,
  cast: [
    { chapter: 1, label: "Chapter I", people: [
      { name: "Mr. Hale", also: ["Hale"], line: "Mr. Hale came in from the rain.", from: 1, from_label: "Chapter I" },
    ] },
    { chapter: 4, label: "Chapter IV", people: [
      { name: "Nora", also: [], line: "Nora, his sister, was waiting.", from: 3, from_label: "Chapter III" },
    ] },
  ],
};

/** A play made up for the tests: grouped by act and scene, with a cast-list description and first words. */
const PLAY: Book = {
  ...BOOK,
  slug: "the-test-play",
  kind: "play",
  units: "scene",
  short: "Ruritania",
  title: "Ruritania",
  cast: [
    { chapter: 2, label: "Act I, Scene I", people: [
      { name: "Claudio", also: [], role: "King of Ruritania", line: "Good morrow, niece", spoken: true, from: 2, from_label: "Act I, Scene I" },
    ] },
    { chapter: 4, label: "Act II, Scene I", people: [
      { name: "A Messenger", also: [], role: "", line: "My lord!", spoken: true, from: 4, from_label: "Act II, Scene I" },
    ] },
  ],
};

const books = BOOKS.length ? BOOKS : [BOOK];
const files = libraryFiles(SHELL, books);
const KNOWN = new Set<string>([
  PLANS, ...EDITIONS.map(planPath),
  "/", "/#demo", "/#pricing", ...Object.values(PAGE_PATHS), ...Object.values(SECTION_PATHS), ...GUIDES.map((guide) => guide.path),
  LIBRARY_PATH, ...books.map(bookPath), AUTHORS_PATH, ...authorsWithPages().map(authorPath), COLLECTIONS_PATH,
  ...COLLECTIONS.map(collectionPath),
]);
const head = (document: string, pattern: RegExp) => pattern.exec(document)?.[1];
const structured = (document: string) =>
  [...document.matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/g)].map(([, json]) => JSON.parse(json));

describe("the book pages written out", () => {
  test("there are book pages, and the data behind them keeps its rules", () => {
    expect(BOOKS.length).toBeGreaterThan(0);
    expect(() => checkBooks()).not.toThrow();
  });

  // Catches: a book not written, or written somewhere the proxy doesn't look (Caddyfile
  // `rewrite @content {path}.html`).
  test("every book and the index is a file at its own address", () => {
    expect(Object.keys(files).sort()).toEqual([...books.map((book) => `library/${book.slug}.html`), "library.html"].sort());
  });

  test("no script runs on them, and they keep the app's look", () => {
    for (const [name, document] of Object.entries(files)) {
      expect(document, name).not.toMatch(/<script(?![^>]*(application\/ld\+json|src=\"\/site(-[a-z]+)?\.js\"))/);
      expect(document, name).toContain('<link rel="stylesheet" crossorigin href="/assets/index-abc.css">');
      expect(document, name).not.toContain('<div id="root"></div>');
    }
  });

  // Catches: two pages competing for one search, a title or description too long to show, a
  // relative canonical address.
  test("each has its own title, description and absolute address", () => {
    const titles = new Set<string>();
    const descriptions = new Set<string>();
    for (const [name, document] of Object.entries(files)) {
      const path = `/${name.replace(/\.html$/, "")}`;
      const title = head(document, /<title>([^<]+)<\/title>/)!;
      const description = head(document, /<meta name="description" content="([^"]+)"/)!;
      expect(title.replace(/&[a-z]+;/g, "x").length, name).toBeLessThanOrEqual(70);
      expect(description.replace(/&[a-z]+;/g, "x").length, name).toBeLessThanOrEqual(160);
      expect(titles.has(title), title).toBe(false);
      expect(descriptions.has(description), description).toBe(false);
      titles.add(title);
      descriptions.add(description);
      expect(document).toContain(`<link rel="canonical" href="https://mothli.com${path}" />`);
      expect(document.match(/<h1[ >]/g), name).toHaveLength(1);
    }
  });

  test("each book page names the book, its author and the way to read it, for search engines too", () => {
    for (const book of books) {
      const document = files[`library/${book.slug}.html`];
      const [data, crumbs] = structured(document);
      expect(data["@type"]).toBe("Book");
      expect(data.name).toBe(book.title);
      expect(data.isAccessibleForFree).toBe(true);
      expect(data.sameAs).toBe(`https://www.gutenberg.org/ebooks/${book.pg}`);
      expect(data.potentialAction.target).toBe(`https://mothli.com${readHref(book)}`);
      expect(data.image).toBe(book.cover ? `https://mothli.com/book-covers/${book.pg}.webp` : "https://mothli.com/mothli-card.png?v=2");
      expect(crumbs["@type"]).toBe("BreadcrumbList");
      expect(crumbs.itemListElement.map((item: { item: string }) => item.item)).toEqual(
        ["https://mothli.com/", "https://mothli.com/library", `https://mothli.com${bookPath(book)}`]);
      expect(document).toContain(`href="${readHref(book).replace(/&/g, "&amp;")}"`);
      expect(document).toContain("Read free in Mothli");
    }
  });

  test("every link inside the site leads to a page that exists, or into the free library", () => {
    for (const [name, document] of Object.entries(files)) {
      const body = document.split("<body>")[1];
      for (const [, href] of body.matchAll(/href="([^"]+)"/g)) {
        if (href.startsWith("#") || /^https?:\/\//.test(href)) continue;
        if (href.startsWith("/?library=1&amp;q=")) continue;
        expect(KNOWN.has(href), `${name} links to ${href}`).toBe(true);
      }
    }
  });

  test("the shared header links to the demo and pricing on every front-page variant", () => {
    for (const html of Object.values(markup().front)) {
      for (const id of ["demo", "pricing"]) {
        expect(files["library.html"]).toContain(`href="/#${id}"`);
        expect(html).toContain(`id="${id}"`);
      }
    }
  });

  test("the free-classics guide leads to the book pages", () => {
    const guide = guideFiles(SHELL)["guides/free-classic-books-online.html"];
    expect(guide).toContain(`href="${LIBRARY_PATH}"`);
  });
});

describe("the who's who keeps to its chapters", () => {
  // Catches: a person's names or line shown before the reader opens the chapter it belongs to.
  test("each chapter is closed until opened, and its heading names no one", () => {
    for (const book of books) {
      const document = files[`library/${book.slug}.html`];
      const sections = [...document.matchAll(/<details class="lb-chapter"([^>]*)>\s*<summary>([\s\S]*?)<\/summary>/g)];
      expect(sections).toHaveLength(book.cast.length);
      sections.forEach(([, attributes, summary], index) => {
        expect(attributes, book.slug).not.toMatch(/\sopen(?:=|\s|$)/);
        for (const person of book.cast[index].people) expect(summary).not.toContain(`>${person.name}<`);
      });
    }
  });

  // Catches: a line from later in the book under an earlier chapter, sections out of order, or a
  // line that doesn't name the person it is about.
  test("a book whose cast breaks the rule fails the build", () => {
    const later = structuredClone(BOOK);
    later.cast[0].people[0].from = 2;
    expect(() => checkBooks([later])).toThrow(/from after Chapter I/);
    const reversed = structuredClone(BOOK);
    reversed.cast.reverse();
    expect(() => checkBooks([reversed])).toThrow(/out of order/);
    const unnamed = structuredClone(BOOK);
    unnamed.cast[1].people[0].line = "Someone was waiting.";
    expect(() => checkBooks([unnamed])).toThrow(/doesn't name them/);
    expect(() => checkBooks([BOOK, { ...BOOK }])).toThrow(/two books/);
    expect(() => checkBooks([{ ...BOOK, slug: "Bad Slug" }])).toThrow(/bad book address/);
  });

  test("a person's line says which chapter it is from", () => {
    const { container, unmount } = render(<BookPage book={BOOK} books={[BOOK]} />);
    const chapters = container.querySelectorAll("details.lb-chapter");
    expect(chapters[1].querySelector("summary h3")!.textContent).toBe("Met by the end of Chapter IV");
    expect(chapters[1].querySelector("summary")!.textContent).toContain("1 new person");
    expect(chapters[1].querySelector("blockquote footer")!.textContent).toBe("Chapter III");
    expect(chapters[0].querySelector(".lb-person-also")!.textContent).toBe("Also called Hale");
    unmount();
  });
});

describe("the book's words", () => {
  test("descriptions and titles fit search results, however long the title", () => {
    const long = { ...BOOK, short: "The Remarkable and Entirely Unabridged Adventures of Somebody Quite Important Indeed" };
    for (const book of [BOOK, long]) {
      expect(bookDescription(book).length).toBeLessThanOrEqual(160);
      expect(bookSearchTitle(book).length).toBeLessThanOrEqual(60);
    }
    expect(bookSearchTitle(BOOK)).toBe("The Test of Time Characters: Who’s Who by Chapter");
  });

  test("the way in opens the free library on the book", () => {
    expect(readHref(BOOK)).toBe("/?library=1&q=The+Test+of+Time");
  });

  test("a book with no cover gets a cloth one with its title", () => {
    const { container, unmount } = render(<BookPage book={BOOK} books={[BOOK]} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector(".lb-cloth-title")!.textContent).toBe("The Test of Time");
    unmount();
  });

  test("the related reading shelf prefers matching subjects to unrelated popular titles", () => {
    const match = { ...BOOK, slug: "related", author: "Another writer", subjects: ["Sea stories"] };
    const popular = { ...BOOK, slug: "popular", author: "Popular writer", genres: ["Classics"] };
    expect(nextBooks({ ...BOOK, subjects: ["Sea stories"] }, [BOOK, popular, match], 1)).toEqual([match]);
  });

  test("more to read: the same author first", () => {
    const other = { ...BOOK, slug: "another", rank: 3, author: "Somebody Else" };
    const sibling = { ...BOOK, slug: "sibling", rank: 2 };
    expect(nextBooks(BOOK, [BOOK, other, sibling]).map((book) => book.slug)).toEqual(["sibling", "another"]);
  });
});

describe("what crawlers and assistants read", () => {
  test("the sitemap lists the index and every book, dated when its data last changed", () => {
    const xml = sitemap();
    expect(xml).toContain("<loc>https://mothli.com/library</loc>");
    for (const book of BOOKS) {
      const revision = "2026-12-14";
      expect(xml).toContain(`<loc>https://mothli.com${bookPath(book)}</loc><lastmod>${book.built > revision ? book.built : revision}</lastmod>`);
    }
  });

  test("llms.txt points to the book pages, and names every play and dialogue", () => {
    expect(llmsText()).toContain("(https://mothli.com/library)");
    for (const book of BOOKS.filter((found) => found.kind)) expect(llmsText()).toContain(`(https://mothli.com${bookPath(book)})`);
  });
});

// axe over a whole page with hundreds of links takes several seconds in jsdom, past vitest's
// default 5 s on a slow CI runner.
const AXE_TIMEOUT = 30_000;

describe("as people read them", () => {
  test("a book page and the index meet WCAG 2.1 AA", async () => {
    const page = render(<BookPage book={books[0]} books={books} />);
    expect(await axeAA(page.container)).toHaveNoViolations();
    page.unmount();
    const index = render(<LibraryPage books={books} />);
    expect(await axeAA(index.container)).toHaveNoViolations();
  }, AXE_TIMEOUT);
});

describe("plays", () => {
  test("a play's page says act and scene, shows the cast list's description and the first words", () => {
    expect(bookSearchTitle(PLAY)).toBe("Ruritania Characters: Who’s Who by Act and Scene");
    expect(bookDescription(PLAY)).toContain("Ruritania characters, act by act and scene by scene, with no spoilers");
    const { container, unmount } = render(<BookPage book={PLAY} books={[PLAY]} />);
    expect(container.querySelector("h1")!.textContent).toBe("Ruritania: characters, act by act and scene by scene");
    const first = container.querySelector("details.lb-chapter")!;
    expect(first.querySelector("summary h3")!.textContent).toBe("Met by the end of Act I, Scene I");
    expect(first.querySelector(".lb-person-role")!.textContent).toBe("King of Ruritania");
    expect(first.querySelector("blockquote footer")!.textContent).toBe("First words, Act I, Scene I");
    expect(container.querySelector(".lb-upto-label")!.textContent).toBe("I’ve read or seen up to");
    expect(container.querySelector("[data-step='1']")!.getAttribute("aria-label")).toBe("Next scene");
    expect(container.textContent).not.toContain("chapters ·");
    unmount();
  });

  // Catches: a play's first words taken from another scene than the one the person is listed under
  // (a later one fails as any line from later does).
  test("first words from another scene fail the build", () => {
    expect(() => checkBooks([PLAY])).not.toThrow();
    const earlier = structuredClone(PLAY);
    earlier.cast[1].people[0].from = 2;
    expect(() => checkBooks([earlier])).toThrow(/first words aren't from Act II, Scene I/);
    const later = structuredClone(PLAY);
    later.cast[0].people[0].from = 3;
    expect(() => checkBooks([later])).toThrow(/from after Act I, Scene I/);
  });

  test("a play page meets WCAG 2.1 AA", async () => {
    const { container, unmount } = render(<BookPage book={PLAY} books={[PLAY]} />);
    expect(await axeAA(container)).toHaveNoViolations();
    unmount();
  });
});

describe("plays on the collection pages", () => {
  // Catches: a play listed as "N chapters" with a "who's who by chapter" link, or a play missing
  // from the plays list.
  test("the plays list holds every play, each linked as a who's who by act and scene", () => {
    const plays = COLLECTIONS.find((collection) => collection.slug === "classic-plays")!;
    const expected = BOOKS.filter((book) => book.kind === "play");
    expect(plays.books.map((book) => book.slug).sort()).toEqual(expected.map((book) => book.slug).sort());
    const { container, unmount } = render(<CollectionPage collection={plays} />);
    const hamlet = [...container.querySelectorAll("li.lb-entry")].find((entry) => entry.textContent!.includes("Hamlet"))!;
    expect(hamlet.textContent).toContain("Who’s who by act and scene");
    expect(hamlet.textContent).not.toContain("chapters");
    unmount();
  });
});

describe("one person's names", () => {
  // Catches: Bob Cratchit "also called Mrs. Cratchit", Madame Defarge "also called Monsieur Defarge".
  test("names that belong to two people fail the build", () => {
    expect(conflictingNames(["Bob Cratchit", "Mrs. Cratchit", "Bob"])).not.toBe("");
    expect(conflictingNames(["Madame Defarge", "Monsieur Defarge"])).not.toBe("");
    expect(conflictingNames(["Mr. Micawber", "Mrs. Micawber", "Miss Micawber"])).not.toBe("");
    expect(conflictingNames(["Esther Summerson", "Miss Summerson", "Miss Esther Summerson"])).toBe("");
    expect(conflictingNames(["Rachel Lynde", "Mrs. Rachel Lynde"])).toBe("");
    expect(conflictingNames(["Miss Josephine Barry", "Aunt Josephine"])).toBe("");
    const merged = structuredClone(BOOK);
    merged.cast[0].people[0].also = ["Hale", "Mrs. Hale"];
    expect(() => checkBooks([merged])).toThrow(/another person's name/);
  });
});

/** public/site-library.js, run over a page drawn here as site.js runs it: after the page is read. */
const SCRIPT = readFileSync(resolve(__dirname, "../../../public/site-library.js"), "utf8");
function enhance() {
  const page = window as unknown as { mothliPage?: (() => void)[] };
  page.mothliPage = [];
  new Function(SCRIPT)();
  for (const hook of page.mothliPage) hook();
}
const THREE: Book = {
  ...BOOK,
  slug: "three-chapters",
  cast: [
    ...BOOK.cast,
    { chapter: 7, label: "Chapter VII", people: [
      { name: "Captain Vane", also: ["Vane"], line: "Captain Vane rode up the drive.", from: 7, from_label: "Chapter VII" },
    ] },
  ],
};

describe("the picker", () => {
  afterEach(() => {
    localStorage.clear();
    document.body.innerHTML = "";
  });

  // Catches: the picker shown to a reader without the script (it would do nothing), or the people
  // put into the page only by the script, where a search engine and a reader without it can't see them.
  test("without the script the page is the closed chapters, and the picker waits hidden", () => {
    const document = libraryFiles(SHELL, [THREE])["library/three-chapters.html"];
    expect(document).toContain('<script src="/site-library.js" defer></script>');
    const body = document.split("<body>")[1];
    expect(body).toMatch(/<div class="lb-picker" data-picker="true" hidden="">/);
    expect(body).toMatch(/<div class="lb-view" data-view="true" hidden=""><\/div>/);
    expect(body).toMatch(/<div class="lb-locked" data-locked="true" hidden="">/);
    expect([...body.matchAll(/<option value="(\d+)">([^<]+)<\/option>/g)].map(([, value, label]) => [value, label]))
      .toEqual([["0", "Chapter I"], ["1", "Chapter IV"], ["2", "Chapter VII"]]);
    for (const person of ["Mr. Hale", "Nora", "Captain Vane"]) expect(body).toContain(`>${person}</h4>`);
  });

  // Catches: anyone from after the chosen chapter shown, before or after the reader moves on.
  test("the selected recap is opt-in, resets on rewind and works even when nobody joins the cast", () => {
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    const book = BOOKS.find(b => b.pg === 64317)!;
    const { container } = render(<BookPage book={book} books={[book]} />);
    expect(book.cast).toHaveLength(9);
    expect(container.querySelectorAll(".lb-chapter:not([open]) .lb-recap:not([open])")).toHaveLength(9);
    enhance();
    const view = container.querySelector("[data-view]")!;
    const select = container.querySelector("[data-upto]")!;
    const recap = () => view.querySelector<HTMLDetailsElement>(".lb-recap")!;
    expect(view.textContent).toBe("");
    fireEvent.change(select, { target: { value: "0" } });
    expect(recap().open).toBe(false);
    expect(recap().textContent).toContain("green light");
    expect(view.textContent).not.toMatch(/James Gatz|Myrtle|New Haven/);
    fireEvent.change(select, { target: { value: "1" } });
    fireEvent.input(container.querySelector("[data-find]")!, { target: { value: "Wilson" } });
    expect([...view.querySelectorAll(".lb-person:not([hidden]) h4")].map(h => h.textContent))
      .toEqual(["Myrtle Wilson", "George Wilson"]);
    fireEvent.input(container.querySelector("[data-find]")!, { target: { value: "" } });
    fireEvent.change(select, { target: { value: "5" } });
    fireEvent.input(container.querySelector("[data-find]")!, { target: { value: "Gatsby" } });
    expect([...view.querySelectorAll(".lb-person:not([hidden]) h4")].map(h => h.textContent)).toEqual(["James Gatz"]);
    fireEvent.input(container.querySelector("[data-find]")!, { target: { value: "" } });
    fireEvent.change(select, { target: { value: "7" } });
    expect(view.querySelector(".lb-group--new")).toBeNull();
    expect(recap().textContent).toContain("waiting for a call");
    expect(recap().textContent).not.toContain("funeral");
    recap().open = true;
    fireEvent.change(select, { target: { value: "0" } });
    expect(recap().open).toBe(false);
    expect(view.textContent).not.toMatch(/James Gatz|Myrtle|waiting for a call/);
  });

  test("opening notes stay with their chapters and a play includes acts with no new speakers", () => {
    const book = BOOKS.find(b => b.pg === 2542)!;
    const { container } = render(<BookPage book={book} books={[book]} />);
    enhance();
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    expect(container.querySelector("[data-view]")!.textContent).toBe("");
    expect(book.cast.map(s => s.label)).toEqual(["Act I", "Act II", "Act III"]);
    fireEvent.change(container.querySelector("[data-upto]")!, { target: { value: "0" } });
    expect(container.querySelector("[data-view] .lb-recap:not([open])")?.textContent).toContain("macaroons");
    expect(container.querySelector("[data-view] .lb-person-role")?.textContent).toContain("Torvald");
    for (const reviewed of BOOKS.filter(b => b.intro)) {
      expect(reviewed.cast.find(s => s.people.length)?.people[0].role, reviewed.short).toBeTruthy();
      for (const section of reviewed.cast) {
        expect(!!section.question).toBe(!!section.recap);
        expect(section.people.length || section.recap || section.words).toBeTruthy();
      }
    }
    const dracula = BOOKS.find(b => b.pg === 345)!;
    expect(dracula.cast[0].people.map(p => p.name)).toEqual(["Count Dracula", "Jonathan Harker", "Mina"]);
    expect(JSON.stringify(dracula.cast[0])).not.toMatch(/fiancée|Slovaks|Renfield/);
  });

  // Catches: Villefort given his father's name, places and a book title listed as people, and
  // anything about the two of them shown before the chapter that says it.
  test("Monte Cristo keeps Villefort and Noirtier apart, and lists no places as people", () => {
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    const book = BOOKS.find(b => b.pg === 1184)!;
    const met = (chapter: number, name: string) =>
      book.cast.find(s => s.chapter === chapter)!.people.find(p => p.name === name);
    expect(met(6, "M. Villefort")!.also).toEqual(["M. de Villefort", "Villefort"]);
    expect(met(6, "Noirtier")!.role).toContain("Villefort’s father");
    expect(met(12, "M. Villefort")!.also).toContain("Gérard");
    expect(JSON.stringify(book.cast.filter(s => s.chapter < 6).map(s => s.people))).not.toMatch(/Noirtier|Villefort/);
    expect(JSON.stringify(book.cast.filter(s => s.chapter < 12).map(s => s.people))).not.toContain("Gérard");
    const names = book.cast.flatMap(s => s.people.map(p => p.name));
    for (const wrong of ["Marseilles", "General Monarchy", "M. Nortier", "De Villefort", "Gérard", "Madame Franz",
      "Mademoiselle Noirtier de Villefort"]) expect(names).not.toContain(wrong);
    for (const [index, section] of book.cast.entries()) for (const p of section.people) {
      expect(p.from, `${p.name}, section ${index + 1}`).toBeLessThanOrEqual(section.chapter);
    }

    const { container } = render(<BookPage book={book} books={[book]} />);
    enhance();
    const select = container.querySelector("[data-upto]")!;
    const shown = () => [...container.querySelectorAll("[data-view] .lb-person h4")].map(h => h.textContent);
    fireEvent.change(select, { target: { value: "11" } });
    expect(shown().filter(n => n === "M. Villefort" || n === "Noirtier").sort()).toEqual(["M. Villefort", "Noirtier"]);
    fireEvent.change(select, { target: { value: "4" } });
    expect(shown()).not.toContain("Noirtier");
  });

  // Catches: Miss Minchin given her sister's name, one person listed again under another form of
  // address, and a Large Family name matched to its owner before the chapter that does so.
  test("A Little Princess keeps Miss Minchin and Miss Amelia apart, and lists each person once", () => {
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    const book = BOOKS.find(b => b.pg === 146)!;
    const met = (label: string, name: string) =>
      book.cast.find(s => s.label === label)!.people.find(p => p.name === name);
    expect(met("Chapter 4", "Miss Minchin")!.also).toEqual([]);
    expect(met("Chapter 4", "Miss Amelia")!.role).toContain("Miss Minchin’s sister");
    const names = book.cast.flatMap(s => s.people.map(p => p.name));
    expect(new Set(names).size).toBe(names.length);
    for (const again of ["Miss Legh", "Mademoiselle Sara", "Miss Sara", "Miss Crewe", "Miss Ermengarde", "Guy Clarence",
      "Mr. Montmorency", "Mr. Carrrisford", "Doll"]) expect(names).not.toContain(again);
    const before = (label: string) =>
      JSON.stringify(book.cast.slice(0, book.cast.findIndex(s => s.label === label)).map(s => s.people));
    expect(before("Chapter 10")).not.toMatch(/Donald|Guy Clarence/);
    expect(before("Chapter 12")).not.toMatch(/Carmichael|Montmorency/);
    expect(before("Chapter 18")).not.toContain("Mrs. Carmichael");

    const { container } = render(<BookPage book={book} books={[book]} />);
    enhance();
    const select = container.querySelector("[data-upto]")!;
    const shown = () => [...container.querySelectorAll("[data-view] .lb-person h4")].map(h => h.textContent);
    const upTo = (label: string) =>
      fireEvent.change(select, { target: { value: String(book.cast.findIndex(s => s.label === label)) } });
    upTo("Chapter 4");
    expect(shown()).toEqual(expect.arrayContaining(["Miss Minchin", "Miss Amelia"]));
    upTo("Chapter 17");
    expect(shown()).toContain("Mrs. Montmorency");
    upTo("Chapter 18");
    expect(shown()).toContain("Mrs. Carmichael");
    expect(shown()).not.toContain("Mrs. Montmorency");
  });

  // Catches: relatives given each other's names, a card quoting a line about someone else of the
  // same name, and either of two namesakes shown before the chapter they are met in.
  test("Vanity Fair, Mansfield Park and the Memoirs keep relatives and namesakes apart", () => {
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    const bookOf = (pg: number) => BOOKS.find(b => b.pg === pg)!;
    const met = (pg: number, label: string, name: string) =>
      bookOf(pg).cast.find(s => s.label === label)!.people.find(p => p.name === name);
    const before = (pg: number, label: string) => {
      const { cast } = bookOf(pg);
      return cast.slice(0, cast.findIndex(s => s.label === label)).flatMap(s => s.people.map(p => p.name));
    };

    // Vanity Fair: sisters, an aunt and her niece, brothers, and two women called Miss Briggs.
    expect(met(599, "Chapter I", "Miss Pinkerton")!.also).toEqual([]);
    expect(met(599, "Chapter I", "Jemima")!.also).toEqual(["Miss Jemima Pinkerton"]);
    expect(met(599, "Chapter VIII", "Miss Rose Crawley")).toBeTruthy();
    expect(before(599, "Chapter IX")).not.toContain("Miss Crawley");
    expect(met(599, "Chapter IX", "Miss Crawley")!.also).toEqual([]);
    expect(met(599, "Chapter XI", "Miss Briggs")!.line).toContain("my toady");
    expect(met(599, "Chapter XLVII", "George Gaunt")!.also).toEqual(["Lord George Gaunt"]);
    expect(met(599, "Chapter XLVII", "Lord Gaunt")!.also).toEqual([]);
    expect(before(599, "Chapter XLVII").join("|")).not.toMatch(/Gaunt/);
    for (const [label, name, other] of [
      ["Chapter XIX", "James", "James the First"], ["Chapter XXVIII", "Peggy O'Dowd", "puddle"], ["Chapter XXXV", "Mary", "John or Mary"],
      ["Chapter XXXIX", "Betsy", "for dinner"], ["Chapter XLVII", "Father Mole", "Lady de la Mole"], ["Chapter L", "Mr. Brown", "novelist"],
      ["Chapter LV", "Mr. Trotter", "Mr. Sedley"], ["Chapter LIX", "Polly", "Master Omnium"], ["Chapter LXI", "Rosa", "Sir Pitt"],
    ]) expect(met(599, label, name)!.line, name).not.toContain(other);

    // Mansfield Park: the three Ward sisters, the two Fannys, and William and his father.
    expect(met(141, "Chapter I", "Miss Ward")!.also).toEqual([]);
    expect(met(141, "Chapter I", "Miss Maria Ward")!.also).toEqual(["Miss Maria"]);
    expect(met(141, "Chapter II", "Fanny")!.line).not.toContain("angry letter");
    expect(before(141, "Chapter XXXVIII")).not.toContain("Mr. Price");
    expect(met(141, "Chapter XXXVIII", "Mr. Price")!.role).toContain("father");

    // The Memoirs: a father and a son in each of two stories.
    expect(met(834, "Chapter V", "Mr. Trevor")!.also).toEqual([]);
    expect(met(834, "Chapter V", "Victor Trevor")!.also).toEqual([]);
    expect(met(834, "Chapter VII", "Alec Cunningham")!.also).toEqual(["Mr. Alec Cunningham", "Mr. Alec"]);
    expect(met(834, "Chapter VII", "Mr. Cunningham")!.role).toContain("Alec is his son");

    const { container } = render(<BookPage book={bookOf(599)} books={[bookOf(599)]} />);
    enhance();
    const select = container.querySelector("[data-upto]")!;
    const cards = () => [...container.querySelectorAll("[data-view] .lb-person")];
    const roleOf = (name: string) =>
      cards().filter(c => c.querySelector("h4")!.textContent === name).map(c => c.querySelector(".lb-person-role")?.textContent);
    const upTo = (label: string) =>
      fireEvent.change(select, { target: { value: String(bookOf(599).cast.findIndex(s => s.label === label)) } });
    upTo("Chapter I");
    expect(roleOf("Miss Pinkerton")).toHaveLength(1);
    expect(roleOf("Jemima")).toHaveLength(1);
    expect(roleOf("Miss Briggs")).toEqual(["One of Amelia’s schoolfellows."]);
    upTo("Chapter XI");
    expect(roleOf("Miss Briggs")).toEqual([expect.stringContaining("Miss Crawley’s companion")]);
  });

  // Catches: one person listed again under another form of address, words that aren't people, a
  // card quoting a line about the man's father, and a name shown before the chapter that gives it.
  test("Jane Eyre lists each person once, and no one's later name early", () => {
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    const book = BOOKS.find(b => b.pg === 1260)!;
    const met = (label: string, name: string) =>
      book.cast.find(s => s.label === label)!.people.find(p => p.name === name);
    expect(met("Chapter I", "John Reed")!.also).toEqual(["Master John"]);
    expect(met("Chapter III", "Mrs. Reed")!.also).toEqual(["Aunt Reed", "Missis"]);
    expect(met("Chapter X", "Bessie")!.also).toEqual(["Mrs. Leaven"]);
    expect(met("Chapter XVI", "Lord Ingram")!.line).not.toContain("Old Lord Ingram");
    expect(met("Chapter XXIX", "Mr. Rivers")!.line).not.toContain("Old Mr. Rivers");
    expect(met("Chapter XXIX", "Mary Rivers")!.role).toContain("St. John");
    const names = book.cast.flatMap(s => s.people.filter(p => !p.updates).map(p => p.name));
    expect(new Set(names).size).toBe(names.length);
    for (const gone of ["Master Reed", "Mr. John", "Missis", "Aunt Reed", "Miss Jane", "Miss Adèle", "Tedo", "Janet",
      "Madam Mope", "Lord Himself", "Hope", "Lamb", "Hindostanee", "Queen Boadicea"]) expect(names).not.toContain(gone);
    // The old card "Mary Ingram" came back whenever a later chapter said Mary Rivers.
    expect(names).not.toContain("Mary Ingram");
    const before = (label: string) =>
      JSON.stringify(book.cast.slice(0, book.cast.findIndex(s => s.label === label)).map(s => s.people));
    for (const [label, later] of [["Chapter X", /Leaven/], ["Chapter XIII", /Edward|Rowland/], ["Chapter XXIV", /John Eyre/],
      ["Chapter XXVI", /Bertha|Mrs\. Rochester/], ["Chapter XXIX", /Rivers|Elliott/], ["Chapter XXXI", /Rosamond/]] as const) {
      expect(before(label), label).not.toMatch(later);
    }

    const { container } = render(<BookPage book={book} books={[book]} />);
    enhance();
    const select = container.querySelector("[data-upto]")!;
    const cardsOf = (name: string) =>
      [...container.querySelectorAll("[data-view] .lb-person")].filter(c => c.querySelector("h4")!.textContent === name);
    const upTo = (label: string) =>
      fireEvent.change(select, { target: { value: String(book.cast.findIndex(s => s.label === label)) } });
    upTo("Chapter IX");
    expect(cardsOf("Bessie")).toHaveLength(1);
    expect(cardsOf("Bessie")[0].textContent).not.toContain("Leaven");
    upTo("Chapter X");
    expect(cardsOf("Bessie")).toHaveLength(1);
    expect(cardsOf("Bessie")[0].textContent).toContain("Also called Mrs. Leaven");
    upTo("Chapter XXXVIII");
    for (const name of ["Mrs. Reed", "John Reed", "Mr. Rochester", "Jane Eyre", "Miss Oliver"]) expect(cardsOf(name), name).toHaveLength(1);
  });

  // Catches: one person listed again under a patronymic, nickname or surname, words that aren't
  // people, one woman's card quoting another of her name, and a name shown before its chapter.
  test("The Brothers Karamazov lists each person once, and no one's later name early", () => {
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    const book = BOOKS.find(b => b.pg === 28054)!;
    const section = (chapter: number) => book.cast.find(s => s.chapter === chapter)!;
    const met = (chapter: number, name: string) => section(chapter).people.find(p => p.name === name);
    expect(met(2, "Mitya")!.also).toEqual(["Dmitri Fyodorovitch", "Dmitri"]);
    expect(met(4, "Alyosha")!.also).toEqual(["Alexey Fyodorovitch Karamazov", "Alexey"]);
    expect(met(23, "Grushenka")!.also).toEqual(["Agrafena Alexandrovna"]);
    expect(met(15, "Lizaveta")!.line).not.toContain("babe");
    const names = book.cast.flatMap(s => s.people.filter(p => !p.updates).map(p => p.name));
    expect(new Set(names).size).toBe(names.length);
    for (const gone of ["Dmitri Fyodorovitch", "Dmitri Karamazov", "Alexey Fyodorovitch", "Katya", "Agrafena Alexandrovna",
      "Krassotkin", "Mr. Perhotin", "Mr. Tchernomazov", "Moscow", "Troy", "Thou", "Jew", "Jesuit", "Napoleon"]) expect(names).not.toContain(gone);
    const before = (chapter: number) =>
      JSON.stringify(book.cast.filter(s => s.chapter < chapter).map(s => s.people));
    for (const [chapter, later] of [[23, /Agrafena/], [50, /Perhotin/], [61, /Mussyalovitch/], [63, /Kolya/], [81, /Svyetlov/]] as const) {
      expect(before(chapter), String(chapter)).not.toMatch(later);
    }
    // The saint, the shop's customer and Madame Krassotkin's servant share a name with an earlier card.
    for (const chapter of [48, 50, 54]) expect(section(chapter).mentions).not.toContain("Varvara");
    expect(section(64).mentions).toEqual(["Kolya", "Madame Krassotkin"]);
    expect(section(28).mentions).toContain("Mitya");

    const { container } = render(<BookPage book={book} books={[book]} />);
    enhance();
    const select = container.querySelector("[data-upto]")!;
    const cardsOf = (name: string) =>
      [...container.querySelectorAll("[data-view] .lb-person")].filter(c => c.querySelector("h4")!.textContent === name);
    const upTo = (chapter: number) =>
      fireEvent.change(select, { target: { value: String(book.cast.findIndex(s => s.chapter === chapter)) } });
    upTo(22);
    expect(cardsOf("Grushenka")).toHaveLength(1);
    expect(cardsOf("Grushenka")[0].textContent).not.toContain("Agrafena");
    upTo(23);
    expect(cardsOf("Grushenka")).toHaveLength(1);
    expect(cardsOf("Grushenka")[0].textContent).toContain("Also called Agrafena Alexandrovna");
    upTo(96);
    expect(container.querySelectorAll("[data-view] .lb-person")).toHaveLength(76);
    for (const name of ["Mitya", "Alyosha", "Ivan Fyodorovitch", "Grushenka", "Smerdyakov", "Pyotr Ilyitch"]) expect(cardsOf(name), name).toHaveLength(1);
  });

  // Catches: one person listed again under a title, nickname or first name, words that aren't
  // people, a later namesake filed under an earlier card, and a name shown before its episode.
  test("Ulysses lists each person once, and no one's later name early", () => {
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    const book = BOOKS.find(b => b.pg === 4300)!;
    const section = (chapter: number) => book.cast.find(s => s.chapter === chapter)!;
    const met = (chapter: number, name: string) => section(chapter).people.find(p => p.name === name);
    expect(met(1, "Buck Mulligan")!.also).toEqual(["Mulligan", "Malachi"]);
    expect(met(1, "Stephen Dedalus")).toBeTruthy();
    expect(met(4, "Mr Bloom")!.also).not.toContain("Henry Flower");
    expect(met(5, "Mr Bloom")!.also).toContain("Henry Flower");
    expect(met(4, "Molly")!.also).toEqual(["Marion", "Mrs Marion Bloom"]);
    expect(met(13, "Tommy Caffrey")!.line).toContain("twins");
    expect(met(18, "Gardner")!.line).toContain("lieut");
    const names = book.cast.flatMap(s => s.people.filter(p => !p.updates).map(p => p.name));
    expect(new Set(names).size).toBe(names.length);
    for (const gone of ["Mr Leopold Bloom", "Dr Bloom", "Sir Leopold", "Henry Flower", "Mrs Bloom", "Mr Mulligan", "Malachi",
      "Mr Dedalus", "Mr Stephen", "Douce", "Joe", "Hamlet", "Shakespeare", "Greeks", "Oxford", "Yorkshire", "Helys"]) expect(names).not.toContain(gone);
    const before = (chapter: number) =>
      JSON.stringify(book.cast.filter(s => s.chapter < chapter).map(s => s.people));
    for (const [chapter, later] of [[5, /Henry Flower/], [6, /Goulding/], [11, /Clifford|Lydia|Mina/], [12, /Joe|Jack/],
      [15, /Tweedy|Bella/], [17, /Millicent|Virag \(/]] as const) {
      expect(before(chapter), String(chapter)).not.toMatch(later);
    }
    // Later a lord, a street and Florry share Talbot's name; Cochrane's is a ginger ale, Grogan's a shop.
    for (const chapter of [10, 14, 15, 16, 17]) expect(section(chapter).mentions).not.toContain("Talbot");
    for (const chapter of [5, 11]) expect(section(chapter).mentions).not.toContain("Cochrane");
    expect(section(10).mentions).not.toContain("Grogan");
    // "Mr Dedalus" is Stephen in the library and his father in the carriage.
    expect(section(3).mentions).toContain("Stephen Dedalus");
    expect(section(9).mentions).toContain("Stephen Dedalus");

    const { container } = render(<BookPage book={book} books={[book]} />);
    enhance();
    const select = container.querySelector("[data-upto]")!;
    const cardsOf = (name: string) =>
      [...container.querySelectorAll("[data-view] .lb-person")].filter(c => c.querySelector("h4")!.textContent === name);
    const upTo = (chapter: number) =>
      fireEvent.change(select, { target: { value: String(book.cast.findIndex(s => s.chapter === chapter)) } });
    upTo(4);
    expect(cardsOf("Mr Bloom")).toHaveLength(1);
    expect(cardsOf("Mr Bloom")[0].textContent).not.toContain("Flower");
    upTo(5);
    expect(cardsOf("Mr Bloom")).toHaveLength(1);
    expect(cardsOf("Mr Bloom")[0].textContent).toContain("Henry Flower");
    upTo(18);
    expect(container.querySelectorAll("[data-view] .lb-person")).toHaveLength(153);
    for (const name of ["Mr Bloom", "Molly", "Milly", "Stephen Dedalus", "Buck Mulligan", "Blazes Boylan", "Hynes", "Martha"]) expect(cardsOf(name), name).toHaveLength(1);
  });

  // Catches: the sisters listed again under a full name, pet name or married name, Jo and her parents
  // missing, words that aren't people, a later namesake filed under an earlier card, and a marriage
  // given away before its chapter.
  test("Little Women lists each person once, and no one's married name early", () => {
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    const book = BOOKS.find(b => b.pg === 37106)!;
    const section = (chapter: number) => book.cast.find(s => s.chapter === chapter)!;
    const met = (chapter: number, name: string) => section(chapter).people.find(p => p.name === name);
    for (const name of ["Meg", "Jo", "Beth", "Amy", "Mrs. March", "Aunt March"]) expect(met(1, name), name).toBeTruthy();
    expect(met(4, "Mr. March")).toBeTruthy();
    expect(met(28, "Daisy")!.line).toContain("two Megs");
    const names = book.cast.flatMap(s => s.people.filter(p => !p.updates).map(p => p.name));
    expect(new Set(names).size).toBe(names.length);
    for (const gone of ["Margaret", "Miss Jo", "Miss Josephine", "Miss Elizabeth", "Marmee", "Mr. Ned", "Mrs. John Brooke", "John",
      "Aunt Carrol", "Flo", "Professor Bhaer", "Friedrich Bhaer", "Mrs. Bhaer", "Mrs. Laurence", "Aunt Dodo", "Washington",
      "Operatic Tragedy", "Hamlet", "Emperor", "Friend", "Uncle Tom"]) expect(names).not.toContain(gone);
    const before = (chapter: number) =>
      JSON.stringify(book.cast.filter(s => s.chapter < chapter).map(s => s.people));
    for (const [chapter, later] of [[13, /Teddy/], [20, /John/], [24, /Sallie Moffat/], [25, /Mrs\. Brooke/], [28, /Demi/],
      [33, /Bhaer/], [43, /Mrs\. Laurence/], [45, /Dodo/], [47, /Mrs\. Bhaer/]] as const) {
      expect(before(chapter), String(chapter)).not.toMatch(later);
    }
    // "Mrs. Moffat" is Annie's mother until Sallie marries Ned; Minna is later Mr. Bhaer's sister.
    expect(section(32).mentions).toContain("Mrs. Moffat");
    for (const chapter of [25, 28, 43]) expect(section(chapter).mentions).not.toContain("Mrs. Moffat");
    expect(section(46).mentions).not.toContain("Minna");
    expect(section(38).mentions).not.toContain("Kitty");

    const { container } = render(<BookPage book={book} books={[book]} />);
    enhance();
    const select = container.querySelector("[data-upto]")!;
    const cardsOf = (name: string) =>
      [...container.querySelectorAll("[data-view] .lb-person")].filter(c => c.querySelector("h4")!.textContent === name);
    const upTo = (chapter: number) =>
      fireEvent.change(select, { target: { value: String(book.cast.findIndex(s => s.chapter === chapter)) } });
    upTo(24);
    expect(cardsOf("Meg")).toHaveLength(1);
    expect(cardsOf("Meg")[0].textContent).not.toContain("Mrs. Brooke");
    upTo(25);
    expect(cardsOf("Meg")).toHaveLength(1);
    expect(cardsOf("Meg")[0].textContent).toContain("Also called Margaret, Mrs. Brooke");
    // Mr. March is home from chapter 22, and Mr. Brooke married from 25.
    expect(cardsOf("Mr. March")[0].textContent).toContain("home again from the army");
    expect(cardsOf("Mr. Brooke")[0].textContent).toContain("Meg’s husband");
    upTo(47);
    expect(container.querySelectorAll("[data-view] .lb-person")).toHaveLength(82);
    for (const name of ["Meg", "Jo", "Beth", "Amy", "Laurie", "Mr. Brooke", "Mr. Bhaer", "Mrs. March", "Daisy", "Demi"]) expect(cardsOf(name), name).toHaveLength(1);
  });

  test("every edition has its own reading question, a closed guide and a usable stopping point", () => {
    expect(new Set(BOOKS.map(b => b.readingQuestion)).size).toBe(BOOKS.length);
    for (const book of BOOKS) {
      const html = files[`library/${book.slug}.html`];
      expect(book.readingQuestion, book.slug).toBeTruthy();
      expect(html).toContain("data-guarded");
      expect(html).toContain("A question for your book club");
      expect(book.cast.length).toBe(book.chapters);
      expect(new Set(book.cast.map(s => s.label)).size).toBe(book.cast.length);
      expect(book.cast.every(s => s.words && s.words > 0 && (s.passages?.length ?? 0) <= 3)).toBe(true);
      expect(book.cast.every(s => s.recap || s.passages?.length), book.slug).toBe(true);
    }
  });

  test("the printed order survives contents, omitted final chapters, short chapters and publisher notes", () => {
    for (const [pg, count] of [[12, 12], [43, 10], [135, 365], [65238, 31], [18857, 44], [50603, 71], [4300, 18], [1524, 20]]) {
      expect(BOOKS.find(b => b.pg === pg)?.cast, String(pg)).toHaveLength(count);
    }
    const first = BOOKS.find(b => b.pg === 65238)!.cast[0];
    expect(first.label).toBe("Chapter 1");
    expect(first.people.map(p => p.name)).not.toContain("King Victor");
  });

  test("a saved ordinal from a superseded edition cannot unlock passages or names", () => {
    const book = BOOKS.find(b => b.pg === 1524)!;
    localStorage.setItem("mothli.whoswho." + book.slug, "chapter-20");
    const { container } = render(<BookPage book={book} books={[book]} />);
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    enhance();
    const select = container.querySelector<HTMLSelectElement>("[data-upto]")!;
    const view = container.querySelector("[data-view]")!;
    expect(select.value).toBe("-1");
    expect(view.textContent).toBe("");
    fireEvent.change(select, { target: { value: "3" } });
    expect(view.textContent).toContain("Names mentioned again");
    expect(view.textContent).toContain("Horatio");
    expect(view.textContent).not.toContain("Ophelia’s grave");
    fireEvent.change(select, { target: { value: "-1" } });
    expect(view.textContent).toBe("");
  });

  test("the complete short story is opt-in too", () => {
    const book = BOOKS.find(b => b.pg === 60976)!;
    const { container } = render(<BookPage book={book} books={[book]} />);
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    enhance();
    expect(container.querySelector("[data-view]")!.textContent).toBe("");
    fireEvent.click(container.querySelector("[data-open-cast]")!);
    expect(container.querySelector("[data-view] .lb-recap:not([open])")?.textContent).toContain("bowlers");
  });

  test("with the script, only people met by the chosen chapter are shown, newest first", () => {
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    const { container } = render(<BookPage book={THREE} books={[THREE]} />);
    enhance();
    const names = () => [...container.querySelectorAll("[data-view] .lb-person-name")].map((name) => name.textContent);
    const select = container.querySelector<HTMLSelectElement>("[data-upto]")!;
    expect(container.querySelector("[data-picker]")!.hasAttribute("hidden")).toBe(false);
    expect(container.querySelector("[data-chapters]")!.hasAttribute("hidden")).toBe(true);
    expect(names()).toEqual(["Mr. Hale"]);
    expect(container.querySelector("[data-count]")!.textContent).toBe("1 person so far");
    expect(container.querySelector("[data-locked-title]")!.textContent).toBe("Everything after Chapter I is hidden, so nothing is spoiled.");
    expect(container.querySelector<HTMLButtonElement>("[data-step='-1']")!.disabled).toBe(true);

    fireEvent.change(select, { target: { value: "1" } });
    expect(names()).toEqual(["Nora", "Mr. Hale"]);
    expect(container.querySelector("[data-view] .lb-group--new h3")!.textContent).toBe("New by the end of Chapter IV");
    expect(container.querySelector("[data-view]")!.textContent).not.toContain("Captain Vane");
    expect(localStorage.getItem("mothli.whoswho.three-chapters")).toBe("chapter-4");

    fireEvent.click(container.querySelector("[data-further]")!);
    expect(names()).toEqual(["Captain Vane", "Nora", "Mr. Hale"]);
    expect(container.querySelector("[data-locked]")!.hasAttribute("hidden")).toBe(true);
    expect(container.querySelector("[data-count]")!.textContent).toBe("3 people so far, the whole cast");

    fireEvent.click(container.querySelector("[data-step='-1']")!);
    fireEvent.click(container.querySelector("[data-step='-1']")!);
    expect(names()).toEqual(["Mr. Hale"]);
  });

  test("it remembers the chapter for the book, and finds a name among those shown only", () => {
    localStorage.setItem("mothli.whoswho.three-chapters", "chapter-4");
    const { container } = render(<BookPage book={THREE} books={[THREE]} />);
    enhance();
    expect(container.querySelector<HTMLSelectElement>("[data-upto]")!.value).toBe("1");
    const find = container.querySelector<HTMLInputElement>("[data-find]")!;
    fireEvent.input(find, { target: { value: "hale" } });
    const shown = [...container.querySelectorAll("[data-view] .lb-person")].filter((card) => !card.hasAttribute("hidden"));
    expect(shown.map((card) => card.querySelector("h4")!.textContent)).toEqual(["Mr. Hale"]);
    fireEvent.input(find, { target: { value: "vane" } });
    expect(container.querySelector(".lb-nobody")!.textContent).toBe("No one called “vane” yet, up to Chapter IV. They may not have appeared by then.");
    expect(container.querySelector("[data-view]")!.textContent).not.toContain("Captain Vane");
  });

  // Catches: a link to a later chapter (shared, or a search result's jump to #chapter-N) showing
  // people the reader hasn't met, or overwriting where they really are.
  test("a link to a chapter never shows more than the reader has chosen, nor moves their place", () => {
    history.replaceState(null, "", "#chapter-7");
    const { container } = render(<BookPage book={THREE} books={[THREE]} />);
    enhance();
    const names = () => [...container.querySelectorAll("[data-view] .lb-person-name")].map((name) => name.textContent);
    expect(names()).toEqual(["Mr. Hale"]);
    expect(localStorage.getItem("mothli.whoswho.three-chapters")).toBeNull();
    cleanup();
    localStorage.setItem("mothli.whoswho.three-chapters", "chapter-4");
    history.replaceState(null, "", "#chapter-1");
    const again = render(<BookPage book={THREE} books={[THREE]} />);
    enhance();
    expect(again.container.querySelector<HTMLSelectElement>("[data-upto]")!.value).toBe("0");
    expect(localStorage.getItem("mothli.whoswho.three-chapters")).toBe("chapter-4");
    history.replaceState(null, "", "#");
  });

  test("the full recaps filter only includes editions with questions at every stop", () => {
    const sample = BOOKS.filter(book => [11, 1342, 1524, 345, 69087, 84].includes(book.pg));
    const { container } = render(<LibraryPage books={sample} />);
    enhance();
    fireEvent.click(container.querySelector("[data-filter='recaps']")!);
    const visible = [...container.querySelectorAll("[data-books] > li:not([hidden]) a")];
    expect(visible.map(a => a.getAttribute("href"))).toEqual(
      sample.filter(book => [11, 1342, 1524, 345, 69087].includes(book.pg)).map(bookPath));
  });

  test("surprise me chooses from matching books, skips repeats and clears stale suggestions", () => {
    const { container } = render(<LibraryPage books={[BOOK, PLAY]} />);
    enhance();
    const button = container.querySelector<HTMLButtonElement>("[data-pick]")!;
    const result = container.querySelector<HTMLElement>("[data-recommendation]")!;
    const suggestion = () => result.querySelector("a")!.getAttribute("href");
    fireEvent.click(button);
    const first = suggestion();
    fireEvent.click(button);
    expect(suggestion()).not.toBe(first);
    fireEvent.click(container.querySelector("[data-filter='play']")!);
    expect(result.hidden).toBe(true);
    fireEvent.click(button);
    expect(suggestion()).toBe(bookPath(PLAY));
    fireEvent.click(container.querySelector("[data-dismiss]")!);
    expect(document.activeElement).toBe(button);
    fireEvent.input(container.querySelector("[data-find]")!, { target: { value: "absent" } });
    expect(button.disabled).toBe(true);
    fireEvent.click(container.querySelector("[data-reset]")!);
    expect(button.disabled).toBe(false);
    expect(container.querySelector("[data-shown]")!.textContent).toBe("2 books");
  });

  test("the index's finder narrows the books by words and by kind", () => {
    const { container } = render(<LibraryPage books={[BOOK, PLAY]} />);
    enhance();
    const visible = () => [...container.querySelectorAll("[data-books] > li")].filter((item) => !item.hasAttribute("hidden")).length;
    expect(visible()).toBe(2);
    fireEvent.click(container.querySelector("[data-filter='play']")!);
    expect(visible()).toBe(1);
    expect(container.querySelector("[data-shown]")!.textContent).toBe("1 of 2 books");
    fireEvent.click(container.querySelector("[data-filter='all']")!);
    fireEvent.input(container.querySelector("[data-find]")!, { target: { value: "ruritania" } });
    expect(visible()).toBe(1);
  });
});
