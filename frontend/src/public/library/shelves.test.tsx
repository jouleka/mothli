/** The free library's author and collection pages as written out at build time (guides/render.tsx,
 * shelfFiles): each a plain page of its own, under /library where the proxy serves them, with its
 * own title, description, absolute address and structured data; nothing that runs; links that lead
 * somewhere real; every book page linking to its author and its lists; and every page in the
 * sitemap and llms.txt. */
import { render } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { axeAA } from "../../test-a11y";
import { GUIDES, guideFiles, libraryFiles, llmsText, shelfFiles, sitemap } from "../guides/render";
import { SECTION_PATHS } from "../guides/model";
import { PAGE_PATHS } from "../pages";
import { BOOKS, LIBRARY_PATH, bookPath, type Book } from "./model";
import {
  AUTHORS, AUTHORS_PATH, COLLECTIONS, COLLECTIONS_PATH, COLLECTION_RULES, MIN_COLLECTION, authorDescription, authorPath,
  authorSearchTitle, authorsOf, authorsWithPages, checkShelves, collectionDescription, collectionPath, collectionsOf,
  lifeYears, summaryLine, surname, type Author,
} from "./shelves";
import { AuthorPage, AuthorsPage, Byline, CollectionPage, CollectionsPage, contemporaries } from "./ShelfPages";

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

/** Books made up for the tests: one author with two, a book written by two people, and a book
 * with no catalogue record. */
const make = (slug: string, rank: number, extra: Partial<Book>): Book => ({
  slug, rank, built: "2026-11-30", pg: 90000 + rank, title: slug, short: slug, author: "", blurb: `"${slug}" by Somebody is a novel published in 1850. It follows a young clerk who arrives in a strange town.`,
  genres: ["Mystery & crime"], minutes: 200, chapters: 12, cover: false,
  cast: [{ chapter: 1, label: "Chapter 1", people: [{ name: "Ann", also: [], line: "Ann came.", from: 1, from_label: "Chapter 1" }] }],
  ...extra,
});
const ADA = { name: "Ada Example", born: 1801, died: 1860, gutenberg: 1 };
const BEA = { name: "Bea Example", born: 1840, died: 1901, gutenberg: 2 };
const CAL = { name: "Cal Example", born: 1910, died: null, gutenberg: 3 };
const FIXTURE = [
  make("first", 1, { author: "Ada Example", authors: [ADA] }),
  make("second", 2, { author: "Ada Example, Bea Example", authors: [ADA, BEA] }),
  make("third", 3, { author: "Ada Example", authors: [ADA] }),
  make("fourth", 4, { author: "Bea Example", authors: [BEA] }),
  make("fifth", 5, { author: "Cal Example", authors: [CAL] }),
  make("sixth", 6, { author: "Unrecorded" }),
];

const shelves = shelfFiles(SHELL);
const books = libraryFiles(SHELL);
const guides = guideFiles(SHELL);
const ALL = { ...guides, ...books, ...shelves };
const KNOWN = new Set<string>([
  PLANS, ...EDITIONS.map(planPath),
  "/", "/#demo", "/#pricing", ...Object.values(PAGE_PATHS), ...Object.values(SECTION_PATHS), ...GUIDES.map((guide) => guide.path),
  LIBRARY_PATH, ...BOOKS.map(bookPath), AUTHORS_PATH, ...authorsWithPages().map(authorPath), COLLECTIONS_PATH,
  ...COLLECTIONS.map(collectionPath),
]);
const head = (document: string, pattern: RegExp) => pattern.exec(document)?.[1];
const structured = (document: string) =>
  [...document.matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/g)].map(([, json]) => JSON.parse(json));
const fromSite = (url: string) => url.replace(/^https:\/\/mothli\.com/, "");

describe("the author and collection pages written out", () => {
  test("there are authors with pages and collections worth a page, and the data keeps its rules", () => {
    expect(authorsWithPages().length).toBeGreaterThan(0);
    expect(COLLECTIONS.length).toBeGreaterThanOrEqual(6);
    for (const collection of COLLECTIONS) expect(collection.books.length, collection.slug).toBeGreaterThanOrEqual(MIN_COLLECTION);
    expect(() => checkShelves()).not.toThrow();
  });

  // Catches: a page not written, or written somewhere the proxy doesn't look (Caddyfile
  // `@content` covers /library/*, `rewrite @content {path}.html`).
  test("every author with a page, every collection and both indexes is a file under library/", () => {
    expect(Object.keys(shelves).sort()).toEqual([
      ...authorsWithPages().map((author) => `library/authors/${author.slug}.html`),
      ...COLLECTIONS.map((collection) => `library/collections/${collection.slug}.html`),
      "library/authors.html", "library/collections.html",
    ].sort());
  });

  test("no script runs on them, and they keep the app's look", () => {
    for (const [name, document] of Object.entries(shelves)) {
      expect(document, name).not.toMatch(/<script(?![^>]*(application\/ld\+json|src=\"\/site(-[a-z]+)?\.js\"))/);
      expect(document, name).toContain('<link rel="stylesheet" crossorigin href="/assets/index-abc.css">');
    }
  });

  // Catches: two pages competing for one search, anywhere on the site; a title or description too
  // long to show; a relative canonical address.
  test("every page on the site has its own title and description, and these fit search results", () => {
    const titles = new Map<string, string>();
    const descriptions = new Map<string, string>();
    for (const [name, document] of Object.entries(ALL)) {
      const title = head(document, /<title>([^<]+)<\/title>/)!;
      const description = head(document, /<meta name="description" content="([^"]+)"/)!;
      expect(titles.get(title), `${name} and ${titles.get(title)} share "${title}"`).toBeUndefined();
      expect(descriptions.get(description), `${name} and ${descriptions.get(description)} share a description`).toBeUndefined();
      titles.set(title, name);
      descriptions.set(description, name);
    }
    for (const [name, document] of Object.entries(shelves)) {
      const path = `/${name.replace(/\.html$/, "")}`;
      const title = head(document, /<title>([^<]+)<\/title>/)!.replace(/&[a-z]+;/g, "x");
      expect(title.replace(/ · Mothli$/, "").length, name).toBeLessThanOrEqual(65);
      expect(head(document, /<meta name="description" content="([^"]+)"/)!.replace(/&[a-z]+;/g, "x").length, name).toBeLessThanOrEqual(160);
      expect(document).toContain(`<link rel="canonical" href="https://mothli.com${path}" />`);
      expect(document.match(/<h1>/g), name).toHaveLength(1);
    }
  });

  test("readers can choose a book on the shelf by mood and reading time", () => {
    for (const path of ["authors/agatha-christie", "authors/alexandre-dumas", "collections/gothic-horror-classics"]) {
      const page = new DOMParser().parseFromString(shelves["library/" + path + ".html"], "text/html");
      const picks = [...page.querySelectorAll(".lb-picks li")];
      expect(picks.length).toBeGreaterThanOrEqual(2);
      for (const pick of picks) {
        const href = pick.querySelector("a")!.getAttribute("href");
        expect(page.querySelector('.lb-entry a[href="' + href + '"]')).toBeTruthy();
        expect(pick.querySelector("span")!.textContent).toMatch(/hour|minute/);
      }
      expect(sitemap()).toContain("<loc>https://mothli.com/library/" + path + "</loc><lastmod>" + (path.startsWith("authors/") ? "2026-12-14" : "2026-12-13"));
    }
  });

  test("an author page names the person, their years and their books, for search engines too", () => {
    for (const author of authorsWithPages()) {
      const document = shelves[`library/authors/${author.slug}.html`];
      const [person, list, crumbs] = structured(document);
      expect(person["@type"]).toBe("Person");
      expect(person.name).toBe(author.name);
      if (author.born !== null && author.born > 0) expect(person.birthDate).toBe(String(author.born));
      if (author.died !== null && author.died > 0) expect(person.deathDate).toBe(String(author.died));
      expect(list["@type"]).toBe("ItemList");
      expect(list.itemListElement.map((item: { url: string }) => fromSite(item.url))).toEqual(author.books.map(bookPath));
      expect(crumbs["@type"]).toBe("BreadcrumbList");
      expect(crumbs.itemListElement.map((item: { item: string }) => fromSite(item.item))).toEqual(["/", LIBRARY_PATH, AUTHORS_PATH, authorPath(author)]);
      for (const book of author.books) expect(document, author.slug).toContain(`href="${bookPath(book)}"`);
      const years = lifeYears(author);
      if (years) expect(document).toContain(years);
    }
  });

  test("a collection page lists its books, for search engines too", () => {
    for (const collection of COLLECTIONS) {
      const document = shelves[`library/collections/${collection.slug}.html`];
      const [crumbs, page] = structured(document);
      expect(crumbs["@type"]).toBe("BreadcrumbList");
      expect(page["@type"]).toBe("CollectionPage");
      expect(page.url).toBe(`https://mothli.com${collectionPath(collection)}`);
      expect(page.mainEntity["@type"]).toBe("ItemList");
      expect(page.mainEntity.numberOfItems).toBe(collection.books.length);
      expect(page.mainEntity.itemListElement.map((item: { url: string }) => fromSite(item.url))).toEqual(collection.books.map(bookPath));
      for (const book of collection.books) expect(document, collection.slug).toContain(`href="${bookPath(book)}"`);
    }
  });

  // Catches: an address in the structured data or the page that leads nowhere.
  test("every link and every address in the structured data leads to a page that exists", () => {
    for (const [name, document] of Object.entries({ ...books, ...shelves })) {
      const body = document.split("<body>")[1];
      for (const [, href] of body.matchAll(/href="([^"]+)"/g)) {
        if (href.startsWith("#")) {
          expect(body, `${name}: ${href}`).toContain(`id="${href.slice(1)}"`);
          continue;
        }
        if (/^https?:\/\//.test(href) || href.startsWith("/?library=1&amp;q=")) continue;
        expect(KNOWN.has(href), `${name} links to ${href}`).toBe(true);
      }
      for (const data of structured(document)) {
        for (const [, url] of JSON.stringify(data).matchAll(/"(https:\/\/mothli\.com[^"#]*)"/g)) {
          const path = fromSite(url);
          if (path.startsWith("/?") || path.startsWith("/book-covers/") || path === "/mothli-card.png?v=2") continue;
          expect(KNOWN.has(path), `${name}'s structured data names ${url}`).toBe(true);
        }
      }
    }
  });
});

describe("the links that lead to them", () => {
  test("every book page links to its author's page and to each list it is in", () => {
    for (const author of authorsWithPages()) {
      for (const book of author.books) expect(books[`library/${book.slug}.html`], book.slug).toContain(`href="${authorPath(author)}"`);
    }
    for (const collection of COLLECTIONS) {
      for (const book of collection.books) expect(books[`library/${book.slug}.html`], book.slug).toContain(`href="${collectionPath(collection)}"`);
    }
  });

  test("the library's index and the free-classics guide lead to every collection and the authors", () => {
    const index = books["library.html"];
    const guide = guides["guides/free-classic-books-online.html"];
    for (const document of [index, guide]) {
      expect(document).toContain(`href="${AUTHORS_PATH}"`);
      for (const collection of COLLECTIONS) expect(document).toContain(`href="${collectionPath(collection)}"`);
    }
  });

  test("the authors index lists everyone, with a page or straight to their one book", () => {
    const index = shelves["library/authors.html"];
    for (const author of AUTHORS) {
      expect(index, author.name).toContain(`href="${author.books.length >= 2 ? authorPath(author) : bookPath(author.books[0])}"`);
    }
  });
});

describe("the rules behind them", () => {
  test("an author is everyone a book's catalogue record names, and only those with two books get a page", () => {
    const authors = authorsOf(FIXTURE);
    expect(authors.map((author) => [author.name, author.books.map((book) => book.slug)])).toEqual([
      ["Ada Example", ["first", "second", "third"]],
      ["Bea Example", ["second", "fourth"]],
      ["Cal Example", ["fifth"]],
    ]);
    expect(authorsWithPages(authors).map((author) => author.slug)).toEqual(["ada-example", "bea-example"]);
  });

  test("an author's years are only what the catalogue records", () => {
    expect(lifeYears(ADA)).toBe("1801–1860");
    expect(lifeYears(CAL)).toBe("born 1910");
    expect(lifeYears({ born: null, died: 1745 })).toBe("died 1745");
    expect(lifeYears({ born: -750, died: null })).toBe("born 750 BC");
    expect(lifeYears({ born: null, died: null })).toBeNull();
    expect(surname("Alexandre Dumas, fils")).toBe("Dumas");
  });

  test("writers of the same time are those whose lives overlapped", () => {
    const authors = authorsOf(FIXTURE);
    const [ada, bea] = authors;
    expect(contemporaries(ada, authors)).toEqual([bea]);
    expect(contemporaries(authors[2], authors)).toEqual([]); // no death year: no claim
  });

  test("a collection is only written with enough books, in its own order", () => {
    const rule = { ...COLLECTION_RULES[1], test: (book: Book) => book.genres.includes("Mystery & crime") };
    expect(collectionsOf(FIXTURE, [rule])[0].books.map((book) => book.slug)).toEqual(["first", "second", "third", "fourth", "fifth", "sixth"]);
    expect(collectionsOf(FIXTURE.slice(0, 5), [rule])).toEqual([]);
    const shortest = { ...rule, order: (a: Book, b: Book) => (a.minutes ?? 0) - (b.minutes ?? 0) };
    const timed = FIXTURE.map((book, index) => ({ ...book, minutes: 600 - index }));
    expect(collectionsOf(timed, [shortest])[0].books[0].slug).toBe("sixth");
  });

  test("a book's line in a list is from its summary, past the 'X by Y is a novel' opening", () => {
    expect(summaryLine(FIXTURE[0])).toBe("It follows a young clerk who arrives in a strange town.");
    expect(summaryLine({ ...FIXTURE[0], blurb: "A clerk arrives in a strange town. Nobody there will say why." })).toBe("A clerk arrives in a strange town.");
    expect(summaryLine({ ...FIXTURE[0], blurb: "\"Whose Body? A Novel\" by Dorothy L. Sayers is a mystery novel published in 1923." }))
      .toBe("A mystery novel published in 1923.");
    // Catches: a line cut short at "Dr." or an initial, and a summary that was cut off after "Dr.".
    expect(summaryLine({ ...FIXTURE[0], blurb: "\"The Strange Case of Dr. Jekyll and Mr. Hyde\" by Robert Louis Stevenson is a novella published in 1886. It follows Mr. Utterson, a London lawyer. He worries." }))
      .toBe("It follows Mr. Utterson, a London lawyer.");
    expect(summaryLine({ ...FIXTURE[0], blurb: "A story by H. G. Wells about a man who comes to a village. It is winter." }))
      .toBe("A story by H. G. Wells about a man who comes to a village.");
    expect(summaryLine({ ...FIXTURE[0], blurb: "\"Jekyll\" by R. L. Stevenson is a novella published in 1886. A lawyer looks into strange happenings around his old friend Dr." }))
      .toBe("A lawyer looks into strange happenings around his old friend…");
  });

  test("titles and descriptions fit search results, however long the name", () => {
    const authors = authorsOf(FIXTURE);
    expect(authorSearchTitle(authors[0])).toBe("Ada Example Books: Read Free Online, with Who’s Who by Chapter");
    const long: Author = { ...authors[0], name: "Maria Theresa Philippina Walburga Example-Somebody von Langenname" };
    expect(authorSearchTitle(long).length).toBeLessThanOrEqual(65);
    expect(authorDescription(long).length).toBeLessThanOrEqual(160);
    expect(authorDescription(authors[0])).toBe("Read three books by Ada Example free online: first, second and third. Each with a who’s who by chapter and no spoilers.");
    for (const collection of COLLECTIONS) expect(collectionDescription(collection)).not.toMatch(/[{}]/);
  });

  test("a bad author or collection fails the build", () => {
    const authors = authorsOf(FIXTURE);
    expect(() => checkShelves([...authors, { ...authors[0] }], [], FIXTURE)).toThrow(/two authors/);
    expect(() => checkShelves(authors, [], [...FIXTURE, make("authors", 9, {})])).toThrow(/taken by an index/);
    const few = { ...COLLECTION_RULES[0], books: FIXTURE.slice(0, 2) };
    expect(() => checkShelves(authors, [few], FIXTURE)).toThrow(/fewer than/);
  });

  test("a book page's byline links each author to their page, with their years", () => {
    const authors = authorsOf(FIXTURE);
    const both = render(<Byline book={FIXTURE[1]} authors={authors} />);
    expect(both.container.textContent).toBe("by Ada Example (1801–1860) and Bea Example (1840–1901)");
    expect([...both.container.querySelectorAll("a")].map((link) => link.getAttribute("href")))
      .toEqual(["/library/authors/ada-example", "/library/authors/bea-example"]);
    both.unmount();
    const alone = render(<Byline book={FIXTURE[4]} authors={authors} />);
    expect(alone.container.textContent).toBe("by Cal Example (born 1910)");
    expect(alone.container.querySelector("a")).toBeNull(); // one book: no page of their own
    alone.unmount();
    const unrecorded = render(<Byline book={FIXTURE[5]} authors={authors} />);
    expect(unrecorded.container.textContent).toBe("by Unrecorded");
    unrecorded.unmount();
  });
});

describe("what crawlers and assistants read", () => {
  test("the sitemap lists every author page and collection", () => {
    const xml = sitemap();
    for (const path of [AUTHORS_PATH, COLLECTIONS_PATH, ...authorsWithPages().map(authorPath), ...COLLECTIONS.map(collectionPath)]) {
      expect(xml).toContain(`<loc>https://mothli.com${path}</loc>`);
    }
  });

  test("llms.txt points to every author page and collection", () => {
    const text = llmsText();
    for (const path of [AUTHORS_PATH, COLLECTIONS_PATH, ...authorsWithPages().map(authorPath), ...COLLECTIONS.map(collectionPath)]) {
      expect(text).toContain(`(https://mothli.com${path})`);
    }
  });
});

// axe over a whole page with hundreds of links takes several seconds in jsdom, past vitest's
// default 5 s on a slow CI runner.
const AXE_TIMEOUT = 30_000;

describe("as people read them", () => {
  test("an author page, a collection and both indexes meet WCAG 2.1 AA", async () => {
    const pages = [
      <AuthorPage key="a" author={authorsWithPages()[0]} />,
      <AuthorsPage key="b" />,
      <CollectionPage key="c" collection={COLLECTIONS[0]} />,
      <CollectionsPage key="d" />,
    ];
    for (const page of pages) {
      const { container, unmount } = render(page);
      expect(await axeAA(container)).toHaveNoViolations();
      unmount();
    }
  }, AXE_TIMEOUT);
});
