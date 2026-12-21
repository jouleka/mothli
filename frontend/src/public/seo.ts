/** What search engines, link previews and AI assistants read about Mothli's public pages: the
 * site's own address, each page's absolute canonical address, the Open Graph and Twitter card
 * tags, and the structured data (schema.org JSON-LD) that names Mothli, the site and the app.
 *
 * Used by prerender.tsx (the front page and the four small-print pages, which the server fills
 * in) and by guides/render.tsx (the guides and comparisons, written out as plain files). Nothing
 * here runs in the reader's browser.
 *
 * `MOTHLI_SITE_ORIGIN` at build time names another address (a test server); without it, the
 * public site. */

import { APPLE_ID, APP_STORE, APPS_PATH, GOOGLE_PLAY } from "./platforms";

const ENVIRONMENT = (globalThis as { process?: { env?: Record<string, string | undefined> } }).process?.env;

export const SITE_ORIGIN = (ENVIRONMENT?.MOTHLI_SITE_ORIGIN ?? "https://mothli.com").replace(/\/+$/, "");
export const SITE_NAME = "Mothli";

/** The picture link previews show (1200 × 630), kept in public/. */
export const CARD_IMAGE = { path: "/mothli-card.png?v=2", width: 1200, height: 630, alt: "Mothli: read with a friend in the margin. A spoiler-free AI reading companion that only knows your book as far as you’ve read." };

/** The front page's description, as index.html has it, for the structured data and llms.txt. */
export const FRONT_DESCRIPTION =
  "Read EPUBs and free classics on iPhone, iPad, Android and the web. Ask Mothli who’s who or catch up with an AI recap that stops at your bookmark.";

export const absolute = (path: string) => `${SITE_ORIGIN}${path === "/" ? "/" : path}`;

export const escapeAttribute = (text: string) =>
  text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

/** JSON for a <script type="application/ld+json">: "<" written as \u003c so no text can close
 * the element. */
export const jsonLd = (data: unknown) =>
  `<script type="application/ld+json">${JSON.stringify(data).replace(/</g, "\\u003c")}</script>`;

export type HeadOf = {
  path: string;
  /** Already escaped for an attribute. */
  title: string;
  /** Already escaped for an attribute. */
  description: string;
  type?: "website" | "article";
  structured?: unknown[];
  card?: typeof CARD_IMAGE;
};

/** The tags a page carries in its head beyond its title and description. */
export function headTags({ path, title, description, type = "website", structured = [], card = CARD_IMAGE }: HeadOf): string[] {
  const url = absolute(path);
  const image = absolute(card.path);
  return [
    ...(path === "/" || path === APPS_PATH ? [`<meta name="apple-itunes-app" content="app-id=${APPLE_ID}" />`] : []),
    `<link rel="canonical" href="${url}" />`,
    `<meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1" />`,
    `<meta property="og:type" content="${type}" />`,
    `<meta property="og:site_name" content="${SITE_NAME}" />`,
    `<meta property="og:locale" content="en_US" />`,
    `<meta property="og:url" content="${url}" />`,
    `<meta property="og:title" content="${title}" />`,
    `<meta property="og:description" content="${description}" />`,
    `<meta property="og:image" content="${image}" />`,
    `<meta property="og:image:width" content="${card.width}" />`,
    `<meta property="og:image:height" content="${card.height}" />`,
    `<meta property="og:image:alt" content="${escapeAttribute(card.alt)}" />`,
    `<meta name="twitter:card" content="summary_large_image" />`,
    `<meta name="twitter:title" content="${title}" />`,
    `<meta name="twitter:description" content="${description}" />`,
    `<meta name="twitter:image" content="${image}" />`,
    `<meta name="twitter:image:alt" content="${escapeAttribute(card.alt)}" />`,
    ...structured.map(jsonLd),
  ];
}

const ORGANIZATION_ID = `${SITE_ORIGIN}/#organization`;
const WEBSITE_ID = `${SITE_ORIGIN}/#website`;
const APP_ID = `${SITE_ORIGIN}/#app`;

/** Who Mothli is, the site, and the app: on the front page. Only what is true of the app as it
 * is: reading, the library and highlights are free; the companion is a paid plan, priced on the
 * front page itself (from Polar's catalog, so not repeated here). No ratings or reviews. */
export function frontStructuredData(): unknown[] {
  return [
    {
      "@context": "https://schema.org",
      "@type": "Organization",
      "@id": ORGANIZATION_ID,
      name: SITE_NAME,
      url: absolute("/"),
      logo: { "@type": "ImageObject", url: absolute("/mothli-icon-512.png?v=2"), width: 512, height: 512 },
    },
    {
      "@context": "https://schema.org",
      "@type": "WebSite",
      "@id": WEBSITE_ID,
      name: SITE_NAME,
      alternateName: "Mothli reading companion",
      url: absolute("/"),
      inLanguage: "en",
      publisher: { "@id": ORGANIZATION_ID },
    },
    {
      "@context": "https://schema.org",
      "@type": "MobileApplication",
      "@id": absolute("/#ios"),
      name: SITE_NAME,
      applicationCategory: "LifestyleApplication",
      operatingSystem: "iOS 17.4 or later, iPadOS 17.4 or later",
      downloadUrl: APP_STORE,
      url: absolute(APPS_PATH),
      screenshot: absolute("/apps/lib.webp"),
      isAccessibleForFree: true,
      publisher: { "@id": ORGANIZATION_ID },
    },
    {
      "@context": "https://schema.org",
      "@type": "MobileApplication",
      "@id": absolute("/#android"),
      name: SITE_NAME,
      applicationCategory: "LifestyleApplication",
      operatingSystem: "Android",
      downloadUrl: GOOGLE_PLAY,
      url: absolute(APPS_PATH),
      isAccessibleForFree: true,
      publisher: { "@id": ORGANIZATION_ID },
    },
    {
      "@context": "https://schema.org",
      "@type": "WebApplication",
      "@id": APP_ID,
      name: SITE_NAME,
      url: absolute("/"),
      description: FRONT_DESCRIPTION,
      applicationCategory: "LifestyleApplication",
      applicationSubCategory: "E-book reader with an AI reading companion",
      operatingSystem: "Any modern web browser",
      browserRequirements: "Requires JavaScript and a modern web browser.",
      image: absolute(CARD_IMAGE.path),
      softwareHelp: absolute(APPS_PATH),
      inLanguage: "en",
      isAccessibleForFree: true,
      featureList: [
        "Spoiler-free AI reading companion that only knows the book up to your bookmark",
        "Ask who a character is, what just happened, or for the story so far",
        "Who’s who: a character list that grows as you read",
        "Read your own DRM-free EPUB books in the browser",
        "A free library of public-domain classics from Project Gutenberg",
        "Highlights, notes and bookmarks synced across devices",
        "Read aloud",
        "Installable app (PWA) that keeps your place offline",
      ],
      offers: {
        "@type": "Offer",
        name: "Reading, the free library and highlights",
        price: "0",
        priceCurrency: "USD",
        availability: "https://schema.org/InStock",
        url: absolute("/"),
      },
      publisher: { "@id": ORGANIZATION_ID },
    },
  ];
}

/** A guide or comparison: the article, where it sits, and its questions with their answers. */
export function guideStructuredData(page: {
  path: string;
  title: string;
  description: string;
  updated: string;
  card?: typeof CARD_IMAGE;
  crumbs: { name: string; path: string }[];
  faq?: { question: string; answer: string }[];
}): unknown[] {
  const data: unknown[] = [
    {
      "@context": "https://schema.org",
      "@type": "Article",
      headline: page.title,
      description: page.description,
      url: absolute(page.path),
      mainEntityOfPage: absolute(page.path),
      image: absolute((page.card ?? CARD_IMAGE).path),
      dateModified: page.updated,
      inLanguage: "en",
      author: { "@id": ORGANIZATION_ID, "@type": "Organization", name: SITE_NAME, url: absolute("/") },
      publisher: { "@id": ORGANIZATION_ID, "@type": "Organization", name: SITE_NAME, url: absolute("/") },
      about: { "@id": APP_ID },
    },
    {
      "@context": "https://schema.org",
      "@type": "BreadcrumbList",
      itemListElement: page.crumbs.map((crumb, index) => ({
        "@type": "ListItem",
        position: index + 1,
        name: crumb.name,
        item: absolute(crumb.path),
      })),
    },
  ];
  if (page.faq?.length) {
    data.push({
      "@context": "https://schema.org",
      "@type": "FAQPage",
      mainEntity: page.faq.map(({ question, answer }) => ({
        "@type": "Question",
        name: question,
        acceptedAnswer: { "@type": "Answer", text: answer },
      })),
    });
  }
  return data;
}

/** A free-library book page: the book (public domain, free to read, Project Gutenberg's edition),
 * the way to read it in Mothli, and where the page sits. */
export function bookStructuredData(page: {
  path: string;
  title: string;
  author: string;
  description: string;
  pg: number;
  genres: string[];
  image: string | null;
  readPath: string;
  updated: string;
  crumbs: { name: string; path: string }[];
}): unknown[] {
  const authors = page.author.split(",").map((name) => name.trim()).filter(Boolean);
  return [
    {
      "@context": "https://schema.org",
      "@type": "Book",
      "@id": `${absolute(page.path)}#book`,
      name: page.title,
      ...(authors.length ? { author: authors.map((name) => ({ "@type": "Person", name })) } : {}),
      description: page.description,
      url: absolute(page.path),
      mainEntityOfPage: absolute(page.path),
      image: absolute(page.image ?? CARD_IMAGE.path),
      inLanguage: "en",
      bookFormat: "https://schema.org/EBook",
      ...(page.genres.length ? { genre: page.genres } : {}),
      isAccessibleForFree: true,
      copyrightNotice: "Public domain in the United States.",
      sameAs: `https://www.gutenberg.org/ebooks/${page.pg}`,
      dateModified: page.updated,
      potentialAction: {
        "@type": "ReadAction",
        target: absolute(page.readPath),
        expectsAcceptanceOf: { "@type": "Offer", price: "0", priceCurrency: "USD", availability: "https://schema.org/InStock" },
      },
      publisher: { "@id": ORGANIZATION_ID, "@type": "Organization", name: SITE_NAME, url: absolute("/") },
    },
    breadcrumbData(page.crumbs),
  ];
}

export function breadcrumbData(crumbs: { name: string; path: string }[]): unknown {
  return {
    "@context": "https://schema.org",
    "@type": "BreadcrumbList",
    itemListElement: crumbs.map((crumb, index) => ({
      "@type": "ListItem",
      position: index + 1,
      name: crumb.name,
      item: absolute(crumb.path),
    })),
  };
}
