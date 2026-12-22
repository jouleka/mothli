/** The first session (ADR 0069). The rules and the store are the companion core's
 * (`companion/firstSession.ts`); this is the web's one store, in this browser's storage. */
import { useSyncExternalStore } from "react";
import { createFirstSession } from "../companion/firstSession";
import { browserOwner, browserStore } from "../companion/web";

/** How a book opens: from its beginning, with no question about where the reader is, or with
 * Mothli's cast beside it. */
export type Arrival = "start" | "cast";

const store = createFirstSession({ store: browserStore, owner: browserOwner });

export const firstNotes = store.notes;
export const noteFirst = store.note;
export const useFirstNotes = () => useSyncExternalStore(store.subscribe, store.notes, store.notes);

/** Names on the page are switched on (the reader's display settings, on this device). */
export function namesOnPage(): boolean {
  try {
    return localStorage.getItem("mothli.nameTaps") !== "off";
  } catch {
    return true;
  }
}
