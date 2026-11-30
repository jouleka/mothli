/** Hosted mode: the question a reader who does not pay asked anyway, kept for them (ADR 0046,
 * "Keep their question"). Moved from `ui/keptQuestion.ts`, which keeps the web's one store and
 * its React hook.
 *
 * One question waits per book, and one on the home screen, on this device only (never on the
 * server), for the reader signed in here. It stays until the reader removes it, edits it, or it is
 * taken to be sent: `take` hands it out once and forgets it in the same step, so a waiting question
 * is sent at most once. A copy is held in memory too, so it still works for this visit where
 * storage is unavailable. */
import type { KeyValueStore, Owner } from "./ports";

const PREFIX = "mothli.keptQuestion:";
/** As much as the boxes take. */
const LONGEST = 500;

/** Where a question waits: a book, or the home screen. */
export type KeptScope = { book: string } | "home";

export type KeptQuestions = {
  /** The question waiting here, if any. */
  get: (scope: KeptScope) => string | null;
  /** Keep the reader's question here, in place of any that was waiting. */
  keep: (scope: KeptScope, question: string) => void;
  /** The reader removed it, or took it back into the box to edit. */
  drop: (scope: KeptScope) => void;
  /** The waiting question, handed out once to be sent: it is forgotten here in the same step, so
   * a second caller (a second panel, a second effect run) gets nothing. */
  take: (scope: KeptScope) => string | null;
  subscribe: (listener: () => void) => () => void;
};

/** Storage key: `mothli.keptQuestion:<owner>:home` or `…:book:<book>`, each part URI-encoded. */
export function keptQuestionKey(owner: string, scope: KeptScope): string {
  const where = scope === "home" ? "home" : `book:${encodeURIComponent(scope.book)}`;
  return `${PREFIX}${encodeURIComponent(owner)}:${where}`;
}

export function createKeptQuestions({ store, owner }: { store: KeyValueStore; owner: Owner }): KeptQuestions {
  const memory = new Map<string, string | null>();
  const listeners = new Set<() => void>();
  const tell = () => listeners.forEach((listener) => listener());

  const keyOf = (scope: KeptScope) => keptQuestionKey(owner(), scope);

  function read(key: string): string | null {
    let stored: unknown;
    try {
      stored = JSON.parse(store.getItem(key) ?? "null");
    } catch {
      // No storage here: what this visit kept.
      return memory.get(key) ?? null;
    }
    const question = (stored as { question?: unknown } | null)?.question;
    return typeof question === "string" && question.trim().length >= 2 ? question.slice(0, LONGEST) : null;
  }

  function write(key: string, question: string | null) {
    memory.set(key, question);
    try {
      if (question) store.setItem(key, JSON.stringify({ question }));
      else store.removeItem(key);
    } catch {
      /* Kept for this visit only. */
    }
    tell();
  }

  return {
    get: (scope) => read(keyOf(scope)),
    keep: (scope, question) => {
      const words = question.trim().slice(0, LONGEST);
      if (words.length >= 2) write(keyOf(scope), words);
    },
    drop: (scope) => {
      const key = keyOf(scope);
      if (read(key) !== null) write(key, null);
    },
    take: (scope) => {
      const key = keyOf(scope);
      const question = read(key);
      if (question !== null) write(key, null);
      return question;
    },
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}
