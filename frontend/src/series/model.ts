/** Books that belong together (ADR 0065): the wire types, and the few rules the web app and the
 * phone apps share. Nothing here asks the server for anything. */
import type { CharacterScene, EntityId } from "../api";

export type VolumePlace = { state: "new" | "reading" | "finished"; chapter: number; chapters: number };
export type SeriesVolume = { book_id: string; number: number | null; place?: VolumePlace };
export type Series = { series_id: string; name: string; revision: number; books: SeriesVolume[] };
export type SeriesEdit = { name: string; revision: number; books: { book_id: string; number: number | null }[] };
export type SeriesSuggestion = { name: string; series_id: string | null; books: { book_id: string; number: number | null }[] };
export type SeriesShelf = { series: Series[]; suggestions: SeriesSuggestion[] };

type InSeries = { series_id: string; name: string; number: number | null };
/** An earlier volume as far as it was read; `remembered` is how many chapters Mothli has notes on. */
export type EarlierBook = {
  book_id: string; title: string; number: number | null; chapters: number; read: number; through: number;
  state: "finished" | "partly" | "unread"; remembered: number; gaps?: boolean;
};
/** The first thing somebody had a part in there, with its chapter. */
export type Met = { chapter: number; text: string };
/** "name": the same full name. "reader": the reader said so. "likely": a question, never a fact.
 * "apart": the reader said it is somebody else, kept only so that they can change their mind. */
export type EarlierMatch = { book_id: string; entity_id: EntityId; name: string; how: "name" | "likely" | "reader" | "apart"; note: string | null; met?: Met | null };
export type Earlier = {
  series: InSeries | null; books: EarlierBook[];
  people: { entity_id: EntityId; name: string; type: string; earlier: EarlierMatch[] }[];
};
export type RefresherPerson = { reminder?: string; entity_id: EntityId; name: string; note: string | null; met?: Met | null; ties: { label: string; name: string }[] };
export type RefresherBook = EarlierBook & {
  last: { chapter: number; text: string }[]; story: { chapter: number; text: string }[]; people: RefresherPerson[];
};
export type Refresher = { series: InSeries; books: RefresherBook[] };
export type HistoryBook = EarlierBook & {
  entity_id: EntityId; name: string; how: EarlierMatch["how"]; note: string | null;
  ties: { label: string; chapter: number | null; name: string; shared_event?: string | null }[];
  events: { chapter: number | null; text: string }[];
  scenes: (CharacterScene & { chapter: number | null })[];
};
export type PersonHistory = { books: HistoryBook[] };

/** "Marilla Cuthbert (brother and sister)": a tie beside the other name, as the notes word it. A
 * note that begins with one of the two names keeps its capital. */
export const tieWords = (tie: { label: string; name: string }, own = "") => {
  const label = tie.label.replace(/\.$/, "");
  const first = /^[A-Z][a-z]+(?=[ ,]|$)/.exec(label)?.[0];
  return `${tie.name} (${first && !`${own} ${tie.name}`.includes(first) ? first.toLowerCase() + label.slice(first.length) : label})`;
};

/** A tie in a person's history; the other's name only where the words do not give it already. */
export const tieWith = (tie: { label: string; name: string }) => tie.label.includes(tie.name) ? "" : ` · ${tie.name}`;

/** "Last time, we finished …": how the offer begins, before the title. */
export const lastTime = (book: EarlierBook) => `Last time, we ${book.state === "finished" ? "finished" : "were reading"} `;

export const volumeName = (number: number | null) => (number == null ? "Side story" : `Book ${number}`);

/** The volume to carry on with: the one opened last and not finished, else the first being read,
 * else the first not finished. Null when all of it is read. */
export function currentVolume(series: Series, recent: readonly string[] = []): SeriesVolume | null {
  const open = series.books.filter((book) => book.place?.state !== "finished");
  return recent.map((id) => open.find((book) => book.book_id === id && book.place?.state === "reading")).find(Boolean)
    ?? open.find((book) => book.place?.state === "reading") ?? open[0] ?? null;
}

export type Slot =
  | { kind: "book"; volume: SeriesVolume; label: string; words: string; mark: "done" | "here" | "ahead" }
  | { kind: "gap"; key: string; label: string };

/** A series in order, a jump in the numbers shown as the volumes it leaves out. */
export function slots(series: Series, recent: readonly string[] = []): Slot[] {
  const now = currentVolume(series, recent);
  const found: Slot[] = [];
  let last = 0;
  for (const volume of series.books) {
    const { number, place } = volume;
    if (number != null && number > last + 1 && number > 1) {
      const from = last + 1, to = number - 1;
      found.push({ kind: "gap", key: `gap-${from}`, label: from === to ? `Book ${from}` : `Books ${from}–${to}` });
    }
    if (number != null) last = Math.max(last, number);
    const reading = place?.state === "reading";
    found.push({
      kind: "book", volume, label: volumeName(number),
      mark: place?.state === "finished" ? "done" : reading ? "here" : "ahead",
      words: place?.state === "finished" ? "Finished" : reading ? `Chapter ${place.chapter} of ${place.chapters}`
        : volume === now ? (series.books.some((book) => book.place?.state !== "new") ? "Next" : "Ready to begin") : "Not started",
    });
  }
  return found;
}

/** A long series on the shelf: the slots around the reader, the rest one tap away. */
export function slotsNearby(all: Slot[], size: number): Slot[] {
  if (all.length <= size) return all;
  const here = all.findIndex((slot) => slot.kind === "book" && slot.mark !== "done");
  const from = Math.max(0, Math.min((here < 0 ? all.length : here) - 1, all.length - size));
  return all.slice(from, from + size);
}

type Row = { book_id: string; number: number | null };
/** The same books in a new order: the numbers stay with the places, and a side story keeps none. */
export function reordered(books: readonly Row[], from: number, to: number): Row[] {
  if (to < 0 || to >= books.length) return [...books];
  const next = [...books];
  next.splice(to, 0, ...next.splice(from, 1));
  const numbers = books.flatMap((book) => (book.number == null ? [] : [book.number]));
  return next.map((book) => ({ ...book, number: book.number == null ? null : numbers.shift()! }));
}

/** One book's number changed, and with it its place: it takes the place of the book that had the number,
 * or goes where the number belongs. A side story keeps the place it has. */
export function renumbered(books: readonly Row[], at: number, number: number | null): Row[] {
  const was = books[at];
  if (!was) return [...books];
  const row = { ...was, number };
  if (number == null) return books.map((book, index) => (index === at ? row : book));
  const held = books.findIndex((book, index) => index !== at && book.number === number);
  if (held >= 0 && was.number != null) return reordered(books, at, held);
  const rest = books.filter((_, index) => index !== at);
  const first = rest.findIndex((book) => book.number != null && book.number >= number);
  rest.splice(first < 0 ? rest.length : first, 0, row);
  let last = -1;
  return rest.map((book) => {
    if (book.number == null) return book;
    last = Math.max(book.number, last + 1);
    return { ...book, number: last };
  });
}

/** Books a file says belong in a series the reader has, put where their numbers go. */
export function withAdded(books: readonly Row[], added: readonly Row[]): Row[] {
  const next = books.map(({ book_id, number }) => ({ book_id, number }));
  for (const { book_id, number } of added) {
    const before = number == null ? -1 : next.findIndex((book) => book.number != null && book.number > number);
    next.splice(before < 0 ? next.length : before, 0, { book_id, number });
  }
  return next;
}

export function nextNumber(books: readonly Row[]) {
  return books.reduce((last, book) => Math.max(last, book.number ?? 0), 0) + 1;
}

/** Words the titles share from their start ("Anne of"), else the first title: a name to begin with,
 * always the reader's to change. */
export function suggestedName(titles: readonly string[]): string {
  if (titles.length < 2) return "";
  const split = titles.map((title) => title.split(/\s+/));
  let shared = 0;
  while (split.every((words) => words[shared] && words[shared].toLowerCase() === split[0][shared].toLowerCase())) shared++;
  // "The Lamp Room, Night One" and "… Two": the name ends before the first words of their own titles.
  let name = split[0].slice(0, shared).join(" ");
  name = /^(.+)[,:;](?= |$)/.exec(name)?.[1] ?? name;
  while (/(?:^| )(?:the|a|an|of|and|in|to|at|on|de|la|le|[–—-])$/i.test(name)) name = name.replace(/ ?[^ ]+$/, "");
  return name.length > 3 ? name : "";
}

/** How much of an earlier volume Mothli can speak of, when that is not all of it. */
export function coverage(book: EarlierBook): string | null {
  if (book.state === "unread") return `You haven’t read ${book.title} here, so I can’t remind you of it.`;
  if (book.gaps) return `I couldn’t make notes on every chapter of ${book.title}. Here’s what I could verify.`;
  if (book.through > book.remembered && book.state === "partly") return book.remembered
    ? `I have notes through chapter ${book.remembered} of ${book.title}.`
    : `I don’t have notes on ${book.title} yet.`;
  if (book.state === "partly") return book.remembered
    ? `You read up to chapter ${book.through} of ${book.chapters}, so I stop there too.`
    : `You’ve read parts of ${book.title}. I can remind you once its first chapters are read in order.`;
  if (book.remembered < book.chapters)
    return book.remembered ? `My notes reach chapter ${book.remembered} so far.` : `I don’t have notes on ${book.title} yet.`;
  return null;
}

/** The same for the volumes there is nothing to tell of: those that stand alike share one line. */
export function silences(books: EarlierBook[]): string[] {
  const unread = books.filter((book) => book.state === "unread");
  const waiting = books.filter((book) => book.state === "finished" && !book.remembered);
  const alike = [unread, waiting].filter((group) => group.length > 1);
  const titles = (group: EarlierBook[]) => inAFewWords(group.map((book) => book.title));
  return [
    ...(unread.length > 1 ? [`You haven’t read these here, so I can’t remind you of them: ${titles(unread)}.`] : []),
    ...(waiting.length > 1 ? [`I don’t have notes on these yet: ${titles(waiting)}.`] : []),
    ...books.filter((book) => !alike.some((group) => group.includes(book))).flatMap((book) => coverage(book) ?? []),
  ];
}

/** Whether there is anything to offer before a sequel is begun. */
export const worthOffering = (refresher: Refresher) => refresher.books.some((book) => book.last.length > 0);

/** A passage's quote from its first whole sentence that still holds the name, marked where it is cut. */
export function quoted(quote: string, name: string): string {
  const text = quote.trim();
  const start = /^[“"‘']?[A-Z]/.test(text) ? 0 : (/[.!?][”"’']*\s+(?=[“"‘']*[A-Z])/.exec(text)?.index ?? -1);
  const from = start > 0 ? start + (/^[.!?][”"’']*\s+/.exec(text.slice(start))?.[0].length ?? 0) : 0;
  const kept = from && text.slice(from).includes(name) ? text.slice(from) : text;
  return `${kept === text && start !== 0 ? "…" : ""}${kept}${/[.!?][”"’']*$/.test(kept) ? "" : "…"}`;
}

const TURNED = /\b(?:no|not|never|longer|former|formerly|ex|once|was|were|ended|broken|estranged|false|secretly)\b/i;

/** One volume's history in the order it happened: nothing told twice, a chapter named once. */
export function timeline(book: HistoryBook, told: readonly string[] = []) {
  // "Dinah is Alice's cat", then "Dinah is Alice's pet cat": the same tie, learned once. "No longer
  // friends" is another.
  const wordsOf = (label: string): string[] => label.toLowerCase().match(/[\p{L}\p{N}’']+/gu) ?? [];
  const within = (a: string, b: string) => wordsOf(a).every((word) => wordsOf(b).includes(word));
  const ties = book.ties.filter((tie, at) => !book.ties.slice(0, at).some((before) => before.name === tie.name
    && (within(tie.label, before.label) || within(before.label, tie.label) && !TURNED.test(tie.label))));
  const said = new Set([...told, ...ties.map((tie) => tie.shared_event)]);
  const lines = [
    ...ties.map((tie) => ({ at: tie.chapter, tie: { name: tie.name, label: tie.label.replace(/\.$/, "") }, text: tie.shared_event ?? null })),
    ...book.events.filter((event) => !said.has(event.text)).map((event) => ({ at: event.chapter, tie: null, text: event.text })),
  ].sort((a, b) => (a.at ?? 0) - (b.at ?? 0));
  return lines.map((line, at) => ({ ...line, when: at && lines[at - 1].at === line.at ? null : line.at ? `Chapter ${line.at}` : "Earlier" }));
}

/** Titles in a line: all of a few, else the first two and the last. */
export const inAFewWords = (titles: string[]): string => titles.length < 5 ? titles.join(", ")
  : `${titles[0]}, ${titles[1]} … ${titles.at(-1)} (${titles.length} books)`;
