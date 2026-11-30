/** Known bugs pinned at 1624976. The fixture rows that carry `knownBug` reproduce today's
 * behaviour on purpose, so the web and the apps stay identical until the owner decides; they are
 * NOT the specification. To fix one: change `shownToday` to `intended` here, update the rows that
 * name it, and fix the code (a behaviour change, in its own pull request). */

export type KnownBugId = "B1" | "B2";

export const KNOWN_BUGS: Record<KnownBugId, {
  title: string; pinnedAt: "1624976"; where: string; shownToday: string; intended: string;
}> = {
  B1: {
    title: "known bug pinned at 1624976: a reply that fails a check shows the generic line",
    pinnedAt: "1624976",
    where: "bookChat.ts sendQuestion (throws a plain Error) and errors.ts askErrorLine (reads only ApiError fields)",
    shownToday: "I couldn’t get a reply. Try again?",
    intended: "I couldn’t check that reply against your read pages. Try again?",
  },
  B2: {
    title: "known bug pinned at 1624976: the kept question's in-memory copy is unreachable",
    pinnedAt: "1624976",
    where: "keptQuestion.ts: read() trusts storage that answers null after a failed write; owner() is called outside the try",
    shownToday: "storage that refuses writes loses the question; storage that refuses reads makes keeping it throw",
    intended: "the question is kept in memory for this visit",
  },
};
