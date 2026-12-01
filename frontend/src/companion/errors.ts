/** How a failed call becomes what the reader is shown: a pause said calmly, the invitation (no line
 * at all), or an error line, and whether "Retry" stands beside it. Moved unchanged from
 * `ui/companionPause.ts`, `AskTheBook.tsx` (`send`'s catch, the closeout and "Who was that?") and
 * `HomeChat.tsx` (`send`'s catch).
 *
 * Which errors are the server's is the one thing told from outside (`isApiFailure`: the web's
 * `instanceof ApiError`), so a pause, a plan refusal and a status are recognised exactly as the
 * web recognises them. An app makes one set and shares it between its panels: the allowance lines
 * it has said are remembered across them. */
import {
  ALLOWANCE_LINE,
  BOOK_PLACE,
  BOOK_USAGE_LIMIT_MESSAGE,
  BUSY_LINE,
  CLEAR_FAILED,
  CLOSEOUT_FAILED,
  CLOSEOUT_NOT_READY,
  HOME_FAILED,
  HOME_UNCHECKED,
  NAMES_FAILED,
  NO_NAMES_KEPT,
  NO_REPLY,
  PAGES_UNVERIFIED,
  PASSAGE_HELP_ABSENT,
  PASSAGE_UNVERIFIED,
  POSITION_CHANGED,
  REQUEST_TOO_LARGE_MESSAGE,
  SHELF_PLACE,
  SHORT_BREAK,
  TOO_LONG,
} from "./lines";
import { ReplyRejected } from "./checks";
import type { IsApiFailure } from "./ports";
import { AI_CONSENT_REQUIRED, MOTHLI_PLAN } from "./standing";

export type CompanionErrors = {
  /** Whether a failure is the server's answer (the web: `instanceof ApiError`). */
  isApiFailure: IsApiFailure;
  /** What the chats say when Mothli has to stop for a while in hosted mode (ADR 0041 section 6):
   * the line to show, and whether asking again now could help (it cannot at the allowance).
   * `shelf`: said in the home chat, so it speaks of the books rather than one book. */
  companionPause: (reason: unknown, options?: { shelf?: boolean }) => { line: string; final: boolean } | null;
  /** Mothli needs the plan (ADR 0045), or the reader's OK about AI companies first (ADR 0047): no
   * line at all; the panel shows its invitation, or the consent step. */
  needsPlan: (reason: unknown) => boolean;
  /** A line shown at the allowance: no "Retry" beside it, since asking again now cannot work. */
  isAllowanceLine: (line: string) => boolean;
  /** The line under a question in the book that got no reply, or whose reply failed its checks
   * (`ReplyRejected`: its own line). Never called for `needsPlan`. `passage`: the question was
   * about a picked passage. */
  askErrorLine: (reason: unknown, passage: boolean) => string;
  /** Whether "Retry" stands beside an error line in the book's conversation. */
  retryOffered: (line: string) => boolean;
  /** The line when a chapter closeout Mothli opens with fails (other than a 404). */
  closeoutErrorLine: (reason: unknown) => string;
  /** The line when "Who was that?" cannot find names (never called for `needsPlan`). */
  peopleErrorLine: (reason: unknown) => string;
  /** The home chat's answer to a failed question (never called for `needsPlan`): a calm pause, or
   * an error line. */
  homeFailure: (reason: unknown) => { pause: string } | { error: string };
};

export function createCompanionErrors(isApiFailure: IsApiFailure): CompanionErrors {
  const finalLines = new Set([ALLOWANCE_LINE]);

  // ui/companionPause.ts
  const companionPause: CompanionErrors["companionPause"] = (reason, { shelf = false } = {}) => {
    if (!isApiFailure(reason)) return null;
    if (reason.code === "allowance_reached") {
      const said = reason.message && reason.status === 429 ? reason.message : ALLOWANCE_LINE;
      const line = shelf ? said.replace(BOOK_PLACE, SHELF_PLACE) : said;
      finalLines.add(line);
      return { line, final: true };
    }
    if (reason.code === "companion_busy") return { line: BUSY_LINE, final: false };
    return null;
  };
  // Mothli is closed to the reader, for the plan or (checked first by the server) for consent: the
  // question is kept and the panel shows what opens Mothli again, never an error line.
  const needsPlan = (reason: unknown) =>
    isApiFailure(reason) && (reason.code === MOTHLI_PLAN || reason.code === AI_CONSENT_REQUIRED);
  const isAllowanceLine = (line: string) => finalLines.has(line);

  return {
    isApiFailure,
    companionPause,
    needsPlan,
    isAllowanceLine,
    // AskTheBook.tsx, `send`
    askErrorLine: (reason, passage) =>
      companionPause(reason)?.line ??
      (isApiFailure(reason) && reason.status === 413
        ? REQUEST_TOO_LARGE_MESSAGE
        : isApiFailure(reason) && reason.status === 429
        ? /cost ceiling/i.test(reason.message)
          ? BOOK_USAGE_LIMIT_MESSAGE
          : SHORT_BREAK
        : isApiFailure(reason) && reason.status === 502 && /cleared against (your read pages|the selected passage)/i.test(reason.message)
        ? passage
          ? PASSAGE_UNVERIFIED
          : PAGES_UNVERIFIED
        : isApiFailure(reason) && reason.status === 409
        ? POSITION_CHANGED
        : passage && isApiFailure(reason) && reason.status === 404
        ? PASSAGE_HELP_ABSENT
        : isApiFailure(reason) && reason.code === "ask_timeout"
        ? TOO_LONG
        : reason instanceof ReplyRejected
        ? reason.message
        : NO_REPLY),
    // AskTheBook.tsx, the status line's "Retry"
    retryOffered: (line) =>
      line !== BOOK_USAGE_LIMIT_MESSAGE && line !== REQUEST_TOO_LARGE_MESSAGE && line !== CLEAR_FAILED && !isAllowanceLine(line),
    // AskTheBook.tsx, the closeout seed
    closeoutErrorLine: (reason) =>
      companionPause(reason)?.line ??
      (isApiFailure(reason) && reason.status === 409
        ? CLOSEOUT_NOT_READY
        : isApiFailure(reason) && reason.status === 429
          ? BOOK_USAGE_LIMIT_MESSAGE
          : CLOSEOUT_FAILED),
    // AskTheBook.tsx, `openPeople`
    peopleErrorLine: (reason) => (isApiFailure(reason) && reason.status === 404 ? NO_NAMES_KEPT : NAMES_FAILED),
    // HomeChat.tsx, `send`
    homeFailure: (reason) => {
      const paused = companionPause(reason, { shelf: true });
      if (paused) return { pause: paused.line };
      return { error: isApiFailure(reason) && reason.status === 503 ? HOME_UNCHECKED : HOME_FAILED };
    },
  };
}
