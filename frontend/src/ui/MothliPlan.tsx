/** Hosted mode: what a reader sees of the gate (ADR 0045 section 6, ADR 0046).
 *
 * The invitation, for a reader who does not pay, in place of a panel's content (the chat in a
 * book, the home chat, the cast, "Story so far"): worded for a reader who has never had Mothli
 * (`new`) or for one whose plan ended (`plan`), with one button that opens the plan sheet.
 * Joining updates where the reader stands at once, and each panel comes back without a reload.
 *
 * A question the reader asks anyway is kept (`KeptQuestion`): their own words stay on screen, the
 * invitation speaks of their book and their place in it, and the question is sent once they join.
 *
 * No number of replies, no counter, no countdown, no price, never "unlimited". */
import { type RefObject, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import { PLAN_TITLE_NEW, PlanSheet } from "../shelf/PlanSheet";
import { aiConsentNeeded } from "./aiConsent";
import { Button } from "./Button";
import { Moth } from "./Moth";
import { MothliConsent } from "./MothliConsent";
import {
  mothliClosed,
  type MothliStanding,
  noteMothliJoined,
  noteTaste,
  setMothliStanding,
  useAiConsentNeed,
  useTaste,
} from "./mothliStanding";
import "./mothli-plan.css";

export const INVITATIONS: Record<"new" | "plan", string> = {
  new: "Hi, I’m Mothli! I’d love to read along with you. I only know the pages you’ve read, so no spoilers, promise. Join me on the plan and you can ask me anything. Your books, your place and your highlights stay free, always.",
  plan: "Your plan has ended, so I’m taking a little rest. Your books, your place and your highlights stay right here, free, always. Come back any time and we’ll pick up right where we left off.",
};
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
/** The invitation under a question the reader asked anyway: their book, by name, and their place
 * in it (the chapter they are in, as the footer names it), never anything past it. At home there
 * is no one book, so neither is named. */
export function keptInvitation(
  why: MothliStanding["why"],
  book: { title?: string | null; place?: string | null } = {},
): string {
  const pages = `the pages${book.title ? ` of ${book.title}` : ""} you’ve read so far${book.place ? `, up to your page in ${book.place}` : ""}`;
  return why === "plan"
    ? `Ooh, I’ve missed these! I’d love to answer, using only ${pages}. Come back to the plan and I’ll answer right away.`
    : `Ooh, good one! I’d love to answer, using only ${pages}. Join me on the plan and I’ll answer right away.`;
}
/** Under the question once the reader has said not now, and whenever they come back to it. */
export const KEPT_FOR_YOU = "I’ll keep this for you.";
/** Said to a screen reader when a question is kept, since focus stays in the box. */
export const KEPT_SAID = "Your question is kept, with a note from Mothli just above.";
export const KEEP_TALKING = "Keep talking with Mothli";
/** The invitation's button for a reader who has never talked with Mothli. */
export const START_TALKING = PLAN_TITLE_NEW;

/** The plan sheet as the invitations open it. Joining updates where the reader stands, and the
 * panel comes back in the invitation's place. Closed without joining: focus goes back to the
 * button, `onDeclined` is told, and a reader already on the plan from elsewhere (another tab,
 * another device) gets the panel back. */
export function usePlanSheet(onDeclined?: () => void) {
  const [seeing, setSeeing] = useState(false);
  const joined = useRef(false);
  const backToButton = useRef(false);
  const buttonRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (seeing) return;
    if (joined.current) {
      // The panel comes back in its place; it puts focus where the reader can carry on.
      noteMothliJoined();
    } else if (backToButton.current) {
      backToButton.current = false;
      buttonRef.current?.focus();
    }
  }, [seeing]);

  const close = () => {
    if (!joined.current) {
      backToButton.current = true;
      onDeclined?.();
      void api.plan()
        .then((plan) => {
          if (plan.state === "paying" && mothliClosed()) setMothliStanding({ state: plan.state, why: plan.why });
        })
        .catch(() => { /* Nothing changes. */ });
    }
    setSeeing(false);
  };

  const sheet = seeing && (
    <PlanSheet
      onJoined={() => {
        joined.current = true;
      }}
      onClose={close}
    />
  );
  return { buttonRef, open: () => setSeeing(true), sheet };
}

/** The words take focus, so a screen reader reads them, when they replace content that held
 * focus (`replaced`) or when focus is outside `scope` (a dialog panel that just opened); never
 * from elsewhere on the page, nor on a page just loaded. */
function useReadOut(textRef: RefObject<HTMLElement>, replaced: boolean, scope?: RefObject<HTMLElement>, waiting = false) {
  useEffect(() => {
    if (waiting) return;
    const active = document.activeElement;
    const lost = !active || active === document.body;
    if ((replaced && lost) || (scope?.current && !scope.current.contains(active)))
      textRef.current?.focus({ preventScroll: true });
  }, [waiting]);
}

/** The plan's refusal, to a reader told they had not chosen yet: another device chose another book. */
const chosenElsewhere = (error: unknown) => error instanceof ApiError && error.status === 402;

/** What the free taste says in this book: its status from the server while the reader has not
 * chosen, asked again when `at` (their place) changes; null where there is nothing to say, and
 * today's invitation stands; undefined until the server has answered. With it, how to change it to
 * what choosing was answered. */
function useTasteOffer(bookId: string | undefined, at: number | undefined) {
  const taste = useTaste(bookId);
  const [offer, setOffer] = useState<"open" | "read" | "waiting" | "elsewhere" | null>();
  useEffect(() => {
    if (!bookId || taste !== "offer") return;
    let live = true;
    api.taste(bookId)
      .then((found) => {
        if (!live) return;
        if (found.book_id) noteTaste(found);
        else setOffer(found.status === "unavailable" ? null : found.status);
      })
      .catch((error) => live && setOffer(chosenElsewhere(error) ? "elsewhere" : null));
    return () => {
      live = false;
    };
  }, [bookId, taste, at]);
  return [taste === "offer" ? offer : taste === "elsewhere" ? taste : null, setOffer] as const;
}

/** Among the chat's shortcuts, always in sight there: the way to the free taste, in the cast,
 * while it may be had in this book or is running in it. */
export function TasteDoor({ bookId, at, onOpen }: { bookId: string; at: number; onOpen: () => void }) {
  const taste = useTaste(bookId);
  const [offer] = useTasteOffer(bookId, at);
  if (offer !== "open" && typeof taste !== "number") return null;
  return <button type="button" className="lp-chip" onClick={onOpen}>{TASTE_DOOR}</button>;
}

/** Under the cast and the story of the free taste, once its last chapter is finished. */
export function TasteEnd({ chapter }: { chapter: string | null }) {
  const { buttonRef, open, sheet } = usePlanSheet();
  return (
    <div className="memory-state mothli-invite">
      <p className="lp-voice">{tasteEnd(chapter)}</p>
      <div>
        <Button ref={buttonRef} variant="primary" aria-haspopup="dialog" onClick={open}>{START_TALKING}</Button>
      </div>
      {sheet}
    </div>
  );
}

/** In place of a panel's content for a reader who does not pay. */
export function MothliInvitation({
  why,
  home = false,
  scope,
  replaced = true,
  bookId,
  at,
}: {
  why: MothliStanding["why"];
  /** The book, where the free taste may be offered in it, and the reader's place in it. */
  bookId?: string;
  at?: number;
  /** The home chat's handwriting rather than a panel's. */
  home?: boolean;
  scope?: RefObject<HTMLElement>;
  replaced?: boolean;
}) {
  const textRef = useRef<HTMLParagraphElement>(null);
  const { buttonRef, open, sheet } = usePlanSheet();
  const [offer, setOffer] = useTasteOffer(bookId, at);
  const [choosing, setChoosing] = useState(false);
  const [failed, setFailed] = useState(false);
  const waiting = offer === undefined;
  useReadOut(textRef, replaced, scope, waiting);
  // The server asks about AI companies before the plan (ADR 0047): so does every panel.
  const consentNeed = useAiConsentNeed();
  // The button they pressed may be gone with the answer: the words in its place take focus, or the
  // tab over the consent step.
  const pressed = useRef(false);
  useEffect(() => {
    if (pressed.current && !choosing && (!document.activeElement || document.activeElement === document.body))
      (textRef.current ?? scope?.current?.querySelector<HTMLElement>(".lp-companion-tabs .is-active"))?.focus({ preventScroll: true });
  }, [choosing]);
  if (consentNeed) return <MothliConsent need={consentNeed} home={home} />;

  const ended = why === "plan";
  if (waiting)
    return <div className="memory-state mothli-invite"><Moth mood="thinking" size={64} /></div>;
  // The panel comes back in its place when the server has fixed the book.
  const choose = async () => {
    if (!bookId || choosing) return;
    pressed.current = true;
    setChoosing(true);
    setFailed(false);
    try {
      const chosen = await api.taste(bookId, true);
      if (chosen.book_id) noteTaste(chosen);
      else setOffer(chosen.status === "unavailable" ? null : chosen.status); // no longer to be had
    } catch (error) {
      // Without the reader's OK about AI companies, the consent step is here instead.
      if (chosenElsewhere(error)) setOffer("elsewhere");
      else setFailed(!aiConsentNeeded());
    } finally {
      setChoosing(false);
    }
  };
  const asking = offer === "open";
  return (
    <div className={home ? "ml-hc-hello mothli-invite mothli-invite--home" : "memory-state mothli-invite"}>
      {!home && <Moth mood={ended ? "sleepy" : "curious"} size={64} />}
      <p ref={textRef} tabIndex={-1} className={home ? "ml-hc-hand" : "lp-voice"}>
        {offer ? TASTE[offer] : INVITATIONS[ended ? "plan" : "new"]}
      </p>
      {failed && <p role="alert">{TASTE.failed}</p>}
      {asking && <div><Button variant="primary" aria-disabled={choosing} onClick={() => void choose()}>{TASTE_YES}</Button></div>}
      <div>
        <Button ref={buttonRef} variant={asking ? "secondary" : "primary"} aria-haspopup="dialog" onClick={open}>
          {ended ? KEEP_TALKING : START_TALKING}
        </Button>
      </div>
      <a href="/?sample=pride" target="_blank" rel="noopener">Try a sample book <span className="sr-only">(opens in a new tab)</span>↗</a>
      {sheet}
    </div>
  );
}

/** The question a reader who does not pay asked anyway, kept: their own words as theirs in the
 * thread, Mothli's invitation about their book and their place in it, one button for the plan
 * sheet, and a way to edit or remove it. Once they have said not now (or come back to it later),
 * "I'll keep this for you." Nothing more is asked of them: no pop-up, no countdown. */
export function KeptQuestion({
  question,
  why,
  book,
  home = false,
  earlier = false,
  scope,
  onEdit,
  onRemove,
}: {
  question: string;
  why: MothliStanding["why"];
  book?: { title?: string | null; place?: string | null };
  /** The home chat's handwriting rather than a panel's. */
  home?: boolean;
  /** Kept in an earlier sitting: it is already waiting. */
  earlier?: boolean;
  scope?: RefObject<HTMLElement>;
  onEdit: () => void;
  onRemove: () => void;
}) {
  const [waiting, setWaiting] = useState(earlier);
  const textRef = useRef<HTMLParagraphElement>(null);
  const { buttonRef, open, sheet } = usePlanSheet(() => setWaiting(true));
  // Only when a dialog panel just opened on it: a question just asked leaves focus in the box.
  useReadOut(textRef, false, scope);
  const consentNeed = useAiConsentNeed();

  const ended = why === "plan";
  const line = keptInvitation(why, book);
  const editOrRemove = (
    <div className="mothli-kept-edit">
      <button type="button" onClick={onEdit}>Edit my question</button>
      <button type="button" onClick={onRemove}>Remove it</button>
    </div>
  );
  // Mothli waits for the reader's OK about AI companies (ADR 0047): the consent step under their
  // question, which is sent once they agree (and, without the plan, the invitation after that).
  if (consentNeed) {
    const step = <MothliConsent need={consentNeed} home={home} asking>{editOrRemove}</MothliConsent>;
    return home ? (
      <div className="ml-hc-thread mothli-kept" role="region" aria-label="Your question, kept">
        <ol className="ml-hc-turns">
          <li className="ml-hc-exchange" data-latest>
            <p className="ml-hc-you"><span className="sr-only">You: </span>{question}</p>
            {step}
          </li>
        </ol>
      </div>
    ) : (
      <section className="mothli-exchange lp-exchange mothli-kept" aria-label="Your question, kept" data-latest-exchange>
        <p className="mothli-question lp-you">{question}</p>
        <div className="mothli-reply lp-reply"><div className="lp-reply-body">{step}</div></div>
      </section>
    );
  }
  const actions = (
    <div className="mothli-kept-actions">
      <div>
        <Button ref={buttonRef} variant="primary" aria-haspopup="dialog" onClick={open}>
          {ended ? KEEP_TALKING : START_TALKING}
        </Button>
      </div>
      {waiting && <p className="mothli-kept-note">{KEPT_FOR_YOU}</p>}
      {editOrRemove}
      {sheet}
    </div>
  );
  return home ? (
    <div className="ml-hc-thread mothli-kept" role="region" aria-label="Your question, kept">
      <ol className="ml-hc-turns">
        <li className="ml-hc-exchange" data-latest>
          <p className="ml-hc-you"><span className="sr-only">You: </span>{question}</p>
          <p ref={textRef} tabIndex={-1} className="ml-hc-reply" aria-live="polite">
            <span className="sr-only">Mothli: </span>{line}
          </p>
          {actions}
        </li>
      </ol>
    </div>
  ) : (
    <section className="mothli-exchange lp-exchange mothli-kept" aria-label="Your question, kept" data-latest-exchange>
      <p className="mothli-question lp-you">{question}</p>
      <div className="mothli-reply lp-reply">
        <div className="lp-reply-body">
          <p ref={textRef} tabIndex={-1} aria-live="polite">{line}</p>
          {actions}
        </div>
      </div>
    </section>
  );
}
