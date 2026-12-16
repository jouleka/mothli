/** The home conversation's send path: one conversation across the reader's books. Every sentence
 * shown has already been checked on the server; there is no chapter check here (the home chat is
 * about the whole shelf). Moved unchanged from `shelf/HomeChat.tsx`'s `send`, which now passes
 * what to draw at each step (`HomeSendView`). */
import type { CompanionErrors } from "./errors";
import type { KeptQuestions } from "./keptQuestion";
import { NOTHING_SHOWN } from "./lines";
import { type AbortControllerLike, type HomeChatApi, newAbortController } from "./ports";
import type { HomeTurn, ReadSkipped, SuggestedBook } from "./wire";

export type HomeChatPorts = {
  api: HomeChatApi;
  kept: Pick<KeptQuestions, "keep">;
  errors: CompanionErrors;
};

/** What the panel draws at each step of a send, called in this order. */
export type HomeSendView = {
  /** Without the plan: the question was kept, nothing asked; the box empties if it came from it. */
  keptInstead: (fromBox: boolean) => void;
  /** Asking: clear the lines, show the question in flight (and empty the box if it came from it). */
  started: (question: string, fromBox: boolean) => void;
  /** A checked sentence of the reply arrived. */
  sentence: (text: string) => void;
  /** The reply is complete: the exchange to add, the sentences not yet spoken, and the offers and
   * books it carries (at most three of each; null when none). */
  answered: (reply: {
    turns: [HomeTurn, HomeTurn];
    unsaid: string[];
    offers: ReadSkipped[] | null;
    suggested: SuggestedBook[] | null;
  }) => void;
  /** No reply: Mothli needs the plan (the question is kept just after, no line), a calm pause, or
   * an error line. The question goes back in the box unless it is kept. */
  failed: (outcome: { plan: true } | { pause: string } | { error: string }, question: string) => void;
  /** The send is over, whatever happened. */
  settled: () => void;
};

/** Send a question in the home chat. `busy`: a reply is already on its way; `closed`: Mothli is
 * closed to the reader. `request` holds the reply in flight, so leaving the screen can stop it. */
export async function sendHomeQuestion(
  ports: HomeChatPorts,
  state: { busy: boolean; closed: boolean; request: { current: AbortControllerLike | null } },
  value: string,
  fromBox: boolean,
  view: HomeSendView,
): Promise<void> {
  if (value.length < 2 || state.busy) return;
  // Mothli needs the plan: nothing is asked. The question is kept on screen as theirs, with the
  // invitation under it, and sent once they join.
  if (state.closed) {
    ports.kept.keep("home", value);
    view.keptInstead(fromBox);
    return;
  }
  view.started(value, fromBox);
  const streamed: string[] = [];
  const controller = newAbortController();
  state.request.current = controller;
  try {
    const answer = await ports.api.askHome(value, (sentence) => {
      if (controller.signal.aborted) return;
      streamed.push(sentence);
      view.sentence(sentence);
    }, controller.signal);
    if (controller.signal.aborted) return;
    const claims = answer.claims.map((claim) => claim.text);
    const reply = claims.join(" ") || NOTHING_SHOWN;
    const unsaid = claims.length ? claims.filter((text) => !streamed.includes(text)) : [NOTHING_SHOWN];
    view.answered({
      turns: [{ role: "user", content: value }, { role: "assistant", content: reply, ...(answer.passages?.length ? { passages: answer.passages } : {}) }],
      unsaid,
      offers: answer.offers?.length ? answer.offers.slice(0, 3) : null,
      suggested: answer.suggested?.length ? answer.suggested.slice(0, 3) : null,
    });
  } catch (reason) {
    if (controller.signal.aborted) return;
    // Mothli needs the plan: the question is kept, with the invitation under it, and no line
    // is said.
    if (ports.errors.needsPlan(reason)) {
      view.failed({ plan: true }, value);
      ports.kept.keep("home", value);
      return;
    }
    view.failed(ports.errors.homeFailure(reason), value);
  } finally {
    if (state.request.current === controller) state.request.current = null;
    view.settled();
  }
}

/** The reader is on the plan and their conversation is here: the question kept for them is sent,
 * once, exactly as if they had just asked it (not from the box). Where the server told nothing,
 * it waits. Returns the question to send, already taken out of keeping, or null. */
export function takeHomeKeptQuestion(
  kept: Pick<KeptQuestions, "take">,
  state: { paying: boolean; closed: boolean; loaded: number; conversationShown: boolean; busy: boolean },
): string | null {
  if (!state.paying || state.closed || !state.loaded || !state.conversationShown || state.busy) return null;
  return kept.take("home");
}
