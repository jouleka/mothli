/** Mothli's note at the end of a book (hosted mode, a reader who pays): one ordinary reply in the
 * book's own conversation, asked with a fixed line from the app as if the reader had said it.
 * Moved from `reader/bookEndNote.ts`, which keeps the web's entry points.
 *
 * Nothing here writes or checks a word Mothli says: the line goes the way any question goes
 * (`askBookStream`, the server's `stream_read_prefix`), and every sentence that comes back has
 * already been checked by the server. The whole book is read by then, so the usual "up to your
 * place" is the whole book.
 *
 * Once per book per reader: the server's stored conversation is looked at first (a free read), so
 * a line already asked on any device is not asked again, and this device remembers it too, so a
 * reload or finishing again sends nothing. At the reader's day's rest the server answers without
 * calling anything, and the note is simply not left. */
import { replyOutOfBounds } from "./checks";
import type { BookEndNoteApi, KeyValueStore, Owner, PrepareReadContext } from "./ports";

/** What the reader "says" when they finish: Mothli's reply is the note. */
export const BOOK_END_LINE = "I just finished the book! What did you make of the ending?";

export type BookEndNotePorts = { api: BookEndNoteApi; store: KeyValueStore; owner: Owner };

/** Storage key: `mothli.bookEndNote:<owner>:<book>`, holding "yes". */
export const bookEndNoteKey = (owner: string, bookId: string) => `mothli.bookEndNote:${owner}:${bookId}`;

export function bookEndNoteLeft({ store, owner }: Pick<BookEndNotePorts, "store" | "owner">, bookId: string): boolean {
  try {
    return store.getItem(bookEndNoteKey(owner(), bookId)) === "yes";
  } catch {
    return false;
  }
}

function rememberBookEndNote({ store, owner }: Pick<BookEndNotePorts, "store" | "owner">, bookId: string): void {
  try {
    store.setItem(bookEndNoteKey(owner(), bookId), "yes");
  } catch {
    /* Without storage the server's conversation still says it was asked. */
  }
}

/** Ask for the note. Resolves with the checked sentences to show, or null when there is nothing
 * to show: already asked, the day's rest, Mothli busy, offline, or no reply that could be shown. */
export async function leaveBookEndNote(
  ports: BookEndNotePorts,
  bookId: string,
  prepareReadContext: PrepareReadContext,
  isCurrent: () => boolean,
): Promise<string | null> {
  const { api } = ports;
  if (bookEndNoteLeft(ports, bookId) || !api.askBookStream) return null;
  // Claimed before anything is asked: a reload while the reply streams never asks twice.
  rememberBookEndNote(ports, bookId);
  try {
    const stored = await api.bookConversation?.(bookId);
    if (stored?.turns?.some((turn) => turn.role === "user" && turn.content.trim() === BOOK_END_LINE))
      return null;
    const point = await prepareReadContext();
    if (!point || !isCurrent()) return null;
    const sentences: string[] = [];
    const answer = await api.askBookStream(bookId, BOOK_END_LINE, point.available_chapter, point,
      (sentence) => sentences.push(sentence));
    if (!answer || answer.insufficient_evidence || !isCurrent()) return null;
    // The same check the chat panel makes of any reply (`replyOutOfBounds`), up to the frontier.
    if (replyOutOfBounds(answer, point.available_chapter, point))
      return null;
    const text = sentences.join(" ").trim();
    return text || null;
  } catch {
    // The day's rest (or the app's), Mothli still busy, the plan stopped, offline: nothing shown,
    // and the note is not asked again.
    return null;
  }
}
