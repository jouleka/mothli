/** Bugs found when the companion core was extracted, pinned at 1624976. While a bug is open
 * (`fixedIn: null`) the rows and tests that carry `knownBug` or its title reproduce the behaviour
 * on purpose, and are NOT the specification. Once fixed, the rows describe the correct behaviour
 * and this entry records what was wrong and which commit fixed it. */

export type KnownBugId = "B1" | "B2";

export const KNOWN_BUGS: Record<KnownBugId, {
  title: string;
  pinnedAt: "1624976";
  where: string;
  /** What the reader got while the bug stood. */
  before: string;
  /** The correct behaviour. */
  now: string;
  /** The commit (by subject) that fixed it, or null while it is open. */
  fixedIn: string | null;
}> = {
  B1: {
    title: "fixed bug B1: a reply that fails a check shows its own line",
    pinnedAt: "1624976",
    where: "bookChat.ts sendQuestion throws ReplyRejected; errors.ts askErrorLine shows its message",
    before: "I couldn’t get a reply. Try again?",
    now: "I couldn’t check that reply against your read pages. Try again?",
    fixedIn: "Say when Mothli's reply failed its checks, rather than that no reply came",
  },
  B2: {
    title: "fixed bug B2: the kept question is kept for this visit when storage fails",
    pinnedAt: "1624976",
    where: "keptQuestion.ts: read() now prefers this visit's copy after a refused write; the reader's lookup is guarded",
    before: "storage that refuses writes lost the question; storage that refuses reads made keeping it throw",
    now: "the question is kept in memory for this visit; storage that works is still read each time",
    fixedIn: "Keep a reader's question for the visit when the browser's storage is full or blocked",
  },
};
