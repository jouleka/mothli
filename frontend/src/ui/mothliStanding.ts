/** Hosted mode: where the reader stands with Mothli (ADR 0045 step 5, ADR 0046). The rules and
 * the store are the companion core's (`companion/standing.ts`); this is the web's one copy of it,
 * with its React hooks. */
import { useSyncExternalStore } from "react";
import { closedIn, createStandingStore } from "../companion/standing";
import { aiConsentNeed, aiConsentNeeded, type ConsentNeed, subscribeAiConsent } from "./aiConsent";

export { MOTHLI_PLAN, standingOf, type MothliStanding } from "../companion/standing";

const store = createStandingStore();

/** Set from the session (and in tests). `readerEmail` is prefilled in the plan sheet's checkout. */
export const setMothliStanding = store.set;
export const mothliStanding = store.get;
export const mothliEmail = store.email;
/** The server refused a Mothli route with `mothli_plan`. */
export const noteMothliPlan = store.notePlan;
/** The plan sheet says the reader is on the plan. */
export const noteMothliJoined = store.noteJoined;
/** Whether Mothli is closed to the reader: new or ended (the invitation stands in place of each
 * Mothli panel), or waiting for their OK about AI companies (the consent step stands there,
 * `ui/aiConsent.ts`). Null (the server told nothing) and paying show Mothli. */
export const mothliClosed = () => store.closed() || aiConsentNeeded();

export function useMothliStanding() {
  return useSyncExternalStore(store.subscribe, mothliStanding, mothliStanding);
}

export function useMothliClosed(): boolean {
  const consent = useAiConsentNeed();
  return closedIn(useMothliStanding()?.state) || consent !== null;
}

/** Whether, and why, Mothli waits for the reader's OK about AI companies (`ui/aiConsent.ts`). */
export function useAiConsentNeed(): ConsentNeed | null {
  return useSyncExternalStore(subscribeAiConsent, aiConsentNeed, aiConsentNeed);
}
