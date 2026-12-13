import { absolute } from "../seo";

/** Offline edition measurements and questions. This module is used at prerender time only. */
export type Edition = {
  pg: number;
  query?: string;
  slug: string;
  title: string;
  author: string;
  words: number;
  genres: string[];
  stops: [endWord: number, line: string, topic: string, occurrences: number][];
};

const plans = import.meta.glob<Edition[]>("./readingPlans.json", { eager: true, import: "default" });
const prompts = import.meta.glob<Record<string, string>>("./motifs.json", { eager: true, import: "default" });
export const EDITIONS = plans["./readingPlans.json"];
export const PROMPTS = prompts["./motifs.json"];
export const PLANS = "/library/reading-plans";
export const PLANS_DATE = "2026-12-14";
export const planPath = (book: Edition) => PLANS + "/" + book.slug;
export const editionSource = (book: Edition) => "https://www.gutenberg.org/ebooks/" + book.pg;
export const minutesFor = (book: Edition, wpm = 250) => Math.ceil(book.words / wpm);
export const duration = (n: number) => [n >= 60 && Math.floor(n / 60) + " hr", n % 60 > 0 && n % 60 + " min"].filter(Boolean).join(" ");
export const numberText = (n: number) => n.toLocaleString("en-US");
export const clip = (title: string, max: number) => title.length <= max ? title : title.slice(0, max - 1).replace(/\s+\S*$/, "") + "…";
function searchName(book: Edition) {
  const name = book.title.replace("Lucy Maud Montgomery Short Stories, ", "L. M. Montgomery Stories ")
    .replace("The Divine Comedy by Dante, Illustrated, ", "Dante Illustrated · ").replace(/, Complete$/, "")
    .replace("Divine Comedy, Longfellow's Translation, ", "Dante · Longfellow · ")
    .replace("Divine Comedy, Longfellow's Translation", "Divine Comedy (Longfellow)")
    .replace("Divine Comedy, Cary's Translation", "Divine Comedy (Cary)");
  return name.length > 40 ? name.split(/: |; [Oo]r, /)[0] : name;
}
export function planTitle(book: Edition) {
  const title = searchName(book);
  if (title.length <= 26 && !/[?!.]$/.test(title)) return "How Long Does It Take to Read " + title + "?";
  if (title.length <= 40) return title + " Reading Time & Plan";
  return clip(title, 48) + " Reading Time";
}
export function planDescription(book: Edition) {
  const name = clip(book.title, 44);
  const eta = duration(minutesFor(book));
  return `${name} · ${eta} at 250 wpm. Print a free reading plan and discuss passages from Project Gutenberg #${book.pg}.`;
}

export function editionCsv() {
  const cell = (value: string | number) => {
    const safe = String(value).replace(/^([=+@-])/, "'$1");
    return '"' + safe.replaceAll('"', '""') + '"';
  };
  const rows = EDITIONS.map(b => [b.title, b.author, b.words, minutesFor(b, 250), minutesFor(b, 200),
    editionSource(b), absolute(planPath(b))]);
  return "\uFEFF" + [["Title", "Author", "Words", "Minutes at 250 wpm", "Minutes at 200 wpm", "Source", "Reading plan"],
    ...rows].map(row => row.map(cell).join(",")).join("\r\n") + "\r\n";
}

export function relatedPlans(book: Edition) {
  return EDITIONS.filter(other => other.pg !== book.pg).map(other => ({
    other,
    score: (other.author === book.author ? 10 : 0) + other.genres.filter(g => book.genres.includes(g)).length
      - Math.min(1, Math.abs(Math.log(other.words / book.words)) / 4),
  })).sort((a, b) => b.score - a.score).slice(0, 3).map(r => r.other);
}
