/** What the reader is shown: every fixed line of the companion's conversations, and how a reply
 * becomes the words on screen. Moved unchanged from `AskTheBook.tsx`, `HomeChat.tsx`,
 * `SelectionAssistant.tsx` and `ui/companionPause.ts`; the free taste's, a picked name's and the first
 * session's, which the apps say too. */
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
/** A reply that failed one of the checks (`checks.ts`), shown in place of it. */
export const UNCHECKED_REPLY = "I couldn’t check that reply against your read pages. Try again?";
/** A passage reply whose source is not the passage picked, shown in place of it. */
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

// ---- The free taste (ui/MothliPlan.tsx). ----
/** The free taste (ADR 0066): the first three chapters' cast and story in one book, before the plan. */
export const TASTE = {
  open: "The first three chapters are on me: who’s who, and the story so far. It’s free, in one book. Shall it be this one?",
  read: "Read your first chapter and I’ll show you who’s who, free.",
  waiting: "I’m still gathering my notes on these chapters. Have another look in a little while.",
  elsewhere: "Your free look was in another of your books. Join me on the plan and I’ll read this one with you too.",
  failed: "That didn’t go through. Try again in a moment.",
};
export const TASTE_YES = "Yes, this book";
export const TASTE_DOOR = "See who’s who, free";
/** Under the cast and the story once the reader has finished the last chapter of it. */
export const tasteEnd = (chapter: string | null) =>
  `That’s the free part of this book${chapter ? `, up to the end of ${chapter}` : ""}. Join me on the plan and I’ll keep up with you to the last page.`;

// ---- A picked name (reader/SelectionLookup.tsx, ADR 0067). ----
/** The button that opens the card of the person, place, group or thing the picked text names. */
export const nameQuestion = (name: string, type?: string) =>
  !type || type === "character" ? `Who is ${name}?` : `About ${name}`;

// ---- The first session (companion/firstSession.ts, ADR 0069). ----
/** The free library's three books on an empty shelf. */
export const FIRST_BOOKS_LINE = "Start with one of these and you’ll be reading in a moment.";
export const FIRST_BOOKS_TITLE = "Free, and open on page one";
/** On a new reader's first pages, until they pick something: where a finger does it, and a mouse. */
export const HOLD_A_WORD = "Hold any word to see what it means.";
export const DOUBLE_CLICK_A_WORD = "Double-click any word to see what it means.";
/** A chapter's title as Mothli says it. An illustrated edition runs a picture's caption into the
 * heading under it ("He rode a black horse. CHAPTER III."): the chapter alone is said. */
export const chapterSaid = (title: string) =>
  title.replace(/^(?:.*[^\w\s]\s*)?chapter\s*([ivxlcdm]+|\d+)\.?$/i, (_, number: string) => `Chapter ${number.toUpperCase()}`);
/** At the end of a chapter, once in a book, while the free taste may be had in it (`TASTE_DOOR`). */
export const tasteAsk = (chapter: string) => `That’s ${chapter} read. Shall I show you who’s who so far?`;
/** At the foot of the first cast a reader sees. */
export const CAST_LINE = "On the page, the names I know carry a dotted line. Press one whenever you forget who they are.";
export const TRY_TITLE = "Things to try";
export const TRY_HIDE = "Hide";
export const TRY = {
  word: "Look up a word",
  cast: "See who’s who in your book",
  name: "Press a name on the page",
  line: "Save a line you like",
  list: "Bring in your Goodreads list",
};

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
