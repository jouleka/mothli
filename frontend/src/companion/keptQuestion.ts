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
/** Who the question is kept for when the signed-in reader cannot be read (storage blocked): the
 * reader the web's `activeOfflineOwner` names when nothing is stored. */
const NOBODY_SIGNED_IN = "local";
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
  // Places whose last write storage refused (full, blocked): memory holds what was kept there.
  const unsaved = new Set<string>();
  const listeners = new Set<() => void>();
  const tell = () => listeners.forEach((listener) => listener());

  function keyOf(scope: KeptScope): string {
    let who: string;
    try {
      who = owner();
    } catch {
      // Storage blocked: the reader cannot be read either. Keep for this visit all the same.
      who = NOBODY_SIGNED_IN;
    }
    return keptQuestionKey(who, scope);
  }

  function read(key: string): string | null {
    // Storage refused the last write here: what this visit kept, not storage's older copy.
    if (unsaved.has(key)) return memory.get(key) ?? null;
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
      unsaved.delete(key);
    } catch {
      /* Kept for this visit only. */
      unsaved.add(key);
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
