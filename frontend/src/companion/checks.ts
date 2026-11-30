/** The checks the app makes of what the server sends before anything of it is shown. The server
 * has already checked every sentence; these refuse to show a reply that claims more than the
 * question asked for. Moved unchanged from `AskTheBook.tsx` and `bookEndNote.ts`. A check that
 * fails means nothing is shown (true = reject). */
import type { AskAnswer, AskCitation, ReadFrontier } from "./wire";

/** A reply the app refused to show because it failed one of these checks. Its message is the line
 * the reader is shown (`UNCHECKED_REPLY`, `UNCHECKED_PASSAGE`), as distinct from a reply that never
 * came (`NO_REPLY`). */
export class ReplyRejected extends Error {}

/** The chapter a question asks up to: the reader's chapter counter, or the read frontier's
 * chapter when that is further (AskTheBook.tsx `send`). */
export function requestBookmarkOf(bookmark: number, readPoint: ReadFrontier | null): number {
  return Math.max(bookmark, readPoint?.available_chapter ?? 0);
}

/** The three checks of a reply in the book (AskTheBook.tsx `send`; the book-end note makes the
 * same three): it speaks from a chapter past the one asked up to; it cites a chapter past it; or
 * it was asked with a read frontier and does not answer from that same frontier. */
export function replyOutOfBounds(
  result: Pick<AskAnswer, "as_of_chapter" | "citations" | "read_frontier">,
  requestBookmark: number,
  readPoint: ReadFrontier | null,
): boolean {
  return !!(
    result.as_of_chapter > requestBookmark ||
    result.citations.some((citation) => citation.ordinal > requestBookmark) ||
    (readPoint && result.read_frontier?.id !== readPoint.id)
  );
}

/** A reply about a picked passage (local mode) must cite that passage: the same chapter and the
 * same place in it. */
export function passageReplyOutOfBounds(
  citation: (AskCitation & { cfi?: string }) | null,
  anchor: { atom: number; cfi: string },
): boolean {
  return !!(citation && (citation.ordinal !== anchor.atom || citation.cfi !== anchor.cfi));
}

/** A chapter closeout Mothli opens with (local mode): nothing past the reader's chapter counter. */
export function closeoutOutOfBounds(result: Pick<AskAnswer, "as_of_chapter" | "citations">, bookmark: number): boolean {
  return result.as_of_chapter > bookmark || result.citations.some((citation) => citation.ordinal > bookmark);
}

/** "Who was that?": a cast list from past the reader's chapter counter is not shown. */
export function castOutOfBounds(asOfChapter: number, bookmark: number): boolean {
  return asOfChapter > bookmark;
}

/** "Who was that?" from read pages: the names must come from the same read frontier asked with. */
export function namesFromPoint(answerFrontier: Pick<ReadFrontier, "id">, point: Pick<ReadFrontier, "id">): boolean {
  return answerFrontier.id === point.id;
}

/** Which exchanges the conversation shows (AskTheBook.tsx): the server's (it decides which stored
 * turns may be shown, from what is read now), a passage reply, and any other kept only here while
 * it is from no further than the chapter the reader has reached. */
export function exchangeShown(
  exchange: { stored?: boolean; passage?: boolean; answer: Pick<AskAnswer, "as_of_chapter"> },
  bookmark: number,
): boolean {
  return !!(exchange.stored || exchange.passage || exchange.answer.as_of_chapter <= bookmark);
}
