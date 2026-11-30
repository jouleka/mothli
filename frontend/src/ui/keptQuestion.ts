/** Hosted mode: the question a reader who does not pay asked anyway, kept for them (ADR 0046,
 * "Keep their question"). The rules are the companion core's (`companion/keptQuestion.ts`); this
 * is the web's one store, in this browser's storage, with its React hook. */
import { useSyncExternalStore } from "react";
import { createKeptQuestions, type KeptScope } from "../companion/keptQuestion";
import { browserOwner, browserStore } from "../companion/web";

export type { KeptScope } from "../companion/keptQuestion";

export const keptQuestions = createKeptQuestions({ store: browserStore, owner: browserOwner });

/** The question waiting here, if any. */
export const keptQuestion = keptQuestions.get;
/** Keep the reader's question here, in place of any that was waiting. */
export const keepQuestion = keptQuestions.keep;
/** The reader removed it, or took it back into the box to edit. */
export const dropKeptQuestion = keptQuestions.drop;
/** The waiting question, handed out once to be sent. */
export const takeKeptQuestion = keptQuestions.take;

export function useKeptQuestion(scope: KeptScope): string | null {
  const get = () => keptQuestion(scope);
  return useSyncExternalStore(keptQuestions.subscribe, get, get);
}
