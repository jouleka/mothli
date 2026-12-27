/** Hosted mode: where the reader stands with Mothli (ADR 0045 step 5, ADR 0046), as the app knows
 * it now. Moved from `ui/mothliStanding.ts`, which keeps the web's one store and its React hooks.
 *
 * It starts from the session's `mothli` and changes, without a reload, when the server says so:
 * any Mothli route answering `402 mothli_plan` (a question, a stored conversation, the cast, the
 * notes, or a reply refused mid-stream), and the plan sheet saying the reader is on the plan.
 * `new` is a reader who has never had a plan or a gift; `ended` one whose plan or gift stopped.
 * Null where the server told nothing (local mode, no chat, the plan unreadable just then,
 * offline): the app then behaves exactly as before. Only the server decides; this is the app's
 * copy of its last word. */

export type MothliStanding = {
  state: "new" | "paying" | "ended";
  why: "plan" | null;
  /** The free taste (ADR 0066), told only to a new reader while the server has it on: the one
   * book they chose and the last chapter it shows, both null until they choose. */
  taste?: { book_id: string | null; through: number | null };
};

/** The code every gated route answers a reader who does not pay with. */
export const MOTHLI_PLAN = "mothli_plan";
/** The code every gated route answers, before the plan, a reader whose answer about sending their
 * reading to Mothli's AI companies does not allow it (ADR 0047 part 7): a no, or a yes to an
 * older version of the question. Mothli is closed to them until they say yes to the current one. */
export const AI_CONSENT_REQUIRED = "ai_consent_required";

const STATES = new Set(["new", "paying", "ended"]);

function tasteOf(value: unknown): MothliStanding["taste"] {
  if (!value || typeof value !== "object") return undefined;
  const { book_id, through } = value as Record<string, unknown>;
  return typeof book_id === "string" && typeof through === "number"
    ? { book_id, through } : { book_id: null, through: null };
}

const whyOf = (value: unknown): MothliStanding["why"] => (value === "plan" ? "plan" : null);

/** The server's object, checked; anything else is "nothing told". */
export function standingOf(value: unknown): MothliStanding | null {
  if (!value || typeof value !== "object") return null;
  const { state, why, taste } = value as Record<string, unknown>;
  if (typeof state !== "string" || !STATES.has(state)) return null;
  const offered = state === "new" ? tasteOf(taste) : undefined;
  return { state: state as MothliStanding["state"], why: state === "ended" ? whyOf(why) : null,
    ...(offered && { taste: offered }) };
}

/** The free taste in one book: the last chapter it shows when it is running here, `offer` before
 * the reader has chosen a book, `elsewhere` when they chose another; null when there is none. */
export function tasteIn(standing: MothliStanding | null, bookId: string): number | "offer" | "elsewhere" | null {
  const taste = standing?.taste;
  if (!taste) return null;
  return taste.book_id === null ? "offer" : taste.book_id === bookId ? taste.through : "elsewhere";
}

/** Whether a finished chapter may offer the free taste in this book: not to a reader who said no to
 * the notice about AI companies, or whose yes is out of date. One who never answered it is offered
 * it, and answers it in the cast, before anything is shown. */
export function mayOfferTaste(standing: MothliStanding | null, need: "no" | "changed" | "asked" | null, bookId: string): boolean {
  return (need === null || need === "asked") && tasteIn(standing, bookId) === "offer";
}
/** What the device notes once it has: once before that answer, and once after it, when the notes
 * the answer started may be ready. */
export const tasteNote = (need: "no" | "changed" | "asked" | null, bookId: string) =>
  `taste:${bookId}${need ? ":unanswered" : ""}` as const;

/** Whether Mothli is closed to the reader in this state (new or ended): the invitation stands in
 * place of each Mothli panel. Null (the server told nothing) and paying show Mothli. */
export function closedIn(state: MothliStanding["state"] | undefined): boolean {
  return state === "new" || state === "ended";
}

export type StandingStore = {
  set: (next: unknown) => void;
  get: () => MothliStanding | null;
  /** The server refused a Mothli route with `mothli_plan`: why `plan` is a reader whose plan or
   * gift stopped, anything else one who has never had either. `book` is the book asked about: a
   * refusal in the book of the free taste means the taste is over. */
  notePlan: (why: unknown, book?: string | null) => void;
  /** The plan sheet says the reader is on the plan. */
  noteJoined: () => void;
  /** Whether Mothli is closed to the reader now (new or ended). */
  closed: () => boolean;
  subscribe: (listener: () => void) => () => void;
};

/** One copy of the server's last word; an app keeps exactly one. */
export function createStandingStore(): StandingStore {
  let standing: MothliStanding | null = null;
  const listeners = new Set<() => void>();
  const tell = () => listeners.forEach((listener) => listener());
  return {
    set: (next) => {
      standing = standingOf(next);
      tell();
    },
    get: () => standing,
    notePlan: (why, book) => {
      const next: MothliStanding = whyOf(why) === "plan" ? { state: "ended", why: "plan" } : { state: "new", why: null };
      const over = !!book && standing?.taste?.book_id === book;
      if (standing?.state === next.state && standing.why === next.why && !over) return;
      standing = next;
      tell();
    },
    noteJoined: () => {
      standing = { state: "paying", why: null };
      tell();
    },
    closed: () => closedIn(standing?.state),
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}
