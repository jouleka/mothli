/** The first session (ADR 0069): the three books on an empty shelf, what this device remembers of
 * a reader's first steps, and which "Things to try" Home shows. Nothing here asks the server
 * anything. */
import type { KeyValueStore, Owner } from "./ports";
import type { MothliStanding } from "./standing";

/** Free-library books (Project Gutenberg's numbers), in English, each small and quick to fetch,
 * the shortest first chapter first: the free taste begins once it is finished. */
export const FIRST_BOOKS = [
  { id: "1342", title: "Pride and Prejudice", author: "Jane Austen" },
  { id: "84", title: "Frankenstein", author: "Mary Shelley" },
  { id: "1661", title: "Sherlock Holmes", author: "Arthur Conan Doyle" },
] as const;

/** Things to try, in their order on Home. */
export const DEEDS = ["word", "cast", "name", "line", "list"] as const;
export type Deed = (typeof DEEDS)[number];

/** `began`: their shelf was seen empty here, so this is a new reader. `chapter`: they finished a
 * book's first chapter. `castLine`: the line under the cast was shown. `hidden`: they hid Things to
 * try. `taste:<book>`: asked there about the free taste (`tasteNote`). */
export type FirstNote = "began" | "chapter" | "castLine" | "hidden" | `taste:${string}` | `done:${Deed}`;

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
  /** What this visit noted where storage refused it, for each reader. */
  const memory = new Map<string, ReadonlySet<string>>();
  const listeners = new Set<() => void>();
  const keyNow = () => `${PREFIX}${encodeURIComponent(owner())}`;
  const notes = () => {
    const key = keyNow();
    const held = memory.get(key);
    if (held) return held;
    let raw = "";
    try {
      raw = store.getItem(key) ?? "";
    } catch {
      /* No storage here, and nothing noted yet. */
    }
    if (key !== kept.key || raw !== kept.raw) kept = { key, raw, notes: setOf(raw) };
    return kept.notes;
  };
  return {
    notes,
    note: (one) => {
      const before = notes();
      // What a reader has done matters only to the card, which only a new reader has.
      if (before.has(one) || (one.startsWith("done:") && !before.has("began"))) return;
      const next = [...before, one];
      try {
        store.setItem(keyNow(), JSON.stringify(next));
        memory.delete(keyNow());
      } catch {
        memory.set(keyNow(), new Set(next));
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
 * this device saw them begin, after they hid it, or while nothing in it is left to do. */
export function thingsToTry(notes: ReadonlySet<string>, now: {
  /** The language of the book Home would open; none where it could not be asked. */
  language: string | undefined;
  /** This server has Mothli's chat, and there is a book on the shelf to see the cast of. */
  chat: boolean;
  /** Null while a hosted server has not said; undefined in local mode, which has no plans. */
  standing: MothliStanding | null | undefined;
  /** What Mothli waits for about AI companies. One who never answered answers it in the cast. */
  consent: "no" | "changed" | "asked" | null;
  /** Names on the page are switched on. */
  names: boolean;
  /** This server takes reading lists from other apps. */
  history: boolean;
}): { deed: Deed; done: boolean }[] {
  if (!notes.has("began") || notes.has("hidden")) return [];
  const cast = now.chat && (!now.consent || now.consent === "asked") &&
    (now.standing === undefined || now.standing?.state === "paying" || !!now.standing?.taste);
  const can: Record<Deed, boolean> = {
    word: isEnglish(now.language), cast, line: true, list: now.history,
    // While the free taste is only on offer, no name on the page is marked yet.
    name: cast && !now.consent && now.names && now.standing?.taste?.book_id !== null,
  };
  const rows = DEEDS.map((deed) => ({ deed, done: notes.has(`done:${deed}`) })).filter(({ deed, done }) => done || can[deed]);
  return rows.every(({ done }) => done) ? [] : rows;
}
