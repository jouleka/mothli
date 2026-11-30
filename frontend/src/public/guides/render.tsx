/** The guides and comparisons written out at build time (scripts/prerender.mjs), with the files
 * search engines and assistants read about the whole site:
 *
 * - each guide, comparison and section index as a plain HTML file under dist/ (`/compare/x` is
 *   `compare/x.html`), served as it is by the proxy (deploy/Caddyfile, `@content`): the built
 *   index.html's head and stylesheet, without the app's script, so nothing runs on them;
 * - sitemap.xml: every public address;
 * - robots.txt: everything public may be read, the API not, and where the sitemap is;
 * - llms.txt: what Mothli is and where to read more, for AI assistants (llmstxt.org). */
import { renderToStaticMarkup } from "react-dom/server";
import { PAGE_PATHS } from "../pages";
import { TITLES } from "../PublicPage";
import { FRONT_DESCRIPTION, SITE_ORIGIN, absolute, escapeAttribute, guideStructuredData, headTags } from "../seo";
import { COMPARISONS } from "./compare";
import { FEATURE_GUIDES } from "./features";
import { GuidePage, SectionPage, crumbsOf } from "./GuidePage";
import {
  PATH_PATTERN, SECTION_DESCRIPTIONS, SECTION_PATHS, SECTION_SEARCH_TITLES, SECTION_TITLES, type Guide, type Section,
} from "./model";

export const GUIDES: Guide[] = [...FEATURE_GUIDES, ...COMPARISONS];
const SECTIONS: Section[] = ["guides", "compare"];

const ROOT = '<div id="root"></div>';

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
}): string {
  if (shell.split(ROOT).length !== 2) throw new Error(`index.html must hold ${ROOT} once`);
  const title = escapeAttribute(page.title);
  const description = escapeAttribute(page.description);
  const head = headTags({ path: page.path, title, description, type: page.type, structured: page.structured }).join("\n    ");
  const document = shell
    .replace(/<html lang="en">/, () => '<html lang="en" data-theme="light">')
    .replace(/\s*<script type="module"[^>]*><\/script>/g, "")
    .replace(/\s*<link rel="modulepreload"[^>]*>/g, "")
    .replace(/<title>[\s\S]*?<\/title>/, () => `<title>${title}</title>`)
    .replace(/(<meta name="description" content=")[^"]*(")/, (_all, before, after) => `${before}${description}${after}`)
    .replace("</head>", () => `  ${head}\n  </head>`)
    .replace(ROOT, () => `<div id="root">${page.markup}</div>`);
  if (/<script(?![^>]*application\/ld\+json)/.test(document)) throw new Error(`${page.path}: a script is left on a guide`);
  return document;
}

/** Every guide and section index, by its file under dist/. */
export function guideFiles(shell: string): Record<string, string> {
  checkGuides();
  const files: Record<string, string> = {};
  for (const guide of GUIDES) {
    const shown = guide.searchTitle ?? guide.title;
    const title = /\bMothli\b/.test(shown) ? shown : `${shown} · Mothli`;
    files[`${guide.path.slice(1)}.html`] = staticDocument(shell, {
      path: guide.path,
      title,
      description: guide.description,
      type: "article",
      markup: renderToStaticMarkup(<GuidePage guide={guide} titleOf={titleOf} />),
      structured: guideStructuredData({
        path: guide.path, title: guide.title, description: guide.description, updated: guide.updated,
        crumbs: crumbsOf(guide), faq: guide.faq,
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

const xml = (text: string) => text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/** Every public address: the front page, the guides and their indexes, and the small print. */
export function sitemap(built: string): string {
  const entries: { path: string; modified: string; priority: string }[] = [
    { path: "/", modified: built, priority: "1.0" },
    ...SECTIONS.map((section) => ({ path: SECTION_PATHS[section], modified: built, priority: "0.8" })),
    ...GUIDES.map((guide) => ({ path: guide.path, modified: guide.updated, priority: "0.7" })),
    ...Object.values(PAGE_PATHS).map((path) => ({ path, modified: built, priority: "0.3" })),
  ];
  const urls = entries.map(({ path, modified, priority }) =>
    `  <url><loc>${xml(absolute(path))}</loc><lastmod>${modified}</lastmod><priority>${priority}</priority></url>`);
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

Mothli (${SITE_ORIGIN}/) is a web reading app and an AI reading companion. Readers sign in, keep a shelf of their own DRM-free EPUB books (FB2, MOBI and AZW3 files are converted to EPUB in the browser) or add public-domain classics from a free library built from Project Gutenberg, and read in any modern browser on phone, tablet or computer. The app can be installed to a home screen or dock.

Mothli, the companion, only knows a book as far as the reader has read it. As chapters are read, it keeps notes on what happened and who was involved, each stamped with the chapter that revealed it, and when the reader asks something it is given only the notes and passages from before their bookmark. Readers can chat about the book beside the page, see who's who (the Cast) and the story so far, mark a line and react to it, and ask for a passage to be explained. It identifies itself as an AI.

Reading, highlights, notes, bookmarks, syncing across devices, read-aloud and the free library are free. The companion is a paid plan (monthly or yearly); current prices are on the front page. Payments are handled by Paddle.

## Guides

${list(GUIDES.filter((guide) => guide.section === "guides"))}

## Comparisons

${list(GUIDES.filter((guide) => guide.section === "compare"))}

## Small print

${Object.entries(PAGE_PATHS).map(([name, path]) => `- [${TITLES[name as keyof typeof TITLES]}](${absolute(path)})`).join("\n")}
`;
}
