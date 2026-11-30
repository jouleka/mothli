/** Mothli's note at the end of a book (hosted mode, a reader who pays). The note itself is the
 * companion core's (`companion/bookEndNote.ts`); this gives it the web's `api` and this browser's
 * storage, and says when moving the chapter counter finished the book. */
import { api, type Atom, type ReadFrontier } from "../api";
import * as core from "../companion/bookEndNote";
import { browserOwner, browserStore } from "../companion/web";
import { chapterCount, chaptersFinished } from "./chapterPlace";

export { BOOK_END_LINE } from "../companion/bookEndNote";

const ports = (): core.BookEndNotePorts => ({ api, store: browserStore, owner: browserOwner });

export function bookEndNoteLeft(bookId: string): boolean {
  return core.bookEndNoteLeft(ports(), bookId);
}

/** Whether moving the chapter counter from `previous` to `bookmark` finished the book: the last of
 * its chapters, as the footer counts them, is now done. Opening a finished book is not finishing. */
export function finishedTheBook(atoms: Atom[], previous: number | null, bookmark: number): boolean {
  const total = chapterCount(atoms);
  if (previous == null || total < 1) return false;
  return chaptersFinished(atoms, previous) < total && chaptersFinished(atoms, bookmark) >= total;
}

/** Ask for the note. Resolves with the checked sentences to show, or null when there is nothing
 * to show: already asked, the day's rest, Mothli busy, offline, or no reply that could be shown. */
export function leaveBookEndNote(
  bookId: string,
  prepareReadContext: () => Promise<ReadFrontier | null>,
  isCurrent: () => boolean,
): Promise<string | null> {
  return core.leaveBookEndNote(ports(), bookId, prepareReadContext, isCurrent);
}
