/** What the reader is shown: every fixed line of the companion's conversations, and how a reply
 * becomes the words on screen. Moved unchanged from `AskTheBook.tsx`, `HomeChat.tsx`,
 * `SelectionAssistant.tsx` and `ui/companionPause.ts`. */
import type { AskAnswer } from "./wire";

// ---- Pauses (ui/companionPause.ts): ADR 0041 section 6. ----
export const ALLOWANCE_LINE =
  "We’ve talked a lot today — let’s pick this up tomorrow. Your book and your place are right here.";
export const BUSY_LINE = "Give me a second — I’m still on your last question. Ask again in a moment.";
/** In the home chat, the reader is on their shelf: the pause speaks of the books (only these words change). */
export const BOOK_PLACE = "Your book and your place are right here.";
export const SHELF_PLACE = "Your books and your place in each are right here.";

// ---- The book's conversation (AskTheBook.tsx). ----
export const BOOK_USAGE_LIMIT_MESSAGE =
  "Mothli is paused for this book: its usage limit has been reached.";
export const REQUEST_TOO_LARGE_MESSAGE = "That’s a lot of pages at once. Pick a passage and we can start there.";
export const HISTORY_UNREACHABLE = "I can’t reach our earlier conversation right now, so I’m not showing it.";
export const CLEAR_FAILED = "I couldn’t clear our conversation just now, so it is still here.";
/** For a stored question with no stored reply: every sentence of that reply was held back, and
 * the server's copy does not say which fixed line the reader saw then. */
export const NO_REPLY_KEPT = "I didn’t have an answer for that from what you’d read.";
/** Thrown when a reply fails one of the checks (`checks.ts`). Known bug B1, pinned at 1624976
 * (`fixtures/knownBugs.ts`): never shown; the reader sees `NO_REPLY` instead. */
export const UNCHECKED_REPLY = "I couldn’t check that reply against your read pages. Try again?";
/** Thrown when a passage reply's source is not the passage picked. Known bug B1 as above: never
 * shown; the reader sees `NO_REPLY` instead. */
export const UNCHECKED_PASSAGE = "I couldn’t check that passage. Please select it again.";
export const SHORT_BREAK = "Mothli needs a short break. Try again shortly.";
export const PASSAGE_UNVERIFIED = "I couldn’t verify that from the selected passage. Try selecting a little more context.";
export const PAGES_UNVERIFIED =
  "I couldn’t back that up from your pages, so I’d rather not guess. Try naming the person or moment you mean.";
export const POSITION_CHANGED = "Your reading position changed. Please try again from this page.";
export const TOO_LONG = "That took too long, so I stopped. Try again?";
export const NO_REPLY = "I couldn’t get a reply. Try again?";
/** Said when the server has no help for a picked passage (a 404: hosted mode, for now). */
export const PASSAGE_HELP_ABSENT =
  "I can’t help with a picked passage here yet. Just ask me about it in your own words.";
// A chapter closeout Mothli opens with (local mode).
export const CLOSEOUT_NOT_READY = "I’m still taking notes on that chapter. Ask me again in a minute.";
export const CLOSEOUT_FAILED = "I couldn’t gather my thoughts on that chapter. Try again?";
// "Who was that?"
export const NO_NAMES_KEPT = "I don’t keep a list of names for this book yet. Ask me about anyone in your own words.";
export const NAMES_FAILED = "Couldn’t find the names. Try again?";

// ---- The home conversation (HomeChat.tsx). ----
export const NOTHING_SHOWN = "We haven’t got there yet, or I don’t have enough from what we’ve read to say.";
export const HOME_THINKING = "Mothli is thinking it over.";
export const HOME_UNCHECKED = "Mothli can’t check its reply right now, so it said nothing. Try again in a moment.";
export const HOME_FAILED = "That didn’t go through. Your question is still here.";

/** A reply in the book, as the reader reads it. */
export function readableAnswer(answer: AskAnswer): string {
  return [answer.calculation, readableBookAnswer(answer)].filter(Boolean).join("\n\n");
}
function readableBookAnswer(answer: AskAnswer): string {
  if (answer.answer_type === "conversation") return answer.message ?? "Which moment do you mean?";
  if (answer.insufficient_evidence) {
    switch (answer.status) {
      case "preparing":
        return "I’m still catching up. Try again in a moment, or pick a passage.";
      case "preparation_failed":
        return "I couldn’t prepare that chapter. You can still pick a passage to discuss.";
      case "not_started":
        return "Pick a passage and let’s start there.";
      case "paratext_only":
        return "We’re still in the opening pages. Pick a passage to talk about.";
      case "ahead":
        return "We haven’t got there yet. I only know the pages you’ve read, so I can’t say what’s coming.";
      default:
        return "I can’t find that in what you’ve read so far. If it’s on these pages, point me to the bit you mean.";
    }
  }
  const body = answer.answer_type === "recap"
    ? (answer.recap ?? "")
    : answer.style === "prose"
      ? [...answer.claims.map((claim) => claim.text), answer.closing].filter(Boolean).join(" ")
      : answer.claims.map((claim) => claim.text).join("\n\n");
  return [answer.acknowledgment, body].filter(Boolean).join("\n\n");
}
