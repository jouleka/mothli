/** The checks the app makes of what the server sends before anything of it is shown. The server
 * has already checked every sentence; these refuse to show a reply that claims more than the
 * question asked for. Moved unchanged from `AskTheBook.tsx` and `bookEndNote.ts`. A check that
 * fails means nothing is shown (true = reject). */
import type { AnswerPassage, AskAnswer, AskCitation, BookTurn, ReadFrontier } from "./wire";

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
  result: Pick<AskAnswer, "as_of_chapter" | "citations" | "read_frontier" | "passages">,
  requestBookmark: number,
  readPoint: ReadFrontier | null,
  bookId?: string,
): boolean {
  return !!(
    result.passages?.some((p) => !Number.isInteger(p.atom) || p.atom < 1 ||
      p.atom > requestBookmark || (bookId !== undefined && p.book_id !== bookId)) ||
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

/** Locally kept answers carry ids only. Require the same assistant turn and every source
 * in the server's current view. Losing access, a reset or clearing history hides the answer. */
export function checkedSavedReply<T extends { body: string; passageIds?: string[]; passages?: AnswerPassage[] }>(
  reply: T, turns: BookTurn[], bookId: string, before?: (bookId: string) => unknown,
): (T & { passages?: AnswerPassage[] }) | null {
  if (reply.passageIds === undefined) return reply.passages ? null : reply;
  const ids = reply.passageIds;
  if (!Array.isArray(ids) || !ids.length || ids.length > 2) return null;
  const turn = turns.find(t => t.role === "assistant" && t.content === reply.body &&
    t.passages?.length === ids.length && t.passages.every((p, i) => (p.book_id === bookId || before?.(p.book_id)) && p.id === ids[i]));
  return turn ? { ...reply, passages: turn.passages } : null;
}

/** Narrow the candidates for checkedSavedReply without trusting a single ID as proof.
 * One source can belong to more than one answer, including two-source answers. */
export function indexPassageTurns(turns: BookTurn[]): Map<string, BookTurn[]> {
  const index = new Map<string, BookTurn[]>();
  for (const turn of turns) {
    const first = turn.passages?.[0]?.id;
    if (!first || turn.role !== "assistant") continue;
    const matches = index.get(first);
    if (matches) matches.push(turn);
    else index.set(first, [turn]);
  }
  return index;
}
