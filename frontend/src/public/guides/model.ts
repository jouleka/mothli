/** The guides and comparisons: public pages about reading with Mothli, written out as plain HTML
 * files at build time (render.tsx) and served as they are by the proxy (deploy/Caddyfile,
 * `@content`). They are for people searching for what Mothli does, and for the assistants that
 * answer them. No JavaScript runs on them; every link is an ordinary link.
 *
 * What they say about Mothli is true of the hosted app as it is. What they say about another
 * product is what that product's own pages said on the date the page gives, with the address. */
import type { ReactNode } from "react";

export type Section = "guides" | "compare";

export type Question = { question: string; answer: string };

export type Guide = {
  /** Its address: /guides/… or /compare/…, lowercase words joined by hyphens. */
  path: string;
  section: Section;
  /** The page's heading, also its title in search results (before " · Mothli"). */
  title: string;
  /** Its own title in search results, when shorter or plainer than the heading. */
  searchTitle?: string;
  /** One or two sentences: the search result's description (at most about 160 characters). */
  description: string;
  /** The first paragraph under the heading. */
  lede: string;
  /** When its words were last checked, as YYYY-MM-DD. */
  updated: string;
  body: () => ReactNode;
  /** Shown on the page under "Questions", and given to search engines as the same. */
  faq?: Question[];
  /** Other guides' addresses, linked at the end. */
  related: string[];
};

export const SECTION_TITLES: Record<Section, string> = {
  guides: "Reading guides",
  compare: "Mothli compared",
};

export const SECTION_PATHS: Record<Section, string> = {
  guides: "/guides",
  compare: "/compare",
};

/** Each index's title in search results. */
export const SECTION_SEARCH_TITLES: Record<Section, string> = {
  guides: "Spoiler-Free Reading Guides · Mothli",
  compare: "Compare AI Reading Apps: Mothli vs Kindle, ChatGPT & More",
};

export const SECTION_LEDES: Record<Section, string> = {
  guides:
    "Short, practical guides to reading with Mothli: catching up on a book without spoilers, keeping track of who’s who, and reading your own EPUBs or free classics in the browser.",
  compare:
    "How Mothli compares with other ways to get help with a book: e-reader features, AI reading apps and general chatbots. Each page says when we checked and links to the other product’s own pages.",
};

export const SECTION_DESCRIPTIONS: Record<Section, string> = {
  guides:
    "Guides to spoiler-free reading with Mothli: book recaps, character lists, reading EPUBs online and free classic books.",
  compare:
    "Mothli compared with Kindle X-Ray, ChatGPT, BookPal, Readwise Reader and other AI reading companions: spoilers, your own books, price.",
};

export const PATH_PATTERN = /^\/(guides|compare)\/[a-z0-9]+(-[a-z0-9]+)*$/;
