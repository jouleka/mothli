/** The guides and comparisons written out at build time (scripts/prerender.mjs), with the files
 * search engines and assistants read about the whole site:
 *
 * - each guide, comparison and section index as a plain HTML file under dist/ (`/compare/x` is
 *   `compare/x.html`), served as it is by the proxy (deploy/Caddyfile, `@content`): the built
 *   index.html's head and stylesheet, without the app's script, so nothing runs on them;
 * - the free library's book pages and their index (library/model.ts), the same way: `/library/x`
 *   is `library/x.html`;
 * - its author and collection pages and their indexes (library/shelves.ts), under /library too:
 *   `/library/authors/x` is `library/authors/x.html`;
 * - sitemap.xml: every public address;
 * - robots.txt: everything public may be read, the API not, and where the sitemap is;
 * - llms.txt: what Mothli is and where to read more, for AI assistants (llmstxt.org). */
import { renderToStaticMarkup } from "react-dom/server";
import { PAGE_PATHS } from "../pages";
import { TITLES } from "../PublicPage";
import {
  FRONT_DESCRIPTION, SITE_ORIGIN, absolute, bookStructuredData, breadcrumbData, escapeAttribute, guideStructuredData,
  headTags, type HeadOf,
} from "../seo";
import { EDITORIAL_DATE } from "../library/editorial";
import { startingPoints } from "../library/startingPoints";
import { BookPage, LibraryPage, crumbsOfBook } from "../library/BookPage";
import {
  BOOKS, LIBRARY_PATH, LIBRARY_TITLE, bookDescription, bookPath, bookSearchTitle, checkBooks, coverPath, firstAuthor,
  readHref, type Book,
} from "../library/model";
import {
  AUTHORS_CRUMBS, AuthorPage, AuthorsPage, COLLECTIONS_CRUMBS, CollectionPage, CollectionsPage, crumbsOfAuthor,
  crumbsOfCollection,
} from "../library/ShelfPages";
import {
  AUTHORS, AUTHORS_DESCRIPTION, AUTHORS_PATH, AUTHORS_SEARCH_TITLE, AUTHORS_TITLE, COLLECTIONS, COLLECTIONS_DESCRIPTION,
  COLLECTIONS_PATH, COLLECTIONS_SEARCH_TITLE, COLLECTIONS_TITLE, authorDescription, authorPath, authorSearchTitle,
  authorsWithPages, checkShelves, collectionDescription, collectionPath, lifeYears, type Author, type BuiltCollection,
} from "../library/shelves";
import { PLAN_CARD, READING_PLAN } from "./ReadingPlan";
import { EDITIONS, PLANS, PLANS_DATE, planPath, planTitle, planDescription } from "../library/editions";
import { EditionPage, PlansIndex, PLAN_CRUMBS, crumbsOfPlan, openEdition } from "../library/EditionPages";
import { FINDER } from "./ClassicFinder";
import { WAR_AND_PEACE, WAR_CARD } from "./WarAndPeace";
import { CHARACTERS } from "./Characters";
import { COMPARISONS } from "./compare";
import { APPS } from "./Apps";
import { APP_STORE, GOOGLE_PLAY } from "../platforms";
import { FEATURE_GUIDES } from "./features";
import { GuidePage, SectionPage, crumbsOf } from "./GuidePage";
import {
  PATH_PATTERN, SECTION_DESCRIPTIONS, SECTION_PATHS, SECTION_SEARCH_TITLES, SECTION_TITLES, type Guide, type Section,
} from "./model";

export const GUIDES: Guide[] = [...FEATURE_GUIDES, APPS, READING_PLAN, WAR_AND_PEACE, FINDER, ...CHARACTERS, ...COMPARISONS];
const SECTIONS: Section[] = ["guides", "compare"];

const ROOT = '<div id="root"></div>';
/** Light or dark before the first paint, on every public page (public/site.js; index.html carries it). */
export const SITE_SCRIPT = '<script src="/site.js"></script>';

/** Each guide's heading, by address, for the links between them. */
export function titleOf(path: string): string {
  const section = SECTIONS.find((name) => SECTION_PATHS[name] === path);
  if (section) return SECTION_TITLES[section];
  const guide = GUIDES.find((found) => found.path === path);
  if (!guide) throw new Error(`no guide at ${path}`);
  return guide.title;
}

/** The checks a broken guide fails at build time: a bad or repeated address, a link to a guide
 * that isn't there, a description too long for a search result. */
export function checkGuides(guides: Guide[] = GUIDES): void {
  const seen = new Set<string>();
  for (const guide of guides) {
    if (!PATH_PATTERN.test(guide.path)) throw new Error(`bad guide address ${guide.path}`);
    if (!guide.path.startsWith(`${SECTION_PATHS[guide.section]}/`)) throw new Error(`${guide.path} is not in ${guide.section}`);
    if (seen.has(guide.path)) throw new Error(`two guides at ${guide.path}`);
    seen.add(guide.path);
    if (guide.description.length > 170) throw new Error(`${guide.path}: description over 170 characters`);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(guide.updated)) throw new Error(`${guide.path}: updated is not YYYY-MM-DD`);
    for (const path of guide.related) titleOf(path);
  }
}

/** The built index.html made into a page with no script: its own title, description, head tags
 * and markup; the app's module script and preloads taken out, its stylesheet kept. */
export function staticDocument(shell: string, page: {
  path: string; title: string; description: string; markup: string; structured: unknown[]; type: "website" | "article";
  card?: HeadOf["card"];
  /** The page's own enhancements (public/site-*.js), run after it is read; it is whole without them. */
  scripts?: `/site-${string}.js`[];
}): string {
  if (shell.split(ROOT).length !== 2) throw new Error(`index.html must hold ${ROOT} once`);
  const title = escapeAttribute(page.title);
  const description = escapeAttribute(page.description);
  const head = headTags({ path: page.path, title, description, type: page.type, structured: page.structured, card: page.card }).join("\n    ");
  const document = shell
    .replace(/\s*<script type="module"[^>]*><\/script>/g, "")
    .replace(/\s*<link rel="modulepreload"[^>]*>/g, "")
    .replace(/<title>[\s\S]*?<\/title>/, () => `<title>${title}</title>`)
    .replace(/(<meta name="description" content=")[^"]*(")/, (_all, before, after) => `${before}${description}${after}`)
    .replace("</head>", () => `  ${head}${shell.includes(SITE_SCRIPT) ? "" : `\n    ${SITE_SCRIPT}`}${page.scripts?.map((src) => `\n    <script src="${src}" defer></script>`).join("") ?? ""}\n  </head>`)
    .replace(ROOT, () => `<div id="root">${page.markup}</div>`);
  // Only the public pages' own small script (public/site.js: light or dark, and what each page
  // adds on top of its written-out words, site-*.js) and structured data; never the app's.
  if (/<script(?![^>]*(application\/ld\+json|src="\/site(-[a-z]+)?\.js"))/.test(document)) {
    throw new Error(`${page.path}: a script is left on a guide`);
  }
  return document;
}

/** Every guide and section index, by its file under dist/. */
export function guideFiles(shell: string): Record<string, string> {
  checkGuides();
  const files: Record<string, string> = {};
  for (const guide of GUIDES) {
    const card = guide === READING_PLAN ? PLAN_CARD : guide === WAR_AND_PEACE ? WAR_CARD : undefined;
    const shown = guide.searchTitle ?? guide.title;
    const title = /\bMothli\b/.test(shown) ? shown : `${shown} · Mothli`;
    files[`${guide.path.slice(1)}.html`] = staticDocument(shell, {
      path: guide.path,
      title,
      description: guide.description,
      type: "article",
      markup: renderToStaticMarkup(<GuidePage guide={guide} titleOf={titleOf} />),
      card,
      scripts: guide === READING_PLAN ? ["/site-guides.js", "/site-plan.js"]
        : guide === FINDER ? ["/site-guides.js", "/site-finder.js"]
        : guide === WAR_AND_PEACE ? ["/site-guides.js", "/site-chapters.js"]
        : CHARACTERS.includes(guide) ? ["/site-guides.js", "/site-card.js"] : ["/site-guides.js"],
      structured: guideStructuredData({
        path: guide.path, title: guide.title, description: guide.description, updated: guide.updated,
        crumbs: crumbsOf(guide), faq: guide.faq, card,
      }),
    });
  }
  for (const section of SECTIONS) {
    const path = SECTION_PATHS[section];
    files[`${path.slice(1)}.html`] = staticDocument(shell, {
      path,
      title: SECTION_SEARCH_TITLES[section],
      description: SECTION_DESCRIPTIONS[section],
      type: "website",
      markup: renderToStaticMarkup(<SectionPage section={section} guides={GUIDES.filter((guide) => guide.section === section)} />),
      structured: [{
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        itemListElement: [
          { "@type": "ListItem", position: 1, name: "Mothli", item: absolute("/") },
          { "@type": "ListItem", position: 2, name: SECTION_TITLES[section], item: absolute(path) },
        ],
      }],
    });
  }
  return files;
}

/** Print-friendly edition guides sit outside the independently reviewed cast catalogue. */
export function editionFiles(shell: string): Record<string, string> {
  const files: Record<string, string> = {};
  const title = "Book Reading Times and Free Reading Plans · Mothli";
  files[PLANS.slice(1) + ".html"] = staticDocument(shell, {
    path: PLANS, title, type: "website",
    description: `Compare the reading times of ${EDITIONS.length} classics. Set a daily goal and print a free plan with discussion stops for your book club.`,
    markup: renderToStaticMarkup(<PlansIndex />), scripts: ["/site-editions.js"],
    structured: [breadcrumbData(PLAN_CRUMBS), {
      "@context": "https://schema.org", "@type": "CollectionPage", name: title, url: absolute(PLANS),
    }],
  });
  const titles = new Set<string>();
  const descriptions = new Set<string>();
  for (const book of EDITIONS) {
    const path = planPath(book);
    const title = planTitle(book) + " · Mothli";
    const description = planDescription(book);
    if (titles.has(title) || descriptions.has(description) || files[path.slice(1) + ".html"]) {
      throw new Error("Duplicate reading plan " + path);
    }
    titles.add(title);
    descriptions.add(description);
    files[path.slice(1) + ".html"] = staticDocument(shell, {
      path, title, description, type: "article",
      markup: renderToStaticMarkup(<EditionPage book={book} />), scripts: ["/site-editions.js"],
      structured: bookStructuredData({
        path, title: book.title, author: book.author, pg: book.pg, genres: book.genres,
        description, image: null, readPath: openEdition(book), updated: PLANS_DATE, crumbs: crumbsOfPlan(book),
      }),
    });
  }
  return files;
}

export const LIBRARY_DESCRIPTION =
  "Characters of the most-read Project Gutenberg classics, chapter by chapter with no spoilers, and each book free to read online in Mothli.";

// First release of the new chapter picker, book recommendations and searchable shelves.
// Keep this fixed on rebuilds. Later catalogue edits take precedence.
const PUBLIC_REVISION = "2026-12-12";
const catalogueDate = (book: Book) => book.built > PUBLIC_REVISION ? book.built : PUBLIC_REVISION;
// The finder release also added downloadable question cards to every book.
const bookModified = (book: Book) => book.built > FINDER.updated ? book.built : FINDER.updated;

/** The free library's book pages and their index, by their file under dist/. */
export function libraryFiles(shell: string, books: Book[] = BOOKS): Record<string, string> {
  checkBooks(books);
  const files: Record<string, string> = {};
  for (const book of books) {
    const path = bookPath(book);
    const description = bookDescription(book);
    files[`${path.slice(1)}.html`] = staticDocument(shell, {
      path,
      title: `${bookSearchTitle(book)} · Mothli`,
      description,
      type: "article",
      markup: renderToStaticMarkup(<BookPage book={book} books={books} />),
      scripts: ["/site-library.js", "/site-card.js"],
      structured: bookStructuredData({
        path, title: book.title, author: book.author, description: book.blurb, pg: book.pg, genres: book.genres,
        image: book.cover ? coverPath(book) : null, readPath: readHref(book), updated: bookModified(book),
        crumbs: crumbsOfBook(book),
      }),
    });
  }
  const crumbs = [{ name: "Mothli", path: "/" }, { name: "Free classics", path: LIBRARY_PATH }];
  files[`${LIBRARY_PATH.slice(1)}.html`] = staticDocument(shell, {
    path: LIBRARY_PATH,
    title: "Project Gutenberg Classics: Characters by Chapter · Mothli",
    description: LIBRARY_DESCRIPTION,
    type: "website",
    markup: renderToStaticMarkup(<LibraryPage books={books} />),
    scripts: ["/site-library.js"],
    structured: [
      breadcrumbData(crumbs),
      {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        name: LIBRARY_TITLE,
        url: absolute(LIBRARY_PATH),
        description: LIBRARY_DESCRIPTION,
        mainEntity: {
          "@type": "ItemList",
          numberOfItems: books.length,
          itemListElement: books.map((book, index) => ({
            "@type": "ListItem", position: index + 1, url: absolute(bookPath(book)), name: book.short,
          })),
        },
      },
    ],
  });
  return files;
}

/** A list of books for search engines: each one's page, in the order shown. */
function bookList(name: string, books: Book[]): unknown {
  return {
    "@type": "ItemList",
    name,
    numberOfItems: books.length,
    itemListElement: books.map((book, index) => ({
      "@type": "ListItem", position: index + 1, url: absolute(bookPath(book)), name: book.short,
    })),
  };
}

/** An author page's structured data: the person (with their years and Project Gutenberg's page for
 * them), their books here, and where the page sits. */
export function authorStructuredData(author: Author): unknown[] {
  const path = authorPath(author);
  return [
    {
      "@context": "https://schema.org",
      "@type": "Person",
      "@id": `${absolute(path)}#person`,
      name: author.name,
      url: absolute(path),
      ...(author.born !== null && author.born > 0 ? { birthDate: String(author.born) } : {}),
      ...(author.died !== null && author.died > 0 ? { deathDate: String(author.died) } : {}),
      ...(author.gutenberg ? { sameAs: `https://www.gutenberg.org/ebooks/author/${author.gutenberg}` } : {}),
    },
    {
      "@context": "https://schema.org",
      ...(bookList(`Books by ${author.name}`, author.books) as object),
      url: absolute(path),
    },
    breadcrumbData(crumbsOfAuthor(author)),
  ];
}

function collectionData(path: string, name: string, description: string, list: unknown): unknown {
  return {
    "@context": "https://schema.org",
    "@type": "CollectionPage",
    name,
    url: absolute(path),
    description,
    inLanguage: "en",
    isPartOf: { "@type": "WebSite", name: "Mothli", url: absolute("/") },
    mainEntity: list,
  };
}

/** The author pages, the collections and their two indexes, by their file under dist/. */
export function shelfFiles(shell: string, authors: Author[] = AUTHORS, collections: BuiltCollection[] = COLLECTIONS): Record<string, string> {
  checkShelves(authors, collections);
  const files: Record<string, string> = {};
  for (const author of authorsWithPages(authors)) {
    const path = authorPath(author);
    files[`${path.slice(1)}.html`] = staticDocument(shell, {
      path,
      title: `${authorSearchTitle(author)} · Mothli`,
      description: authorDescription(author),
      type: "website",
      markup: renderToStaticMarkup(<AuthorPage author={author} authors={authors} collections={collections} />),
      structured: authorStructuredData(author),
    });
  }
  files[`${AUTHORS_PATH.slice(1)}.html`] = staticDocument(shell, {
    path: AUTHORS_PATH,
    title: `${AUTHORS_SEARCH_TITLE} · Mothli`,
    description: AUTHORS_DESCRIPTION,
    type: "website",
    markup: renderToStaticMarkup(<AuthorsPage authors={authors} />),
    structured: [
      breadcrumbData(AUTHORS_CRUMBS),
      collectionData(AUTHORS_PATH, AUTHORS_TITLE, AUTHORS_DESCRIPTION, {
        "@type": "ItemList",
        numberOfItems: authorsWithPages(authors).length,
        itemListElement: authorsWithPages(authors).map((author, index) => ({
          "@type": "ListItem", position: index + 1, url: absolute(authorPath(author)), name: author.name,
        })),
      }),
    ],
  });
  for (const collection of collections) {
    const path = collectionPath(collection);
    const description = collectionDescription(collection);
    files[`${path.slice(1)}.html`] = staticDocument(shell, {
      path,
      title: `${collection.searchTitle} · Mothli`,
      description,
      type: "website",
      markup: renderToStaticMarkup(<CollectionPage collection={collection} authors={authors} collections={collections} />),
      structured: [
        breadcrumbData(crumbsOfCollection(collection)),
        collectionData(path, collection.title, description, bookList(collection.title, collection.books)),
      ],
    });
  }
  files[`${COLLECTIONS_PATH.slice(1)}.html`] = staticDocument(shell, {
    path: COLLECTIONS_PATH,
    title: `${COLLECTIONS_SEARCH_TITLE} · Mothli`,
    description: COLLECTIONS_DESCRIPTION,
    type: "website",
    markup: renderToStaticMarkup(<CollectionsPage collections={collections} />),
    structured: [
      breadcrumbData(COLLECTIONS_CRUMBS),
      collectionData(COLLECTIONS_PATH, COLLECTIONS_TITLE, COLLECTIONS_DESCRIPTION, {
        "@type": "ItemList",
        numberOfItems: collections.length,
        itemListElement: collections.map((collection, index) => ({
          "@type": "ListItem", position: index + 1, url: absolute(collectionPath(collection)), name: collection.title,
        })),
      }),
    ],
  });
  return files;
}

const xml = (text: string) => text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/** The day the newest of these books' data last changed. */
function shelfModified(shelf: Author | BuiltCollection) {
  const date = shelf.books.map(catalogueDate).sort().at(-1)!;
  const hasPlans = "name" in shelf && EDITIONS.some(book => book.author === shelf.name);
  const newSearchTitle = ["agatha-christie", "alexandre-dumas"].includes(shelf.slug);
  return [date, startingPoints[shelf.slug] ? EDITORIAL_DATE : "", hasPlans || newSearchTitle ? PLANS_DATE : ""].sort().at(-1)!;
}

/** Every public address: the front page, the guides and their indexes, the free library's book
 * pages, and the small print. */
export function sitemap(): string {
  const entries: { path: string; modified?: string; priority: string }[] = [
    { path: "/", modified: FINDER.updated, priority: "1.0" },
    ...SECTIONS.map((section) => ({ path: SECTION_PATHS[section], modified: GUIDES.filter((guide) => guide.section === section).map((guide) => guide.updated).sort().at(-1), priority: "0.8" })),
    ...GUIDES.map((guide) => ({ path: guide.path, modified: guide.updated, priority: "0.7" })),
    { path: LIBRARY_PATH, modified: FINDER.updated, priority: "0.7" },
    { path: PLANS, modified: PLANS_DATE, priority: "0.7" },
    ...EDITIONS.map((book) => ({ path: planPath(book), modified: PLANS_DATE, priority: "0.6" })),
    ...BOOKS.map((book) => ({ path: bookPath(book), modified: bookModified(book), priority: "0.6" })),
    { path: AUTHORS_PATH, modified: PUBLIC_REVISION, priority: "0.6" },
    ...authorsWithPages().map((author) => ({ path: authorPath(author), modified: shelfModified(author), priority: "0.6" })),
    { path: COLLECTIONS_PATH, modified: PUBLIC_REVISION, priority: "0.6" },
    ...COLLECTIONS.map((collection) => ({ path: collectionPath(collection), modified: shelfModified(collection), priority: "0.6" })),
    ...Object.values(PAGE_PATHS).map((path) => ({ path, priority: "0.3" })),
  ];
  // Include a date only where the content carries one. A rebuild can leave a page unchanged.
  const urls = entries.map(({ path, modified, priority }) => {
    const lastmod = modified ? `<lastmod>${modified}</lastmod>` : "";
    return `  <url><loc>${xml(absolute(path))}</loc>${lastmod}<priority>${priority}</priority></url>`;
  });
  return `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls.join("\n")}\n</urlset>\n`;
}

export function robotsText(): string {
  return `# Mothli: every public page may be read and listed. A reader's own pages are behind sign-in.
User-agent: *
Allow: /
Disallow: /api/

Sitemap: ${absolute("/sitemap.xml")}
`;
}

/** What Mothli is, in plain words, with links: for AI assistants asked about reading apps. */
export function llmsText(): string {
  const list = (guides: Guide[]) => guides.map((guide) => `- [${guide.title}](${absolute(guide.path)}): ${guide.description}`).join("\n");
  return `# Mothli

> ${FRONT_DESCRIPTION}

Mothli (${SITE_ORIGIN}/) is an EPUB reader for adults 18 and over, with an optional AI reading companion. Get Mothli for [iPhone and iPad](${APP_STORE}) or [Android](${GOOGLE_PLAY}), or read in your browser. The same account syncs books, progress, highlights and notes. Bring DRM-free EPUBs or pick a public-domain classic from Project Gutenberg. The web reader also converts FB2, MOBI and AZW3 files to EPUB.

Mothli, the companion, only knows a book as far as the reader has read it. As chapters are read, it keeps notes on what happened and who was involved, each stamped with the chapter that revealed it, and when the reader asks something it is given only the notes and passages from before their bookmark. Readers can chat about the book beside the page, see who's who (the Cast) and the story so far, mark a line and react to it, and ask for a passage to be explained. It identifies itself as an AI.

Reading, highlights, notes, bookmarks, syncing across devices, read-aloud and the free library are free. A reader who has never had the plan, paid or as a gift, can also see the Cast and the story so far free, for the first three chapters of one book. The companion is a paid plan (monthly or yearly); current prices are on the front page. Polar handles web purchases, Apple handles App Store purchases and Google handles Google Play purchases.

## Guides

${list(GUIDES.filter((guide) => guide.section === "guides"))}

## Comparisons

${list(GUIDES.filter((guide) => guide.section === "compare"))}

## Free classics

Free-library book pages: each public-domain book free to read in Mothli, with a spoiler-free who's who by chapter. All of them: [${LIBRARY_TITLE}](${absolute(LIBRARY_PATH)}). The public guides can be used without signing in. Each includes a book club question. For spoiler-sensitive requests, ask which section the reader has finished before discussing plot details.

### Complete section recaps

${BOOKS.filter(book => book.cast.length && book.cast.every(section => section.recap)).map(book => `- [${book.short}](${absolute(bookPath(book))}) — ${book.cast.length} sections`).join("\n")}

### All book guides, in order of popularity

${BOOKS.map((book) => `- [${book.short}, ${firstAuthor(book)}](${absolute(bookPath(book))})`).join("\n")}

Plays, with who's who by act and scene, and dialogues, by their own list of persons:

${BOOKS.filter((book) => book.kind).map((book) => `- [${book.short}, ${firstAuthor(book)}](${absolute(bookPath(book))})`).join("\n")}

## Reading time and printable plans

[Reading plans for ${EDITIONS.length} more classics](${absolute(PLANS)}) use the word count of the linked edition. These have discussion questions and automatically selected passages by percentage. They do not claim to follow printed chapter boundaries.

## Free classics by author

Authors with more than one book here, each with a page listing their books: all of them A to Z at [${AUTHORS_TITLE}](${absolute(AUTHORS_PATH)}).

${authorsWithPages().map((author) => `- [${author.name}](${absolute(authorPath(author))})${lifeYears(author) ? ` (${lifeYears(author)})` : ""}: ${author.books.length} books`).join("\n")}

## Collections of free classics

Lists chosen from Project Gutenberg's subject headings, bookshelves and book lengths ([all collections](${absolute(COLLECTIONS_PATH)})):

${COLLECTIONS.map((collection) => `- [${collection.title}](${absolute(collectionPath(collection))}): ${collectionDescription(collection)}`).join("\n")}

## Small print

${Object.entries(PAGE_PATHS).map(([name, path]) => `- [${TITLES[name as keyof typeof TITLES]}](${absolute(path)})`).join("\n")}
`;
}
