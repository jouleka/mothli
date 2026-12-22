/** The first session (ADR 0069): the three books on an empty shelf, what this device remembers of
 * a reader's first steps, and which "Things to try" Home shows. Nothing here asks the server
 * anything. */
import type { KeyValueStore, Owner } from "./ports";
import { closedIn, type MothliStanding } from "./standing";

/** Free-library books (Project Gutenberg's numbers), in English, each small and quick to fetch. The
 * first names the most people in its first three chapters, which are the free taste. */
export const FIRST_BOOKS = [
  { id: "1661", title: "The Adventures of Sherlock Holmes", author: "Arthur Conan Doyle" },
  { id: "84", title: "Frankenstein", author: "Mary Shelley" },
  { id: "345", title: "Dracula", author: "Bram Stoker" },
] as const;

/** Things to try, in their order on Home. */
export const DEEDS = ["word", "cast", "name", "line", "list"] as const;
export type Deed = (typeof DEEDS)[number];

/** `began`: their shelf was seen empty here, so this is a new reader. `picked`: something was
 * selected in a book, or a first chapter finished. `castLine`: the line under the cast was shown.
 * `hidden`: Things to try is over. `taste:<book>`: asked there about the free taste. */
export type FirstNote = "began" | "picked" | "castLine" | "hidden" | `taste:${string}` | `done:${Deed}`;

export type FirstSession = {
  /** What is noted for the reader signed in here; the same object until something changes. */
  notes: () => ReadonlySet<string>;
  /** Noted for good, for this reader on this device. A deed is noted only once they `began`. */
  note: (one: FirstNote) => void;
  subscribe: (listener: () => void) => () => void;
};

const PREFIX = "mothli.firstSession:";

function setOf(raw: string): ReadonlySet<string> {
  try {
    const value: unknown = JSON.parse(raw || "[]");
    return new Set(Array.isArray(value) ? value.filter((one) => typeof one === "string") : []);
  } catch {
    return new Set();
  }
}

export function createFirstSession({ store, owner }: { store: KeyValueStore; owner: Owner }): FirstSession {
  let kept = { key: "", raw: "", notes: setOf("") };
  /** Storage refused the last write: this visit's own copy stands. */
  let refused = false;
  const listeners = new Set<() => void>();
  const notes = () => {
    try {
      const key = `${PREFIX}${encodeURIComponent(owner())}`;
      if (refused && key === kept.key) return kept.notes;
      const raw = store.getItem(key) ?? "";
      if (key !== kept.key || raw !== kept.raw) kept = { key, raw, notes: setOf(raw) };
      refused = false;
    } catch {
      /* No storage here: what this visit noted. */
    }
    return kept.notes;
  };
  return {
    notes,
    note: (one) => {
      const before = notes();
      // What a reader has done matters only to the card, which only a new reader has.
      if (before.has(one) || (one.startsWith("done:") && !before.has("began"))) return;
      const next = [...before, one];
      kept = { key: kept.key, raw: JSON.stringify(next), notes: new Set(next) };
      try {
        store.setItem(kept.key, kept.raw);
      } catch {
        refused = true;
      }
      listeners.forEach((listener) => listener());
    },
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}

/** The book's own word that it is in English ("und" is not one). */
export const isEnglish = (language: string | undefined) => /^(en|eng)(-|$)/i.test(language ?? "");

/** The rows of Things to try: what this reader can do now, and what they have done. None before
 * this device saw them begin, nor once the card is over. */
export function thingsToTry(notes: ReadonlySet<string>, now: {
  /** The language of the book Home would open. */
  language: string | undefined;
  /** This server has Mothli's chat, and there is a book on the shelf to see the cast of. */
  chat: boolean;
  standing: MothliStanding | null;
  /** Mothli waits for the reader's OK about AI companies. */
  consentMissing: boolean;
  /** Names on the page are switched on. */
  names: boolean;
  /** This server takes reading lists from other apps. */
  history: boolean;
}): { deed: Deed; done: boolean }[] {
  if (!notes.has("began") || notes.has("hidden")) return [];
  const cast = now.chat && !now.consentMissing && (!closedIn(now.standing?.state) || !!now.standing?.taste);
  const can: Record<Deed, boolean> = {
    word: isEnglish(now.language), cast, name: cast && now.names, line: true, list: now.history,
  };
  return DEEDS.map((deed) => ({ deed, done: notes.has(`done:${deed}`) })).filter(({ deed, done }) => done || can[deed]);
}
