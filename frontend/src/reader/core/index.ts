/** The reader core (reader-webview.md 4.3, review R10): the book page's engine and the reading
 * session, without React. `ReaderPage.tsx` is the web's shell over it; the mobile apps' WebView
 * host page (R11) will be another. */
import type { ReaderPreferences } from "../readerPreferenceState";
import { ReaderEngine } from "./engine";
import { ReaderSession, type SessionPorts } from "./session";

export type ReaderCore = { session: ReaderSession; engine: ReaderEngine };

/** A session and its engine for one book on screen (one per book: README.md, "Lifecycle").
 * `host` is the element the book is laid out in; `preferences` the type and layout to start from
 * until the server's arrive. */
export function createReaderCore(
  ports: SessionPorts,
  bookId: string,
  preferences: ReaderPreferences,
  host: () => HTMLElement | null,
): ReaderCore {
  const session = new ReaderSession(ports, bookId, preferences);
  const engine = new ReaderEngine(session.state, ports.ui, ports.store, host);
  session.engine = engine;
  return { session, engine };
}

export { ReaderEngine, findTocHref, type FoliateView } from "./engine";
export { ReaderSession, OPENING_PATIENCE_MS, startingPlaceKey, type ReadingState, type SessionPorts } from "./session";
export type * from "./ports";
