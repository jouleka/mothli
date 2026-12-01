/** Shared fixtures: the error-to-line table (feature inventory section 4.2, 4.3), row by row.
 * Errors are data: `api` is a failure the server answered (the web's `ApiError`), `other` any
 * other error (offline is a `TypeError` from fetch). Every expected line is the exact string. */

export type ErrorFixture =
  | { api: { status: number; message: string; code?: string | null } }
  | { other: string }
  /** A reply the app refused after its checks (`ReplyRejected`), with the line it carries. */
  | { rejected: string };

export const ALLOWANCE_DAY =
  "We’ve talked a lot today — let’s pick this up tomorrow. Your book and your place are right here.";
export const ALLOWANCE_MONTH =
  "We’ve talked a lot this month — let’s pick this up next month. Your book and your place are right here.";

import type { KnownBugId } from "./knownBugs";

/** In the book: what `send` shows, whether "Retry" stands beside it, and whether it is the plan's
 * invitation instead (no line). `passage`: the question was about a picked passage. */
export const BOOK_ERROR_ROWS: {
  name: string; error: ErrorFixture; passage?: boolean; plan?: boolean; line: string | null; retry: boolean | null;
  /** This row pins a known bug (`knownBugs.ts`): today's behaviour, not the specification. */
  knownBug?: KnownBugId;
}[] = [
  { name: "402 mothli_plan: the invitation, no line", error: { api: { status: 402, message: "plan", code: "mothli_plan" } }, plan: true, line: null, retry: null },
  { name: "403 ai_consent_required: the consent step, no line", error: { api: { status: 403, message: "consent", code: "ai_consent_required" } }, plan: true, line: null, retry: null },
  { name: "allowance_reached with the server's message", error: { api: { status: 429, message: ALLOWANCE_MONTH, code: "allowance_reached" } }, line: ALLOWANCE_MONTH, retry: false },
  { name: "allowance_reached without a message", error: { api: { status: 429, message: "", code: "allowance_reached" } }, line: ALLOWANCE_DAY, retry: false },
  { name: "allowance_reached on a 413: the fixed line", error: { api: { status: 413, message: "ceiling", code: "allowance_reached" } }, line: ALLOWANCE_DAY, retry: false },
  { name: "companion_busy", error: { api: { status: 429, message: "busy", code: "companion_busy" } }, line: "Give me a second — I’m still on your last question. Ask again in a moment.", retry: true },
  { name: "413", error: { api: { status: 413, message: "retrieval budget" } }, line: "That’s a lot of pages at once. Pick a passage and we can start there.", retry: false },
  { name: "429 cost ceiling", error: { api: { status: 429, message: "Book Cost Ceiling reached" } }, line: "Mothli is paused for this book: its usage limit has been reached.", retry: false },
  { name: "429 other", error: { api: { status: 429, message: "slow down" } }, line: "Mothli needs a short break. Try again shortly.", retry: true },
  { name: "502 not cleared against read pages", error: { api: { status: 502, message: "reply could not be cleared against your read pages" } }, line: "I couldn’t back that up from your pages, so I’d rather not guess. Try naming the person or moment you mean.", retry: true },
  { name: "502 not cleared, about a passage", error: { api: { status: 502, message: "could not be cleared against the selected passage" } }, passage: true, line: "I couldn’t verify that from the selected passage. Try selecting a little more context.", retry: true },
  { name: "502 other", error: { api: { status: 502, message: "The reply ended early." } }, line: "I couldn’t get a reply. Try again?", retry: true },
  { name: "409", error: { api: { status: 409, message: "position changed" } }, line: "Your reading position changed. Please try again from this page.", retry: true },
  { name: "404 about a passage", error: { api: { status: 404, message: "nope" } }, passage: true, line: "I can’t help with a picked passage here yet. Just ask me about it in your own words.", retry: true },
  { name: "404 in the book", error: { api: { status: 404, message: "nope" } }, line: "I couldn’t get a reply. Try again?", retry: true },
  { name: "ask_timeout", error: { api: { status: 504, message: "slow", code: "ask_timeout" } }, line: "That took too long, so I stopped. Try again?", retry: true },
  { name: "ask_stopped", error: { api: { status: 499, message: "stopped", code: "ask_stopped" } }, line: "I couldn’t get a reply. Try again?", retry: true },
  { name: "503", error: { api: { status: 503, message: "review unavailable" } }, line: "I couldn’t get a reply. Try again?", retry: true },
  { name: "500", error: { api: { status: 500, message: "boom" } }, line: "I couldn’t get a reply. Try again?", retry: true },
  { name: "offline", error: { other: "Failed to fetch" }, line: "I couldn’t get a reply. Try again?", retry: true },
  { name: "a reply that failed its checks: its own line (B1, fixed)", error: { rejected: "I couldn’t check that reply against your read pages. Try again?" }, line: "I couldn’t check that reply against your read pages. Try again?", retry: true },
  { name: "a passage reply that failed its check: its own line (B1, fixed)", error: { rejected: "I couldn’t check that passage. Please select it again." }, passage: true, line: "I couldn’t check that passage. Please select it again.", retry: true },
  { name: "any other error with the same words is still no reply", error: { other: "I couldn’t check that reply against your read pages. Try again?" }, line: "I couldn’t get a reply. Try again?", retry: true },
];

/** In the home chat: a calm pause, an error line, or the plan's invitation (no line). */
export const HOME_ERROR_ROWS: { name: string; error: ErrorFixture; outcome: { plan: true } | { pause: string } | { error: string } }[] = [
  { name: "402 mothli_plan", error: { api: { status: 402, message: "plan", code: "mothli_plan" } }, outcome: { plan: true } },
  { name: "403 ai_consent_required", error: { api: { status: 403, message: "consent", code: "ai_consent_required" } }, outcome: { plan: true } },
  { name: "allowance, book wording becomes the shelf's", error: { api: { status: 429, message: ALLOWANCE_DAY, code: "allowance_reached" } },
    outcome: { pause: "We’ve talked a lot today — let’s pick this up tomorrow. Your books and your place in each are right here." } },
  { name: "allowance without a message", error: { api: { status: 413, message: "", code: "allowance_reached" } },
    outcome: { pause: "We’ve talked a lot today — let’s pick this up tomorrow. Your books and your place in each are right here." } },
  { name: "companion_busy", error: { api: { status: 429, message: "busy", code: "companion_busy" } },
    outcome: { pause: "Give me a second — I’m still on your last question. Ask again in a moment." } },
  { name: "503", error: { api: { status: 503, message: "down" } }, outcome: { error: "Mothli can’t check its reply right now, so it said nothing. Try again in a moment." } },
  { name: "500", error: { api: { status: 500, message: "boom" } }, outcome: { error: "That didn’t go through. Your question is still here." } },
  { name: "429 other", error: { api: { status: 429, message: "slow" } }, outcome: { error: "That didn’t go through. Your question is still here." } },
  { name: "offline", error: { other: "Failed to fetch" }, outcome: { error: "That didn’t go through. Your question is still here." } },
];

/** A chapter closeout Mothli opens with (local mode), other than a 404 (which asks the chat instead). */
export const CLOSEOUT_ERROR_ROWS: { name: string; error: ErrorFixture; line: string }[] = [
  { name: "companion_busy", error: { api: { status: 429, message: "busy", code: "companion_busy" } }, line: "Give me a second — I’m still on your last question. Ask again in a moment." },
  { name: "409 notes not ready", error: { api: { status: 409, message: "x" } }, line: "I’m still taking notes on that chapter. Ask me again in a minute." },
  { name: "429", error: { api: { status: 429, message: "x" } }, line: "Mothli is paused for this book: its usage limit has been reached." },
  { name: "a check failed", error: { other: "unverified" }, line: "I couldn’t gather my thoughts on that chapter. Try again?" },
];

/** "Who was that?" when no names can be had. */
export const PEOPLE_ERROR_ROWS: { name: string; error: ErrorFixture; line: string }[] = [
  { name: "404", error: { api: { status: 404, message: "x" } }, line: "I don’t keep a list of names for this book yet. Ask me about anyone in your own words." },
  { name: "500", error: { api: { status: 500, message: "x" } }, line: "Couldn’t find the names. Try again?" },
  { name: "offline", error: { other: "Failed to fetch" }, line: "Couldn’t find the names. Try again?" },
];

/** What a reply in the book reads as (`readableAnswer`), by its shape. */
export const READABLE_ROWS: { name: string; answer: Record<string, unknown>; text: string }[] = [
  ...([
    ["preparing", "I’m still catching up. Try again in a moment, or pick a passage."],
    ["preparation_failed", "I couldn’t prepare that chapter. You can still pick a passage to discuss."],
    ["not_started", "Pick a passage and let’s start there."],
    ["paratext_only", "We’re still in the opening pages. Pick a passage to talk about."],
    ["ahead", "We haven’t got there yet. I only know the pages you’ve read, so I can’t say what’s coming."],
    ["ready", "I can’t find that in what you’ve read so far. If it’s on these pages, point me to the bit you mean."],
  ] as const).map(([status, text]) => ({ name: `insufficient evidence, ${status}`, answer: { insufficient_evidence: true, status, claims: [] }, text })),
  { name: "insufficient evidence, no status", answer: { insufficient_evidence: true, claims: [] }, text: "I can’t find that in what you’ve read so far. If it’s on these pages, point me to the bit you mean." },
  { name: "a question back", answer: { insufficient_evidence: false, answer_type: "conversation", message: "Which one?", claims: [] }, text: "Which one?" },
  { name: "a question back, no message", answer: { insufficient_evidence: true, answer_type: "conversation", claims: [] }, text: "Which moment do you mean?" },
  { name: "prose with a closing", answer: { insufficient_evidence: false, style: "prose", closing: "Did it read that way?", claims: [{ text: "One." }, { text: "Two." }] }, text: "One. Two. Did it read that way?" },
  { name: "claims as paragraphs", answer: { insufficient_evidence: false, claims: [{ text: "One." }, { text: "Two." }] }, text: "One.\n\nTwo." },
  { name: "recap with an acknowledgment", answer: { insufficient_evidence: false, answer_type: "recap", recap: "So far…", acknowledgment: "Sure.", claims: [] }, text: "Sure.\n\nSo far…" },
  { name: "a calculation first", answer: { insufficient_evidence: false, calculation: "2 + 2 = 4.", claims: [{ text: "Four." }] }, text: "2 + 2 = 4.\n\nFour." },
];
