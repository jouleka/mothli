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
};

/** The code every gated route answers a reader who does not pay with. */
export const MOTHLI_PLAN = "mothli_plan";
/** The code every gated route answers, before the plan, a reader whose answer about sending their
 * reading to Mothli's AI companies does not allow it (ADR 0047 part 7): a no, or a yes to an
 * older version of the question. Mothli is closed to them until they say yes to the current one. */
export const AI_CONSENT_REQUIRED = "ai_consent_required";

const STATES = new Set(["new", "paying", "ended"]);

const whyOf = (value: unknown): MothliStanding["why"] => (value === "plan" ? "plan" : null);

/** The server's object, checked; anything else is "nothing told". */
export function standingOf(value: unknown): MothliStanding | null {
  if (!value || typeof value !== "object") return null;
  const { state, why } = value as Record<string, unknown>;
  if (typeof state !== "string" || !STATES.has(state)) return null;
  return { state: state as MothliStanding["state"], why: state === "ended" ? whyOf(why) : null };
}

/** Whether Mothli is closed to the reader in this state (new or ended): the invitation stands in
 * place of each Mothli panel. Null (the server told nothing) and paying show Mothli. */
export function closedIn(state: MothliStanding["state"] | undefined): boolean {
  return state === "new" || state === "ended";
}

export type StandingStore = {
  /** Set from the session (and in tests). `readerEmail` is prefilled in the plan sheet's checkout. */
  set: (next: unknown, readerEmail?: string | null) => void;
  get: () => MothliStanding | null;
  email: () => string | null;
  /** The server refused a Mothli route with `mothli_plan`: why `plan` is a reader whose plan or
   * gift stopped, anything else one who has never had either. */
  notePlan: (why: unknown) => void;
  /** The plan sheet says the reader is on the plan. */
  noteJoined: () => void;
  /** Whether Mothli is closed to the reader now (new or ended). */
  closed: () => boolean;
  subscribe: (listener: () => void) => () => void;
};

/** One copy of the server's last word; an app keeps exactly one. */
export function createStandingStore(): StandingStore {
  let standing: MothliStanding | null = null;
  let email: string | null = null;
  const listeners = new Set<() => void>();
  const tell = () => listeners.forEach((listener) => listener());
  return {
    set: (next, readerEmail) => {
      standing = standingOf(next);
      if (readerEmail !== undefined) email = readerEmail;
      tell();
    },
    get: () => standing,
    email: () => email,
    notePlan: (why) => {
      const next: MothliStanding = whyOf(why) === "plan" ? { state: "ended", why: "plan" } : { state: "new", why: null };
      if (standing?.state === next.state && standing.why === next.why) return;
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
